//! Edge response cache for quotes, filings and calendars (spec decision 4).
//!
//! **What is cached.** Only `GET` requests to the routes in [`CachedRoute`], and only
//! responses that are `200`, carry no `Set-Cookie`, no `Cache-Control: no-store`,
//! `private` or `no-cache`, vary on nothing but `Accept-Encoding`, were not made by
//! the gateway itself, and fit in `GATEWAY_CACHE_MAX_ENTRY_BYTES`. None of these
//! routes reads the session, so one stored answer is valid for every visitor.
//!
//! **What bypasses it.** A request carrying `X-OpenAI-Key` or `Authorization`, any
//! conditional or range request (`If-None-Match` and friends go to the app, which
//! answers 304 itself), a client `Cache-Control: no-cache|no-store|max-age=0` or
//! `Pragma: no-cache`, a request body, and, while Python owns sessions, a request
//! without an `fa_session` cookie (so Python can mint one).
//!
//! **Key.** Method, raw path and query, the runtime mode (`APP_MODE`), and the
//! `Accept-Encoding` header bytes; a gzip body is stored as gzip and never re-encoded.
//!
//! **Freshness.** Each route's TTL is at most Python's own TTL for the data behind it
//! ([`CachedRoute::python_ttl`], with the source line), counted from when the
//! response headers arrived. An entry is never served at or after its expiry: there
//! is no stale-while-revalidate and no serving stale on error. The quote card drops a
//! value whose refresh failed (web/src/api/queries.ts), and a stale edge copy would
//! defeat that. Python's caches sit behind this one, so the oldest data a visitor can
//! see is Python's TTL plus the edge TTL; the defaults keep the edge share small.
//!
//! **Single flight.** Concurrent misses on one key wait for the first request's
//! upstream response. If it cannot be stored (or its client leaves), each waiter goes
//! to the app itself, so nothing un-storable is ever shared.
//!
//! **Mode.** `APP_MODE=auto` can switch between demo and live while both processes
//! run, and the SPA rejects a quote whose `is_synthetic` disagrees with the runtime.
//! The gateway cannot see that switch, so the cache is off unless `APP_MODE` is
//! `demo` or `live`. `GATEWAY_CACHE=off` (or a route TTL of 0) is the escape hatch.

use std::collections::{HashMap, VecDeque};
use std::pin::Pin;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use std::task::{Context, Poll};
use std::time::Duration;

use axum::body::Body;
use axum::extract::{Request, State};
use axum::middleware::Next;
use axum::response::Response;
use bytes::{Bytes, BytesMut};
use http::header::{
    ACCEPT_ENCODING, AUTHORIZATION, CACHE_CONTROL, CONTENT_LENGTH, CONTENT_RANGE, IF_MATCH, IF_MODIFIED_SINCE,
    IF_NONE_MATCH, IF_RANGE, IF_UNMODIFIED_SINCE, PRAGMA, RANGE, SET_COOKIE, TRANSFER_ENCODING, VARY,
};
use http::{HeaderMap, HeaderName, Method, StatusCode, Uri};
use http_body::{Body as HttpBody, Frame, SizeHint};
use http_body_util::BodyExt;
use tokio::sync::watch;
use tokio::time::Instant;

use crate::app::AppState;
use crate::config::{CacheMode, Config};
use crate::errors::GatewayError;
use crate::request_id;
use crate::route::{decoded_path, is_param, segments};
use crate::session;

pub const TARGET: &str = "fa_gateway::cache";
pub const X_OPENAI_KEY: HeaderName = HeaderName::from_static("x-openai-key");
pub const DEFAULT_MAX_BYTES: usize = 32 * 1024 * 1024;
pub const DEFAULT_MAX_ENTRY_BYTES: usize = 1024 * 1024;

/// A route the edge cache may serve.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum CachedRoute {
    /// `GET /api/market/{ticker}/quote`
    Quote,
    /// `GET /api/filings/recent`
    FilingsFeed,
    /// `GET /api/companies/{ticker}/filings`
    CompanyFilings,
    /// `GET /api/calendar`
    Calendar,
    /// `GET /api/calendar/earnings/reported`
    ReportedEarnings,
    /// `GET /api/calendar/economic/releases`
    EconomicReleases,
    /// `GET /api/calendar/economic/mentions`
    EconomicMentions,
}

impl CachedRoute {
    pub const ALL: [CachedRoute; 7] = [
        CachedRoute::Quote,
        CachedRoute::FilingsFeed,
        CachedRoute::CompanyFilings,
        CachedRoute::Calendar,
        CachedRoute::ReportedEarnings,
        CachedRoute::EconomicReleases,
        CachedRoute::EconomicMentions,
    ];

    pub fn name(self) -> &'static str {
        match self {
            CachedRoute::Quote => "quote",
            CachedRoute::FilingsFeed => "filings_feed",
            CachedRoute::CompanyFilings => "company_filings",
            CachedRoute::Calendar => "calendar",
            CachedRoute::ReportedEarnings => "reported_earnings",
            CachedRoute::EconomicReleases => "economic_releases",
            CachedRoute::EconomicMentions => "economic_mentions",
        }
    }

    pub fn ttl_env(self) -> &'static str {
        match self {
            CachedRoute::Quote => "GATEWAY_CACHE_TTL_QUOTE",
            CachedRoute::FilingsFeed => "GATEWAY_CACHE_TTL_FILINGS_FEED",
            CachedRoute::CompanyFilings => "GATEWAY_CACHE_TTL_COMPANY_FILINGS",
            CachedRoute::Calendar => "GATEWAY_CACHE_TTL_CALENDAR",
            CachedRoute::ReportedEarnings => "GATEWAY_CACHE_TTL_REPORTED_EARNINGS",
            CachedRoute::EconomicReleases => "GATEWAY_CACHE_TTL_ECONOMIC_RELEASES",
            CachedRoute::EconomicMentions => "GATEWAY_CACHE_TTL_ECONOMIC_MENTIONS",
        }
    }

    /// Python's TTL for the data this route serves; the edge TTL may not exceed it.
    pub fn python_ttl(self) -> Duration {
        match self {
            CachedRoute::Quote | CachedRoute::CompanyFilings => Duration::from_secs(120),
            _ => Duration::from_secs(60),
        }
    }

    /// Where [`Self::python_ttl`] comes from.
    pub fn python_source(self) -> &'static str {
        match self {
            CachedRoute::Quote => {
                "api/services/charts.py `_intraday` @_cached_history(ttl=120), behind market.live_quote; \
                 demo quotes are deterministic (market.demo_quote)"
            }
            CachedRoute::FilingsFeed => "api/services/console.py `recent_filings` @cached(ttl=60)",
            CachedRoute::CompanyFilings => "api/services/console.py `filings_for` @cached(ttl=120)",
            _ => {
                "api/services/calendar_cache.py FAILURE_TTL_SECONDS = 60 (successes 900 s); the edge cannot \
                 tell a degraded calendar from a healthy one, so it uses the shorter"
            }
        }
    }

    pub fn default_ttl(self) -> Duration {
        match self {
            CachedRoute::Quote | CachedRoute::FilingsFeed => Duration::from_secs(30),
            _ => Duration::from_secs(60),
        }
    }

    pub fn index(self) -> usize {
        self as usize
    }
}

/// The cached route a path goes to, on the decoded path as FastAPI routes it.
pub fn classify(path: &str) -> Option<CachedRoute> {
    let decoded = decoded_path(path);
    let parts = segments(&decoded)?;
    match parts.as_slice() {
        [b"api", b"market", ticker, b"quote"] if is_param(ticker) => Some(CachedRoute::Quote),
        [b"api", b"filings", b"recent"] => Some(CachedRoute::FilingsFeed),
        [b"api", b"companies", ticker, b"filings"] if is_param(ticker) => Some(CachedRoute::CompanyFilings),
        [b"api", b"calendar"] => Some(CachedRoute::Calendar),
        [b"api", b"calendar", b"earnings", b"reported"] => Some(CachedRoute::ReportedEarnings),
        [b"api", b"calendar", b"economic", b"releases"] => Some(CachedRoute::EconomicReleases),
        [b"api", b"calendar", b"economic", b"mentions"] => Some(CachedRoute::EconomicMentions),
        _ => None,
    }
}

/// TTLs and size bounds.
#[derive(Clone, Debug, PartialEq)]
pub struct CacheSettings {
    pub ttl: [Duration; 7],
    pub max_bytes: usize,
    pub max_entry_bytes: usize,
}

impl Default for CacheSettings {
    fn default() -> Self {
        CacheSettings {
            ttl: CachedRoute::ALL.map(CachedRoute::default_ttl),
            max_bytes: DEFAULT_MAX_BYTES,
            max_entry_bytes: DEFAULT_MAX_ENTRY_BYTES,
        }
    }
}

/// Why a request skipped the cache.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Bypass {
    OpenAiKey,
    Authorization,
    Conditional,
    ClientNoCache,
    RequestBody,
    FirstContact,
}

fn directive_names(headers: &HeaderMap, name: &HeaderName) -> Vec<String> {
    headers
        .get_all(name)
        .iter()
        .filter_map(|value| value.to_str().ok())
        .flat_map(|value| value.split(','))
        .map(|directive| directive.trim().to_ascii_lowercase())
        .filter(|directive| !directive.is_empty())
        .collect()
}

/// The reason this request must not be answered from, or stored in, the cache.
pub fn bypass_reason(headers: &HeaderMap, sessions_native: bool) -> Option<Bypass> {
    if headers.contains_key(&X_OPENAI_KEY) {
        return Some(Bypass::OpenAiKey);
    }
    if headers.contains_key(AUTHORIZATION) {
        return Some(Bypass::Authorization);
    }
    let conditional = [IF_NONE_MATCH, IF_MODIFIED_SINCE, IF_MATCH, IF_UNMODIFIED_SINCE, IF_RANGE, RANGE];
    if conditional.iter().any(|name| headers.contains_key(name)) {
        return Some(Bypass::Conditional);
    }
    let no_cache = directive_names(headers, &CACHE_CONTROL)
        .iter()
        .any(|directive| matches!(directive.replace(' ', "").as_str(), "no-cache" | "no-store" | "max-age=0"));
    let pragma = directive_names(headers, &PRAGMA).iter().any(|directive| directive == "no-cache");
    if no_cache || pragma {
        return Some(Bypass::ClientNoCache);
    }
    let declared = headers
        .get(CONTENT_LENGTH)
        .and_then(|value| value.to_str().ok())
        .is_some_and(|value| value.trim() != "0");
    if declared || headers.contains_key(TRANSFER_ENCODING) {
        return Some(Bypass::RequestBody);
    }
    let cookie_missing = session::session_cookie_value(headers).map_or(true, |value| value.is_empty());
    if !sessions_native && cookie_missing {
        return Some(Bypass::FirstContact);
    }
    None
}

/// True when the app's response may be stored and shared.
pub fn storable(response: &Response) -> bool {
    let headers = response.headers();
    let cache_control = directive_names(headers, &CACHE_CONTROL);
    let forbidden = cache_control.iter().any(|directive| {
        let name = directive.split('=').next().unwrap_or("").trim();
        matches!(name, "no-store" | "private" | "no-cache")
    });
    let vary_ok = directive_names(headers, &VARY).iter().all(|token| token == "accept-encoding");
    response.status() == StatusCode::OK
        && response.extensions().get::<GatewayError>().is_none()
        && !headers.contains_key(SET_COOKIE)
        && !headers.contains_key(CONTENT_RANGE)
        && !forbidden
        && vary_ok
}

/// Method, raw path and query, runtime mode and `Accept-Encoding`, NUL-separated.
pub fn cache_key(method: &Method, uri: &Uri, mode: &str, headers: &HeaderMap) -> Vec<u8> {
    let mut key = Vec::with_capacity(96);
    key.extend_from_slice(method.as_str().as_bytes());
    key.push(0);
    key.extend_from_slice(uri.path_and_query().map_or(uri.path(), |value| value.as_str()).as_bytes());
    key.push(0);
    key.extend_from_slice(mode.as_bytes());
    key.push(0);
    for value in headers.get_all(ACCEPT_ENCODING) {
        key.extend_from_slice(value.as_bytes());
        key.push(b'\n');
    }
    key
}

/// One stored response.
pub struct Stored {
    headers: HeaderMap,
    body: Bytes,
    expires: Instant,
    size: usize,
}

impl Stored {
    fn new(headers: &HeaderMap, body: Bytes, expires: Instant, key_length: usize) -> Self {
        let mut headers = headers.clone();
        headers.remove(request_id::HEADER);
        let header_bytes: usize = headers.iter().map(|(name, value)| name.as_str().len() + value.len()).sum();
        let size = body.len() + header_bytes + key_length;
        Stored { headers, body, expires, size }
    }

    fn response(&self) -> Response {
        let mut response = Response::new(Body::from(self.body.clone()));
        *response.headers_mut() = self.headers.clone();
        response
    }
}

#[derive(Clone)]
enum Flight {
    Stored(Arc<Stored>),
    NotStored,
}

#[derive(Default)]
struct Store {
    entries: HashMap<Vec<u8>, Arc<Stored>>,
    bytes: usize,
}

impl Store {
    fn fresh(&mut self, key: &[u8], now: Instant) -> Option<Arc<Stored>> {
        let entry = self.entries.get(key)?;
        if now < entry.expires {
            return Some(entry.clone());
        }
        self.remove(key);
        None
    }

    fn remove(&mut self, key: &[u8]) {
        if let Some(old) = self.entries.remove(key) {
            self.bytes -= old.size;
        }
    }

    fn insert(&mut self, key: Vec<u8>, entry: Arc<Stored>, now: Instant, max_bytes: usize) {
        self.remove(&key);
        if entry.size > max_bytes {
            return;
        }
        if self.bytes + entry.size > max_bytes {
            let expired: Vec<Vec<u8>> =
                self.entries.iter().filter(|(_, stored)| now >= stored.expires).map(|(key, _)| key.clone()).collect();
            for key in expired {
                self.remove(&key);
            }
        }
        while self.bytes + entry.size > max_bytes {
            let soonest = self.entries.iter().min_by_key(|(_, stored)| stored.expires).map(|(key, _)| key.clone());
            match soonest {
                Some(key) => self.remove(&key),
                None => break,
            }
        }
        self.bytes += entry.size;
        self.entries.insert(key, entry);
    }
}

/// Counters, for tests and the shutdown log.
#[derive(Debug, Default)]
pub struct CacheStats {
    pub hits: AtomicU64,
    pub misses: AtomicU64,
    pub stores: AtomicU64,
    pub coalesced: AtomicU64,
    pub bypasses: AtomicU64,
    pub not_stored: AtomicU64,
    pub fallbacks: AtomicU64,
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct CacheCounts {
    pub hits: u64,
    pub misses: u64,
    pub stores: u64,
    pub coalesced: u64,
    pub bypasses: u64,
    pub not_stored: u64,
    pub fallbacks: u64,
}

impl CacheStats {
    pub fn counts(&self) -> CacheCounts {
        let read = |counter: &AtomicU64| counter.load(Ordering::Relaxed);
        CacheCounts {
            hits: read(&self.hits),
            misses: read(&self.misses),
            stores: read(&self.stores),
            coalesced: read(&self.coalesced),
            bypasses: read(&self.bypasses),
            not_stored: read(&self.not_stored),
            fallbacks: read(&self.fallbacks),
        }
    }
}

fn bump(counter: &AtomicU64) {
    counter.fetch_add(1, Ordering::Relaxed);
}

pub struct EdgeCache {
    mode: &'static str,
    settings: CacheSettings,
    store: Mutex<Store>,
    flights: Mutex<HashMap<Vec<u8>, watch::Receiver<Option<Flight>>>>,
    pub stats: CacheStats,
}

enum Role {
    Hit(Arc<Stored>),
    Follower(watch::Receiver<Option<Flight>>),
    Leader(FlightGuard),
}

/// Held by the request that fetches a missing key; waiters are released when it
/// finishes or, if it is dropped first, fall back to fetching themselves.
struct FlightGuard {
    cache: Arc<EdgeCache>,
    key: Vec<u8>,
    sender: Option<watch::Sender<Option<Flight>>>,
}

impl FlightGuard {
    fn finish(mut self, flight: Flight) {
        self.cache.flights.lock().expect("flight lock").remove(&self.key);
        if let Some(sender) = self.sender.take() {
            sender.send_replace(Some(flight));
        }
    }
}

impl Drop for FlightGuard {
    fn drop(&mut self) {
        if self.sender.is_some() {
            self.cache.flights.lock().expect("flight lock").remove(&self.key);
        }
    }
}

impl EdgeCache {
    pub fn new(config: &Config) -> Self {
        EdgeCache {
            mode: config.app_mode.as_str(),
            settings: config.cache_settings.clone(),
            store: Mutex::new(Store::default()),
            flights: Mutex::new(HashMap::new()),
            stats: CacheStats::default(),
        }
    }

    pub fn ttl(&self, route: CachedRoute) -> Duration {
        self.settings.ttl[route.index()]
    }

    /// Entries held (including any not yet swept after expiry) and their bytes.
    pub fn usage(&self) -> (usize, usize) {
        let store = self.store.lock().expect("cache lock");
        (store.entries.len(), store.bytes)
    }

    fn lookup(&self, key: &[u8], now: Instant) -> Option<Arc<Stored>> {
        self.store.lock().expect("cache lock").fresh(key, now)
    }

    fn join(self: &Arc<Self>, key: &[u8], now: Instant) -> Role {
        let mut flights = self.flights.lock().expect("flight lock");
        if let Some(hit) = self.lookup(key, now) {
            return Role::Hit(hit);
        }
        if let Some(receiver) = flights.get(key) {
            return Role::Follower(receiver.clone());
        }
        let (sender, receiver) = watch::channel(None);
        flights.insert(key.to_vec(), receiver);
        Role::Leader(FlightGuard { cache: self.clone(), key: key.to_vec(), sender: Some(sender) })
    }
}

pub async fn layer(State(state): State<AppState>, request: Request, next: Next) -> Response {
    if state.effective.cache != CacheMode::On || request.method() != Method::GET {
        return next.run(request).await;
    }
    let Some(route) = classify(request.uri().path()) else {
        return next.run(request).await;
    };
    let cache = state.cache.clone();
    let ttl = cache.ttl(route);
    if ttl.is_zero() {
        return next.run(request).await;
    }
    if let Some(reason) = bypass_reason(request.headers(), state.sessions.is_native()) {
        bump(&cache.stats.bypasses);
        tracing::debug!(target: TARGET, route = route.name(), reason = ?reason, "cache bypassed");
        return next.run(request).await;
    }
    let key = cache_key(request.method(), request.uri(), cache.mode, request.headers());
    let now = Instant::now();
    if let Some(hit) = cache.lookup(&key, now) {
        bump(&cache.stats.hits);
        return hit.response();
    }
    match cache.join(&key, now) {
        Role::Hit(hit) => {
            bump(&cache.stats.hits);
            hit.response()
        }
        Role::Follower(mut receiver) => {
            let flight = receiver.wait_for(Option::is_some).await.ok().and_then(|value| value.clone());
            if let Some(Flight::Stored(stored)) = flight {
                bump(&cache.stats.coalesced);
                return stored.response();
            }
            bump(&cache.stats.fallbacks);
            next.run(request).await
        }
        Role::Leader(guard) => {
            bump(&cache.stats.misses);
            let response = next.run(request).await;
            let received = Instant::now();
            if !storable(&response) {
                bump(&cache.stats.not_stored);
                guard.finish(Flight::NotStored);
                return response;
            }
            let (parts, body) = response.into_parts();
            match collect_capped(body, cache.settings.max_entry_bytes).await {
                Collected::Complete(bytes) => {
                    let stored = Arc::new(Stored::new(&parts.headers, bytes.clone(), received + ttl, key.len()));
                    cache.store.lock().expect("cache lock").insert(key, stored.clone(), received, cache.settings.max_bytes);
                    bump(&cache.stats.stores);
                    guard.finish(Flight::Stored(stored));
                    Response::from_parts(parts, Body::from(bytes))
                }
                Collected::Partial(replay) => {
                    bump(&cache.stats.not_stored);
                    guard.finish(Flight::NotStored);
                    Response::from_parts(parts, Body::new(replay))
                }
            }
        }
    }
}

enum Collected {
    Complete(Bytes),
    Partial(ReplayBody),
}

/// Read the body up to `cap` bytes. Past the cap, on trailers, or on an error, hand
/// back what was read followed by the rest, so the client sees exactly what the app sent.
async fn collect_capped(mut body: Body, cap: usize) -> Collected {
    let mut frames: VecDeque<Frame<Bytes>> = VecDeque::new();
    let mut size = 0usize;
    loop {
        match body.frame().await {
            None => {
                let mut joined = BytesMut::with_capacity(size);
                for frame in frames {
                    if let Ok(data) = frame.into_data() {
                        joined.extend_from_slice(&data);
                    }
                }
                return Collected::Complete(joined.freeze());
            }
            Some(Ok(frame)) => {
                let is_data = frame.is_data();
                if let Some(data) = frame.data_ref() {
                    size += data.len();
                }
                frames.push_back(frame);
                if !is_data || size > cap {
                    return Collected::Partial(ReplayBody { frames, error: None, rest: Some(body) });
                }
            }
            Some(Err(error)) => return Collected::Partial(ReplayBody { frames, error: Some(error), rest: None }),
        }
    }
}

/// Frames already read, then an error or the rest of the original body.
pub struct ReplayBody {
    frames: VecDeque<Frame<Bytes>>,
    error: Option<axum::Error>,
    rest: Option<Body>,
}

impl HttpBody for ReplayBody {
    type Data = Bytes;
    type Error = axum::Error;

    fn poll_frame(mut self: Pin<&mut Self>, cx: &mut Context<'_>) -> Poll<Option<Result<Frame<Bytes>, axum::Error>>> {
        let this = &mut *self;
        if let Some(frame) = this.frames.pop_front() {
            return Poll::Ready(Some(Ok(frame)));
        }
        if let Some(error) = this.error.take() {
            return Poll::Ready(Some(Err(error)));
        }
        match this.rest.as_mut() {
            Some(rest) => Pin::new(rest).poll_frame(cx),
            None => Poll::Ready(None),
        }
    }

    fn is_end_stream(&self) -> bool {
        self.frames.is_empty() && self.error.is_none() && self.rest.as_ref().map_or(true, HttpBody::is_end_stream)
    }

    fn size_hint(&self) -> SizeHint {
        SizeHint::default()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use http::HeaderValue;

    fn headers(pairs: &[(&'static str, &'static str)]) -> HeaderMap {
        let mut map = HeaderMap::new();
        for (name, value) in pairs {
            map.append(HeaderName::from_static(name), HeaderValue::from_static(value));
        }
        map
    }

    fn ok_with(pairs: &[(&'static str, &'static str)]) -> Response {
        let mut response = Response::new(Body::empty());
        *response.headers_mut() = headers(pairs);
        response
    }

    #[test]
    fn covered_routes_are_classified() {
        assert_eq!(classify("/api/market/AAPL/quote"), Some(CachedRoute::Quote));
        assert_eq!(classify("/api/filings/recent"), Some(CachedRoute::FilingsFeed));
        assert_eq!(classify("/api/companies/MSFT/filings"), Some(CachedRoute::CompanyFilings));
        assert_eq!(classify("/api/calendar"), Some(CachedRoute::Calendar));
        assert_eq!(classify("/api/calendar/earnings/reported"), Some(CachedRoute::ReportedEarnings));
        assert_eq!(classify("/api/calendar/economic/releases"), Some(CachedRoute::EconomicReleases));
        assert_eq!(classify("/api/calendar/economic/mentions"), Some(CachedRoute::EconomicMentions));
    }

    #[test]
    fn other_routes_are_never_cached() {
        for path in [
            "/api/runtime",
            "/api/market/AAPL/history",
            "/api/market//quote",
            "/api/calendar/",
            "/api/calendar/economic/sources/abc",
            "/api/companies/AAPL/financials",
            "/api/answers",
        ] {
            assert_eq!(classify(path), None, "{path}");
        }
    }

    #[test]
    fn no_edge_ttl_exceeds_pythons() {
        for route in CachedRoute::ALL {
            assert!(route.default_ttl() <= route.python_ttl(), "{}", route.name());
            assert!(!route.default_ttl().is_zero());
        }
    }

    #[test]
    fn requests_with_a_key_credentials_conditions_or_bodies_bypass() {
        assert_eq!(bypass_reason(&headers(&[("x-openai-key", "sk-x")]), true), Some(Bypass::OpenAiKey));
        assert_eq!(bypass_reason(&headers(&[("authorization", "Bearer x")]), true), Some(Bypass::Authorization));
        assert_eq!(bypass_reason(&headers(&[("if-none-match", "\"v1\"")]), true), Some(Bypass::Conditional));
        assert_eq!(bypass_reason(&headers(&[("cache-control", "no-cache")]), true), Some(Bypass::ClientNoCache));
        assert_eq!(bypass_reason(&headers(&[("cache-control", "max-age=0")]), true), Some(Bypass::ClientNoCache));
        assert_eq!(bypass_reason(&headers(&[("pragma", "no-cache")]), true), Some(Bypass::ClientNoCache));
        assert_eq!(bypass_reason(&headers(&[("content-length", "3")]), true), Some(Bypass::RequestBody));
        assert_eq!(bypass_reason(&headers(&[("content-length", "0")]), true), None);
    }

    #[test]
    fn while_python_owns_sessions_a_cookieless_request_goes_to_python() {
        assert_eq!(bypass_reason(&HeaderMap::new(), false), Some(Bypass::FirstContact));
        assert_eq!(bypass_reason(&headers(&[("cookie", "fa_session=")]), false), Some(Bypass::FirstContact));
        assert_eq!(bypass_reason(&headers(&[("cookie", "fa_session=a.b")]), false), None);
        assert_eq!(bypass_reason(&HeaderMap::new(), true), None);
    }

    #[test]
    fn only_plain_shareable_200s_are_storable() {
        assert!(storable(&ok_with(&[("content-type", "application/json"), ("vary", "Accept-Encoding")])));
        assert!(!storable(&ok_with(&[("set-cookie", "fa_session=a.b")])));
        assert!(!storable(&ok_with(&[("cache-control", "private, no-store")])));
        assert!(!storable(&ok_with(&[("cache-control", "no-cache")])));
        assert!(!storable(&ok_with(&[("vary", "Cookie")])));
        assert!(!storable(&ok_with(&[("vary", "*")])));
        let mut not_ok = ok_with(&[]);
        *not_ok.status_mut() = StatusCode::SERVICE_UNAVAILABLE;
        assert!(!storable(&not_ok));
        let mut gateway_made = ok_with(&[]);
        gateway_made.extensions_mut().insert(GatewayError::UpstreamTimeout);
        assert!(!storable(&gateway_made));
    }

    #[test]
    fn the_key_separates_query_mode_and_encoding() {
        let uri: Uri = "/api/market/AAPL/quote".parse().unwrap();
        let queried: Uri = "/api/market/AAPL/quote?x=1".parse().unwrap();
        let gzip = headers(&[("accept-encoding", "gzip")]);
        let plain = HeaderMap::new();
        let base = cache_key(&Method::GET, &uri, "live", &plain);
        assert_ne!(base, cache_key(&Method::GET, &queried, "live", &plain));
        assert_ne!(base, cache_key(&Method::GET, &uri, "demo", &plain));
        assert_ne!(base, cache_key(&Method::GET, &uri, "live", &gzip));
        assert_eq!(base, cache_key(&Method::GET, &uri, "live", &HeaderMap::new()));
    }

    #[test]
    fn the_store_evicts_expired_then_soonest_to_expire_within_its_byte_budget() {
        let now = Instant::now();
        let entry = |seconds: u64| Arc::new(Stored::new(&HeaderMap::new(), Bytes::from(vec![b'x'; 90]), now + Duration::from_secs(seconds), 10));
        let mut store = Store::default();
        store.insert(b"a".to_vec(), entry(10), now, 250);
        store.insert(b"b".to_vec(), entry(20), now, 250);
        store.insert(b"c".to_vec(), entry(30), now, 250);
        assert_eq!(store.entries.len(), 2);
        assert!(!store.entries.contains_key(b"a".as_slice()));
        assert_eq!(store.bytes, 200);
        store.insert(b"huge".to_vec(), Arc::new(Stored::new(&HeaderMap::new(), Bytes::from(vec![0; 300]), now, 4)), now, 250);
        assert!(!store.entries.contains_key(b"huge".as_slice()));
    }

    #[test]
    fn an_entry_is_not_served_at_or_after_its_expiry() {
        let now = Instant::now();
        let mut store = Store::default();
        store.insert(b"k".to_vec(), Arc::new(Stored::new(&HeaderMap::new(), Bytes::new(), now + Duration::from_secs(5), 1)), now, 1_000);
        assert!(store.fresh(b"k", now + Duration::from_millis(4_999)).is_some());
        assert!(store.fresh(b"k", now + Duration::from_secs(5)).is_none());
        assert_eq!(store.bytes, 0);
    }
}

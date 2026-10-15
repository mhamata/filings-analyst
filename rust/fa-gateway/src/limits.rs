//! Edge rate limits (spec decision 3): token buckets in front of the write routes and
//! a cap on sessions minted per client address.
//!
//! The authoritative controls stay in Python: the question quota, the write limiter,
//! the key-check limiters and the ingest slots. These buckets only see bursts before
//! they reach the app, and every default is at least twice Python's own per-session
//! limit, so one honest browser session never meets them first.
//!
//! | Rule | Routes (POST) | Per session | Per IP (IPv6 /64) |
//! |---|---|---|---|
//! | answers | `/api/answers` | 20 / 60 s | 60 / 60 s |
//! | ingest | `/api/companies/{ticker}/ingest` | 10 / 60 s | 30 / 60 s |
//! | keys | `/api/keys/validate` | 10 / 60 s | 30 / 60 s |
//! | rating | `/api/answers/{id}/rating`, `/background-rating` | 60 / 60 s | 240 / 60 s |
//! | console | `/api/console/view` | 60 / 60 s | 240 / 60 s |
//! | mint | any request that needs a new session | n/a | 120 / 3600 s |
//!
//! Each is a bucket of `count` tokens refilled continuously over `per`, tunable with
//! `GATEWAY_LIMIT_<RULE>_<IP|SESSION>=<count>/<seconds>` and `GATEWAY_LIMIT_MINT_IP`.
//!
//! Modes (`GATEWAY_LIMITS`): `off` does nothing; `log` (the default) keeps the same
//! accounting and logs what would be refused without changing any response;
//! `enforce` answers 429 in the app's envelope with `Retry-After`. A refused request
//! takes no tokens. Over the mint cap, enforcement refuses writes (429) but still
//! serves reads, without a cookie, so a shared address never loses read access.
//!
//! Memory is bounded: buckets that have refilled are swept every minute, and at most
//! `GATEWAY_LIMIT_MAX_KEYS` (100,000) are tracked; past that, new keys go untracked
//! (allowed) and a warning is logged. Log lines carry per-process pseudonymous
//! fingerprints, never an address or a session id.

use std::collections::HashMap;
use std::net::IpAddr;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Mutex;
use std::time::Duration;

use axum::extract::{Request, State};
use axum::middleware::Next;
use axum::response::Response;
use hmac::{Hmac, Mac};
use http::Method;
use sha2::Sha256;
use tokio::time::Instant;

use crate::app::AppState;
use crate::client_ip::{client_ip, ip_key, IpKey};
use crate::config::{LimitsMode, Rate};
use crate::errors;
use crate::logging::redact;
use crate::request_id::RequestId;
use crate::route::{decoded_path, is_param, segments};
use crate::session::Session;

pub const TARGET: &str = "fa_gateway::limits";
const SWEEP_EVERY: Duration = Duration::from_secs(60);
const FULL_SWEEP_SPACING: Duration = Duration::from_secs(1);
const UNTRACKED_WARNING_SPACING: Duration = Duration::from_secs(60);
/// Reads over the mint cap are summarised at most this often: a health checker or a
/// crawler that never keeps cookies would otherwise write a line per request.
const READ_SUMMARY_SPACING: Duration = Duration::from_secs(60);

/// A write route with its own buckets.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum RouteClass {
    Answers,
    Ingest,
    Keys,
    Rating,
    Console,
}

impl RouteClass {
    pub const ALL: [RouteClass; 5] =
        [RouteClass::Answers, RouteClass::Ingest, RouteClass::Keys, RouteClass::Rating, RouteClass::Console];

    pub fn name(self) -> &'static str {
        match self {
            RouteClass::Answers => "answers",
            RouteClass::Ingest => "ingest",
            RouteClass::Keys => "keys",
            RouteClass::Rating => "rating",
            RouteClass::Console => "console",
        }
    }

    pub fn ip_env(self) -> &'static str {
        match self {
            RouteClass::Answers => "GATEWAY_LIMIT_ANSWERS_IP",
            RouteClass::Ingest => "GATEWAY_LIMIT_INGEST_IP",
            RouteClass::Keys => "GATEWAY_LIMIT_KEYS_IP",
            RouteClass::Rating => "GATEWAY_LIMIT_RATING_IP",
            RouteClass::Console => "GATEWAY_LIMIT_CONSOLE_IP",
        }
    }

    pub fn session_env(self) -> &'static str {
        match self {
            RouteClass::Answers => "GATEWAY_LIMIT_ANSWERS_SESSION",
            RouteClass::Ingest => "GATEWAY_LIMIT_INGEST_SESSION",
            RouteClass::Keys => "GATEWAY_LIMIT_KEYS_SESSION",
            RouteClass::Rating => "GATEWAY_LIMIT_RATING_SESSION",
            RouteClass::Console => "GATEWAY_LIMIT_CONSOLE_SESSION",
        }
    }

    pub fn default_ip(self) -> Rate {
        match self {
            RouteClass::Answers => Rate::per_minute(60),
            RouteClass::Ingest | RouteClass::Keys => Rate::per_minute(30),
            RouteClass::Rating | RouteClass::Console => Rate::per_minute(240),
        }
    }

    pub fn default_session(self) -> Rate {
        match self {
            RouteClass::Answers => Rate::per_minute(20),
            RouteClass::Ingest | RouteClass::Keys => Rate::per_minute(10),
            RouteClass::Rating | RouteClass::Console => Rate::per_minute(60),
        }
    }

    fn index(self) -> usize {
        self as usize
    }
}

/// The limited route a request goes to, matched on the decoded path as FastAPI routes
/// it. Trailing-slash spellings are not matched: FastAPI answers them with a 307 to
/// the matched spelling, which is then counted.
pub fn classify(method: &Method, path: &str) -> Option<RouteClass> {
    if method != Method::POST {
        return None;
    }
    let decoded = decoded_path(path);
    let parts = segments(&decoded)?;
    match parts.as_slice() {
        [b"api", b"answers"] => Some(RouteClass::Answers),
        [b"api", b"answers", id, b"rating" | b"background-rating"] if is_param(id) => Some(RouteClass::Rating),
        [b"api", b"companies", ticker, b"ingest"] if is_param(ticker) => Some(RouteClass::Ingest),
        [b"api", b"keys", b"validate"] => Some(RouteClass::Keys),
        [b"api", b"console", b"view"] => Some(RouteClass::Console),
        _ => None,
    }
}

/// Bucket rates per rule.
#[derive(Clone, Debug, PartialEq)]
pub struct LimitSettings {
    pub ip: [Rate; 5],
    pub session: [Rate; 5],
    pub mint_ip: Rate,
    pub max_keys: usize,
}

pub const DEFAULT_MINT_IP: Rate = Rate { count: 120, per: Duration::from_secs(3600) };
pub const DEFAULT_MAX_KEYS: usize = 100_000;

impl Default for LimitSettings {
    fn default() -> Self {
        LimitSettings {
            ip: RouteClass::ALL.map(RouteClass::default_ip),
            session: RouteClass::ALL.map(RouteClass::default_session),
            mint_ip: DEFAULT_MINT_IP,
            max_keys: DEFAULT_MAX_KEYS,
        }
    }
}

/// One bucket's identity.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum Rule {
    Ip(RouteClass),
    Session(RouteClass),
    MintIp,
}

impl Rule {
    pub fn name(self) -> &'static str {
        match self {
            Rule::Ip(RouteClass::Answers) => "answers_ip",
            Rule::Ip(RouteClass::Ingest) => "ingest_ip",
            Rule::Ip(RouteClass::Keys) => "keys_ip",
            Rule::Ip(RouteClass::Rating) => "rating_ip",
            Rule::Ip(RouteClass::Console) => "console_ip",
            Rule::Session(RouteClass::Answers) => "answers_session",
            Rule::Session(RouteClass::Ingest) => "ingest_session",
            Rule::Session(RouteClass::Keys) => "keys_session",
            Rule::Session(RouteClass::Rating) => "rating_session",
            Rule::Session(RouteClass::Console) => "console_session",
            Rule::MintIp => "mint_ip",
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
enum Subject {
    Ip(IpKey),
    Session(u128),
}

#[derive(Clone, Copy, Debug)]
struct Bucket {
    tokens: f64,
    updated: Instant,
    rate: Rate,
}

impl Bucket {
    fn level(&self, now: Instant) -> f64 {
        let elapsed = now.saturating_duration_since(self.updated).as_secs_f64();
        (self.tokens + elapsed * self.rate.per_second()).min(f64::from(self.rate.count))
    }

    fn full_at(&self) -> Instant {
        let missing = f64::from(self.rate.count) - self.tokens;
        self.updated + self.rate.time_for(missing)
    }
}

/// The outcome of a check.
#[derive(Clone, Debug, PartialEq)]
pub enum Verdict {
    Allowed,
    Exceeded { rules: Vec<Rule>, retry_after: Duration },
}

/// What the session layer does for a request that needs a new session.
pub enum MintDecision {
    Mint,
    /// Over the cap under enforcement, on a read: serve it without a cookie.
    Ephemeral,
    /// Over the cap under enforcement, on a limited write.
    Refuse(Response),
}

#[derive(Debug, Default)]
pub struct LimitStats {
    /// Requests that met at least one bucket.
    pub checked: AtomicU64,
    /// Requests over a bucket (logged in either mode).
    pub exceeded: AtomicU64,
    /// Requests refused or served without a cookie under enforcement.
    pub enforced: AtomicU64,
    /// Bucket insertions skipped because the store was full.
    pub untracked: AtomicU64,
}

struct Store {
    buckets: HashMap<(Rule, Subject), Bucket>,
    last_sweep: Instant,
    last_untracked_warning: Option<Instant>,
}

#[derive(Default)]
struct ReadSummary {
    last: Option<Instant>,
    pending: u64,
}

pub struct EdgeLimits {
    mode: LimitsMode,
    settings: LimitSettings,
    trust_fly_headers: bool,
    store: Mutex<Store>,
    read_summary: Mutex<ReadSummary>,
    fingerprint_key: [u8; 32],
    pub stats: LimitStats,
}

impl EdgeLimits {
    pub fn new(mode: LimitsMode, settings: LimitSettings, trust_fly_headers: bool) -> Self {
        let mut fingerprint_key = [0u8; 32];
        getrandom::fill(&mut fingerprint_key).expect("the operating system provides randomness");
        EdgeLimits {
            mode,
            settings,
            trust_fly_headers,
            store: Mutex::new(Store { buckets: HashMap::new(), last_sweep: Instant::now(), last_untracked_warning: None }),
            read_summary: Mutex::new(ReadSummary::default()),
            fingerprint_key,
            stats: LimitStats::default(),
        }
    }

    pub fn mode(&self) -> LimitsMode {
        self.mode
    }

    /// Buckets currently held in memory.
    pub fn tracked(&self) -> usize {
        self.store.lock().expect("limit store lock").buckets.len()
    }

    /// Check a write: the per-IP bucket and, when the session is verified, the
    /// per-session bucket. Both are taken together or not at all.
    pub fn check_write(&self, class: RouteClass, ip: Option<IpAddr>, session: Option<&str>, now: Instant) -> Verdict {
        let mut wants = Vec::with_capacity(2);
        if let Some(ip) = ip {
            wants.push((Rule::Ip(class), Subject::Ip(ip_key(ip)), self.settings.ip[class.index()]));
        }
        if let Some(id) = session.and_then(|id| u128::from_str_radix(id, 16).ok()) {
            wants.push((Rule::Session(class), Subject::Session(id), self.settings.session[class.index()]));
        }
        self.take(&wants, now)
    }

    /// Check one more minted session for this address.
    pub fn check_mint(&self, ip: Option<IpAddr>, now: Instant) -> Verdict {
        match ip {
            Some(ip) => self.take(&[(Rule::MintIp, Subject::Ip(ip_key(ip)), self.settings.mint_ip)], now),
            None => Verdict::Allowed,
        }
    }

    /// Decide whether the session layer may mint for `request`.
    pub fn admit_mint(&self, request: &Request, ip: Option<IpAddr>) -> MintDecision {
        if self.mode == LimitsMode::Off {
            return MintDecision::Mint;
        }
        let Verdict::Exceeded { rules, retry_after } = self.check_mint(ip, Instant::now()) else {
            return MintDecision::Mint;
        };
        let enforce = self.mode == LimitsMode::Enforce;
        if enforce {
            self.stats.enforced.fetch_add(1, Ordering::Relaxed);
        }
        if classify(request.method(), request.uri().path()).is_some() {
            self.report(request, &rules, ip, None, retry_after, if enforce { "refused" } else { "logged" });
            return if enforce { MintDecision::Refuse(errors::rate_limited(retry_after)) } else { MintDecision::Mint };
        }
        // Reads keep working for a shared address (served without a cookie under
        // enforcement). Health checkers and crawlers never keep cookies, so this is
        // summarised rather than logged per request.
        self.summarise_read(enforce);
        if enforce {
            MintDecision::Ephemeral
        } else {
            MintDecision::Mint
        }
    }

    fn summarise_read(&self, enforce: bool) {
        let now = Instant::now();
        let mut summary = self.read_summary.lock().expect("read summary lock");
        summary.pending += 1;
        let due = match summary.last {
            Some(last) => now.saturating_duration_since(last) >= READ_SUMMARY_SPACING,
            None => true,
        };
        if due {
            tracing::info!(
                target: TARGET,
                mode = if enforce { "enforce" } else { "log" },
                action = if enforce { "served_without_cookie" } else { "would_serve_without_cookie" },
                rules = "mint_ip",
                count = summary.pending,
                "reads over the session mint cap (summarised, at most one line a minute)"
            );
            summary.last = Some(now);
            summary.pending = 0;
        }
    }

    fn take(&self, wants: &[(Rule, Subject, Rate)], now: Instant) -> Verdict {
        if wants.is_empty() {
            return Verdict::Allowed;
        }
        self.stats.checked.fetch_add(1, Ordering::Relaxed);
        let mut store = self.store.lock().expect("limit store lock");
        self.sweep_if_due(&mut store, now);

        let mut rules = Vec::new();
        let mut retry_after = Duration::ZERO;
        for (rule, subject, rate) in wants {
            let level = store.buckets.get(&(*rule, *subject)).map_or(f64::from(rate.count), |bucket| bucket.level(now));
            if level < 1.0 {
                rules.push(*rule);
                retry_after = retry_after.max(rate.time_for(1.0 - level));
            }
        }
        if !rules.is_empty() {
            self.stats.exceeded.fetch_add(1, Ordering::Relaxed);
            return Verdict::Exceeded { rules, retry_after };
        }
        for (rule, subject, rate) in wants {
            if let Some(bucket) = store.buckets.get_mut(&(*rule, *subject)) {
                bucket.tokens = bucket.level(now) - 1.0;
                bucket.updated = now;
                continue;
            }
            if store.buckets.len() >= self.settings.max_keys {
                self.stats.untracked.fetch_add(1, Ordering::Relaxed);
                let due = match store.last_untracked_warning {
                    Some(last) => now.saturating_duration_since(last) >= UNTRACKED_WARNING_SPACING,
                    None => true,
                };
                if due {
                    store.last_untracked_warning = Some(now);
                    tracing::warn!(target: TARGET, max_keys = self.settings.max_keys, "edge limit store is full; new clients are not tracked");
                }
                continue;
            }
            store.buckets.insert((*rule, *subject), Bucket { tokens: f64::from(rate.count) - 1.0, updated: now, rate: *rate });
        }
        Verdict::Allowed
    }

    /// Drop buckets that have refilled: an absent bucket is a full one.
    fn sweep_if_due(&self, store: &mut Store, now: Instant) {
        let since = now.saturating_duration_since(store.last_sweep);
        let crowded = store.buckets.len() >= self.settings.max_keys && since >= FULL_SWEEP_SPACING;
        if since >= SWEEP_EVERY || crowded {
            store.buckets.retain(|_, bucket| now < bucket.full_at());
            store.last_sweep = now;
        }
    }

    fn fingerprint(&self, label: &[u8], value: &[u8]) -> String {
        let mut mac = Hmac::<Sha256>::new_from_slice(&self.fingerprint_key).expect("HMAC accepts any key");
        mac.update(label);
        mac.update(value);
        hex::encode(&mac.finalize().into_bytes()[..6])
    }

    fn report(&self, request: &Request, rules: &[Rule], ip: Option<IpAddr>, session: Option<&str>, retry_after: Duration, action: &str) {
        let names: Vec<&str> = rules.iter().map(|rule| rule.name()).collect();
        let request_id = request.extensions().get::<RequestId>().map(RequestId::as_str).unwrap_or("");
        let ip_fp = ip.map(|ip| self.fingerprint(b"ip", &ip_key(ip).to_bytes())).unwrap_or_default();
        let session_fp = session.map(|id| self.fingerprint(b"session", id.as_bytes())).unwrap_or_default();
        tracing::warn!(
            target: TARGET,
            mode = if self.mode == LimitsMode::Enforce { "enforce" } else { "log" },
            action,
            rules = %names.join(","),
            retry_after_s = retry_after_seconds(retry_after),
            ip_fp = %ip_fp,
            session_fp = %session_fp,
            method = %request.method(),
            path = %redact(request.uri().path()),
            request_id,
            "edge limit exceeded"
        );
    }
}

/// Whole seconds for `Retry-After`, rounded up, at least 1.
pub fn retry_after_seconds(wait: Duration) -> u64 {
    (wait.as_secs_f64().ceil() as u64).max(1)
}

pub async fn layer(State(state): State<AppState>, request: Request, next: Next) -> Response {
    let limits = state.limits.clone();
    if limits.mode == LimitsMode::Off {
        return next.run(request).await;
    }
    let Some(class) = classify(request.method(), request.uri().path()) else {
        return next.run(request).await;
    };
    let ip = client_ip(request.headers(), request.extensions(), limits.trust_fly_headers);
    let session = request.extensions().get::<Session>().map(|session| session.id.clone());
    match limits.check_write(class, ip, session.as_deref(), Instant::now()) {
        Verdict::Allowed => next.run(request).await,
        Verdict::Exceeded { rules, retry_after } => {
            if limits.mode == LimitsMode::Enforce {
                limits.stats.enforced.fetch_add(1, Ordering::Relaxed);
                limits.report(&request, &rules, ip, session.as_deref(), retry_after, "refused");
                return errors::rate_limited(retry_after);
            }
            limits.report(&request, &rules, ip, session.as_deref(), retry_after, "logged");
            next.run(request).await
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn limits(settings: LimitSettings) -> EdgeLimits {
        EdgeLimits::new(LimitsMode::Enforce, settings, false)
    }

    fn tight() -> LimitSettings {
        LimitSettings {
            ip: [Rate { count: 3, per: Duration::from_secs(60) }; 5],
            session: [Rate { count: 2, per: Duration::from_secs(60) }; 5],
            mint_ip: Rate { count: 2, per: Duration::from_secs(3600) },
            max_keys: 1_000,
        }
    }

    const SESSION_A: &str = "0123456789abcdef0123456789abcdef";
    const SESSION_B: &str = "fedcba9876543210fedcba9876543210";

    #[test]
    fn write_routes_are_classified_on_the_decoded_path() {
        assert_eq!(classify(&Method::POST, "/api/answers"), Some(RouteClass::Answers));
        assert_eq!(classify(&Method::POST, "/api/%61nswers"), Some(RouteClass::Answers));
        assert_eq!(classify(&Method::POST, "/api/answers/17/rating"), Some(RouteClass::Rating));
        assert_eq!(classify(&Method::POST, "/api/answers/17/background-rating"), Some(RouteClass::Rating));
        assert_eq!(classify(&Method::POST, "/api/companies/AAPL/ingest"), Some(RouteClass::Ingest));
        assert_eq!(classify(&Method::POST, "/api/keys/validate"), Some(RouteClass::Keys));
        assert_eq!(classify(&Method::POST, "/api/console/view"), Some(RouteClass::Console));
    }

    #[test]
    fn reads_other_paths_and_trailing_slashes_are_not_limited() {
        assert_eq!(classify(&Method::GET, "/api/answers"), None);
        assert_eq!(classify(&Method::POST, "/api/answers/"), None);
        assert_eq!(classify(&Method::POST, "/api/answers//rating"), None);
        assert_eq!(classify(&Method::POST, "/api/runtime"), None);
    }

    #[test]
    fn the_session_bucket_refuses_once_empty_without_touching_the_ip_bucket() {
        let limits = limits(tight());
        let ip = Some("192.0.2.1".parse().unwrap());
        let now = Instant::now();
        assert_eq!(limits.check_write(RouteClass::Answers, ip, Some(SESSION_A), now), Verdict::Allowed);
        assert_eq!(limits.check_write(RouteClass::Answers, ip, Some(SESSION_A), now), Verdict::Allowed);
        let Verdict::Exceeded { rules, .. } = limits.check_write(RouteClass::Answers, ip, Some(SESSION_A), now) else {
            panic!("the third request in a minute exceeds a two-token session bucket");
        };
        assert_eq!(rules, vec![Rule::Session(RouteClass::Answers)]);
        // The refused request took no IP token, so another session still gets one.
        assert_eq!(limits.check_write(RouteClass::Answers, ip, Some(SESSION_B), now), Verdict::Allowed);
    }

    #[test]
    fn buckets_refill_continuously_and_report_the_wait() {
        let limits = limits(tight());
        let ip = Some("192.0.2.1".parse().unwrap());
        let now = Instant::now();
        for _ in 0..3 {
            assert_eq!(limits.check_write(RouteClass::Keys, ip, None, now), Verdict::Allowed);
        }
        let Verdict::Exceeded { retry_after, .. } = limits.check_write(RouteClass::Keys, ip, None, now) else {
            panic!("the IP bucket is empty");
        };
        assert_eq!(retry_after, Duration::from_secs(20));
        assert_eq!(limits.check_write(RouteClass::Keys, ip, None, now + Duration::from_secs(20)), Verdict::Allowed);
    }

    #[test]
    fn classes_have_separate_buckets() {
        let limits = limits(tight());
        let ip = Some("192.0.2.1".parse().unwrap());
        let now = Instant::now();
        for _ in 0..3 {
            limits.check_write(RouteClass::Rating, ip, None, now);
        }
        assert_eq!(limits.check_write(RouteClass::Console, ip, None, now), Verdict::Allowed);
    }

    #[test]
    fn the_mint_cap_counts_per_slash_64() {
        let limits = limits(tight());
        let now = Instant::now();
        assert_eq!(limits.check_mint(Some("2001:db8::1".parse().unwrap()), now), Verdict::Allowed);
        assert_eq!(limits.check_mint(Some("2001:db8::2".parse().unwrap()), now), Verdict::Allowed);
        assert!(matches!(limits.check_mint(Some("2001:db8::3".parse().unwrap()), now), Verdict::Exceeded { .. }));
        assert_eq!(limits.check_mint(Some("2001:db8:0:1::1".parse().unwrap()), now), Verdict::Allowed);
    }

    #[test]
    fn refilled_buckets_are_swept_and_the_store_is_bounded() {
        let mut settings = tight();
        settings.max_keys = 4;
        let limits = limits(settings);
        let now = Instant::now();
        for host in 1..=10u8 {
            limits.check_write(RouteClass::Answers, Some(IpAddr::from([192, 0, 2, host])), None, now);
        }
        assert_eq!(limits.tracked(), 4);
        assert_eq!(limits.stats.untracked.load(Ordering::Relaxed), 6);
        // A minute later every bucket has refilled and the next check sweeps them.
        limits.check_write(RouteClass::Answers, Some(IpAddr::from([198, 51, 100, 1])), None, now + Duration::from_secs(61));
        assert_eq!(limits.tracked(), 1);
    }

    #[test]
    fn retry_after_rounds_up_to_whole_seconds() {
        assert_eq!(retry_after_seconds(Duration::from_millis(1)), 1);
        assert_eq!(retry_after_seconds(Duration::from_millis(20_001)), 21);
        assert_eq!(retry_after_seconds(Duration::ZERO), 1);
    }

    #[test]
    fn fingerprints_never_contain_the_address() {
        let limits = limits(tight());
        let fingerprint = limits.fingerprint(b"ip", &ip_key("192.0.2.1".parse().unwrap()).to_bytes());
        assert_eq!(fingerprint.len(), 12);
        assert!(!fingerprint.contains("192"));
    }
}

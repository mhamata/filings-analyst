//! A mock upstream API and helpers shared by the proxy, cache and notifier tests.
#![allow(dead_code)]

use std::collections::HashMap;
use std::net::SocketAddr;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use axum::body::Body;
use axum::extract::{Path, Query, State};
use axum::http::{HeaderMap, StatusCode};
use axum::response::Response;
use axum::routing::{get, post};
use axum::Router;
use fa_desktop_proxy::{start, Cache, CacheLimits, MemoryFiles, ProxyConfig, RunningProxy};
use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio::net::{TcpListener, TcpStream};
use tokio::sync::Notify;

/// One `shown` report: event id, body, CSRF header, cookie header.
pub type ShownReport = (String, String, Option<String>, Option<String>);

#[derive(Default)]
pub struct MockState {
    /// When set, every cacheable route answers 503 (the upstream is "down").
    pub down: AtomicBool,
    /// When set, the alert routes answer 404 (phase 8 not deployed).
    pub no_alerts: AtomicBool,
    pub filings_hits: AtomicU64,
    pub not_modified: AtomicU64,
    pub inbox_hits: AtomicU64,
    pub runtime_hits: AtomicU64,
    pub sse_gate: Notify,
    /// Request headers seen per path, newest last.
    pub seen: Mutex<Vec<(String, HashMap<String, String>)>>,
    /// Bodies of `POST /api/alerts/events/{id}/shown`, with the CSRF header and cookie.
    pub shown: Mutex<Vec<ShownReport>>,
    /// The alert inbox document.
    pub inbox: Mutex<serde_json::Value>,
}

pub struct Mock {
    pub addr: SocketAddr,
    pub state: Arc<MockState>,
}

impl Mock {
    pub fn origin(&self) -> String {
        format!("http://{}", self.addr)
    }
}

fn header_map(headers: &HeaderMap) -> HashMap<String, String> {
    headers
        .iter()
        .map(|(name, value)| {
            (
                name.as_str().to_owned(),
                value.to_str().unwrap_or("").to_owned(),
            )
        })
        .collect()
}

fn remember(state: &MockState, path: &str, headers: &HeaderMap) {
    state
        .seen
        .lock()
        .unwrap()
        .push((path.to_owned(), header_map(headers)));
}

pub async fn mock_upstream() -> Mock {
    let state = Arc::new(MockState::default());
    let app = Router::new()
        .route("/api/fixed", get(fixed))
        .route("/api/echo", post(echo))
        .route("/api/sse", get(sse))
        .route("/api/cookie", get(cookie))
        .route("/api/runtime", get(runtime))
        .route("/api/companies/{ticker}/filings", get(filings))
        .route(
            "/api/companies/{ticker}/overview",
            get(|| async { cached_json("private, max-age=60", "overview") }),
        )
        .route(
            "/api/companies/{ticker}/coverage",
            get(|| async { cached_json("no-store", "coverage") }),
        )
        .route("/api/companies/{ticker}/financials", get(sized))
        .route("/api/companies/{ticker}/ownership", get(slow))
        .route("/api/alerts/inbox", get(inbox))
        .route("/api/alerts/events/{id}/shown", post(shown))
        .fallback(unmatched)
        .layer(axum::extract::DefaultBodyLimit::disable())
        .with_state(state.clone());
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let addr = listener.local_addr().unwrap();
    tokio::spawn(async move { axum::serve(listener, app).await.unwrap() });
    Mock { addr, state }
}

/// Any path the mock does not route is recorded, so a test can prove nothing was forwarded.
async fn unmatched(
    State(state): State<Arc<MockState>>,
    uri: axum::http::Uri,
    headers: HeaderMap,
) -> Response {
    remember(&state, &format!("unmatched {uri}"), &headers);
    Response::builder()
        .status(404)
        .body(Body::from(r#"{"detail":"Not Found"}"#))
        .unwrap()
}

fn cached_json(cache_control: &str, name: &str) -> Response {
    Response::builder()
        .header("content-type", "application/json")
        .header("cache-control", cache_control)
        .body(Body::from(format!(r#"{{"route":"{name}"}}"#)))
        .unwrap()
}

async fn runtime(State(state): State<Arc<MockState>>) -> Response {
    if state.down.load(Ordering::SeqCst) {
        return Response::builder()
            .status(502)
            .body(Body::from("bad gateway"))
            .unwrap();
    }
    let hit = state.runtime_hits.fetch_add(1, Ordering::SeqCst) + 1;
    Response::builder()
        .header("content-type", "application/json")
        .body(Body::from(format!(r#"{{"mode":"demo","hit":{hit}}}"#)))
        .unwrap()
}

async fn fixed() -> Response {
    Response::builder()
        .status(StatusCode::OK)
        .header("content-type", "application/octet-stream")
        .header("x-custom", "one")
        .header("etag", "\"v1\"")
        .header("vary", "Accept")
        .header("keep-alive", "timeout=5")
        .header("proxy-authenticate", "Basic")
        .body(Body::from(vec![0u8, 1, 2, 255, b'{', b'}']))
        .unwrap()
}

async fn echo(headers: HeaderMap, body: axum::body::Bytes) -> Response {
    let json = serde_json::json!({ "headers": header_map(&headers), "length": body.len() });
    Response::builder()
        .header("content-type", "application/json")
        .body(Body::from(json.to_string()))
        .unwrap()
}

async fn sse(State(state): State<Arc<MockState>>) -> Response {
    let stream = async_stream(state);
    Response::builder()
        .header("content-type", "text/event-stream")
        .header("cache-control", "no-store")
        .body(Body::from_stream(stream))
        .unwrap()
}

fn async_stream(
    state: Arc<MockState>,
) -> impl futures_util::Stream<Item = Result<axum::body::Bytes, std::io::Error>> {
    futures_util::stream::unfold(0u8, move |step| {
        let state = state.clone();
        async move {
            match step {
                0 => Some((
                    Ok(axum::body::Bytes::from_static(
                        b"event: first\ndata: one\n\n",
                    )),
                    1,
                )),
                1 => {
                    state.sse_gate.notified().await;
                    Some((
                        Ok(axum::body::Bytes::from_static(
                            b"event: second\ndata: two\n\n",
                        )),
                        2,
                    ))
                }
                _ => None,
            }
        }
    })
}

async fn cookie() -> Response {
    Response::builder()
        .header("content-type", "application/json")
        .header("set-cookie", "fa_session=s1.sig; Domain=filings-analyst.fly.dev; Path=/; Max-Age=2592000; HttpOnly; Secure; SameSite=Lax")
        .header("set-cookie", "fa_owner=o1; Path=/; HttpOnly; Secure; SameSite=Lax")
        .body(Body::from("{}"))
        .unwrap()
}

async fn filings(
    State(state): State<Arc<MockState>>,
    Path(ticker): Path<String>,
    headers: HeaderMap,
) -> Response {
    remember(
        &state,
        &format!("/api/companies/{ticker}/filings"),
        &headers,
    );
    if state.down.load(Ordering::SeqCst) {
        return Response::builder()
            .status(503)
            .body(Body::from("down"))
            .unwrap();
    }
    state.filings_hits.fetch_add(1, Ordering::SeqCst);
    let etag = format!("\"f-{ticker}\"");
    if headers.get("if-none-match").and_then(|v| v.to_str().ok()) == Some(etag.as_str()) {
        state.not_modified.fetch_add(1, Ordering::SeqCst);
        return Response::builder()
            .status(304)
            .header("etag", etag)
            .body(Body::empty())
            .unwrap();
    }
    Response::builder()
        .header("content-type", "application/json")
        .header("etag", etag)
        .header("cache-control", "public, max-age=1800")
        .header("set-cookie", "fa_session=fresh; Path=/; HttpOnly")
        .body(Body::from(format!(
            r#"{{"ticker":"{ticker}","filings":[]}}"#
        )))
        .unwrap()
}

async fn sized(
    State(state): State<Arc<MockState>>,
    Query(query): Query<HashMap<String, String>>,
) -> Response {
    if state.down.load(Ordering::SeqCst) {
        return Response::builder()
            .status(503)
            .body(Body::from("down"))
            .unwrap();
    }
    let size: usize = query.get("size").and_then(|s| s.parse().ok()).unwrap_or(10);
    Response::builder()
        .header("content-type", "application/octet-stream")
        .body(Body::from(vec![b'x'; size]))
        .unwrap()
}

async fn slow() -> Response {
    tokio::time::sleep(Duration::from_secs(3)).await;
    cached_json("public", "ownership")
}

async fn inbox(State(state): State<Arc<MockState>>, headers: HeaderMap) -> Response {
    remember(&state, "/api/alerts/inbox", &headers);
    if state.no_alerts.load(Ordering::SeqCst) {
        return Response::builder()
            .status(404)
            .body(Body::from(r#"{"detail":"Not Found"}"#))
            .unwrap();
    }
    state.inbox_hits.fetch_add(1, Ordering::SeqCst);
    let body = state.inbox.lock().unwrap().to_string();
    Response::builder()
        .header("content-type", "application/json")
        .body(Body::from(body))
        .unwrap()
}

async fn shown(
    State(state): State<Arc<MockState>>,
    Path(id): Path<String>,
    headers: HeaderMap,
    body: String,
) -> Response {
    if state.no_alerts.load(Ordering::SeqCst) {
        return Response::builder().status(404).body(Body::empty()).unwrap();
    }
    let csrf = headers
        .get("x-requested-with")
        .and_then(|v| v.to_str().ok())
        .map(str::to_owned);
    let cookie = headers
        .get("cookie")
        .and_then(|v| v.to_str().ok())
        .map(str::to_owned);
    state.shown.lock().unwrap().push((id, body, csrf, cookie));
    Response::builder().status(204).body(Body::empty()).unwrap()
}

pub fn test_files() -> Arc<MemoryFiles> {
    let mut files = MemoryFiles::new();
    files.insert(
        "index.html",
        b"<!doctype html><title>FA</title><div id=root></div>",
    );
    files.insert("assets/app-123.js", b"console.log('app')");
    files.insert("favicon.svg", b"<svg/>");
    Arc::new(files)
}

pub async fn proxy_with(upstream: &str, configure: impl FnOnce(&mut ProxyConfig)) -> RunningProxy {
    let mut config = ProxyConfig::new(upstream, test_files());
    configure(&mut config);
    start(config).await.unwrap()
}

pub fn temp_cache(limits: CacheLimits) -> (tempfile::TempDir, Cache) {
    let dir = tempfile::tempdir().unwrap();
    let cache = Cache::open(dir.path(), limits).unwrap();
    (dir, cache)
}

pub fn client() -> reqwest::Client {
    fa_desktop_proxy::upstream_client(Duration::from_secs(2))
}

/// Send raw HTTP/1.1 text and read the whole reply (the request must say `Connection: close`).
pub async fn raw(addr: SocketAddr, request: &str) -> String {
    let mut stream = TcpStream::connect(addr).await.unwrap();
    stream.write_all(request.as_bytes()).await.unwrap();
    let mut out = Vec::new();
    stream.read_to_end(&mut out).await.unwrap();
    String::from_utf8_lossy(&out).into_owned()
}

/// Wait until `check` holds (cache writes land on a blocking thread after the body ends).
pub async fn eventually(mut check: impl FnMut() -> bool) -> bool {
    for _ in 0..100 {
        if check() {
            return true;
        }
        tokio::time::sleep(Duration::from_millis(20)).await;
    }
    false
}

/// A loopback port nothing listens on.
pub async fn closed_port() -> u16 {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let port = listener.local_addr().unwrap().port();
    drop(listener);
    port
}

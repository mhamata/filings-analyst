//! The loopback server: Host and Origin checks, static files, and `/api` forwarding.

use std::collections::VecDeque;
use std::net::{Ipv4Addr, SocketAddr};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use axum::body::Body;
use axum::extract::{Request, State};
use axum::response::Response;
use axum::Router;
use http::header::{CACHE_CONTROL, CONTENT_LENGTH, CONTENT_TYPE, HOST, ORIGIN, REFERER};
use http::{HeaderMap, HeaderValue, Method, StatusCode};
use tokio::net::TcpListener;
use tokio::sync::oneshot;
use tokio::task::JoinHandle;

use crate::cache::Cache;
use crate::cookies::SessionCookies;
use crate::forward;
use crate::static_files::{self, StaticFiles};

/// Everything the proxy needs; [`ProxyConfig::new`] fills the spec defaults.
#[derive(Clone)]
pub struct ProxyConfig {
    /// Upstream base URL, such as `https://filings-analyst.fly.dev` (no trailing slash).
    pub upstream: String,
    pub files: Arc<dyn StaticFiles>,
    pub cache: Option<Cache>,
    /// `0` asks the OS for an ephemeral port.
    pub port: u16,
    /// With a cached copy, wait this long for upstream headers before serving it offline.
    pub offline_after: Duration,
    /// The longest wait for upstream headers when nothing cached can stand in.
    pub header_timeout: Duration,
    pub connect_timeout: Duration,
    /// Largest request body forwarded (the 25 MB investigation backup must fit).
    pub body_cap: u64,
    pub cookies: SessionCookies,
}

impl ProxyConfig {
    pub fn new(upstream: &str, files: Arc<dyn StaticFiles>) -> Self {
        ProxyConfig {
            upstream: upstream.trim_end_matches('/').to_owned(),
            files,
            cache: None,
            port: 0,
            offline_after: Duration::from_secs(10),
            header_timeout: Duration::from_secs(120),
            connect_timeout: Duration::from_secs(5),
            body_cap: 32 * 1024 * 1024,
            cookies: SessionCookies::new(),
        }
    }
}

/// Counters and a short request log (the self-tests and the offline check read it).
#[derive(Default, Debug)]
pub struct ProxyStats {
    pub static_served: AtomicU64,
    pub api_forwarded: AtomicU64,
    pub offline_served: AtomicU64,
    pub rejected: AtomicU64,
    log: Mutex<VecDeque<String>>,
}

impl ProxyStats {
    const LOG_LIMIT: usize = 500;

    pub fn record(&self, line: String) {
        let mut log = self.log.lock().expect("log lock");
        if log.len() == Self::LOG_LIMIT {
            log.pop_front();
        }
        log.push_back(line);
    }

    pub fn recent(&self) -> Vec<String> {
        self.log.lock().expect("log lock").iter().cloned().collect()
    }
}

pub(crate) struct Shared {
    pub upstream: String,
    /// The upstream URL's own path without a trailing `/` (usually empty), so the
    /// forwarder can check that reqwest sends exactly the path it classified.
    pub upstream_path: String,
    pub files: Arc<dyn StaticFiles>,
    pub cache: Option<Cache>,
    pub offline_after: Duration,
    pub header_timeout: Duration,
    pub body_cap: u64,
    pub cookies: SessionCookies,
    pub client: reqwest::Client,
    pub allowed_hosts: [String; 2],
    pub allowed_origins: [String; 2],
    pub stats: Arc<ProxyStats>,
}

/// A started proxy. Dropping it leaves the server running until the runtime stops;
/// call [`RunningProxy::shutdown`] to stop it.
pub struct RunningProxy {
    pub addr: SocketAddr,
    pub stats: Arc<ProxyStats>,
    pub cookies: SessionCookies,
    shutdown: Option<oneshot::Sender<()>>,
    task: JoinHandle<()>,
}

impl RunningProxy {
    /// `http://127.0.0.1:<port>`.
    pub fn origin(&self) -> String {
        format!("http://127.0.0.1:{}", self.addr.port())
    }

    pub async fn shutdown(mut self) {
        if let Some(sender) = self.shutdown.take() {
            let _ = sender.send(());
        }
        let _ = self.task.await;
    }
}

/// Bind `127.0.0.1:<port>` and serve until shut down.
pub async fn start(config: ProxyConfig) -> std::io::Result<RunningProxy> {
    let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, config.port)).await?;
    let addr = listener.local_addr()?;
    let port = addr.port();
    let stats = Arc::new(ProxyStats::default());
    let shared = Arc::new(Shared {
        upstream: config.upstream.clone(),
        upstream_path: reqwest::Url::parse(&config.upstream)
            .map(|url| url.path().trim_end_matches('/').to_owned())
            .unwrap_or_default(),
        files: config.files.clone(),
        cache: config.cache.clone(),
        offline_after: config.offline_after,
        header_timeout: config.header_timeout,
        body_cap: config.body_cap,
        cookies: config.cookies.clone(),
        client: crate::upstream_client(config.connect_timeout),
        allowed_hosts: [format!("127.0.0.1:{port}"), format!("localhost:{port}")],
        allowed_origins: [
            format!("http://127.0.0.1:{port}"),
            format!("http://localhost:{port}"),
        ],
        stats: stats.clone(),
    });
    let router = Router::new().fallback(handle).with_state(shared);
    let (sender, receiver) = oneshot::channel::<()>();
    let task = tokio::spawn(async move {
        let served = axum::serve(listener, router).with_graceful_shutdown(async move {
            let _ = receiver.await;
        });
        if let Err(error) = served.await {
            tracing::error!(target: "fa_desktop_proxy", %error, "proxy server stopped");
        }
    });
    tracing::info!(target: "fa_desktop_proxy", %addr, upstream = %config.upstream, "proxy listening");
    Ok(RunningProxy {
        addr,
        stats,
        cookies: config.cookies,
        shutdown: Some(sender),
        task,
    })
}

async fn handle(State(shared): State<Arc<Shared>>, request: Request) -> Response {
    let method = request.method().clone();
    let path = request.uri().path().to_owned();
    let response = route(&shared, request).await;
    let marker = response
        .headers()
        .get(crate::CACHE_HEADER)
        .and_then(|value| value.to_str().ok())
        .unwrap_or("-")
        .to_owned();
    let line = format!(
        "{method} {path} {} cache={marker}",
        response.status().as_u16()
    );
    tracing::info!(target: "fa_desktop_proxy::access", "{line}");
    shared.stats.record(line);
    response
}

async fn route(shared: &Arc<Shared>, request: Request) -> Response {
    // DNS rebinding: only our own loopback name and port are answered.
    let host = request
        .headers()
        .get(HOST)
        .and_then(|value| value.to_str().ok())
        .unwrap_or("");
    if !shared
        .allowed_hosts
        .iter()
        .any(|allowed| allowed.eq_ignore_ascii_case(host))
    {
        shared.stats.rejected.fetch_add(1, Ordering::Relaxed);
        return json_error(
            StatusCode::FORBIDDEN,
            "This address is not served by the desktop proxy.",
        );
    }
    let method = request.method().clone();
    if method != Method::GET && method != Method::HEAD {
        if let Some(origin) = request.headers().get(ORIGIN) {
            let origin = origin.to_str().unwrap_or("");
            if !shared
                .allowed_origins
                .iter()
                .any(|allowed| allowed.eq_ignore_ascii_case(origin))
            {
                shared.stats.rejected.fetch_add(1, Ordering::Relaxed);
                return json_error(
                    StatusCode::FORBIDDEN,
                    "Cross-origin writes are not accepted.",
                );
            }
        }
    }
    let path = request.uri().path();
    if path == "/api" || path.starts_with("/api/") {
        // S3 review finding 8: a page on another site, or on another localhost port
        // (same-site), may not drive the API through the webview's session.
        if is_other_site(request.headers()) {
            shared.stats.rejected.fetch_add(1, Ordering::Relaxed);
            return json_error(
                StatusCode::FORBIDDEN,
                "Requests from other sites are not accepted.",
            );
        }
        // S3 review finding 7: classify the path the upstream will route, or refuse.
        let Some(classified) = crate::routes::normalised_api_path(path) else {
            shared.stats.rejected.fetch_add(1, Ordering::Relaxed);
            return json_error(StatusCode::BAD_REQUEST, REFUSED_PATH_DETAIL);
        };
        let from_webview = from_webview(request.headers(), &shared.allowed_origins);
        shared.stats.api_forwarded.fetch_add(1, Ordering::Relaxed);
        return forward::forward(shared, request, &classified, from_webview).await;
    }
    serve_static(shared, &method, path)
}

pub(crate) const REFUSED_PATH_DETAIL: &str =
    "This address has encoded separators or dot segments and is not forwarded.";

/// `Sec-Fetch-Site: cross-site` or `same-site`. Another `localhost` port is
/// same-site, so it is refused too; `same-origin` and `none` (a typed or
/// bookmarked navigation) pass.
pub(crate) fn is_other_site(headers: &HeaderMap) -> bool {
    headers
        .get("sec-fetch-site")
        .map(|site| {
            let site = site.as_bytes();
            site.eq_ignore_ascii_case(b"cross-site") || site.eq_ignore_ascii_case(b"same-site")
        })
        .unwrap_or(false)
}

/// Did the webview's own page make this request? Only then may the notifier learn
/// `fa_session` and `fa_owner` from it (S3 review finding 8).
///
/// * With Fetch Metadata (WebView2, WKWebView on macOS 13.4+): `Sec-Fetch-Site`
///   must be `same-origin`.
/// * Without it (WKWebView on macOS 11 to 13.3, which the app still supports):
///   the `Origin`, or else the `Referer`, must be this proxy's own origin.
/// * A present `Origin` must always be ours, whatever `Sec-Fetch-Site` says.
pub(crate) fn from_webview(headers: &HeaderMap, allowed_origins: &[String]) -> bool {
    let is_ours = |origin: &str| {
        allowed_origins
            .iter()
            .any(|allowed| allowed.eq_ignore_ascii_case(origin))
    };
    let origin = headers
        .get(ORIGIN)
        .map(|value| value.to_str().unwrap_or(""));
    if origin.is_some_and(|origin| !is_ours(origin)) {
        return false;
    }
    if let Some(site) = headers.get("sec-fetch-site") {
        return site.as_bytes().eq_ignore_ascii_case(b"same-origin");
    }
    if origin.is_some() {
        return true;
    }
    let Some(referer) = headers.get(REFERER).and_then(|value| value.to_str().ok()) else {
        return false;
    };
    allowed_origins.iter().any(|allowed| {
        referer.len() >= allowed.len()
            && referer.is_char_boundary(allowed.len())
            && referer[..allowed.len()].eq_ignore_ascii_case(allowed)
            && matches!(
                referer.as_bytes().get(allowed.len()),
                None | Some(b'/' | b'?' | b'#')
            )
    })
}

fn serve_static(shared: &Shared, method: &Method, path: &str) -> Response {
    if method != Method::GET && method != Method::HEAD {
        return json_error(
            StatusCode::METHOD_NOT_ALLOWED,
            "Only GET and HEAD are served here.",
        );
    }
    let Some((name, bytes)) = static_files::resolve(shared.files.as_ref(), path) else {
        return Response::builder()
            .status(StatusCode::NOT_FOUND)
            .header(CONTENT_TYPE, "text/plain; charset=utf-8")
            .body(Body::from("Not found"))
            .expect("static response");
    };
    shared.stats.static_served.fetch_add(1, Ordering::Relaxed);
    let cache_control = if name.starts_with("assets/") {
        "public, max-age=31536000, immutable"
    } else {
        "no-cache"
    };
    let length = bytes.len();
    let body = if method == Method::HEAD {
        Body::empty()
    } else {
        Body::from(bytes.into_owned())
    };
    Response::builder()
        .status(StatusCode::OK)
        .header(CONTENT_TYPE, static_files::content_type(&name))
        .header(CONTENT_LENGTH, length)
        .header(CACHE_CONTROL, cache_control)
        .header("x-content-type-options", "nosniff")
        .body(body)
        .expect("static response")
}

/// A FastAPI-shaped error: `{"detail": "..."}`.
pub(crate) fn json_error(status: StatusCode, detail: &str) -> Response {
    let body = serde_json::json!({ "detail": detail }).to_string();
    let mut response = Response::new(Body::from(body));
    *response.status_mut() = status;
    response
        .headers_mut()
        .insert(CONTENT_TYPE, HeaderValue::from_static("application/json"));
    response
}

#[cfg(test)]
mod tests {
    use super::*;

    fn origins() -> [String; 2] {
        [
            "http://127.0.0.1:4100".to_owned(),
            "http://localhost:4100".to_owned(),
        ]
    }

    fn headers(pairs: &[(&'static str, &str)]) -> HeaderMap {
        let mut map = HeaderMap::new();
        for (name, value) in pairs {
            map.insert(*name, HeaderValue::from_str(value).unwrap());
        }
        map
    }

    #[test]
    fn webview_provenance_needs_same_origin_metadata_or_our_origin() {
        let origins = origins();
        let yes = [
            headers(&[("sec-fetch-site", "same-origin")]),
            headers(&[("origin", "http://127.0.0.1:4100")]),
            headers(&[("referer", "http://localhost:4100/terminal")]),
            headers(&[("referer", "http://127.0.0.1:4100")]),
        ];
        for map in &yes {
            assert!(from_webview(map, &origins), "{map:?}");
        }
        let no = [
            headers(&[]),
            headers(&[("sec-fetch-site", "none")]),
            headers(&[("sec-fetch-site", "same-site")]),
            headers(&[("sec-fetch-site", "same-origin"), ("origin", "null")]),
            headers(&[("origin", "http://127.0.0.1:4101")]),
            headers(&[("referer", "http://127.0.0.1:41000/")]),
            headers(&[("referer", "http://127.0.0.1:4100.evil.example/")]),
            headers(&[
                ("sec-fetch-site", "cross-site"),
                ("referer", "http://127.0.0.1:4100/"),
            ]),
        ];
        for map in &no {
            assert!(!from_webview(map, &origins), "{map:?}");
        }
    }
}

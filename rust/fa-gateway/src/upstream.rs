//! The pooled HTTP/1.1 client to the FastAPI app, its retry rule and its idle timeout.
//!
//! * Connect timeout 5 s, `TCP_NODELAY`, connections pooled and dropped after 4 s idle
//!   (before uvicorn's 5 s keep-alive closes them).
//! * No total timeout. [`IdleTimeoutBody`] cuts a response only after 60 s with no
//!   bytes; the app's 15 s SSE keepalive resets it.
//! * hyper's own "retry a request that was cancelled on a reused connection" is off,
//!   so the only retry is ours: [`may_retry`] allows one, for a GET with an empty
//!   body, after a connect failure. A POST (answers, ingest) is never re-sent.
//! * The transport is TCP in production. [`MemoryConnector`] carries the same client
//!   over in-memory pipes so tests can run the proxy under tokio's paused clock.

use std::future::Future;
use std::io;
use std::pin::Pin;
use std::sync::atomic::{AtomicU32, AtomicU64, Ordering};
use std::sync::Arc;
use std::task::{Context, Poll};
use std::time::Duration;

use axum::body::Body;
use bytes::Bytes;
use http::{Method, Request, Response, Uri};
use http_body::{Body as HttpBody, Frame, SizeHint};
use hyper::body::Incoming;
use hyper::rt::{Read, ReadBufCursor, Write};
use hyper_util::client::legacy::connect::{Connected, Connection, HttpConnector};
use hyper_util::client::legacy::Client;
use hyper_util::rt::{TokioExecutor, TokioIo, TokioTimer};
use tokio::io::DuplexStream;
use tokio::net::TcpStream;
use tokio::sync::mpsc;
use tokio::time::{Instant, Sleep};
use tower::Service;

use crate::config::POOL_IDLE_TIMEOUT;

type BoxError = Box<dyn std::error::Error + Send + Sync>;

/// Counters a test or an operator can read.
#[derive(Debug, Default)]
pub struct UpstreamStats {
    /// Every connection attempt, including the retried one.
    pub connect_attempts: AtomicU64,
    /// GET requests re-sent after a connect failure.
    pub retries: AtomicU64,
}

/// Why the upstream produced no response.
#[derive(Debug)]
pub enum UpstreamFailure {
    /// No connection could be opened (after the permitted retry, if any).
    Connect(BoxError),
    /// No response headers within the idle timeout.
    Timeout,
    /// The connection broke after it was opened and before headers arrived.
    Broken(BoxError),
}

/// The one retry rule: a GET whose body is empty may be re-sent once, and only when
/// the first attempt never connected. Everything else is sent exactly once.
pub fn may_retry(method: &Method, body_is_empty: bool, connect_failed: bool, attempts_so_far: u32) -> bool {
    method == Method::GET && body_is_empty && connect_failed && attempts_so_far < 2
}

#[derive(Clone)]
pub struct Upstream {
    client: Client<UpstreamConnector, Body>,
    origin: Uri,
    stats: Arc<UpstreamStats>,
    idle_timeout: Duration,
}

impl Upstream {
    /// A TCP upstream at `origin` (`http://host:port`).
    pub fn tcp(origin: Uri, connect_timeout: Duration, idle_timeout: Duration) -> Self {
        let mut http = HttpConnector::new();
        http.set_nodelay(true);
        http.enforce_http(true);
        Self::with_transport(Transport::Tcp(http), origin, connect_timeout, idle_timeout)
    }

    /// An upstream reached through in-memory pipes (tests and embedding).
    pub fn memory(connector: MemoryConnector, connect_timeout: Duration, idle_timeout: Duration) -> Self {
        Self::with_transport(
            Transport::Memory(connector),
            Uri::from_static("http://upstream.memory"),
            connect_timeout,
            idle_timeout,
        )
    }

    fn with_transport(transport: Transport, origin: Uri, connect_timeout: Duration, idle_timeout: Duration) -> Self {
        let stats = Arc::new(UpstreamStats::default());
        let connector = UpstreamConnector { transport, connect_timeout, stats: stats.clone() };
        let client = Client::builder(TokioExecutor::new())
            .pool_timer(TokioTimer::new())
            .pool_idle_timeout(POOL_IDLE_TIMEOUT)
            // A request handed a pooled connection that turned out dead is not re-sent:
            // the only retry is the explicit GET rule in `send`.
            .retry_canceled_requests(false)
            // Keep the visitor's Host; only fill it in when a request has none.
            .set_host(true)
            .build(connector);
        Upstream { client, origin, stats, idle_timeout }
    }

    pub fn stats(&self) -> Arc<UpstreamStats> {
        self.stats.clone()
    }

    pub fn idle_timeout(&self) -> Duration {
        self.idle_timeout
    }

    /// The upstream URI for an incoming request's path and query.
    pub fn uri_for(&self, incoming: &Uri) -> Uri {
        let mut parts = self.origin.clone().into_parts();
        parts.path_and_query = Some(
            incoming
                .path_and_query()
                .cloned()
                .unwrap_or_else(|| http::uri::PathAndQuery::from_static("/")),
        );
        Uri::from_parts(parts).expect("origin plus an incoming path is a valid URI")
    }

    /// Send once; re-send at most once under [`may_retry`]. Waiting for headers is
    /// bounded by the idle timeout; the body is not.
    pub async fn send(&self, request: Request<Body>) -> Result<Response<Incoming>, UpstreamFailure> {
        let body_is_empty = request.body().size_hint().exact() == Some(0);
        // Only a request that may be retried keeps a copy of its head.
        let template = (request.method() == Method::GET && body_is_empty).then(|| {
            let mut copy = Request::new(());
            *copy.method_mut() = request.method().clone();
            *copy.uri_mut() = request.uri().clone();
            *copy.version_mut() = request.version();
            *copy.headers_mut() = request.headers().clone();
            copy
        });
        let method = request.method().clone();
        let mut attempt = 1;
        let mut outcome = self.send_once(request).await;
        loop {
            match outcome {
                Err(UpstreamFailure::Connect(error)) if may_retry(&method, body_is_empty, true, attempt) => {
                    let Some(template) = template.as_ref() else {
                        return Err(UpstreamFailure::Connect(error));
                    };
                    tracing::warn!(
                        target: "fa_gateway::upstream",
                        error = %crate::logging::redact(&error_chain(error.as_ref())),
                        "connect failed; retrying the GET once"
                    );
                    self.stats.retries.fetch_add(1, Ordering::Relaxed);
                    attempt += 1;
                    let (parts, ()) = template.clone().into_parts();
                    outcome = self.send_once(Request::from_parts(parts, Body::empty())).await;
                }
                other => return other,
            }
        }
    }

    async fn send_once(&self, request: Request<Body>) -> Result<Response<Incoming>, UpstreamFailure> {
        match tokio::time::timeout(self.idle_timeout, self.client.request(request)).await {
            Err(_) => Err(UpstreamFailure::Timeout),
            Ok(Ok(response)) => Ok(response),
            Ok(Err(error)) if error.is_connect() => Err(UpstreamFailure::Connect(Box::new(error))),
            Ok(Err(error)) => Err(UpstreamFailure::Broken(Box::new(error))),
        }
    }
}

/// `error: cause: cause` on one line, for logs.
pub fn error_chain(error: &(dyn std::error::Error + 'static)) -> String {
    let mut text = error.to_string();
    let mut source = error.source();
    while let Some(cause) = source {
        text.push_str(": ");
        text.push_str(&cause.to_string());
        source = cause.source();
    }
    text
}

/// An upstream response body that fails after `idle` without a frame.
pub struct IdleTimeoutBody {
    inner: Incoming,
    idle: Duration,
    deadline: Pin<Box<Sleep>>,
}

impl IdleTimeoutBody {
    pub fn new(inner: Incoming, idle: Duration) -> Self {
        IdleTimeoutBody { inner, idle, deadline: Box::pin(tokio::time::sleep(idle)) }
    }
}

/// Why an upstream body stopped early. The downstream connection is then aborted
/// without a final chunk, so the client sees a truncated stream, never a made-up end.
#[derive(Debug)]
pub enum UpstreamBodyError {
    IdleTimeout(Duration),
    Upstream(hyper::Error),
}

impl std::fmt::Display for UpstreamBodyError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            UpstreamBodyError::IdleTimeout(idle) => write!(f, "upstream sent nothing for {}s", idle.as_secs()),
            UpstreamBodyError::Upstream(error) => write!(f, "upstream body failed: {error}"),
        }
    }
}

impl std::error::Error for UpstreamBodyError {
    fn source(&self) -> Option<&(dyn std::error::Error + 'static)> {
        match self {
            UpstreamBodyError::IdleTimeout(_) => None,
            UpstreamBodyError::Upstream(error) => Some(error),
        }
    }
}

impl HttpBody for IdleTimeoutBody {
    type Data = Bytes;
    type Error = UpstreamBodyError;

    fn poll_frame(mut self: Pin<&mut Self>, cx: &mut Context<'_>) -> Poll<Option<Result<Frame<Bytes>, Self::Error>>> {
        let this = &mut *self;
        // Data that has arrived always wins over the timer.
        match Pin::new(&mut this.inner).poll_frame(cx) {
            Poll::Ready(Some(Ok(frame))) => {
                let next = Instant::now() + this.idle;
                this.deadline.as_mut().reset(next);
                Poll::Ready(Some(Ok(frame)))
            }
            Poll::Ready(Some(Err(error))) => Poll::Ready(Some(Err(UpstreamBodyError::Upstream(error)))),
            Poll::Ready(None) => Poll::Ready(None),
            Poll::Pending => match this.deadline.as_mut().poll(cx) {
                Poll::Ready(()) => Poll::Ready(Some(Err(UpstreamBodyError::IdleTimeout(this.idle)))),
                Poll::Pending => Poll::Pending,
            },
        }
    }

    fn is_end_stream(&self) -> bool {
        self.inner.is_end_stream()
    }

    fn size_hint(&self) -> SizeHint {
        self.inner.size_hint()
    }
}

#[derive(Clone)]
enum Transport {
    Tcp(HttpConnector),
    Memory(MemoryConnector),
}

/// Counts attempts and bounds each connect by the connect timeout.
#[derive(Clone)]
pub struct UpstreamConnector {
    transport: Transport,
    connect_timeout: Duration,
    stats: Arc<UpstreamStats>,
}

#[derive(Debug)]
struct ConnectTimeout(Duration);

impl std::fmt::Display for ConnectTimeout {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "connect timed out after {}s", self.0.as_secs())
    }
}

impl std::error::Error for ConnectTimeout {}

impl Service<Uri> for UpstreamConnector {
    type Response = UpstreamIo;
    type Error = BoxError;
    type Future = Pin<Box<dyn Future<Output = Result<UpstreamIo, BoxError>> + Send>>;

    fn poll_ready(&mut self, cx: &mut Context<'_>) -> Poll<Result<(), Self::Error>> {
        match &mut self.transport {
            Transport::Tcp(http) => http.poll_ready(cx).map_err(Into::into),
            Transport::Memory(_) => Poll::Ready(Ok(())),
        }
    }

    fn call(&mut self, uri: Uri) -> Self::Future {
        self.stats.connect_attempts.fetch_add(1, Ordering::Relaxed);
        let limit = self.connect_timeout;
        match &mut self.transport {
            Transport::Tcp(http) => {
                let connecting = http.call(uri);
                Box::pin(async move {
                    match tokio::time::timeout(limit, connecting).await {
                        Ok(Ok(io)) => Ok(UpstreamIo::Tcp(io)),
                        Ok(Err(error)) => Err(error.into()),
                        Err(_) => Err(Box::new(ConnectTimeout(limit)) as BoxError),
                    }
                })
            }
            Transport::Memory(memory) => {
                let memory = memory.clone();
                Box::pin(async move {
                    match tokio::time::timeout(limit, memory.connect()).await {
                        Ok(Ok(io)) => Ok(UpstreamIo::Memory(TokioIo::new(io))),
                        Ok(Err(error)) => Err(error.into()),
                        Err(_) => Err(Box::new(ConnectTimeout(limit)) as BoxError),
                    }
                })
            }
        }
    }
}

/// One upstream connection, over TCP or an in-memory pipe.
pub enum UpstreamIo {
    Tcp(TokioIo<TcpStream>),
    Memory(TokioIo<DuplexStream>),
}

impl Read for UpstreamIo {
    fn poll_read(self: Pin<&mut Self>, cx: &mut Context<'_>, buf: ReadBufCursor<'_>) -> Poll<io::Result<()>> {
        match self.get_mut() {
            UpstreamIo::Tcp(io) => Pin::new(io).poll_read(cx, buf),
            UpstreamIo::Memory(io) => Pin::new(io).poll_read(cx, buf),
        }
    }
}

impl Write for UpstreamIo {
    fn poll_write(self: Pin<&mut Self>, cx: &mut Context<'_>, buf: &[u8]) -> Poll<io::Result<usize>> {
        match self.get_mut() {
            UpstreamIo::Tcp(io) => Pin::new(io).poll_write(cx, buf),
            UpstreamIo::Memory(io) => Pin::new(io).poll_write(cx, buf),
        }
    }

    fn poll_flush(self: Pin<&mut Self>, cx: &mut Context<'_>) -> Poll<io::Result<()>> {
        match self.get_mut() {
            UpstreamIo::Tcp(io) => Pin::new(io).poll_flush(cx),
            UpstreamIo::Memory(io) => Pin::new(io).poll_flush(cx),
        }
    }

    fn poll_shutdown(self: Pin<&mut Self>, cx: &mut Context<'_>) -> Poll<io::Result<()>> {
        match self.get_mut() {
            UpstreamIo::Tcp(io) => Pin::new(io).poll_shutdown(cx),
            UpstreamIo::Memory(io) => Pin::new(io).poll_shutdown(cx),
        }
    }
}

impl Connection for UpstreamIo {
    fn connected(&self) -> Connected {
        match self {
            UpstreamIo::Tcp(io) => io.connected(),
            UpstreamIo::Memory(_) => Connected::new(),
        }
    }
}

/// Hands one end of an in-memory pipe to whatever serves the receiver.
#[derive(Clone)]
pub struct MemoryConnector {
    sender: mpsc::UnboundedSender<DuplexStream>,
    refusals: Arc<AtomicU32>,
}

impl MemoryConnector {
    /// The connector and the receiver a fake upstream accepts connections from.
    pub fn new() -> (Self, mpsc::UnboundedReceiver<DuplexStream>) {
        let (sender, receiver) = mpsc::unbounded_channel();
        (MemoryConnector { sender, refusals: Arc::new(AtomicU32::new(0)) }, receiver)
    }

    /// Refuse the next `count` connects, as a stopped upstream would.
    pub fn refuse_next(&self, count: u32) {
        self.refusals.store(count, Ordering::SeqCst);
    }

    async fn connect(&self) -> io::Result<DuplexStream> {
        // A compare-exchange loop: `fetch_update` is deprecated on new toolchains and
        // its replacement is newer than this crate's minimum Rust version.
        let mut left = self.refusals.load(Ordering::SeqCst);
        let refused = loop {
            if left == 0 {
                break false;
            }
            match self.refusals.compare_exchange(left, left - 1, Ordering::SeqCst, Ordering::SeqCst) {
                Ok(_) => break true,
                Err(actual) => left = actual,
            }
        };
        if refused {
            return Err(io::Error::new(io::ErrorKind::ConnectionRefused, "connection refused"));
        }
        let (ours, theirs) = tokio::io::duplex(64 * 1024);
        self.sender
            .send(theirs)
            .map_err(|_| io::Error::new(io::ErrorKind::ConnectionRefused, "connection refused"))?;
        Ok(ours)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_get_with_no_body_is_retried_once_after_a_connect_failure() {
        assert!(may_retry(&Method::GET, true, true, 1));
        assert!(!may_retry(&Method::GET, true, true, 2));
    }

    #[test]
    fn nothing_but_get_is_ever_retried() {
        for method in [Method::POST, Method::PUT, Method::PATCH, Method::DELETE, Method::HEAD, Method::OPTIONS] {
            assert!(!may_retry(&method, true, true, 1), "{method} must not be retried");
        }
    }

    #[test]
    fn a_get_is_not_retried_after_the_connection_was_opened() {
        assert!(!may_retry(&Method::GET, true, false, 1));
    }

    #[test]
    fn a_get_carrying_a_body_is_not_retried() {
        assert!(!may_retry(&Method::GET, false, true, 1));
    }

    #[test]
    fn the_upstream_uri_keeps_the_path_and_query_and_replaces_the_origin() {
        let upstream = Upstream::tcp(
            Uri::from_static("http://127.0.0.1:8530"),
            Duration::from_secs(5),
            Duration::from_secs(60),
        );
        let incoming: Uri = "/api/symbols?q=sk-abc&x=%20y".parse().unwrap();
        assert_eq!(upstream.uri_for(&incoming).to_string(), "http://127.0.0.1:8530/api/symbols?q=sk-abc&x=%20y");
    }
}

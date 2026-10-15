//! Test bed shared by the integration tests: a fake FastAPI upstream that can play
//! scripted SSE streams (frames, pauses, resets), record what reached it, refuse or
//! break connections; a gateway on a real TCP port or on in-memory pipes (for
//! tokio's paused clock); and small HTTP/1.1 client helpers.
#![allow(dead_code)]

use std::io;
use std::net::SocketAddr;
use std::pin::Pin;
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};
use std::task::{Context, Poll};
use std::time::Duration;

use axum::body::Body;
use axum::Router;
use bytes::Bytes;
use fa_gateway::upstream::{MemoryConnector, Upstream, UpstreamStats};
use fa_gateway::{Config, DrainOutcome, Gateway};
use http::{HeaderMap, Method, Request, Response, Uri};
use http_body::{Body as HttpBody, Frame};
use http_body_util::{BodyExt, Full};
use hyper::body::Incoming;
use hyper_util::rt::TokioIo;
use hyper_util::service::TowerToHyperService;
use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio::net::{TcpListener, TcpStream};
use tokio::sync::{mpsc, oneshot};
use tokio::task::JoinHandle;

pub type BoxError = Box<dyn std::error::Error + Send + Sync>;

pub const SSE_CONTENT_TYPE: &str = "text/event-stream; charset=utf-8";
pub const KEEPALIVE: &[u8] = b": keepalive\n\n";
pub const HOST: &str = "filings.example";

/// `event: <name>\ndata: <json>\n\n`, the app's frame format (api/streaming.py).
pub fn frame(event: &str, data: &str) -> Bytes {
    Bytes::from(format!("event: {event}\ndata: {data}\n\n"))
}

// ----------------------------------------------------------------------------
// Scripted SSE bodies
// ----------------------------------------------------------------------------

/// A response body fed from a channel: `Ok` is a frame, `Err` aborts the connection
/// (what an upstream crash or reset looks like on the wire). Dropping it (the
/// gateway closed the stream) sets `dropped`.
pub struct ChannelBody {
    receiver: mpsc::UnboundedReceiver<Result<Bytes, ()>>,
    dropped: Arc<AtomicBool>,
}

pub struct StreamHandle {
    pub sender: mpsc::UnboundedSender<Result<Bytes, ()>>,
    pub dropped: Arc<AtomicBool>,
}

pub fn channel_body() -> (StreamHandle, ChannelBody) {
    let (sender, receiver) = mpsc::unbounded_channel();
    let dropped = Arc::new(AtomicBool::new(false));
    (StreamHandle { sender, dropped: dropped.clone() }, ChannelBody { receiver, dropped })
}

impl HttpBody for ChannelBody {
    type Data = Bytes;
    type Error = io::Error;

    fn poll_frame(mut self: Pin<&mut Self>, cx: &mut Context<'_>) -> Poll<Option<Result<Frame<Bytes>, io::Error>>> {
        match self.receiver.poll_recv(cx) {
            Poll::Ready(Some(Ok(bytes))) => Poll::Ready(Some(Ok(Frame::data(bytes)))),
            Poll::Ready(Some(Err(()))) => {
                Poll::Ready(Some(Err(io::Error::new(io::ErrorKind::ConnectionReset, "scripted upstream reset"))))
            }
            Poll::Ready(None) => Poll::Ready(None),
            Poll::Pending => Poll::Pending,
        }
    }
}

impl Drop for ChannelBody {
    fn drop(&mut self) {
        self.dropped.store(true, Ordering::SeqCst);
    }
}

/// The app's SSE response head (api/streaming.py, api/sse.py) around `body`.
pub fn sse_response(body: ChannelBody) -> Response<Body> {
    Response::builder()
        .status(200)
        .header("content-type", SSE_CONTENT_TYPE)
        .header("cache-control", "no-cache, no-transform")
        .header("x-accel-buffering", "no")
        .header("connection", "keep-alive")
        .body(Body::new(body))
        .unwrap()
}

#[derive(Clone, Debug)]
pub enum Step {
    Send(Bytes),
    Sleep(Duration),
    Reset,
}

/// Plays `steps` on a detached task, as the app's worker does; the response head
/// is returned at once.
pub fn scripted_sse(steps: Vec<Step>) -> (Response<Body>, Arc<AtomicBool>) {
    let (handle, body) = channel_body();
    let dropped = handle.dropped.clone();
    tokio::spawn(async move {
        for step in steps {
            match step {
                Step::Send(bytes) => {
                    let _ = handle.sender.send(Ok(bytes));
                }
                Step::Sleep(duration) => tokio::time::sleep(duration).await,
                Step::Reset => {
                    let _ = handle.sender.send(Err(()));
                    return;
                }
            }
        }
    });
    (sse_response(body), dropped)
}

/// A router whose every request plays the same script.
pub fn script_router(steps: Vec<Step>) -> Router {
    Router::new().fallback(move || {
        let steps = steps.clone();
        async move { scripted_sse(steps).0 }
    })
}

// ----------------------------------------------------------------------------
// A recording upstream
// ----------------------------------------------------------------------------

#[derive(Clone, Debug)]
pub struct Seen {
    pub method: Method,
    pub uri: Uri,
    pub headers: HeaderMap,
    pub body: Bytes,
}

#[derive(Clone, Default)]
pub struct Recorder(Arc<Mutex<Vec<Seen>>>);

impl Recorder {
    pub fn count(&self) -> usize {
        self.0.lock().unwrap().len()
    }

    pub fn last(&self) -> Seen {
        self.0.lock().unwrap().last().cloned().expect("the upstream saw a request")
    }

    /// Record a request a custom handler has already read.
    pub fn record(&self, parts: http::request::Parts, body: Bytes) {
        self.push(Seen { method: parts.method, uri: parts.uri, headers: parts.headers, body });
    }

    fn push(&self, seen: Seen) {
        self.0.lock().unwrap().push(seen);
    }
}

/// Records each complete request and answers `200 {"ok":true}`. A request whose
/// body never completes is not recorded.
pub fn recording_router(recorder: Recorder) -> Router {
    Router::new().fallback(move |request: Request<Body>| {
        let recorder = recorder.clone();
        async move {
            let (parts, body) = request.into_parts();
            match body.collect().await {
                Ok(collected) => {
                    recorder.push(Seen {
                        method: parts.method,
                        uri: parts.uri,
                        headers: parts.headers,
                        body: collected.to_bytes(),
                    });
                    Response::builder()
                        .header("content-type", "application/json")
                        .body(Body::from(r#"{"ok":true}"#))
                        .unwrap()
                }
                Err(_) => Response::builder().status(400).body(Body::empty()).unwrap(),
            }
        }
    })
}

// ----------------------------------------------------------------------------
// Upstreams on TCP
// ----------------------------------------------------------------------------

pub async fn spawn_upstream(router: Router) -> SocketAddr {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let address = listener.local_addr().unwrap();
    tokio::spawn(async move {
        axum::serve(listener, router).await.unwrap();
    });
    address
}

/// Accepts, reads the request head, then closes without answering.
pub async fn spawn_closing_upstream() -> (SocketAddr, Arc<AtomicUsize>) {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let address = listener.local_addr().unwrap();
    let accepted = Arc::new(AtomicUsize::new(0));
    let counter = accepted.clone();
    tokio::spawn(async move {
        loop {
            let Ok((mut stream, _)) = listener.accept().await else { return };
            counter.fetch_add(1, Ordering::SeqCst);
            tokio::spawn(async move {
                let mut buffer = [0u8; 8192];
                let _ = stream.read(&mut buffer).await;
                drop(stream);
            });
        }
    });
    (address, accepted)
}

/// A port nothing listens on.
pub async fn dead_port() -> SocketAddr {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let address = listener.local_addr().unwrap();
    drop(listener);
    address
}

pub fn config_for(upstream: SocketAddr) -> Config {
    Config::for_upstream(format!("http://{upstream}").parse().unwrap())
}

// ----------------------------------------------------------------------------
// The gateway on TCP
// ----------------------------------------------------------------------------

pub struct TestGateway {
    pub address: SocketAddr,
    pub stats: Arc<UpstreamStats>,
    shutdown: Option<oneshot::Sender<()>>,
    pub finished: JoinHandle<DrainOutcome>,
}

impl TestGateway {
    pub fn shutdown(&mut self) {
        if let Some(sender) = self.shutdown.take() {
            let _ = sender.send(());
        }
    }
}

pub async fn spawn_gateway(config: Config) -> TestGateway {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let address = listener.local_addr().unwrap();
    let gateway = Gateway::new(config);
    let stats = gateway.upstream_stats();
    let (sender, receiver) = oneshot::channel::<()>();
    let finished = tokio::spawn(gateway.serve(listener, async move {
        let _ = receiver.await;
    }));
    TestGateway { address, stats, shutdown: Some(sender), finished }
}

/// A gateway in front of `router`, both on TCP.
pub async fn gateway_for(router: Router) -> TestGateway {
    let upstream = spawn_upstream(router).await;
    spawn_gateway(config_for(upstream)).await
}

// ----------------------------------------------------------------------------
// The gateway and upstream on in-memory pipes (for the paused clock)
// ----------------------------------------------------------------------------

pub struct MemoryRig {
    gateway: Gateway,
    pub connector: MemoryConnector,
    pub stats: Arc<UpstreamStats>,
}

pub fn memory_rig(router: Router) -> MemoryRig {
    memory_rig_with(router, Config::for_upstream(Uri::from_static("http://upstream.memory")))
}

pub fn memory_rig_with(router: Router, config: Config) -> MemoryRig {
    let (connector, mut incoming) = MemoryConnector::new();
    tokio::spawn(async move {
        while let Some(io) = incoming.recv().await {
            let service = TowerToHyperService::new(router.clone());
            tokio::spawn(async move {
                let _ = hyper::server::conn::http1::Builder::new()
                    .serve_connection(TokioIo::new(io), service)
                    .await;
            });
        }
    });
    let upstream = Upstream::memory(connector.clone(), config.connect_timeout, config.idle_timeout);
    let gateway = Gateway::with_upstream(config, upstream);
    let stats = gateway.upstream_stats();
    MemoryRig { gateway, connector, stats }
}

impl MemoryRig {
    pub async fn send<B>(&self, request: Request<B>) -> Response<Incoming>
    where
        B: HttpBody + Send + 'static,
        B::Data: Send,
        B::Error: Into<BoxError>,
    {
        let (client_io, server_io) = tokio::io::duplex(64 * 1024);
        tokio::spawn(self.gateway.connection(server_io, "192.0.2.10:40000".parse().unwrap()));
        let (mut sender, connection) = hyper::client::conn::http1::handshake(TokioIo::new(client_io)).await.unwrap();
        tokio::spawn(async move {
            let _ = connection.await;
        });
        sender.send_request(request).await.unwrap()
    }
}

// ----------------------------------------------------------------------------
// Client helpers
// ----------------------------------------------------------------------------

pub fn request(method: Method, path: &str) -> http::request::Builder {
    Request::builder().method(method).uri(path).header("host", HOST)
}

pub fn get(path: &str) -> Request<Full<Bytes>> {
    request(Method::GET, path).body(Full::new(Bytes::new())).unwrap()
}

pub fn post_json(path: &str, json: &str) -> Request<Full<Bytes>> {
    request(Method::POST, path)
        .header("content-type", "application/json")
        .header("accept", "text/event-stream")
        .header("x-requested-with", "filings-analyst")
        .body(Full::new(Bytes::from(json.to_owned())))
        .unwrap()
}

/// One request on a fresh connection. The connection task is returned so a test can
/// abort it to simulate the client going away.
pub async fn send_on_new_connection<B>(address: SocketAddr, request: Request<B>) -> (Response<Incoming>, JoinHandle<()>)
where
    B: HttpBody + Send + 'static,
    B::Data: Send,
    B::Error: Into<BoxError>,
{
    let stream = TcpStream::connect(address).await.unwrap();
    let (mut sender, connection) = hyper::client::conn::http1::handshake(TokioIo::new(stream)).await.unwrap();
    let task = tokio::spawn(async move {
        let _ = connection.await;
    });
    let response = sender.send_request(request).await.unwrap();
    (response, task)
}

pub async fn send<B>(address: SocketAddr, request: Request<B>) -> Response<Incoming>
where
    B: HttpBody + Send + 'static,
    B::Data: Send,
    B::Error: Into<BoxError>,
{
    send_on_new_connection(address, request).await.0
}

/// Everything a body delivered, and the error that ended it, if any.
pub struct Collected {
    pub parts: http::response::Parts,
    pub bytes: Vec<u8>,
    pub error: Option<hyper::Error>,
}

impl Collected {
    pub fn text(&self) -> String {
        String::from_utf8(self.bytes.clone()).expect("utf-8 body")
    }
}

pub async fn collect(response: Response<Incoming>) -> Collected {
    let (parts, mut body) = response.into_parts();
    let mut bytes = Vec::new();
    loop {
        match body.frame().await {
            None => return Collected { parts, bytes, error: None },
            Some(Ok(frame)) => {
                if let Some(data) = frame.data_ref() {
                    bytes.extend_from_slice(data);
                }
            }
            Some(Err(error)) => return Collected { parts, bytes, error: Some(error) },
        }
    }
}

/// The next data chunk, skipping trailers.
pub async fn next_data(body: &mut Incoming) -> Option<Result<Bytes, hyper::Error>> {
    loop {
        match body.frame().await? {
            Ok(frame) => {
                if let Ok(data) = frame.into_data() {
                    return Some(Ok(data));
                }
            }
            Err(error) => return Some(Err(error)),
        }
    }
}

/// Write a raw HTTP/1.1 request and read the whole reply (the request should carry
/// `Connection: close`). Returns the head as text and the raw body bytes.
pub async fn raw_exchange(address: SocketAddr, request: &str) -> (String, Vec<u8>) {
    let mut stream = TcpStream::connect(address).await.unwrap();
    stream.write_all(request.as_bytes()).await.unwrap();
    let mut reply = Vec::new();
    stream.read_to_end(&mut reply).await.unwrap();
    let split = reply.windows(4).position(|window| window == b"\r\n\r\n").expect("a response head") + 4;
    (String::from_utf8_lossy(&reply[..split]).into_owned(), reply[split..].to_vec())
}

/// Poll `condition` every 10 ms until it holds or `limit` passes.
pub async fn eventually(limit: Duration, condition: impl Fn() -> bool) -> bool {
    let deadline = tokio::time::Instant::now() + limit;
    while tokio::time::Instant::now() < deadline {
        if condition() {
            return true;
        }
        tokio::time::sleep(Duration::from_millis(10)).await;
    }
    condition()
}

// ----------------------------------------------------------------------------
// G2 helpers: configuration from variables, log capture, a shared session secret
// ----------------------------------------------------------------------------

/// The secret the G2 tests share with their "app".
pub const TEST_SECRET: &str = "g2-test-secret";

/// A configuration parsed the way `main` parses the environment, pointing at `upstream`.
pub fn config_from(upstream: &str, pairs: &[(&str, &str)]) -> Config {
    let mut map: std::collections::HashMap<String, String> =
        pairs.iter().map(|(name, value)| (name.to_string(), value.to_string())).collect();
    map.insert("GATEWAY_UPSTREAM".into(), upstream.to_string());
    Config::from_lookup(|name| map.get(name).cloned()).expect("test configuration parses")
}

pub fn config_for_with(upstream: SocketAddr, pairs: &[(&str, &str)]) -> Config {
    config_from(&format!("http://{upstream}"), pairs)
}

/// Every `Set-Cookie` value of a response.
pub fn set_cookies(parts: &http::response::Parts) -> Vec<String> {
    parts.headers.get_all("set-cookie").iter().map(|value| value.to_str().unwrap().to_owned()).collect()
}

/// The token inside an `fa_session` `Set-Cookie` value.
pub fn token_of(set_cookie: &str) -> String {
    set_cookie.split(';').next().unwrap().trim().strip_prefix("fa_session=").expect("an fa_session cookie").to_owned()
}

/// Captured log output of the gateway's own subscriber (single-threaded tests only).
#[derive(Clone, Default)]
pub struct LogCapture(Arc<Mutex<Vec<u8>>>);

pub struct LogCaptureWriter(Arc<Mutex<Vec<u8>>>);

impl io::Write for LogCaptureWriter {
    fn write(&mut self, buf: &[u8]) -> io::Result<usize> {
        self.0.lock().unwrap().extend_from_slice(buf);
        Ok(buf.len())
    }

    fn flush(&mut self) -> io::Result<()> {
        Ok(())
    }
}

impl<'a> tracing_subscriber::fmt::MakeWriter<'a> for LogCapture {
    type Writer = LogCaptureWriter;

    fn make_writer(&'a self) -> LogCaptureWriter {
        LogCaptureWriter(self.0.clone())
    }
}

impl LogCapture {
    pub fn text(&self) -> String {
        String::from_utf8(self.0.lock().unwrap().clone()).unwrap()
    }

    pub fn lines_for(&self, target: &str) -> Vec<serde_json::Value> {
        self.text()
            .lines()
            .map(|line| serde_json::from_str::<serde_json::Value>(line).expect("every line is JSON"))
            .filter(|line| line["target"] == target)
            .collect()
    }
}

pub fn capture_logs(filter: &str) -> (LogCapture, tracing::subscriber::DefaultGuard) {
    // Tests run in parallel threads and each capture is a thread-scoped default.
    // A callsite first hit on a thread with no scoped subscriber could cache its
    // interest as "never" and race with a capture registering elsewhere, losing
    // events (seen on CI). A process-wide subscriber that is interested in every
    // callsite keeps that cache from ever saying "never"; each thread's scoped
    // default still decides what it records.
    static GLOBAL: std::sync::Once = std::sync::Once::new();
    GLOBAL.call_once(|| {
        let _ = tracing::subscriber::set_global_default(tracing_subscriber::registry());
    });
    let capture = LogCapture::default();
    let guard = tracing::subscriber::set_default(fa_gateway::logging::subscriber(capture.clone(), filter));
    (capture, guard)
}

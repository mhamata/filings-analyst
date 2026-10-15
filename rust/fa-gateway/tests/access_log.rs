//! The access log: one JSON line per request with only the documented fields, and
//! no OpenAI key in any log path (inventory 9.2 "Logging"). Each test installs the
//! gateway's own subscriber (`logging::subscriber`) over an in-memory sink; the
//! test runtime is single-threaded, so the thread-local subscriber sees every task.

mod common;

use std::io;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use axum::body::Body;
use axum::Router;
use common::*;
use http::{Response, StatusCode};
use tracing_subscriber::fmt::MakeWriter;

const SYNTHETIC_KEY: &str = "sk-proj-SYNTHETIC0000aaaaBBBB_cccc-dddd1234";

#[derive(Clone, Default)]
struct Sink(Arc<Mutex<Vec<u8>>>);

impl Sink {
    fn text(&self) -> String {
        String::from_utf8(self.0.lock().unwrap().clone()).unwrap()
    }

    fn access_lines(&self) -> Vec<serde_json::Value> {
        self.text()
            .lines()
            .map(|line| serde_json::from_str::<serde_json::Value>(line).expect("every line is JSON"))
            .filter(|line| line["target"] == "fa_gateway::access")
            .collect()
    }
}

struct SinkWriter(Arc<Mutex<Vec<u8>>>);

impl io::Write for SinkWriter {
    fn write(&mut self, buf: &[u8]) -> io::Result<usize> {
        self.0.lock().unwrap().extend_from_slice(buf);
        Ok(buf.len())
    }

    fn flush(&mut self) -> io::Result<()> {
        Ok(())
    }
}

impl<'a> MakeWriter<'a> for Sink {
    type Writer = SinkWriter;

    fn make_writer(&'a self) -> SinkWriter {
        SinkWriter(self.0.clone())
    }
}

fn capture() -> (Sink, tracing::subscriber::DefaultGuard) {
    let sink = Sink::default();
    let guard = tracing::subscriber::set_default(fa_gateway::logging::subscriber(sink.clone(), "info"));
    (sink, guard)
}

#[tokio::test]
async fn one_line_per_request_with_only_the_documented_fields() {
    let (sink, _guard) = capture();
    let gateway = gateway_for(recording_router(Recorder::default())).await;
    let collected = collect(send(gateway.address, get("/api/symbols?q=apple&token=hidden")).await).await;
    assert_eq!(collected.parts.status, StatusCode::OK);
    assert!(eventually(Duration::from_secs(2), || sink.access_lines().len() == 1).await);
    let line = &sink.access_lines()[0];
    let mut keys: Vec<&str> = line.as_object().unwrap().keys().map(String::as_str).collect();
    keys.sort();
    assert_eq!(
        keys,
        ["bytes", "duration_ms", "level", "message", "method", "outcome", "path", "request_id", "status", "target", "timestamp", "ttfb_ms"]
    );
    assert_eq!(line["method"], "GET");
    assert_eq!(line["path"], "/api/symbols", "no query string");
    assert_eq!(line["status"], 200);
    assert_eq!(line["bytes"], 11);
    assert_eq!(line["outcome"], "complete");
    assert_eq!(line["request_id"], collected.parts.headers["x-request-id"].to_str().unwrap());
    assert!(!sink.text().contains("hidden"));
}

#[tokio::test]
async fn a_synthetic_key_never_reaches_any_log_line() {
    let (sink, _guard) = capture();
    let gateway = gateway_for(recording_router(Recorder::default())).await;

    // In a header, a cookie, the path, the query and the body.
    let mut request = post_json(&format!("/api/keys/{SYNTHETIC_KEY}?key={SYNTHETIC_KEY}"), &format!(r#"{{"key":"{SYNTHETIC_KEY}"}}"#));
    request.headers_mut().insert("x-openai-key", SYNTHETIC_KEY.parse().unwrap());
    request.headers_mut().insert("cookie", format!("k={SYNTHETIC_KEY}").parse().unwrap());
    request.headers_mut().insert("x-request-id", "abc".parse().unwrap());
    collect(send(gateway.address, request).await).await;

    // The upstream-failure path logs an error detail too.
    let down = spawn_gateway(config_for(dead_port().await)).await;
    let mut failing = get(&format!("/api/keys/{SYNTHETIC_KEY}"));
    failing.headers_mut().insert("x-openai-key", SYNTHETIC_KEY.parse().unwrap());
    collect(send(down.address, failing).await).await;

    assert!(eventually(Duration::from_secs(2), || sink.access_lines().len() == 2).await);
    let text = sink.text();
    assert!(!text.contains("SYNTHETIC"), "a key leaked: {text}");
    assert!(text.contains("upstream did not answer"), "the failure path was exercised");
    assert_eq!(sink.access_lines()[0]["path"], "/api/keys/sk-***");
}

#[tokio::test]
async fn a_client_that_leaves_a_stream_is_logged_as_client_closed() {
    let (sink, _guard) = capture();
    let router = Router::new().fallback(|| async {
        let (handle, body) = channel_body();
        tokio::spawn(async move {
            for _ in 0..200 {
                if handle.sender.send(Ok(frame("progress", "{}"))).is_err() {
                    return;
                }
                tokio::time::sleep(Duration::from_millis(10)).await;
            }
        });
        sse_response(body)
    });
    let gateway = gateway_for(router).await;
    let (response, connection) = send_on_new_connection(gateway.address, post_json("/api/answers", "{}")).await;
    let mut body = response.into_body();
    next_data(&mut body).await.unwrap().unwrap();
    drop(body);
    connection.abort();
    assert!(eventually(Duration::from_secs(3), || sink.access_lines().len() == 1).await);
    let line = &sink.access_lines()[0];
    assert_eq!(line["outcome"], "client_closed");
    assert_eq!(line["status"], 200);
}

#[tokio::test]
async fn a_gateway_made_413_is_logged_with_its_status() {
    let (sink, _guard) = capture();
    let gateway = gateway_for(recording_router(Recorder::default())).await;
    collect(send(gateway.address, post_json("/api/answers", &"x".repeat(70_000))).await).await;
    assert!(eventually(Duration::from_secs(2), || sink.access_lines().len() == 1).await);
    assert_eq!(sink.access_lines()[0]["status"], 413);
    // Response bodies are never logged.
    assert!(!sink.text().contains("Content Too Large"));
}

#[tokio::test]
async fn an_upstream_error_status_is_logged_as_it_was_sent() {
    let (sink, _guard) = capture();
    let router = Router::new().fallback(|| async { Response::builder().status(503).body(Body::from("{}")).unwrap() });
    let gateway = gateway_for(router).await;
    collect(send(gateway.address, get("/api/companies/AAPL/overview")).await).await;
    assert!(eventually(Duration::from_secs(2), || sink.access_lines().len() == 1).await);
    assert_eq!(sink.access_lines()[0]["status"], 503);
    assert_eq!(sink.access_lines()[0]["outcome"], "complete");
}

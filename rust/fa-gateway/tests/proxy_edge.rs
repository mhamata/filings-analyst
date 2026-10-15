//! Edge behaviour (spec decision 7): request ids, forwarded headers, Host, the body
//! cap, the retry rule, native liveness, upstream failures and HTTP/2 downstream.

mod common;

use std::convert::Infallible;
use std::sync::atomic::Ordering;
use std::time::Duration;

use axum::body::Body;
use axum::Router;
use bytes::Bytes;
use common::*;
use http::{Method, Response, StatusCode};
use http_body::Frame;
use http_body_util::{BodyExt, Full, StreamBody};
use hyper_util::rt::{TokioExecutor, TokioIo};

type ChunkedBody = StreamBody<futures_util::stream::Iter<std::vec::IntoIter<Result<Frame<Bytes>, Infallible>>>>;

/// A request body with no length, sent with chunked transfer encoding.
fn chunked(total: usize, chunk: usize) -> ChunkedBody {
    let mut frames = Vec::new();
    let mut left = total;
    while left > 0 {
        let size = left.min(chunk);
        frames.push(Ok(Frame::data(Bytes::from(vec![b'x'; size]))));
        left -= size;
    }
    StreamBody::new(futures_util::stream::iter(frames))
}

// ---------------------------------------------------------------- request ids

#[tokio::test]
async fn a_request_without_an_id_gets_one_forwarded_and_echoed() {
    let recorder = Recorder::default();
    let gateway = gateway_for(recording_router(recorder.clone())).await;
    let collected = collect(send(gateway.address, get("/api/runtime")).await).await;
    let echoed = collected.parts.headers["x-request-id"].to_str().unwrap().to_owned();
    assert_eq!(echoed.len(), 32);
    assert!(echoed.chars().all(|c| c.is_ascii_hexdigit()));
    assert_eq!(recorder.last().headers["x-request-id"], echoed.as_str());
}

#[tokio::test]
async fn a_well_formed_caller_id_is_kept() {
    let recorder = Recorder::default();
    let gateway = gateway_for(recording_router(recorder.clone())).await;
    let mut request = get("/api/runtime");
    request.headers_mut().insert("x-request-id", "01HZX3K8Q9-fly.abc".parse().unwrap());
    let collected = collect(send(gateway.address, request).await).await;
    assert_eq!(collected.parts.headers["x-request-id"], "01HZX3K8Q9-fly.abc");
    assert_eq!(recorder.last().headers["x-request-id"], "01HZX3K8Q9-fly.abc");
}

#[tokio::test]
async fn a_malformed_caller_id_is_replaced() {
    let recorder = Recorder::default();
    let gateway = gateway_for(recording_router(recorder.clone())).await;
    let mut request = get("/api/runtime");
    request.headers_mut().insert("x-request-id", "a\"b, {sk-xxxxxxxxxx}".parse().unwrap());
    let collected = collect(send(gateway.address, request).await).await;
    let id = collected.parts.headers["x-request-id"].to_str().unwrap().to_owned();
    assert_eq!(id.len(), 32);
    assert_eq!(recorder.last().headers.get_all("x-request-id").iter().count(), 1);
    assert_eq!(recorder.last().headers["x-request-id"], id.as_str());
}

// ---------------------------------------------------------------- Host and X-Forwarded-*

#[tokio::test]
async fn host_is_preserved_and_forwarded_headers_are_set() {
    let recorder = Recorder::default();
    let gateway = gateway_for(recording_router(recorder.clone())).await;
    collect(send(gateway.address, get("/api/runtime")).await).await;
    let headers = recorder.last().headers;
    assert_eq!(headers["host"], HOST);
    assert_eq!(headers["x-forwarded-for"], "127.0.0.1");
    assert_eq!(headers["x-forwarded-proto"], "http");
    assert_eq!(headers["x-forwarded-host"], HOST);
}

#[tokio::test]
async fn flys_forwarded_proto_and_client_chain_survive() {
    let recorder = Recorder::default();
    let gateway = gateway_for(recording_router(recorder.clone())).await;
    let mut request = get("/api/runtime");
    request.headers_mut().insert("x-forwarded-proto", "https".parse().unwrap());
    request.headers_mut().insert("x-forwarded-for", "203.0.113.7".parse().unwrap());
    request.headers_mut().insert("x-forwarded-host", "filings-analyst.fly.dev".parse().unwrap());
    collect(send(gateway.address, request).await).await;
    let headers = recorder.last().headers;
    assert_eq!(headers["x-forwarded-proto"], "https", "api/session.py sets Secure from it");
    assert_eq!(headers["x-forwarded-for"], "203.0.113.7, 127.0.0.1");
    assert_eq!(headers["x-forwarded-host"], "filings-analyst.fly.dev");
}

#[tokio::test]
async fn paths_and_query_strings_reach_the_app_byte_for_byte() {
    let recorder = Recorder::default();
    let gateway = gateway_for(recording_router(recorder.clone())).await;
    let path = "/api/documents/BRK.B/0001067983-24-000010?q=net%20income&section=Item%207&x=%E2%82%AC";
    collect(send(gateway.address, get(path)).await).await;
    assert_eq!(recorder.last().uri.to_string(), path);
}

#[tokio::test]
async fn redirects_pass_through_untouched() {
    let router = Router::new().fallback(|| async {
        Response::builder()
            .status(307)
            .header("location", "http://filings.example/api/companies/")
            .body(Body::empty())
            .unwrap()
    });
    let gateway = gateway_for(router).await;
    let collected = collect(send(gateway.address, get("/api/companies")).await).await;
    assert_eq!(collected.parts.status, StatusCode::TEMPORARY_REDIRECT);
    assert_eq!(collected.parts.headers["location"], "http://filings.example/api/companies/");
}

#[tokio::test]
async fn every_set_cookie_header_from_the_app_reaches_the_client() {
    let router = Router::new().fallback(|| async {
        Response::builder()
            .header("set-cookie", "fa_session=abc.def; HttpOnly; Max-Age=2592000; Path=/; SameSite=lax")
            .header("set-cookie", "other=1; Path=/")
            .body(Body::empty())
            .unwrap()
    });
    let gateway = gateway_for(router).await;
    let collected = collect(send(gateway.address, get("/api/runtime")).await).await;
    let cookies: Vec<_> = collected.parts.headers.get_all("set-cookie").iter().collect();
    assert_eq!(cookies.len(), 2);
    assert_eq!(cookies[0], "fa_session=abc.def; HttpOnly; Max-Age=2592000; Path=/; SameSite=lax");
}

// ---------------------------------------------------------------- body cap

#[tokio::test]
async fn a_declared_body_over_64kb_is_refused_like_starlette_without_contacting_the_app() {
    let recorder = Recorder::default();
    let gateway = gateway_for(recording_router(recorder.clone())).await;
    let body = format!(r#"{{"question":"{}"}}"#, "x".repeat(100_000));
    let collected = collect(send(gateway.address, post_json("/api/answers", &body)).await).await;
    assert_eq!(collected.parts.status, StatusCode::PAYLOAD_TOO_LARGE);
    assert_eq!(collected.parts.headers["content-type"], "text/plain; charset=utf-8");
    assert_eq!(collected.parts.headers["content-length"], "17");
    assert_eq!(collected.text(), "Content Too Large");
    assert_eq!(gateway.stats.connect_attempts.load(Ordering::SeqCst), 0);
    assert_eq!(recorder.count(), 0);
}

#[tokio::test]
async fn exactly_64kb_is_accepted_as_in_python() {
    let recorder = Recorder::default();
    let gateway = gateway_for(recording_router(recorder.clone())).await;
    let request = request(Method::POST, "/api/answers").body(Full::new(Bytes::from(vec![b'x'; 65_536]))).unwrap();
    let collected = collect(send(gateway.address, request).await).await;
    assert_eq!(collected.parts.status, StatusCode::OK);
    assert_eq!(recorder.last().body.len(), 65_536);
}

#[tokio::test]
async fn a_streamed_body_that_passes_64kb_is_refused_and_never_completes_upstream() {
    let recorder = Recorder::default();
    let gateway = gateway_for(recording_router(recorder.clone())).await;
    let request = request(Method::POST, "/api/answers").body(chunked(70_000, 8_192)).unwrap();
    let collected = collect(send(gateway.address, request).await).await;
    assert_eq!(collected.parts.status, StatusCode::PAYLOAD_TOO_LARGE);
    assert_eq!(collected.text(), "Content Too Large");
    tokio::time::sleep(Duration::from_millis(100)).await;
    assert_eq!(recorder.count(), 0, "the app never received a complete body");
}

#[tokio::test]
async fn a_streamed_body_of_exactly_64kb_passes() {
    let recorder = Recorder::default();
    let gateway = gateway_for(recording_router(recorder.clone())).await;
    let request = request(Method::POST, "/api/answers").body(chunked(65_536, 8_192)).unwrap();
    let collected = collect(send(gateway.address, request).await).await;
    assert_eq!(collected.parts.status, StatusCode::OK);
    assert_eq!(recorder.last().body.len(), 65_536);
}

// ---------------------------------------------------------------- retry rule

#[tokio::test]
async fn a_get_is_retried_once_after_a_refused_connect_and_succeeds() {
    let recorder = Recorder::default();
    let rig = memory_rig(recording_router(recorder.clone()));
    rig.connector.refuse_next(1);
    let response = rig.send(get("/api/market/AAPL/quote")).await;
    assert_eq!(response.status(), StatusCode::OK);
    assert_eq!(rig.stats.connect_attempts.load(Ordering::SeqCst), 2);
    assert_eq!(rig.stats.retries.load(Ordering::SeqCst), 1);
    assert_eq!(recorder.count(), 1);
}

#[tokio::test]
async fn a_get_is_retried_at_most_once() {
    let rig = memory_rig(recording_router(Recorder::default()));
    rig.connector.refuse_next(5);
    let collected = collect(rig.send(get("/api/market/AAPL/quote")).await).await;
    assert_eq!(collected.parts.status, StatusCode::SERVICE_UNAVAILABLE);
    assert_eq!(rig.stats.connect_attempts.load(Ordering::SeqCst), 2);
}

#[tokio::test]
async fn a_get_is_not_retried_once_the_connection_was_open() {
    let (upstream, accepted) = spawn_closing_upstream().await;
    let gateway = spawn_gateway(config_for(upstream)).await;
    let collected = collect(send(gateway.address, get("/api/runtime")).await).await;
    assert_eq!(collected.parts.status, StatusCode::BAD_GATEWAY);
    assert!(collected.text().contains("\"bad_gateway\""));
    tokio::time::sleep(Duration::from_millis(100)).await;
    assert_eq!(accepted.load(Ordering::SeqCst), 1);
}

#[tokio::test]
async fn a_stopped_app_gives_a_503_envelope_with_retry_after_after_two_get_attempts_and_one_post_attempt() {
    let gateway = spawn_gateway(config_for(dead_port().await)).await;
    let read = collect(send(gateway.address, get("/api/runtime")).await).await;
    assert_eq!(read.parts.status, StatusCode::SERVICE_UNAVAILABLE);
    assert_eq!(read.parts.headers["retry-after"], "5");
    assert_eq!(read.parts.headers["content-type"], "application/json");
    let envelope: serde_json::Value = serde_json::from_slice(&read.bytes).unwrap();
    assert_eq!(envelope["error"]["code"], "unavailable");
    assert_eq!(gateway.stats.connect_attempts.load(Ordering::SeqCst), 2);

    let write = collect(send(gateway.address, post_json("/api/answers", "{}")).await).await;
    assert_eq!(write.parts.status, StatusCode::SERVICE_UNAVAILABLE);
    assert_eq!(gateway.stats.connect_attempts.load(Ordering::SeqCst), 3, "the POST made exactly one attempt");
}

// ---------------------------------------------------------------- native liveness

fn app_without_liveness(recorder: Recorder) -> Router {
    recording_router(recorder)
}

#[tokio::test]
async fn liveness_with_a_session_cookie_is_answered_without_the_app() {
    let recorder = Recorder::default();
    let gateway = gateway_for(app_without_liveness(recorder.clone())).await;
    let mut request = get("/api/health/live");
    request.headers_mut().insert("cookie", "fa_session=0123456789abcdef0123456789abcdef.abc".parse().unwrap());
    let collected = collect(send(gateway.address, request).await).await;
    assert_eq!(collected.parts.status, StatusCode::OK);
    assert_eq!(collected.parts.headers["content-type"], "application/json");
    assert_eq!(collected.text(), r#"{"status":"ok"}"#);
    assert_eq!(recorder.count(), 0);
}

#[tokio::test]
async fn first_contact_liveness_goes_to_the_app_so_python_mints_the_cookie() {
    let router = Router::new().fallback(|| async {
        Response::builder()
            .header("content-type", "application/json")
            .header("set-cookie", "fa_session=minted.sig; HttpOnly; Max-Age=2592000; Path=/; SameSite=lax")
            .body(Body::from(r#"{"status":"ok"}"#))
            .unwrap()
    });
    let gateway = gateway_for(router).await;
    let collected = collect(send(gateway.address, get("/api/health/live")).await).await;
    assert_eq!(collected.text(), r#"{"status":"ok"}"#);
    assert!(collected.parts.headers["set-cookie"].to_str().unwrap().starts_with("fa_session=minted.sig"));
}

#[tokio::test]
async fn liveness_stays_green_while_the_app_is_down() {
    let gateway = spawn_gateway(config_for(dead_port().await)).await;
    let collected = collect(send(gateway.address, get("/api/health/live")).await).await;
    assert_eq!(collected.parts.status, StatusCode::OK);
    assert_eq!(collected.text(), r#"{"status":"ok"}"#);
}

#[tokio::test]
async fn other_methods_on_the_liveness_path_are_the_apps_to_answer() {
    let recorder = Recorder::default();
    let gateway = gateway_for(recording_router(recorder.clone())).await;
    let mut head = request(Method::HEAD, "/api/health/live").body(Full::new(Bytes::new())).unwrap();
    head.headers_mut().insert("cookie", "fa_session=x.y".parse().unwrap());
    collect(send(gateway.address, head).await).await;
    collect(send(gateway.address, post_json("/api/health/live", "{}")).await).await;
    assert_eq!(recorder.count(), 2);
}

#[tokio::test]
async fn the_native_liveness_switch_falls_back_to_pure_proxying() {
    let recorder = Recorder::default();
    let upstream = spawn_upstream(recording_router(recorder.clone())).await;
    let mut config = config_for(upstream);
    config.native_health = false;
    let gateway = spawn_gateway(config).await;
    let mut request = get("/api/health/live");
    request.headers_mut().insert("cookie", "fa_session=x.y".parse().unwrap());
    let collected = collect(send(gateway.address, request).await).await;
    assert_eq!(collected.text(), r#"{"ok":true}"#);
    assert_eq!(recorder.count(), 1);
}

// ---------------------------------------------------------------- HTTP/2 downstream

#[tokio::test]
async fn an_http2_client_is_proxied_with_its_authority_as_host() {
    let recorder = Recorder::default();
    let gateway = gateway_for(recording_router(recorder.clone())).await;
    let stream = tokio::net::TcpStream::connect(gateway.address).await.unwrap();
    let (mut sender, connection) =
        hyper::client::conn::http2::handshake(TokioExecutor::new(), TokioIo::new(stream)).await.unwrap();
    tokio::spawn(async move {
        let _ = connection.await;
    });
    let request = http::Request::builder()
        .method(Method::GET)
        .uri(format!("http://{HOST}/api/runtime"))
        .body(Full::new(Bytes::new()))
        .unwrap();
    let response = sender.send_request(request).await.unwrap();
    assert_eq!(response.status(), StatusCode::OK);
    assert!(response.headers().get("connection").is_none());
    let body = response.into_body().collect().await.unwrap().to_bytes();
    assert_eq!(body, Bytes::from_static(br#"{"ok":true}"#));
    let seen = recorder.last();
    assert_eq!(seen.headers["host"], HOST);
    assert_eq!(seen.uri.to_string(), "/api/runtime");
}

//! Native sessions end to end (spec decision 2): one stable `fa_session` per visitor
//! whether the gateway or the app sees them first, at most one session `Set-Cookie`,
//! the app never minting a second, and an opaque passthrough when the gateway has no
//! secret or is told not to own sessions.

mod common;

use axum::body::Body;
use axum::Router;
use bytes::Bytes;
use common::*;
use fa_gateway::session::{parse_token, session_token};
use http::{Method, Response, StatusCode};
use http_body_util::Full;

fn native(upstream: std::net::SocketAddr) -> fa_gateway::Config {
    config_for_with(upstream, &[("SESSION_SECRET", TEST_SECRET)])
}

fn valid_token() -> String {
    session_token(TEST_SECRET.as_bytes(), "0123456789abcdef0123456789abcdef")
}

fn cookie_seen_by_app(recorder: &Recorder) -> Option<String> {
    recorder.last().headers.get("cookie").map(|value| value.to_str().unwrap().to_owned())
}

#[tokio::test]
async fn first_contact_mints_one_cookie_and_the_app_sees_the_same_token() {
    let recorder = Recorder::default();
    let upstream = spawn_upstream(recording_router(recorder.clone())).await;
    let gateway = spawn_gateway(native(upstream)).await;
    let collected = collect(send(gateway.address, get("/api/runtime")).await).await;
    let cookies = set_cookies(&collected.parts);
    assert_eq!(cookies.len(), 1);
    let token = token_of(&cookies[0]);
    assert_eq!(cookies[0], format!("fa_session={token}; HttpOnly; Max-Age=2592000; Path=/; SameSite=lax"));
    assert!(parse_token(TEST_SECRET.as_bytes(), token.as_bytes()).is_some());
    assert_eq!(cookie_seen_by_app(&recorder), Some(format!("fa_session={token}")));
}

#[tokio::test]
async fn a_returning_visitor_keeps_the_session_and_gets_no_cookie() {
    let recorder = Recorder::default();
    let upstream = spawn_upstream(recording_router(recorder.clone())).await;
    let gateway = spawn_gateway(native(upstream)).await;
    let mut request = get("/api/runtime");
    request.headers_mut().insert("cookie", format!("theme=dark; fa_session={}", valid_token()).parse().unwrap());
    let collected = collect(send(gateway.address, request).await).await;
    assert!(set_cookies(&collected.parts).is_empty());
    assert_eq!(cookie_seen_by_app(&recorder), Some(format!("theme=dark; fa_session={}", valid_token())));
}

#[tokio::test]
async fn a_tampered_cookie_is_replaced_before_it_reaches_the_app() {
    let recorder = Recorder::default();
    let upstream = spawn_upstream(recording_router(recorder.clone())).await;
    let gateway = spawn_gateway(native(upstream)).await;
    let mut tampered = valid_token();
    let last = tampered.pop().unwrap();
    tampered.push(if last == '0' { '1' } else { '0' });
    let mut request = get("/api/runtime");
    request.headers_mut().insert("cookie", format!("fa_session={tampered}").parse().unwrap());
    let collected = collect(send(gateway.address, request).await).await;
    let fresh = token_of(&set_cookies(&collected.parts)[0]);
    assert_ne!(fresh, tampered);
    assert_eq!(cookie_seen_by_app(&recorder), Some(format!("fa_session={fresh}")));
}

#[tokio::test]
async fn duplicate_session_cookies_resolve_like_starlette_and_reach_the_app_as_one() {
    let recorder = Recorder::default();
    let upstream = spawn_upstream(recording_router(recorder.clone())).await;
    let gateway = spawn_gateway(native(upstream)).await;
    // Starlette reads the last fa_session; here that is the valid one.
    let mut request = get("/api/runtime");
    request.headers_mut().append("cookie", "fa_session=junk".parse().unwrap());
    request.headers_mut().append("cookie", format!("fa_session={}", valid_token()).parse().unwrap());
    let collected = collect(send(gateway.address, request).await).await;
    assert!(set_cookies(&collected.parts).is_empty());
    assert_eq!(cookie_seen_by_app(&recorder), Some(format!("fa_session={}", valid_token())));
}

#[tokio::test]
async fn forwarded_https_and_the_secure_setting_mark_the_cookie_secure() {
    let upstream = spawn_upstream(recording_router(Recorder::default())).await;
    let gateway = spawn_gateway(native(upstream)).await;
    let mut request = get("/api/runtime");
    request.headers_mut().insert("x-forwarded-proto", "https".parse().unwrap());
    let collected = collect(send(gateway.address, request).await).await;
    assert!(set_cookies(&collected.parts)[0].ends_with("; SameSite=lax; Secure"));

    let forced = spawn_gateway(config_for_with(upstream, &[("SESSION_SECRET", TEST_SECRET), ("SESSION_COOKIE_SECURE", "1")])).await;
    let collected = collect(send(forced.address, get("/api/runtime")).await).await;
    assert!(set_cookies(&collected.parts)[0].ends_with("; Secure"));
}

#[tokio::test]
async fn the_413_for_a_new_visitor_now_carries_the_cookie() {
    let recorder = Recorder::default();
    let upstream = spawn_upstream(recording_router(recorder.clone())).await;
    let gateway = spawn_gateway(native(upstream)).await;
    let request = request(Method::POST, "/api/answers")
        .header("content-type", "application/json")
        .body(Full::new(Bytes::from(vec![b'x'; 70_000])))
        .unwrap();
    let collected = collect(send(gateway.address, request).await).await;
    assert_eq!(collected.parts.status, StatusCode::PAYLOAD_TOO_LARGE);
    assert_eq!(set_cookies(&collected.parts).len(), 1);
    assert_eq!(recorder.count(), 0);
}

#[tokio::test]
async fn native_liveness_mints_without_contacting_the_app() {
    let recorder = Recorder::default();
    let upstream = spawn_upstream(recording_router(recorder.clone())).await;
    let gateway = spawn_gateway(native(upstream)).await;
    let collected = collect(send(gateway.address, get("/api/health/live")).await).await;
    assert_eq!((collected.text(), set_cookies(&collected.parts).len(), recorder.count()), (r#"{"status":"ok"}"#.to_owned(), 1, 0));
}

#[tokio::test]
async fn the_cookie_rides_on_gateway_made_failures_too() {
    let gateway = spawn_gateway(native(dead_port().await)).await;
    let collected = collect(send(gateway.address, get("/api/runtime")).await).await;
    assert_eq!(collected.parts.status, StatusCode::SERVICE_UNAVAILABLE);
    assert_eq!(set_cookies(&collected.parts).len(), 1);
}

#[tokio::test]
async fn other_cookies_the_app_sets_are_kept_beside_the_session() {
    let router = Router::new().fallback(|| async {
        Response::builder().header("set-cookie", "theme=dark; Path=/").body(Body::from("{}")).unwrap()
    });
    let gateway = spawn_gateway(native(spawn_upstream(router).await)).await;
    let cookies = set_cookies(&collect(send(gateway.address, get("/api/runtime")).await).await.parts);
    assert_eq!(cookies.len(), 2);
    assert_eq!(cookies.iter().filter(|cookie| cookie.starts_with("fa_session=")).count(), 1);
}

#[tokio::test]
async fn an_app_that_mints_anyway_hands_sessions_back_to_python() {
    // The app minting despite a verified cookie means the secrets differ.
    let recorder = Recorder::default();
    let seen = recorder.clone();
    let router = Router::new().fallback(move |request: http::Request<Body>| {
        let seen = seen.clone();
        async move {
            let (parts, _) = request.into_parts();
            seen.record(parts, Bytes::new());
            Response::builder()
                .header("set-cookie", "fa_session=python.minted; HttpOnly; Max-Age=2592000; Path=/; SameSite=lax")
                .body(Body::from("{}"))
                .unwrap()
        }
    });
    let gateway = spawn_gateway(native(spawn_upstream(router).await)).await;
    let (capture, _guard) = capture_logs("info");
    let first = collect(send(gateway.address, get("/api/runtime")).await).await;
    assert_eq!(set_cookies(&first.parts), vec!["fa_session=python.minted; HttpOnly; Max-Age=2592000; Path=/; SameSite=lax".to_owned()]);
    collect(send(gateway.address, get("/api/runtime")).await).await;
    assert_eq!(cookie_seen_by_app(&recorder), None, "passthrough: nothing injected any more");
    assert_eq!(capture.lines_for("fa_gateway::session").len(), 1, "logged once");
}

#[tokio::test]
async fn without_a_secret_cookies_pass_through_opaquely() {
    let recorder = Recorder::default();
    let upstream = spawn_upstream(recording_router(recorder.clone())).await;
    for gateway in [
        spawn_gateway(config_for(upstream)).await,
        spawn_gateway(config_for_with(upstream, &[("SESSION_SECRET", TEST_SECRET), ("GATEWAY_SESSIONS", "passthrough")])).await,
    ] {
        let mut request = get("/api/runtime");
        request.headers_mut().insert("cookie", "fa_session=not.signed; theme=dark".parse().unwrap());
        let collected = collect(send(gateway.address, request).await).await;
        assert!(set_cookies(&collected.parts).is_empty());
        assert_eq!(cookie_seen_by_app(&recorder), Some("fa_session=not.signed; theme=dark".to_owned()));
    }
}

#[tokio::test]
async fn tokens_ids_and_the_secret_never_reach_a_log_line() {
    let recorder = Recorder::default();
    let upstream = spawn_upstream(recording_router(recorder.clone())).await;
    let gateway = spawn_gateway(native(upstream)).await;
    let (capture, _guard) = capture_logs("trace");
    let minted = collect(send(gateway.address, get("/api/runtime")).await).await;
    let token = token_of(&set_cookies(&minted.parts)[0]);
    let mut returning = get("/api/runtime");
    returning.headers_mut().insert("cookie", format!("fa_session={token}").parse().unwrap());
    collect(send(gateway.address, returning).await).await;
    let mut tampered = get("/api/runtime");
    tampered.headers_mut().insert("cookie", "fa_session=0123456789abcdef0123456789abcdef.deadbeef".parse().unwrap());
    collect(send(gateway.address, tampered).await).await;
    let text = capture.text();
    let (session_id, signature) = token.split_once('.').unwrap();
    assert!(!text.is_empty());
    assert!(!text.contains(session_id) && !text.contains(signature) && !text.contains("deadbeef") && !text.contains(TEST_SECRET));
}

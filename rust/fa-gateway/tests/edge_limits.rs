//! Edge limits end to end (spec decision 3): `log` changes nothing but the logs,
//! `enforce` answers 429 in the app's envelope with `Retry-After`, buckets follow the
//! client address (IPv6 by /64, `Fly-Client-IP` only when trusted) and the verified
//! session, and the per-IP mint cap refuses writes but never reads.

mod common;

use std::time::Duration;

use axum::body::Body;
use axum::Router;
use bytes::Bytes;
use common::*;
use fa_gateway::errors::RATE_LIMITED_BODY;
use fa_gateway::session::{parse_token, session_token};
use http::{Response, StatusCode};
use http_body_util::Full;

const SESSION_A: &str = "0123456789abcdef0123456789abcdef";
const SESSION_B: &str = "fedcba9876543210fedcba9876543210";

fn answer(cookie: Option<&str>, fly_ip: Option<&str>) -> http::Request<Full<Bytes>> {
    let mut request = post_json("/api/answers", r#"{"question":"q"}"#);
    if let Some(session_id) = cookie {
        let token = session_token(TEST_SECRET.as_bytes(), session_id);
        request.headers_mut().insert("cookie", format!("fa_session={token}").parse().unwrap());
    }
    if let Some(ip) = fly_ip {
        request.headers_mut().insert("fly-client-ip", ip.parse().unwrap());
    }
    request
}

async fn status_of(address: std::net::SocketAddr, request: http::Request<Full<Bytes>>) -> StatusCode {
    collect(send(address, request).await).await.parts.status
}

#[tokio::test]
async fn log_mode_serves_everything_and_logs_only_what_it_would_refuse() {
    let recorder = Recorder::default();
    let upstream = spawn_upstream(recording_router(recorder.clone())).await;
    let gateway = spawn_gateway(config_for_with(upstream, &[("GATEWAY_LIMIT_ANSWERS_IP", "2/60")])).await;
    let (capture, _guard) = capture_logs("info");
    for _ in 0..3 {
        assert_eq!(status_of(gateway.address, answer(None, None)).await, StatusCode::OK);
    }
    assert_eq!(recorder.count(), 3);
    let lines = capture.lines_for("fa_gateway::limits");
    assert_eq!(lines.len(), 1);
    let line = &lines[0];
    assert_eq!((line["action"].as_str(), line["rules"].as_str()), (Some("logged"), Some("answers_ip")));
    assert!(!capture.text().contains("127.0.0.1"), "no client address in any log line");
}

#[tokio::test]
async fn enforce_mode_answers_429_in_the_apps_envelope_with_retry_after() {
    let recorder = Recorder::default();
    let upstream = spawn_upstream(recording_router(recorder.clone())).await;
    let gateway =
        spawn_gateway(config_for_with(upstream, &[("GATEWAY_LIMITS", "enforce"), ("GATEWAY_LIMIT_ANSWERS_IP", "2/60")])).await;
    for _ in 0..2 {
        assert_eq!(status_of(gateway.address, answer(None, None)).await, StatusCode::OK);
    }
    let refused = collect(send(gateway.address, answer(None, None)).await).await;
    assert_eq!(refused.parts.status, StatusCode::TOO_MANY_REQUESTS);
    assert_eq!(refused.text(), RATE_LIMITED_BODY);
    assert_eq!(refused.parts.headers["content-type"], "application/json");
    assert_eq!(refused.parts.headers["retry-after"], "30");
    assert_eq!(recorder.count(), 2, "a refused request never reaches the app");
}

#[tokio::test]
async fn every_write_route_is_limited_and_reads_are_not() {
    let upstream = spawn_upstream(recording_router(Recorder::default())).await;
    let mut pairs = vec![("GATEWAY_LIMITS", "enforce")];
    for variable in ["GATEWAY_LIMIT_ANSWERS_IP", "GATEWAY_LIMIT_INGEST_IP", "GATEWAY_LIMIT_KEYS_IP", "GATEWAY_LIMIT_RATING_IP", "GATEWAY_LIMIT_CONSOLE_IP"] {
        pairs.push((variable, "1/60"));
    }
    let gateway = spawn_gateway(config_for_with(upstream, &pairs)).await;
    for path in ["/api/answers", "/api/companies/AAPL/ingest", "/api/keys/validate", "/api/answers/7/rating", "/api/console/view"] {
        assert_eq!(status_of(gateway.address, post_json(path, "{}")).await, StatusCode::OK, "{path}");
        assert_eq!(status_of(gateway.address, post_json(path, "{}")).await, StatusCode::TOO_MANY_REQUESTS, "{path}");
    }
    // Ratings and background ratings share one bucket; a percent-encoded spelling is the same route.
    assert_eq!(status_of(gateway.address, post_json("/api/answers/7/background-rating", "{}")).await, StatusCode::TOO_MANY_REQUESTS);
    assert_eq!(status_of(gateway.address, post_json("/api/%61nswers", "{}")).await, StatusCode::TOO_MANY_REQUESTS);
    for _ in 0..3 {
        assert_eq!(status_of(gateway.address, get("/api/answers")).await, StatusCode::OK);
    }
}

#[tokio::test]
async fn the_session_bucket_follows_the_verified_session() {
    let upstream = spawn_upstream(recording_router(Recorder::default())).await;
    let config = config_for_with(
        upstream,
        &[("SESSION_SECRET", TEST_SECRET), ("GATEWAY_LIMITS", "enforce"), ("GATEWAY_LIMIT_ANSWERS_SESSION", "1/60")],
    );
    let gateway = spawn_gateway(config).await;
    assert_eq!(status_of(gateway.address, answer(Some(SESSION_A), None)).await, StatusCode::OK);
    assert_eq!(status_of(gateway.address, answer(Some(SESSION_A), None)).await, StatusCode::TOO_MANY_REQUESTS);
    assert_eq!(status_of(gateway.address, answer(Some(SESSION_B), None)).await, StatusCode::OK, "same address, other session");
}

#[tokio::test]
async fn fly_client_ip_counts_only_when_trusted() {
    let upstream = spawn_upstream(recording_router(Recorder::default())).await;
    let untrusted =
        spawn_gateway(config_for_with(upstream, &[("GATEWAY_LIMITS", "enforce"), ("GATEWAY_LIMIT_ANSWERS_IP", "1/60")])).await;
    assert_eq!(status_of(untrusted.address, answer(None, Some("203.0.113.1"))).await, StatusCode::OK);
    assert_eq!(
        status_of(untrusted.address, answer(None, Some("203.0.113.2"))).await,
        StatusCode::TOO_MANY_REQUESTS,
        "a forged header does not buy a fresh bucket"
    );

    let trusted = spawn_gateway(config_for_with(
        upstream,
        &[("GATEWAY_LIMITS", "enforce"), ("GATEWAY_LIMIT_ANSWERS_IP", "1/60"), ("GATEWAY_TRUST_FLY_HEADERS", "1")],
    ))
    .await;
    assert_eq!(status_of(trusted.address, answer(None, Some("203.0.113.1"))).await, StatusCode::OK);
    assert_eq!(status_of(trusted.address, answer(None, Some("203.0.113.2"))).await, StatusCode::OK);
    assert_eq!(status_of(trusted.address, answer(None, Some("2001:db8:5:6::1"))).await, StatusCode::OK);
    assert_eq!(
        status_of(trusted.address, answer(None, Some("2001:db8:5:6:abcd::9"))).await,
        StatusCode::TOO_MANY_REQUESTS,
        "one IPv6 /64 is one client"
    );
}

#[tokio::test(start_paused = true)]
async fn a_bucket_refills_with_time() {
    let config = config_from("http://upstream.memory", &[("GATEWAY_LIMITS", "enforce"), ("GATEWAY_LIMIT_KEYS_IP", "1/60")]);
    let rig = memory_rig_with(recording_router(Recorder::default()), config);
    assert_eq!(collect(rig.send(post_json("/api/keys/validate", "{}")).await).await.parts.status, StatusCode::OK);
    let refused = collect(rig.send(post_json("/api/keys/validate", "{}")).await).await;
    assert_eq!((refused.parts.status, refused.parts.headers["retry-after"].to_str().unwrap()), (StatusCode::TOO_MANY_REQUESTS, "60"));
    tokio::time::advance(Duration::from_secs(59)).await;
    assert_eq!(collect(rig.send(post_json("/api/keys/validate", "{}")).await).await.parts.status, StatusCode::TOO_MANY_REQUESTS);
    tokio::time::advance(Duration::from_secs(1)).await;
    assert_eq!(collect(rig.send(post_json("/api/keys/validate", "{}")).await).await.parts.status, StatusCode::OK);
}

#[tokio::test]
async fn off_mode_never_limits_or_logs() {
    let upstream = spawn_upstream(recording_router(Recorder::default())).await;
    let gateway = spawn_gateway(config_for_with(upstream, &[("GATEWAY_LIMITS", "off"), ("GATEWAY_LIMIT_ANSWERS_IP", "1/60")])).await;
    let (capture, _guard) = capture_logs("debug");
    for _ in 0..4 {
        assert_eq!(status_of(gateway.address, answer(None, None)).await, StatusCode::OK);
    }
    assert!(capture.lines_for("fa_gateway::limits").is_empty());
}

#[tokio::test]
async fn the_apps_own_429_passes_through_untouched() {
    let router = Router::new().fallback(|| async {
        Response::builder().status(429).header("content-type", "application/json").body(Body::from(RATE_LIMITED_BODY)).unwrap()
    });
    let gateway = spawn_gateway(config_for_with(spawn_upstream(router).await, &[("GATEWAY_LIMITS", "enforce")])).await;
    let collected = collect(send(gateway.address, answer(None, None)).await).await;
    assert_eq!((collected.parts.status, collected.text()), (StatusCode::TOO_MANY_REQUESTS, RATE_LIMITED_BODY.to_owned()));
    assert!(collected.parts.headers.get("retry-after").is_none(), "the gateway adds nothing to the app's answer");
}

#[tokio::test]
async fn over_the_mint_cap_enforcement_refuses_writes_and_serves_reads_without_a_cookie() {
    let recorder = Recorder::default();
    let upstream = spawn_upstream(recording_router(recorder.clone())).await;
    let config =
        config_for_with(upstream, &[("SESSION_SECRET", TEST_SECRET), ("GATEWAY_LIMITS", "enforce"), ("GATEWAY_LIMIT_MINT_IP", "1/3600")]);
    let gateway = spawn_gateway(config).await;

    let first = collect(send(gateway.address, get("/api/runtime")).await).await;
    let token = token_of(&set_cookies(&first.parts)[0]);

    let read = collect(send(gateway.address, get("/api/runtime")).await).await;
    assert_eq!((read.parts.status, set_cookies(&read.parts).len()), (StatusCode::OK, 0));
    let injected = recorder.last().headers["cookie"].to_str().unwrap().strip_prefix("fa_session=").unwrap().to_owned();
    assert!(parse_token(TEST_SECRET.as_bytes(), injected.as_bytes()).is_some(), "the app still sees a valid session, so it mints none");

    let before = recorder.count();
    let write = collect(send(gateway.address, post_json("/api/answers", "{}")).await).await;
    assert_eq!((write.parts.status, set_cookies(&write.parts).len(), recorder.count()), (StatusCode::TOO_MANY_REQUESTS, 0, before));

    let mut with_cookie = post_json("/api/answers", "{}");
    with_cookie.headers_mut().insert("cookie", format!("fa_session={token}").parse().unwrap());
    assert_eq!(status_of(gateway.address, with_cookie).await, StatusCode::OK, "a visitor with a session is unaffected");
}

#[tokio::test]
async fn log_mode_still_mints_over_the_cap_and_says_so() {
    let upstream = spawn_upstream(recording_router(Recorder::default())).await;
    let config = config_for_with(upstream, &[("SESSION_SECRET", TEST_SECRET), ("GATEWAY_LIMIT_MINT_IP", "1/3600")]);
    let gateway = spawn_gateway(config).await;
    let (capture, _guard) = capture_logs("info");
    for _ in 0..5 {
        let collected = collect(send(gateway.address, get("/api/runtime")).await).await;
        assert_eq!(set_cookies(&collected.parts).len(), 1);
    }
    // Four reads over the cap, one summary line (a health checker must not flood the log).
    let lines = capture.lines_for("fa_gateway::limits");
    assert_eq!(lines.len(), 1);
    assert_eq!((lines[0]["rules"].as_str(), lines[0]["action"].as_str()), (Some("mint_ip"), Some("would_serve_without_cookie")));

    // A write over the cap is logged every time.
    for _ in 0..2 {
        assert_eq!(collect(send(gateway.address, post_json("/api/answers", "{}")).await).await.parts.status, StatusCode::OK);
    }
    let writes: Vec<_> = capture.lines_for("fa_gateway::limits").into_iter().filter(|line| line["action"] == "logged").collect();
    assert_eq!(writes.len(), 2);
}

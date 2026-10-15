//! The edge cache end to end (spec decision 4): short TTLs that never serve past
//! expiry, single flight on misses, nothing shared between visitors except the
//! session-free body, and every bypass rule (key header, Set-Cookie, non-200,
//! conditional requests, private responses, other routes and methods).

mod common;

use std::collections::HashMap;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use axum::body::Body;
use axum::Router;
use bytes::Bytes;
use common::*;
use fa_gateway::session::session_token;
use http::{HeaderMap, Method, Request, Response, StatusCode};
use http_body_util::Full;

/// Upstream reads per path (with query), so a test can tell a hit from a miss.
#[derive(Clone, Default)]
struct Reads(Arc<Mutex<HashMap<String, usize>>>);

impl Reads {
    fn of(&self, path: &str) -> usize {
        self.0.lock().unwrap().get(path).copied().unwrap_or(0)
    }

    fn bump(&self, path: &str) -> usize {
        let mut map = self.0.lock().unwrap();
        let count = map.entry(path.to_owned()).or_default();
        *count += 1;
        *count
    }
}

/// A fake app whose quote body is `{"n":<read number>}`; the ticker picks a behaviour.
fn app(reads: Reads) -> Router {
    Router::new().fallback(move |request: Request<Body>| {
        let reads = reads.clone();
        async move {
            let path = request.uri().path_and_query().unwrap().as_str().to_owned();
            let n = reads.bump(&path);
            let headers: HeaderMap = request.headers().clone();
            let json = |body: String| Response::builder().header("content-type", "application/json").body(Body::from(body));
            let response = match request.uri().path() {
                "/api/market/SETC/quote" => json(format!(r#"{{"n":{n}}}"#)).map(|mut r| {
                    r.headers_mut().insert("set-cookie", "theme=dark; Path=/".parse().unwrap());
                    r
                }),
                "/api/market/FAIL/quote" if n == 1 => Response::builder().status(503).body(Body::from(r#"{"error":{}}"#)),
                "/api/market/SLOW/quote" => {
                    tokio::time::sleep(Duration::from_millis(300)).await;
                    json(format!(r#"{{"n":{n}}}"#))
                }
                "/api/market/SLOWFAIL/quote" => {
                    tokio::time::sleep(Duration::from_millis(300)).await;
                    Response::builder().status(503).body(Body::from(format!("{n}")))
                }
                "/api/market/BIG/quote" => json("x".repeat(2 * 1024 * 1024)),
                "/api/market/PRIV/quote" => json(format!(r#"{{"n":{n}}}"#)).map(|mut r| {
                    r.headers_mut().insert("cache-control", "private, no-store".parse().unwrap());
                    r
                }),
                "/api/market/ETAG/quote" if headers.get("if-none-match").is_some_and(|tag| tag == "\"v1\"") => {
                    Response::builder().status(304).header("etag", "\"v1\"").body(Body::empty())
                }
                "/api/market/ETAG/quote" => json(format!(r#"{{"n":{n}}}"#)).map(|mut r| {
                    r.headers_mut().insert("etag", "\"v1\"".parse().unwrap());
                    r
                }),
                "/api/market/ENC/quote" => {
                    let encoding = headers.get("accept-encoding").map(|v| v.to_str().unwrap().to_owned()).unwrap_or_default();
                    json(format!(r#"{{"n":{n},"encoding":"{encoding}"}}"#))
                }
                _ => json(format!(r#"{{"n":{n}}}"#)),
            };
            response.unwrap()
        }
    })
}

const LIVE_NATIVE: &[(&str, &str)] = &[("APP_MODE", "live"), ("SESSION_SECRET", TEST_SECRET)];

async fn cached_gateway(reads: &Reads, extra: &[(&str, &str)]) -> TestGateway {
    let upstream = spawn_upstream(app(reads.clone())).await;
    let mut pairs = LIVE_NATIVE.to_vec();
    pairs.extend_from_slice(extra);
    spawn_gateway(config_for_with(upstream, &pairs)).await
}

async fn body_of(address: std::net::SocketAddr, request: Request<Full<Bytes>>) -> String {
    collect(send(address, request).await).await.text()
}

fn with_header(mut request: Request<Full<Bytes>>, name: &'static str, value: &str) -> Request<Full<Bytes>> {
    request.headers_mut().insert(name, value.parse().unwrap());
    request
}

#[tokio::test]
async fn a_repeat_read_within_the_ttl_is_served_from_the_edge() {
    let reads = Reads::default();
    let gateway = cached_gateway(&reads, &[]).await;
    let first = collect(send(gateway.address, get("/api/market/AAPL/quote")).await).await;
    let second = collect(send(gateway.address, get("/api/market/AAPL/quote")).await).await;
    assert_eq!((first.text(), second.text()), (r#"{"n":1}"#.to_owned(), r#"{"n":1}"#.to_owned()));
    assert_eq!(reads.of("/api/market/AAPL/quote"), 1);
    assert_eq!(second.parts.headers["content-type"], "application/json");
    assert_ne!(first.parts.headers["x-request-id"], second.parts.headers["x-request-id"], "ids stay per request");
}

#[tokio::test]
async fn quotes_filings_and_calendars_are_cached_and_nothing_else_is() {
    let reads = Reads::default();
    let gateway = cached_gateway(&reads, &[]).await;
    let cached = [
        "/api/market/MSFT/quote",
        "/api/filings/recent?ticker=MSFT",
        "/api/companies/MSFT/filings",
        "/api/calendar?tickers=MSFT",
        "/api/calendar/earnings/reported?tickers=MSFT",
        "/api/calendar/economic/releases?family=cpi",
        "/api/calendar/economic/mentions?topic=rates&tickers=MSFT",
    ];
    let uncached = ["/api/runtime", "/api/market/MSFT/history", "/api/calendar/economic/sources/abc", "/api/companies/MSFT/financials"];
    for path in cached.iter().chain(uncached.iter()) {
        for _ in 0..2 {
            body_of(gateway.address, get(path)).await;
        }
    }
    for path in cached {
        assert_eq!(reads.of(path), 1, "{path}");
    }
    for path in uncached {
        assert_eq!(reads.of(path), 2, "{path}");
    }
}

#[tokio::test(start_paused = true)]
async fn an_entry_is_never_served_at_or_after_its_ttl() {
    let reads = Reads::default();
    let config = config_from("http://upstream.memory", LIVE_NATIVE);
    let rig = memory_rig_with(app(reads.clone()), config);
    let read = || async { collect(rig.send(get("/api/market/AAPL/quote")).await).await.text() };
    assert_eq!(read().await, r#"{"n":1}"#);
    tokio::time::advance(Duration::from_millis(29_999)).await;
    assert_eq!(read().await, r#"{"n":1}"#, "still inside the 30 s quote TTL");
    tokio::time::advance(Duration::from_millis(1)).await;
    assert_eq!(read().await, r#"{"n":2}"#, "at 30 s the edge copy is gone, not served stale");
    tokio::time::advance(Duration::from_secs(29)).await;
    assert_eq!(read().await, r#"{"n":2}"#);
}

#[tokio::test(start_paused = true)]
async fn each_route_uses_its_own_ttl() {
    let reads = Reads::default();
    let config = config_from("http://upstream.memory", &[("APP_MODE", "demo"), ("SESSION_SECRET", TEST_SECRET), ("GATEWAY_CACHE_TTL_COMPANY_FILINGS", "120")]);
    let rig = memory_rig_with(app(reads.clone()), config);
    let read = |path: &'static str| {
        let rig = &rig;
        async move { collect(rig.send(get(path)).await).await.text() }
    };
    read("/api/companies/MSFT/filings").await;
    read("/api/filings/recent").await;
    tokio::time::advance(Duration::from_secs(60)).await;
    read("/api/companies/MSFT/filings").await;
    read("/api/filings/recent").await;
    assert_eq!((reads.of("/api/companies/MSFT/filings"), reads.of("/api/filings/recent")), (1, 2));
}

#[tokio::test]
async fn concurrent_misses_share_one_upstream_read() {
    let reads = Reads::default();
    let gateway = cached_gateway(&reads, &[]).await;
    let mut tasks = Vec::new();
    for _ in 0..10 {
        let address = gateway.address;
        tasks.push(tokio::spawn(async move { body_of(address, get("/api/market/SLOW/quote")).await }));
    }
    for task in tasks {
        assert_eq!(task.await.unwrap(), r#"{"n":1}"#);
    }
    assert_eq!(reads.of("/api/market/SLOW/quote"), 1);
}

#[tokio::test]
async fn waiters_on_an_unstorable_answer_each_ask_the_app_themselves() {
    let reads = Reads::default();
    let gateway = cached_gateway(&reads, &[]).await;
    let mut tasks = Vec::new();
    for _ in 0..5 {
        let address = gateway.address;
        tasks.push(tokio::spawn(async move { collect(send(address, get("/api/market/SLOWFAIL/quote")).await).await }));
    }
    let mut bodies = Vec::new();
    for task in tasks {
        let collected = task.await.unwrap();
        assert_eq!(collected.parts.status, StatusCode::SERVICE_UNAVAILABLE);
        bodies.push(collected.text());
    }
    bodies.sort();
    assert_eq!(bodies, vec!["1", "2", "3", "4", "5"], "no 503 was shared between requests");
}

#[tokio::test]
async fn a_response_that_sets_a_cookie_is_never_stored() {
    let reads = Reads::default();
    let gateway = cached_gateway(&reads, &[]).await;
    for expected in 1..=3 {
        assert_eq!(body_of(gateway.address, get("/api/market/SETC/quote")).await, format!(r#"{{"n":{expected}}}"#));
    }
}

#[tokio::test]
async fn a_request_with_an_openai_key_bypasses_the_cache_and_is_not_stored() {
    let reads = Reads::default();
    let gateway = cached_gateway(&reads, &[]).await;
    let keyed = || with_header(get("/api/market/KEY/quote"), "x-openai-key", "sk-test-0000000000");
    assert_eq!(body_of(gateway.address, keyed()).await, r#"{"n":1}"#);
    assert_eq!(body_of(gateway.address, get("/api/market/KEY/quote")).await, r#"{"n":2}"#, "the keyed answer was not stored");
    assert_eq!(body_of(gateway.address, keyed()).await, r#"{"n":3}"#, "nor is a keyed request served from the cache");
    assert_eq!(body_of(gateway.address, get("/api/market/KEY/quote")).await, r#"{"n":2}"#);
}

#[tokio::test]
async fn a_failure_is_not_stored_and_the_next_read_is_fresh() {
    let reads = Reads::default();
    let gateway = cached_gateway(&reads, &[]).await;
    assert_eq!(collect(send(gateway.address, get("/api/market/FAIL/quote")).await).await.parts.status, StatusCode::SERVICE_UNAVAILABLE);
    assert_eq!(body_of(gateway.address, get("/api/market/FAIL/quote")).await, r#"{"n":2}"#);
    assert_eq!(body_of(gateway.address, get("/api/market/FAIL/quote")).await, r#"{"n":2}"#);
}

#[tokio::test]
async fn private_or_no_store_answers_are_not_stored() {
    let reads = Reads::default();
    let gateway = cached_gateway(&reads, &[]).await;
    body_of(gateway.address, get("/api/market/PRIV/quote")).await;
    body_of(gateway.address, get("/api/market/PRIV/quote")).await;
    assert_eq!(reads.of("/api/market/PRIV/quote"), 2);
}

#[tokio::test]
async fn conditional_requests_reach_the_app_and_its_304_passes_through() {
    let reads = Reads::default();
    let gateway = cached_gateway(&reads, &[]).await;
    let first = collect(send(gateway.address, get("/api/market/ETAG/quote")).await).await;
    assert_eq!(first.parts.headers["etag"], "\"v1\"");
    let conditional = collect(send(gateway.address, with_header(get("/api/market/ETAG/quote"), "if-none-match", "\"v1\"")).await).await;
    assert_eq!((conditional.parts.status, reads.of("/api/market/ETAG/quote")), (StatusCode::NOT_MODIFIED, 2));
    let hit = collect(send(gateway.address, get("/api/market/ETAG/quote")).await).await;
    assert_eq!((hit.text(), hit.parts.headers["etag"].to_str().unwrap()), (r#"{"n":1}"#.to_owned(), "\"v1\""));
}

#[tokio::test]
async fn each_accept_encoding_has_its_own_entry() {
    let reads = Reads::default();
    let gateway = cached_gateway(&reads, &[]).await;
    let gzip = || with_header(get("/api/market/ENC/quote"), "accept-encoding", "gzip");
    assert_eq!(body_of(gateway.address, gzip()).await, r#"{"n":1,"encoding":"gzip"}"#);
    assert_eq!(body_of(gateway.address, get("/api/market/ENC/quote")).await, r#"{"n":2,"encoding":""}"#);
    assert_eq!(body_of(gateway.address, gzip()).await, r#"{"n":1,"encoding":"gzip"}"#);
    assert_eq!(body_of(gateway.address, get("/api/market/ENC/quote")).await, r#"{"n":2,"encoding":""}"#);
}

#[tokio::test]
async fn an_oversized_body_is_delivered_whole_but_not_stored() {
    let reads = Reads::default();
    let gateway = cached_gateway(&reads, &[]).await;
    for _ in 0..2 {
        assert_eq!(body_of(gateway.address, get("/api/market/BIG/quote")).await.len(), 2 * 1024 * 1024);
    }
    assert_eq!(reads.of("/api/market/BIG/quote"), 2);
}

#[tokio::test]
async fn visitors_share_the_body_but_never_each_others_cookie() {
    let reads = Reads::default();
    let gateway = cached_gateway(&reads, &[]).await;
    let alice = collect(send(gateway.address, get("/api/market/AAPL/quote")).await).await;
    let bob = collect(send(gateway.address, get("/api/market/AAPL/quote")).await).await;
    let (alice_cookie, bob_cookie) = (set_cookies(&alice.parts), set_cookies(&bob.parts));
    assert_eq!((alice_cookie.len(), bob_cookie.len()), (1, 1), "each new visitor gets exactly their own cookie");
    assert_ne!(token_of(&alice_cookie[0]), token_of(&bob_cookie[0]));
    assert_eq!((alice.text(), bob.text()), (r#"{"n":1}"#.to_owned(), r#"{"n":1}"#.to_owned()));
    let returning = with_header(get("/api/market/AAPL/quote"), "cookie", &format!("fa_session={}", token_of(&alice_cookie[0])));
    let again = collect(send(gateway.address, returning).await).await;
    assert!(set_cookies(&again.parts).is_empty());
    assert_eq!(reads.of("/api/market/AAPL/quote"), 1);
}

#[tokio::test]
async fn post_and_head_are_never_cached() {
    let reads = Reads::default();
    let gateway = cached_gateway(&reads, &[]).await;
    for method in [Method::POST, Method::HEAD] {
        for _ in 0..2 {
            let request = request(method.clone(), "/api/market/VERB/quote").body(Full::new(Bytes::new())).unwrap();
            collect(send(gateway.address, request).await).await;
        }
    }
    assert_eq!(reads.of("/api/market/VERB/quote"), 4);
}

#[tokio::test]
async fn the_switches_turn_the_cache_off_whole_or_per_route() {
    let reads = Reads::default();
    let off = cached_gateway(&reads, &[("GATEWAY_CACHE", "off")]).await;
    body_of(off.address, get("/api/market/OFF/quote")).await;
    body_of(off.address, get("/api/market/OFF/quote")).await;
    assert_eq!(reads.of("/api/market/OFF/quote"), 2);

    let auto = cached_gateway(&reads, &[("APP_MODE", "auto")]).await;
    body_of(auto.address, get("/api/market/AUTO/quote")).await;
    body_of(auto.address, get("/api/market/AUTO/quote")).await;
    assert_eq!(reads.of("/api/market/AUTO/quote"), 2, "APP_MODE=auto can flip demo/live underneath the cache");

    let quote_off = cached_gateway(&reads, &[("GATEWAY_CACHE_TTL_QUOTE", "0")]).await;
    for _ in 0..2 {
        body_of(quote_off.address, get("/api/market/ZERO/quote")).await;
        body_of(quote_off.address, get("/api/filings/recent?ticker=ZERO")).await;
    }
    assert_eq!((reads.of("/api/market/ZERO/quote"), reads.of("/api/filings/recent?ticker=ZERO")), (2, 1));
}

#[tokio::test]
async fn while_python_owns_sessions_only_requests_with_a_cookie_are_served_from_the_cache() {
    let reads = Reads::default();
    let upstream = spawn_upstream(app(reads.clone())).await;
    let gateway = spawn_gateway(config_for_with(upstream, &[("APP_MODE", "live")])).await;
    body_of(gateway.address, get("/api/market/PASS/quote")).await;
    body_of(gateway.address, get("/api/market/PASS/quote")).await;
    assert_eq!(reads.of("/api/market/PASS/quote"), 2, "first-contact requests go to Python, which mints");
    let token = session_token(b"python's secret", "0123456789abcdef0123456789abcdef");
    for _ in 0..2 {
        body_of(gateway.address, with_header(get("/api/market/PASS/quote"), "cookie", &format!("fa_session={token}"))).await;
    }
    assert_eq!(reads.of("/api/market/PASS/quote"), 3);
}

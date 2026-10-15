//! E2: the offline cache contract (docs/desktop/PHASE-6-SPEC.md, D6.4).

mod common;

use std::sync::atomic::Ordering;
use std::time::Duration;

use common::*;
use fa_desktop_proxy::cache::{cache_key, Entry};
use fa_desktop_proxy::{CacheLimits, CACHE_HEADER};

const OFFLINE_MISS: &str = "Offline, and this page was not saved on this computer.";

fn entry(body: &[u8]) -> Entry {
    Entry {
        status: 200,
        content_type: Some("application/json".into()),
        etag: Some("\"e\"".into()),
        last_modified: None,
        cache_control: Some("public".into()),
        body: body.to_vec(),
        fetched_at: "2026-10-15T08:00:00Z".into(),
    }
}

#[tokio::test]
async fn only_allowlisted_get_routes_are_stored() {
    let mock = mock_upstream().await;
    let (_dir, cache) = temp_cache(CacheLimits::default());
    let proxy = proxy_with(&mock.origin(), |config| config.cache = Some(cache.clone())).await;
    let http = client();
    // /api/runtime is offline-only and has its own tests below.
    for path in ["/api/companies/AAPL/filings", "/api/fixed"] {
        let response = http
            .get(format!("{}{path}", proxy.origin()))
            .send()
            .await
            .unwrap();
        assert_eq!(response.status(), 200, "{path}");
        response.bytes().await.unwrap();
    }
    assert!(
        eventually(|| cache.keys(&mock.origin()) == vec![cache_key("/api/companies/AAPL/filings")])
            .await
    );
    tokio::time::sleep(Duration::from_millis(100)).await;
    assert_eq!(
        cache.keys(&mock.origin()),
        vec![cache_key("/api/companies/AAPL/filings")]
    );
    proxy.shutdown().await;
}

#[tokio::test]
async fn no_store_and_private_responses_are_not_stored() {
    let mock = mock_upstream().await;
    let (_dir, cache) = temp_cache(CacheLimits::default());
    let proxy = proxy_with(&mock.origin(), |config| config.cache = Some(cache.clone())).await;
    let http = client();
    for path in [
        "/api/companies/AAPL/overview",
        "/api/companies/AAPL/coverage",
        "/api/companies/AAPL/filings",
    ] {
        http.get(format!("{}{path}", proxy.origin()))
            .send()
            .await
            .unwrap()
            .bytes()
            .await
            .unwrap();
    }
    assert!(eventually(|| !cache.keys(&mock.origin()).is_empty()).await);
    tokio::time::sleep(Duration::from_millis(100)).await;
    assert_eq!(
        cache.keys(&mock.origin()),
        vec![cache_key("/api/companies/AAPL/filings")]
    );
    proxy.shutdown().await;
}

#[tokio::test]
async fn a_stored_entry_is_revalidated_and_a_304_serves_the_stored_body() {
    let mock = mock_upstream().await;
    let (_dir, cache) = temp_cache(CacheLimits::default());
    let proxy = proxy_with(&mock.origin(), |config| config.cache = Some(cache.clone())).await;
    let http = client();
    let url = format!("{}/api/companies/MSFT/filings", proxy.origin());
    let first = http.get(&url).send().await.unwrap().text().await.unwrap();
    assert!(
        eventually(|| cache
            .get(&mock.origin(), &cache_key("/api/companies/MSFT/filings"))
            .is_some())
        .await
    );
    let before = cache
        .get(&mock.origin(), &cache_key("/api/companies/MSFT/filings"))
        .unwrap()
        .fetched_at;

    tokio::time::sleep(Duration::from_millis(1100)).await;
    let second = http.get(&url).send().await.unwrap();
    assert_eq!(second.status(), 200);
    assert_eq!(second.headers()[CACHE_HEADER], "revalidated");
    assert_eq!(second.text().await.unwrap(), first);
    assert_eq!(
        mock.state.not_modified.load(Ordering::SeqCst),
        1,
        "the upstream answered 304 once"
    );
    let seen = mock.state.seen.lock().unwrap().clone();
    let (_, last) = seen.last().unwrap();
    assert_eq!(
        last.get("if-none-match").map(String::as_str),
        Some("\"f-MSFT\"")
    );
    assert!(!last.contains_key("accept-encoding") || last["accept-encoding"] == "identity");

    let after = cache
        .get(&mock.origin(), &cache_key("/api/companies/MSFT/filings"))
        .unwrap()
        .fetched_at;
    assert!(
        after > before,
        "a 304 refreshes fetched_at ({before} -> {after})"
    );
    proxy.shutdown().await;
}

#[tokio::test]
async fn an_upstream_503_serves_the_stored_copy_with_the_offline_marker() {
    let mock = mock_upstream().await;
    let (_dir, cache) = temp_cache(CacheLimits::default());
    let proxy = proxy_with(&mock.origin(), |config| config.cache = Some(cache.clone())).await;
    let http = client();
    let url = format!("{}/api/companies/NVDA/filings", proxy.origin());
    let online = http.get(&url).send().await.unwrap().text().await.unwrap();
    assert!(eventually(|| !cache.keys(&mock.origin()).is_empty()).await);
    let fetched_at = cache
        .get(&mock.origin(), &cache_key("/api/companies/NVDA/filings"))
        .unwrap()
        .fetched_at;

    mock.state.down.store(true, Ordering::SeqCst);
    let offline = http.get(&url).send().await.unwrap();
    assert_eq!(offline.status(), 200);
    assert_eq!(
        offline.headers()[CACHE_HEADER].to_str().unwrap(),
        format!("offline; fetched-at={fetched_at}")
    );
    assert!(
        fetched_at.ends_with('Z') && fetched_at.len() == 20,
        "RFC 3339 UTC: {fetched_at}"
    );
    assert!(
        offline.headers().get("set-cookie").is_none(),
        "Set-Cookie is never stored"
    );
    assert_eq!(offline.text().await.unwrap(), online);
    assert_eq!(proxy.stats.offline_served.load(Ordering::SeqCst), 1);
    proxy.shutdown().await;
}

#[tokio::test]
async fn a_connect_error_serves_the_stored_copy_offline() {
    let port = closed_port().await;
    let upstream = format!("http://127.0.0.1:{port}");
    let (_dir, cache) = temp_cache(CacheLimits::default());
    cache.put(
        &upstream,
        &cache_key("/api/companies/AAPL/overview?x=1"),
        &entry(br#"{"saved":true}"#),
    );
    let proxy = proxy_with(&upstream, |config| config.cache = Some(cache.clone())).await;
    let response = client()
        .get(format!(
            "{}/api/companies/AAPL/overview?x=1",
            proxy.origin()
        ))
        .send()
        .await
        .unwrap();
    assert_eq!(response.status(), 200);
    assert_eq!(
        response.headers()[CACHE_HEADER],
        "offline; fetched-at=2026-10-15T08:00:00Z"
    );
    assert_eq!(response.headers()["etag"], "\"e\"");
    assert_eq!(response.text().await.unwrap(), r#"{"saved":true}"#);
    proxy.shutdown().await;
}

#[tokio::test]
async fn a_slow_upstream_serves_the_stored_copy_after_the_offline_timeout() {
    let mock = mock_upstream().await;
    let (_dir, cache) = temp_cache(CacheLimits::default());
    cache.put(
        &mock.origin(),
        &cache_key("/api/companies/AAPL/ownership"),
        &entry(b"{}"),
    );
    let proxy = proxy_with(&mock.origin(), |config| {
        config.cache = Some(cache.clone());
        config.offline_after = Duration::from_millis(300);
    })
    .await;
    let started = std::time::Instant::now();
    let response = client()
        .get(format!("{}/api/companies/AAPL/ownership", proxy.origin()))
        .send()
        .await
        .unwrap();
    assert!(started.elapsed() < Duration::from_secs(2));
    assert!(response.headers()[CACHE_HEADER]
        .to_str()
        .unwrap()
        .starts_with("offline; fetched-at="));
    proxy.shutdown().await;
}

#[tokio::test]
async fn offline_without_a_stored_copy_is_a_503_with_the_offline_detail() {
    let mock = mock_upstream().await;
    let (_dir, cache) = temp_cache(CacheLimits::default());
    mock.state.down.store(true, Ordering::SeqCst);
    let proxy = proxy_with(&mock.origin(), |config| config.cache = Some(cache.clone())).await;
    let response = client()
        .get(format!("{}/api/companies/TSLA/filings", proxy.origin()))
        .send()
        .await
        .unwrap();
    assert_eq!(response.status(), 503);
    let body: serde_json::Value = serde_json::from_slice(&response.bytes().await.unwrap()).unwrap();
    assert_eq!(body["detail"], OFFLINE_MISS);

    let port = closed_port().await;
    let unreachable = proxy_with(&format!("http://127.0.0.1:{port}"), |config| {
        config.cache = Some(cache.clone())
    })
    .await;
    let response = client()
        .get(format!("{}/api/symbols", unreachable.origin()))
        .send()
        .await
        .unwrap();
    assert_eq!(response.status(), 503);
    proxy.shutdown().await;
    unreachable.shutdown().await;
}

#[test]
fn the_total_budget_evicts_the_least_recently_used_entry() {
    let (_dir, cache) = temp_cache(CacheLimits {
        total_bytes: 250,
        entry_bytes: 100,
    });
    let up = "http://up";
    assert!(cache.put(up, "GET /a", &entry(&[1; 90])));
    assert!(cache.put(up, "GET /b", &entry(&[2; 90])));
    assert!(
        cache.get(up, "GET /a").is_some(),
        "touch /a so /b is now the oldest"
    );
    assert!(cache.put(up, "GET /c", &entry(&[3; 90])));
    assert_eq!(
        cache.keys(up),
        vec!["GET /a".to_owned(), "GET /c".to_owned()]
    );
    assert!(cache.total_bytes() <= 250);
}

#[test]
fn an_entry_over_the_per_entry_limit_is_not_stored() {
    let (_dir, cache) = temp_cache(CacheLimits {
        total_bytes: 1000,
        entry_bytes: 100,
    });
    assert!(!cache.put("http://up", "GET /big", &entry(&[0; 101])));
    assert!(cache.keys("http://up").is_empty());
}

#[tokio::test]
async fn a_streamed_response_over_the_entry_limit_passes_through_unstored() {
    let mock = mock_upstream().await;
    let (_dir, cache) = temp_cache(CacheLimits {
        total_bytes: 1 << 20,
        entry_bytes: 1000,
    });
    let proxy = proxy_with(&mock.origin(), |config| config.cache = Some(cache.clone())).await;
    let http = client();
    let big = http
        .get(format!(
            "{}/api/companies/A/financials?size=5000",
            proxy.origin()
        ))
        .send()
        .await
        .unwrap();
    assert_eq!(big.bytes().await.unwrap().len(), 5000);
    let small = http
        .get(format!(
            "{}/api/companies/B/financials?size=500",
            proxy.origin()
        ))
        .send()
        .await
        .unwrap();
    assert_eq!(small.bytes().await.unwrap().len(), 500);
    assert!(eventually(|| !cache.keys(&mock.origin()).is_empty()).await);
    tokio::time::sleep(Duration::from_millis(100)).await;
    assert_eq!(
        cache.keys(&mock.origin()),
        vec![cache_key("/api/companies/B/financials?size=500")]
    );
    proxy.shutdown().await;
}

#[tokio::test]
async fn cookies_are_never_part_of_the_key_or_the_stored_data() {
    let mock = mock_upstream().await;
    let (dir, cache) = temp_cache(CacheLimits::default());
    let proxy = proxy_with(&mock.origin(), |config| config.cache = Some(cache.clone())).await;
    let http = client();
    let url = format!("{}/api/companies/AMZN/filings", proxy.origin());
    for cookie in [
        "fa_session=visitor-one-secret",
        "fa_session=visitor-two-secret; fa_owner=owner-secret",
    ] {
        http.get(&url)
            .header("Cookie", cookie)
            .send()
            .await
            .unwrap()
            .bytes()
            .await
            .unwrap();
    }
    assert!(eventually(|| !cache.keys(&mock.origin()).is_empty()).await);
    assert_eq!(
        cache.keys(&mock.origin()),
        vec![cache_key("/api/companies/AMZN/filings")]
    );

    // Checkpoint the WAL so the main file holds everything, then scan every file.
    drop(proxy);
    let mut bytes = Vec::new();
    for file in std::fs::read_dir(dir.path()).unwrap() {
        bytes.extend(std::fs::read(file.unwrap().path()).unwrap());
    }
    let haystack = String::from_utf8_lossy(&bytes);
    for secret in [
        "visitor-one-secret",
        "visitor-two-secret",
        "owner-secret",
        "fresh",
    ] {
        assert!(!haystack.contains(secret), "{secret} must not be stored");
    }
}

#[tokio::test]
async fn runtime_is_always_forwarded_while_the_upstream_answers() {
    let mock = mock_upstream().await;
    let (_dir, cache) = temp_cache(CacheLimits::default());
    let proxy = proxy_with(&mock.origin(), |config| config.cache = Some(cache.clone())).await;
    let http = client();
    let url = format!("{}/api/runtime", proxy.origin());
    for hit in 1..=3 {
        let response = http.get(&url).send().await.unwrap();
        assert_eq!(response.status(), 200);
        assert!(
            response.headers().get(CACHE_HEADER).is_none(),
            "never an online cache hit"
        );
        assert_eq!(
            response.text().await.unwrap(),
            format!(r#"{{"mode":"demo","hit":{hit}}}"#)
        );
        assert!(
            eventually(|| cache
                .get(&mock.origin(), &cache_key("/api/runtime"))
                .is_some())
            .await
        );
    }
    assert_eq!(
        mock.state.runtime_hits.load(Ordering::SeqCst),
        3,
        "every request reached the upstream"
    );
    proxy.shutdown().await;
}

#[tokio::test]
async fn runtime_is_served_from_the_last_200_only_when_the_upstream_fails() {
    let mock = mock_upstream().await;
    let (_dir, cache) = temp_cache(CacheLimits::default());
    let proxy = proxy_with(&mock.origin(), |config| config.cache = Some(cache.clone())).await;
    let http = client();
    let url = format!("{}/api/runtime", proxy.origin());
    let online = http.get(&url).send().await.unwrap().text().await.unwrap();
    assert!(
        eventually(|| cache
            .get(&mock.origin(), &cache_key("/api/runtime"))
            .is_some())
        .await
    );
    let fetched_at = cache
        .get(&mock.origin(), &cache_key("/api/runtime"))
        .unwrap()
        .fetched_at;

    mock.state.down.store(true, Ordering::SeqCst);
    let offline = http.get(&url).send().await.unwrap();
    assert_eq!(offline.status(), 200);
    assert_eq!(
        offline.headers()[CACHE_HEADER].to_str().unwrap(),
        format!("offline; fetched-at={fetched_at}")
    );
    assert_eq!(offline.text().await.unwrap(), online);

    mock.state.down.store(false, Ordering::SeqCst);
    let back = http.get(&url).send().await.unwrap();
    assert!(
        back.headers().get(CACHE_HEADER).is_none(),
        "back online, the upstream answers again"
    );
    assert_eq!(back.text().await.unwrap(), r#"{"mode":"demo","hit":2}"#);
    proxy.shutdown().await;
}

#[tokio::test]
async fn runtime_on_a_connect_error_serves_the_stored_copy_or_the_offline_503() {
    let port = closed_port().await;
    let upstream = format!("http://127.0.0.1:{port}");
    let (_dir, cache) = temp_cache(CacheLimits::default());
    let proxy = proxy_with(&upstream, |config| config.cache = Some(cache.clone())).await;
    let http = client();
    let url = format!("{}/api/runtime", proxy.origin());

    let missing = http.get(&url).send().await.unwrap();
    assert_eq!(missing.status(), 503);
    let body: serde_json::Value = serde_json::from_slice(&missing.bytes().await.unwrap()).unwrap();
    assert_eq!(body["detail"], OFFLINE_MISS);

    cache.put(
        &upstream,
        &cache_key("/api/runtime"),
        &entry(br#"{"mode":"live"}"#),
    );
    let saved = http.get(&url).send().await.unwrap();
    assert_eq!(saved.status(), 200);
    assert_eq!(
        saved.headers()[CACHE_HEADER],
        "offline; fetched-at=2026-10-15T08:00:00Z"
    );
    assert_eq!(saved.text().await.unwrap(), r#"{"mode":"live"}"#);
    proxy.shutdown().await;
}

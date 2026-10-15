//! Regression tests for the S3 security review findings 7 and 8
//! (docs/handoffs/S3-SECURITY-REVIEW.md; fix notes in docs/desktop/S6-SECURITY-FIXES.md).

mod common;

use common::*;
use fa_desktop_proxy::CacheLimits;

/// A raw `GET` (so no client normalises the path first) with the webview's cookies.
fn raw_get(port: u16, path: &str) -> String {
    format!(
        "GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nCookie: fa_session=s; fa_owner=own\r\nSec-Fetch-Site: same-origin\r\nConnection: close\r\n\r\n"
    )
}

#[tokio::test]
async fn encoded_slashes_and_dot_segments_are_refused_and_never_forwarded() {
    let mock = mock_upstream().await;
    let (_dir, cache) = temp_cache(CacheLimits::default());
    let proxy = proxy_with(&mock.origin(), |config| config.cache = Some(cache)).await;
    let port = proxy.addr.port();
    let refused = [
        // The review's case: classified as a cacheable document, routed upstream as /api/work/owner.
        "/api/documents/%2e%2e/work%2Fowner",
        // Mixed case.
        "/api/documents/%2E%2e/work%2fowner",
        "/api/documents/.%2E/work/owner",
        // Double encoding.
        "/api/documents/%252e%252e/work%252fowner",
        "/api/documents/AAPL/%252E%252E",
        // Raw dot segments, including a trailing one.
        "/api/documents/AAPL/../../work/owner",
        "/api/documents/AAPL/0001/..",
        "/api/documents/AAPL/0001/.",
        "/api/companies/AAPL/./filings",
        // Trailing dots on a segment.
        "/api/companies/AAPL./filings",
        "/api/companies/AAPL.../filings",
        // Encoded backslashes.
        "/api/documents/AAPL%5c..%5cwork",
        "/api/documents/AAPL%5C..%5Cwork",
        // An encoded slash on its own.
        "/api/companies/AAPL%2Ffilings",
        // A decoded control character.
        "/api/companies/AAPL%00/filings",
    ];
    for path in refused {
        let reply = raw(proxy.addr, &raw_get(port, path)).await;
        assert!(reply.starts_with("HTTP/1.1 400"), "{path}: {reply}");
    }
    let write = raw(
        proxy.addr,
        &format!(
            "DELETE /api/documents/%2e%2e/work%2Fowner HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nOrigin: http://127.0.0.1:{port}\r\nConnection: close\r\n\r\n"
        ),
    )
    .await;
    assert!(write.starts_with("HTTP/1.1 400"), "{write}");
    let forwarded: Vec<String> = mock
        .state
        .seen
        .lock()
        .unwrap()
        .iter()
        .map(|(path, _)| path.clone())
        .collect();
    assert!(forwarded.is_empty(), "forwarded: {forwarded:?}");
    proxy.shutdown().await;
}

#[tokio::test]
async fn ordinary_paths_with_dots_and_encoded_query_slashes_are_still_forwarded() {
    let mock = mock_upstream().await;
    let proxy = proxy_with(&mock.origin(), |_| {}).await;
    let port = proxy.addr.port();
    for path in [
        "/api/companies/BRK.B/filings",
        "/api/companies/AAPL/filings?form=10-K%2F10-Q",
    ] {
        let reply = raw(proxy.addr, &raw_get(port, path)).await;
        assert!(reply.starts_with("HTTP/1.1 200"), "{path}: {reply}");
    }
    proxy.shutdown().await;
}

#[tokio::test]
async fn cross_site_and_same_site_api_requests_are_refused() {
    let mock = mock_upstream().await;
    let proxy = proxy_with(&mock.origin(), |_| {}).await;
    let http = client();
    for site in ["cross-site", "same-site", "Same-Site"] {
        let read = http
            .get(format!("{}/api/fixed", proxy.origin()))
            .header("Sec-Fetch-Site", site)
            .send()
            .await
            .unwrap();
        assert_eq!(read.status(), 403, "GET with {site}");
        let write = http
            .post(format!("{}/api/echo", proxy.origin()))
            .header("Sec-Fetch-Site", site)
            .body("{}")
            .send()
            .await
            .unwrap();
        assert_eq!(write.status(), 403, "POST with {site}");
    }
    for site in ["same-origin", "none"] {
        let read = http
            .get(format!("{}/api/fixed", proxy.origin()))
            .header("Sec-Fetch-Site", site)
            .send()
            .await
            .unwrap();
        assert_eq!(read.status(), 200, "GET with {site}");
    }
    proxy.shutdown().await;
}

#[tokio::test]
async fn cookies_are_not_learned_from_requests_the_webview_did_not_make() {
    let mock = mock_upstream().await;
    let proxy = proxy_with(&mock.origin(), |_| {}).await;
    let http = client();
    let other_port = closed_port().await;
    let attempts: [&[(&str, String)]; 4] = [
        // No provenance at all (an old browser's cross-site navigation).
        &[],
        // A typed or bookmarked navigation.
        &[("Sec-Fetch-Site", "none".into())],
        // A page on another localhost port, from a browser without Fetch Metadata.
        &[("Referer", format!("http://127.0.0.1:{other_port}/"))],
        // Same-origin metadata cannot be paired with a foreign Origin.
        &[
            ("Sec-Fetch-Site", "same-origin".into()),
            ("Origin", format!("http://localhost:{other_port}")),
        ],
    ];
    for headers in attempts {
        let mut request = http
            .get(format!("{}/api/cookie", proxy.origin()))
            .header("Cookie", "fa_session=attacker-s; fa_owner=attacker-o");
        for (name, value) in headers {
            request = request.header(*name, value);
        }
        let response = request.send().await.unwrap();
        assert_eq!(response.status(), 200, "{headers:?}");
        assert_eq!(proxy.cookies.cookie_header(), None, "{headers:?}");
    }
    let same_site = http
        .get(format!("{}/api/cookie", proxy.origin()))
        .header("Cookie", "fa_owner=attacker-o")
        .header("Sec-Fetch-Site", "same-site")
        .send()
        .await
        .unwrap();
    assert_eq!(same_site.status(), 403);
    assert_eq!(proxy.cookies.cookie_header(), None);
    proxy.shutdown().await;
}

#[tokio::test]
async fn cookies_are_learned_from_the_webview_by_fetch_metadata_or_origin_and_referer() {
    let mock = mock_upstream().await;
    let http = client();

    let proxy = proxy_with(&mock.origin(), |_| {}).await;
    http.get(format!("{}/api/cookie", proxy.origin()))
        .header("Sec-Fetch-Site", "same-origin")
        .send()
        .await
        .unwrap();
    assert_eq!(proxy.cookies.get("fa_session").as_deref(), Some("s1.sig"));
    assert_eq!(proxy.cookies.owner().as_deref(), Some("o1"));
    proxy.shutdown().await;

    // A webview without Fetch Metadata (WKWebView before macOS 13.4) still sends Referer.
    let proxy = proxy_with(&mock.origin(), |_| {}).await;
    http.get(format!("{}/api/fixed", proxy.origin()))
        .header("Cookie", "fa_owner=from-referer")
        .header("Referer", format!("{}/terminal?t=AAPL", proxy.origin()))
        .send()
        .await
        .unwrap();
    assert_eq!(proxy.cookies.owner().as_deref(), Some("from-referer"));
    proxy.shutdown().await;

    let proxy = proxy_with(&mock.origin(), |_| {}).await;
    let local = format!("http://localhost:{}", proxy.addr.port());
    http.get(format!("{}/api/fixed", proxy.origin()))
        .header("Cookie", "fa_owner=from-origin")
        .header("Origin", local)
        .send()
        .await
        .unwrap();
    assert_eq!(proxy.cookies.owner().as_deref(), Some("from-origin"));
    proxy.shutdown().await;
}

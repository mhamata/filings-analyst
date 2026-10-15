//! E1: the proxy contract against a mock upstream (docs/desktop/PHASE-6-SPEC.md).

mod common;

use std::time::Duration;

use common::*;
use futures_util::stream;

#[tokio::test]
async fn serves_static_files_with_an_spa_fallback() {
    let mock = mock_upstream().await;
    let proxy = proxy_with(&mock.origin(), |_| {}).await;
    let http = client();
    let base = proxy.origin();

    let root = http.get(format!("{base}/")).send().await.unwrap();
    assert_eq!(root.status(), 200);
    assert!(root.headers()["content-type"]
        .to_str()
        .unwrap()
        .starts_with("text/html"));
    assert!(root.text().await.unwrap().contains("<div id=root>"));

    let terminal = http.get(format!("{base}/terminal")).send().await.unwrap();
    assert_eq!(terminal.status(), 200);
    assert!(terminal.text().await.unwrap().contains("<div id=root>"));

    let script = http
        .get(format!("{base}/assets/app-123.js"))
        .send()
        .await
        .unwrap();
    assert_eq!(
        script.headers()["content-type"],
        "text/javascript; charset=utf-8"
    );
    assert!(script.headers()["cache-control"]
        .to_str()
        .unwrap()
        .contains("immutable"));

    assert_eq!(
        http.get(format!("{base}/assets/missing.js"))
            .send()
            .await
            .unwrap()
            .status(),
        404
    );
    assert_eq!(
        http.get(format!("{base}/missing.png"))
            .send()
            .await
            .unwrap()
            .status(),
        404
    );

    let head = http.head(format!("{base}/terminal")).send().await.unwrap();
    assert_eq!(head.status(), 200);
    assert!(head.bytes().await.unwrap().is_empty());
    proxy.shutdown().await;
}

#[test]
fn directory_files_refuse_paths_outside_the_root() {
    use fa_desktop_proxy::StaticFiles;
    let outer = tempfile::tempdir().unwrap();
    let dist = outer.path().join("dist");
    std::fs::create_dir(&dist).unwrap();
    std::fs::write(dist.join("index.html"), "<p>app</p>").unwrap();
    std::fs::write(outer.path().join("secret.txt"), "secret").unwrap();
    let files = fa_desktop_proxy::DirFiles::new(&dist);
    assert!(files.get("index.html").is_some());
    assert!(files.get("../secret.txt").is_none());
    assert!(files.get("/etc/hosts").is_none());
}

#[tokio::test]
async fn api_responses_match_the_upstream_byte_for_byte() {
    let mock = mock_upstream().await;
    let proxy = proxy_with(&mock.origin(), |_| {}).await;
    let http = client();

    let direct = http
        .get(format!("{}/api/fixed", mock.origin()))
        .send()
        .await
        .unwrap();
    let proxied = http
        .get(format!("{}/api/fixed", proxy.origin()))
        .send()
        .await
        .unwrap();
    assert_eq!(direct.status(), proxied.status());

    let comparable = |headers: &reqwest::header::HeaderMap| {
        let mut pairs: Vec<(String, String)> = headers
            .iter()
            .filter(|(name, _)| {
                !matches!(
                    name.as_str(),
                    "date" | "keep-alive" | "proxy-authenticate" | "connection"
                )
            })
            .map(|(name, value)| (name.to_string(), value.to_str().unwrap().to_owned()))
            .collect();
        pairs.sort();
        pairs
    };
    assert_eq!(comparable(direct.headers()), comparable(proxied.headers()));
    assert!(direct.headers().contains_key("proxy-authenticate"));
    assert!(
        !proxied.headers().contains_key("proxy-authenticate"),
        "hop-by-hop headers are dropped"
    );
    assert!(!proxied.headers().contains_key("keep-alive"));
    assert_eq!(
        direct.bytes().await.unwrap(),
        proxied.bytes().await.unwrap()
    );
    proxy.shutdown().await;
}

#[tokio::test]
async fn sse_events_arrive_before_the_upstream_finishes() {
    let mock = mock_upstream().await;
    let proxy = proxy_with(&mock.origin(), |_| {}).await;
    let mut response = client()
        .get(format!("{}/api/sse", proxy.origin()))
        .send()
        .await
        .unwrap();
    assert_eq!(response.headers()["content-type"], "text/event-stream");

    // The upstream holds the second event until the gate opens, so the first one can
    // only be read here if the proxy forwards frames as they arrive.
    let first = tokio::time::timeout(Duration::from_secs(3), response.chunk())
        .await
        .expect("first event in time");
    let first = first.unwrap().unwrap();
    assert_eq!(&first[..], b"event: first\ndata: one\n\n");

    mock.state.sse_gate.notify_one();
    let mut rest = Vec::new();
    while let Some(chunk) = response.chunk().await.unwrap() {
        rest.extend_from_slice(&chunk);
    }
    assert_eq!(rest, b"event: second\ndata: two\n\n");
    proxy.shutdown().await;
}

#[tokio::test]
async fn set_cookie_is_rewritten_for_the_local_origin_and_remembered_in_memory() {
    let mock = mock_upstream().await;
    let proxy = proxy_with(&mock.origin(), |_| {}).await;
    // Learned only because the webview's page made the request (S3 review finding 8;
    // tests/security.rs covers requests it did not make).
    let response = client()
        .get(format!("{}/api/cookie", proxy.origin()))
        .header("Sec-Fetch-Site", "same-origin")
        .send()
        .await
        .unwrap();
    let cookies: Vec<String> = response
        .headers()
        .get_all("set-cookie")
        .iter()
        .map(|v| v.to_str().unwrap().to_owned())
        .collect();
    assert_eq!(
        cookies,
        vec![
            "fa_session=s1.sig; Path=/; Max-Age=2592000; HttpOnly; SameSite=Lax".to_owned(),
            "fa_owner=o1; Path=/; HttpOnly; SameSite=Lax".to_owned(),
        ]
    );
    assert_eq!(proxy.cookies.get("fa_session").as_deref(), Some("s1.sig"));
    assert_eq!(proxy.cookies.owner().as_deref(), Some("o1"));
    proxy.shutdown().await;
}

#[tokio::test]
async fn cookies_and_the_csrf_header_reach_the_upstream_with_its_own_host() {
    let mock = mock_upstream().await;
    let proxy = proxy_with(&mock.origin(), |_| {}).await;
    let response = client()
        .post(format!("{}/api/echo", proxy.origin()))
        .header("X-Requested-With", "filings-analyst")
        .header("Cookie", "fa_session=abc; fa_owner=own")
        .header("Origin", proxy.origin())
        .header("Content-Type", "application/json")
        .body(r#"{"q":"x"}"#)
        .send()
        .await
        .unwrap();
    assert_eq!(response.status(), 200);
    let echoed: serde_json::Value =
        serde_json::from_slice(&response.bytes().await.unwrap()).unwrap();
    let headers = &echoed["headers"];
    assert_eq!(headers["x-requested-with"], "filings-analyst");
    assert_eq!(headers["cookie"], "fa_session=abc; fa_owner=own");
    assert_eq!(headers["host"], mock.addr.to_string());
    assert_eq!(echoed["length"], 9);
    assert_eq!(proxy.cookies.owner().as_deref(), Some("own"));
    proxy.shutdown().await;
}

#[tokio::test]
async fn a_foreign_host_is_rejected() {
    let mock = mock_upstream().await;
    let proxy = proxy_with(&mock.origin(), |_| {}).await;
    let port = proxy.addr.port();
    let foreign = raw(
        proxy.addr,
        &format!(
            "GET /api/fixed HTTP/1.1\r\nHost: rebind.example:{port}\r\nConnection: close\r\n\r\n"
        ),
    )
    .await;
    assert!(foreign.starts_with("HTTP/1.1 403"), "{foreign}");
    let wrong_port = raw(
        proxy.addr,
        "GET / HTTP/1.1\r\nHost: 127.0.0.1:1\r\nConnection: close\r\n\r\n",
    )
    .await;
    assert!(wrong_port.starts_with("HTTP/1.1 403"), "{wrong_port}");
    let local = raw(
        proxy.addr,
        &format!("GET / HTTP/1.1\r\nHost: localhost:{port}\r\nConnection: close\r\n\r\n"),
    )
    .await;
    assert!(local.starts_with("HTTP/1.1 200"), "{local}");
    proxy.shutdown().await;
}

#[tokio::test]
async fn a_cross_origin_write_is_rejected_but_reads_are_not() {
    let mock = mock_upstream().await;
    let proxy = proxy_with(&mock.origin(), |_| {}).await;
    let http = client();
    let write = http
        .post(format!("{}/api/echo", proxy.origin()))
        .header("Origin", "https://evil.example")
        .body("{}")
        .send()
        .await
        .unwrap();
    assert_eq!(write.status(), 403);
    let read = http
        .get(format!("{}/api/fixed", proxy.origin()))
        .header("Origin", "https://evil.example")
        .send()
        .await
        .unwrap();
    assert_eq!(read.status(), 200);
    let no_origin = http
        .post(format!("{}/api/echo", proxy.origin()))
        .body("{}")
        .send()
        .await
        .unwrap();
    assert_eq!(no_origin.status(), 200);
    proxy.shutdown().await;
}

#[tokio::test]
async fn request_bodies_over_the_cap_are_refused() {
    let mock = mock_upstream().await;
    let proxy = proxy_with(&mock.origin(), |config| config.body_cap = 1024).await;
    let http = client();
    let url = format!("{}/api/echo", proxy.origin());

    let declared = http.post(&url).body(vec![b'a'; 2048]).send().await.unwrap();
    assert_eq!(declared.status(), 413);

    let chunks = stream::iter((0..4).map(|_| Ok::<_, std::io::Error>(vec![b'b'; 512])));
    let chunked = http
        .post(&url)
        .body(reqwest::Body::wrap_stream(chunks))
        .send()
        .await
        .unwrap();
    assert_eq!(chunked.status(), 413);

    let fits = http.post(&url).body(vec![b'c'; 1000]).send().await.unwrap();
    assert_eq!(fits.status(), 200);
    let echoed: serde_json::Value = serde_json::from_slice(&fits.bytes().await.unwrap()).unwrap();
    assert_eq!(echoed["length"], 1000);
    proxy.shutdown().await;
}

#[tokio::test]
async fn the_default_cap_admits_a_25_mb_backup() {
    let mock = mock_upstream().await;
    let proxy = proxy_with(&mock.origin(), |_| {}).await;
    let response = client()
        .post(format!("{}/api/echo", proxy.origin()))
        .body(vec![b'z'; 25 * 1000 * 1000])
        .send()
        .await
        .unwrap();
    assert_eq!(response.status(), 200);
    proxy.shutdown().await;
}

#[tokio::test]
async fn an_unreachable_upstream_gives_a_json_error_for_uncached_routes() {
    let port = closed_port().await;
    let proxy = proxy_with(&format!("http://127.0.0.1:{port}"), |_| {}).await;
    let response = client()
        .post(format!("{}/api/answers", proxy.origin()))
        .header("X-Requested-With", "filings-analyst")
        .body("{}")
        .send()
        .await
        .unwrap();
    assert_eq!(response.status(), 502);
    let body: serde_json::Value = serde_json::from_slice(&response.bytes().await.unwrap()).unwrap();
    assert!(body["detail"]
        .as_str()
        .unwrap()
        .contains("could not be reached"));
    proxy.shutdown().await;
}

//! Forward one `/api` request upstream and stream the answer back (D6.3), with the
//! offline cache in front of allowlisted `GET` routes (D6.4).
//!
//! * Request and response bodies stream; nothing waits for an SSE response to end.
//! * Hop-by-hop headers are dropped both ways. Cookies and `X-Requested-With` pass
//!   through; reqwest sets the upstream `Host` from the URL.
//! * Request bodies over the cap are refused with `413`, by `Content-Length` before
//!   anything is sent, or mid-stream for a chunked body.
//! * `Set-Cookie` is rewritten for the loopback origin; `fa_session` and `fa_owner`
//!   are remembered in memory for the notifier, but only from requests the webview's
//!   own page made (S3 security review, finding 8).
//! * The cache decision uses the checked, percent-decoded path, and a path that
//!   reqwest would normalise into another one is refused (finding 7).

use std::pin::Pin;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use std::task::{Context, Poll};
use std::time::SystemTime;

use axum::body::Body;
use axum::extract::Request;
use axum::response::Response;
use bytes::Bytes;
use futures_util::{Stream, StreamExt};
use http::header::{
    CACHE_CONTROL, CONTENT_LENGTH, CONTENT_TYPE, COOKIE, ETAG, HOST, IF_MODIFIED_SINCE,
    IF_NONE_MATCH, LAST_MODIFIED, SET_COOKIE, TRANSFER_ENCODING,
};
use http::{HeaderMap, HeaderName, HeaderValue, Method, StatusCode};

use crate::cache::{cache_key, forbids_storing, Entry};
use crate::cookies::rewrite_set_cookie;
use crate::server::{json_error, Shared, REFUSED_PATH_DETAIL};
use crate::timefmt::rfc3339_utc;

pub const OFFLINE_MISS_DETAIL: &str = "Offline, and this page was not saved on this computer.";
const UNREACHABLE_DETAIL: &str = "The Filings Analyst service could not be reached.";
const TOO_LARGE_DETAIL: &str = "The request body is larger than the desktop app forwards.";

/// RFC 9110 hop-by-hop headers, plus any header the `Connection` header names.
pub fn strip_hop_by_hop(headers: &mut HeaderMap) {
    let named: Vec<HeaderName> = headers
        .get_all(http::header::CONNECTION)
        .iter()
        .filter_map(|value| value.to_str().ok())
        .flat_map(|value| value.split(','))
        .filter_map(|name| HeaderName::from_bytes(name.trim().as_bytes()).ok())
        .collect();
    for name in named {
        headers.remove(name);
    }
    for name in [
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "proxy-connection",
        "te",
        "trailer",
        "transfer-encoding",
        "upgrade",
    ] {
        headers.remove(name);
    }
}

/// `classified` is the checked, percent-decoded path that decides caching (see
/// [`crate::routes::normalised_api_path`]); `from_webview` says whether the
/// notifier may learn cookies from this exchange.
pub(crate) async fn forward(
    shared: &Arc<Shared>,
    request: Request,
    classified: &str,
    from_webview: bool,
) -> Response {
    let (parts, body) = request.into_parts();
    let path_and_query = parts
        .uri
        .path_and_query()
        .map(|pq| pq.as_str().to_owned())
        .unwrap_or_else(|| "/".into());
    // Send exactly the path that was classified: if reqwest's URL parser would
    // normalise it into something else, refuse instead (S3 review finding 7).
    let url = match reqwest::Url::parse(&format!("{}{}", shared.upstream, path_and_query)) {
        Ok(url) if url.path() == format!("{}{}", shared.upstream_path, parts.uri.path()) => url,
        _ => return json_error(StatusCode::BAD_REQUEST, REFUSED_PATH_DETAIL),
    };

    let declared_length = parts
        .headers
        .get(CONTENT_LENGTH)
        .and_then(|value| value.to_str().ok())
        .and_then(|value| value.parse::<u64>().ok());
    if declared_length.is_some_and(|length| length > shared.body_cap) {
        return json_error(StatusCode::PAYLOAD_TOO_LARGE, TOO_LARGE_DETAIL);
    }
    let has_body = declared_length.is_some_and(|length| length > 0)
        || parts.headers.contains_key(TRANSFER_ENCODING);

    // Only the webview's own requests teach the notifier its cookies; a request from
    // the user's ordinary browser or another localhost page must not (finding 8).
    if from_webview {
        for cookie in parts
            .headers
            .get_all(COOKIE)
            .iter()
            .filter_map(|value| value.to_str().ok())
        {
            shared.cookies.observe_request(cookie);
        }
    }

    let mut headers = parts.headers.clone();
    strip_hop_by_hop(&mut headers);
    headers.remove(HOST);

    let cacheable = parts.method == Method::GET
        && shared.cache.is_some()
        && crate::routes::is_cacheable(classified);
    // Offline-only (runtime): stored like a cached route, but the upstream is always
    // asked and nothing is revalidated or served from the store while it answers.
    let offline_only = parts.method == Method::GET
        && shared.cache.is_some()
        && crate::routes::is_offline_only(classified);
    let storable = cacheable || offline_only;
    let key = cache_key(&path_and_query);
    let client_conditional =
        headers.contains_key(IF_NONE_MATCH) || headers.contains_key(IF_MODIFIED_SINCE);
    let stored = if storable {
        let cache = shared.cache.clone().expect("storable implies a cache");
        let upstream = shared.upstream.clone();
        let lookup = key.clone();
        tokio::task::spawn_blocking(move || cache.get(&upstream, &lookup))
            .await
            .ok()
            .flatten()
    } else {
        None
    };
    let mut injected_conditional = false;
    if storable {
        // Stored bodies are identity-encoded, so ask the upstream for identity too.
        headers.remove(http::header::ACCEPT_ENCODING);
    }
    if cacheable {
        if let (Some(entry), false) = (&stored, client_conditional) {
            if let Some(etag) = entry
                .etag
                .as_deref()
                .and_then(|v| HeaderValue::from_str(v).ok())
            {
                headers.insert(IF_NONE_MATCH, etag);
                injected_conditional = true;
            } else if let Some(modified) = entry
                .last_modified
                .as_deref()
                .and_then(|v| HeaderValue::from_str(v).ok())
            {
                headers.insert(IF_MODIFIED_SINCE, modified);
                injected_conditional = true;
            }
        }
    }

    let exceeded = Arc::new(AtomicBool::new(false));
    let mut builder = shared
        .client
        .request(parts.method.clone(), url)
        .headers(headers);
    if has_body {
        let cap = shared.body_cap;
        let flag = exceeded.clone();
        let mut total: u64 = 0;
        let stream = body.into_data_stream().map(move |chunk| {
            let chunk = chunk.map_err(std::io::Error::other)?;
            total += chunk.len() as u64;
            if total > cap {
                flag.store(true, Ordering::SeqCst);
                return Err(std::io::Error::other("request body over the desktop cap"));
            }
            Ok::<Bytes, std::io::Error>(chunk)
        });
        builder = builder.body(reqwest::Body::wrap_stream(stream));
    }

    let send = builder.send();
    tokio::pin!(send);
    let wait = if stored.is_some() {
        shared.offline_after
    } else {
        shared.header_timeout
    };
    let outcome = tokio::time::timeout(wait, &mut send).await;

    let upstream_response = match outcome {
        Ok(Ok(response)) => response,
        Ok(Err(error)) => {
            if exceeded.load(Ordering::SeqCst) {
                return json_error(StatusCode::PAYLOAD_TOO_LARGE, TOO_LARGE_DETAIL);
            }
            tracing::warn!(target: "fa_desktop_proxy::upstream", path = %parts.uri.path(), %error, "upstream unreachable");
            return offline_or(shared, storable, stored, StatusCode::BAD_GATEWAY);
        }
        Err(_) => {
            tracing::warn!(target: "fa_desktop_proxy::upstream", path = %parts.uri.path(), "no upstream headers in time");
            return offline_or(shared, storable, stored, StatusCode::GATEWAY_TIMEOUT);
        }
    };

    let status = upstream_response.status();
    if storable && matches!(status.as_u16(), 502..=504) {
        return offline_or(shared, true, stored, status);
    }

    if cacheable && status == StatusCode::NOT_MODIFIED {
        if let Some(entry) = &stored {
            let matches_stored = injected_conditional
                || upstream_response
                    .headers()
                    .get(ETAG)
                    .and_then(|v| v.to_str().ok())
                    == entry.etag.as_deref();
            if matches_stored {
                let cache = shared.cache.clone().expect("storable implies a cache");
                let upstream = shared.upstream.clone();
                let refresh_key = key.clone();
                let _ = tokio::task::spawn_blocking(move || cache.refresh(&upstream, &refresh_key))
                    .await;
            }
            if injected_conditional {
                return stored_response(entry, "revalidated");
            }
        }
    }

    let mut response_headers = upstream_response.headers().clone();
    strip_hop_by_hop(&mut response_headers);
    let set_cookies: Vec<String> = response_headers
        .get_all(SET_COOKIE)
        .iter()
        .filter_map(|value| value.to_str().ok().map(str::to_owned))
        .collect();
    if !set_cookies.is_empty() {
        response_headers.remove(SET_COOKIE);
        for cookie in &set_cookies {
            if from_webview {
                shared.cookies.observe_set_cookie(cookie);
            }
            if let Ok(value) = HeaderValue::from_str(&rewrite_set_cookie(cookie)) {
                response_headers.append(SET_COOKIE, value);
            }
        }
    }

    let store = storable
        && status == StatusCode::OK
        && !forbids_storing(
            response_headers
                .get(CACHE_CONTROL)
                .and_then(|v| v.to_str().ok()),
        )
        && !response_headers.contains_key(http::header::CONTENT_ENCODING);
    let stream = upstream_response.bytes_stream();
    let body = if store {
        let cache = shared.cache.clone().expect("storable implies a cache");
        let limit = cache.limits().entry_bytes as usize;
        let header = |name| {
            response_headers
                .get(name)
                .and_then(|v: &HeaderValue| v.to_str().ok())
                .map(str::to_owned)
        };
        let template = Entry {
            status: status.as_u16(),
            content_type: header(CONTENT_TYPE),
            etag: header(ETAG),
            last_modified: header(LAST_MODIFIED),
            cache_control: header(CACHE_CONTROL),
            body: Vec::new(),
            fetched_at: String::new(),
        };
        let upstream = shared.upstream.clone();
        let store_key = key.clone();
        let done: Box<dyn FnOnce(Vec<u8>) + Send> = Box::new(move |bytes| {
            let entry = Entry {
                body: bytes,
                fetched_at: rfc3339_utc(SystemTime::now()),
                ..template
            };
            tokio::task::spawn_blocking(move || {
                cache.put(&upstream, &store_key, &entry);
            });
        });
        let expected = response_headers
            .get(CONTENT_LENGTH)
            .and_then(|v| v.to_str().ok())
            .and_then(|v| v.parse::<usize>().ok());
        Body::from_stream(Tee {
            inner: Box::pin(stream),
            buffer: Some(Vec::new()),
            limit,
            expected,
            done: Some(done),
        })
    } else {
        Body::from_stream(stream)
    };

    let mut response = Response::new(body);
    *response.status_mut() = status;
    *response.headers_mut() = response_headers;
    response
}

/// Serve the stored copy with the offline marker, or say what failed.
fn offline_or(
    shared: &Shared,
    cacheable: bool,
    stored: Option<Entry>,
    failure: StatusCode,
) -> Response {
    match stored {
        Some(entry) => {
            shared.stats.offline_served.fetch_add(1, Ordering::Relaxed);
            let marker = format!("offline; fetched-at={}", entry.fetched_at);
            stored_response(&entry, &marker)
        }
        None if cacheable => json_error(StatusCode::SERVICE_UNAVAILABLE, OFFLINE_MISS_DETAIL),
        None => json_error(failure, UNREACHABLE_DETAIL),
    }
}

fn stored_response(entry: &Entry, marker: &str) -> Response {
    let mut response = Response::new(Body::from(entry.body.clone()));
    *response.status_mut() = StatusCode::from_u16(entry.status).unwrap_or(StatusCode::OK);
    let headers = response.headers_mut();
    let mut put = |name: HeaderName, value: &Option<String>| {
        if let Some(value) = value.as_deref().and_then(|v| HeaderValue::from_str(v).ok()) {
            headers.insert(name, value);
        }
    };
    put(CONTENT_TYPE, &entry.content_type);
    put(ETAG, &entry.etag);
    put(LAST_MODIFIED, &entry.last_modified);
    put(CACHE_CONTROL, &entry.cache_control);
    if let Ok(value) = HeaderValue::from_str(marker) {
        headers.insert(HeaderName::from_static(crate::CACHE_HEADER), value);
    }
    response
}

type ByteStream = Pin<Box<dyn Stream<Item = reqwest::Result<Bytes>> + Send>>;

/// Passes chunks through as they arrive and keeps a copy (up to `limit` bytes) to
/// store once the body has ended cleanly. With a `Content-Length`, hyper stops
/// polling once that many bytes are written, so reaching it counts as the end.
struct Tee {
    inner: ByteStream,
    buffer: Option<Vec<u8>>,
    limit: usize,
    expected: Option<usize>,
    done: Option<Box<dyn FnOnce(Vec<u8>) + Send>>,
}

impl Tee {
    fn finish(&mut self) {
        if let (Some(buffer), Some(done)) = (self.buffer.take(), self.done.take()) {
            done(buffer);
        }
    }
}

impl Stream for Tee {
    type Item = reqwest::Result<Bytes>;

    fn poll_next(mut self: Pin<&mut Self>, cx: &mut Context<'_>) -> Poll<Option<Self::Item>> {
        let this = &mut *self;
        match this.inner.as_mut().poll_next(cx) {
            Poll::Ready(Some(Ok(chunk))) => {
                if let Some(buffer) = &mut this.buffer {
                    if buffer.len() + chunk.len() > this.limit {
                        this.buffer = None;
                    } else {
                        buffer.extend_from_slice(&chunk);
                    }
                }
                let complete = matches!((&this.buffer, this.expected), (Some(buffer), Some(expected)) if buffer.len() == expected);
                if complete {
                    this.finish();
                }
                Poll::Ready(Some(Ok(chunk)))
            }
            Poll::Ready(Some(Err(error))) => {
                this.buffer = None;
                this.done = None;
                Poll::Ready(Some(Err(error)))
            }
            Poll::Ready(None) => {
                let complete = match (&this.buffer, this.expected) {
                    (Some(buffer), Some(expected)) => buffer.len() == expected,
                    _ => true,
                };
                if complete {
                    this.finish();
                }
                Poll::Ready(None)
            }
            Poll::Pending => Poll::Pending,
        }
    }
}

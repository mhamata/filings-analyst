//! The 64 KB request body cap, matching Starlette's `RequestBodyLimitMiddleware`.
//!
//! Python answers 413 `text/plain` "Content Too Large" when `Content-Length` exceeds
//! 65,536 bytes, and when a body without a length streams past it. The gateway does
//! the same at the edge: a declared length over the cap is refused before the
//! upstream is contacted; a streamed body is counted, and the upstream request is
//! aborted the moment the count passes the cap (the app never sees a complete body,
//! so it never starts work). Exactly 65,536 bytes is accepted, as in Python.

use std::pin::Pin;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use std::task::{Context, Poll};

use axum::body::Body;
use axum::extract::{Request, State};
use axum::middleware::Next;
use axum::response::Response;
use bytes::Bytes;
use http::header::CONTENT_LENGTH;
use http::HeaderMap;
use http_body::{Body as HttpBody, Frame, SizeHint};

use crate::app::AppState;
use crate::errors::{self, GatewayError};

/// The body passed the cap while streaming.
#[derive(Debug)]
pub struct BodyTooLarge;

impl std::fmt::Display for BodyTooLarge {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str("request body exceeds the gateway limit")
    }
}

impl std::error::Error for BodyTooLarge {}

/// Starlette's `_get_content_length`: an unparsable value counts as absent.
pub fn declared_length(headers: &HeaderMap) -> Option<u64> {
    headers.get(CONTENT_LENGTH)?.to_str().ok()?.trim().parse().ok()
}

pub async fn enforce(State(state): State<AppState>, request: Request, next: Next) -> Response {
    let limit = state.config.max_body_bytes;
    if declared_length(request.headers()).is_some_and(|length| length > limit) {
        return errors::content_too_large();
    }
    let tripped = Arc::new(AtomicBool::new(false));
    let flag = tripped.clone();
    let request = request.map(|body| Body::new(CappedBody { inner: body, seen: 0, limit, tripped: flag }));
    let response = next.run(request).await;
    // Only a failure the gateway made itself is turned into the 413; if the app
    // answered before reading the whole body, its answer stands.
    if tripped.load(Ordering::SeqCst) && response.extensions().get::<GatewayError>().is_some() {
        return errors::content_too_large();
    }
    response
}

/// Counts request body bytes and fails once they pass `limit`.
pub struct CappedBody {
    inner: Body,
    seen: u64,
    limit: u64,
    tripped: Arc<AtomicBool>,
}

impl HttpBody for CappedBody {
    type Data = Bytes;
    type Error = Box<dyn std::error::Error + Send + Sync>;

    fn poll_frame(mut self: Pin<&mut Self>, cx: &mut Context<'_>) -> Poll<Option<Result<Frame<Bytes>, Self::Error>>> {
        let this = &mut *self;
        match Pin::new(&mut this.inner).poll_frame(cx) {
            Poll::Ready(Some(Ok(frame))) => {
                if let Some(data) = frame.data_ref() {
                    this.seen += data.len() as u64;
                    if this.seen > this.limit {
                        this.tripped.store(true, Ordering::SeqCst);
                        return Poll::Ready(Some(Err(Box::new(BodyTooLarge))));
                    }
                }
                Poll::Ready(Some(Ok(frame)))
            }
            Poll::Ready(Some(Err(error))) => Poll::Ready(Some(Err(Box::new(error)))),
            other => other.map(|frame| frame.map(|result| result.map_err(|error| Box::new(error) as Self::Error))),
        }
    }

    fn is_end_stream(&self) -> bool {
        self.inner.is_end_stream()
    }

    fn size_hint(&self) -> SizeHint {
        self.inner.size_hint()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use http::HeaderValue;

    #[test]
    fn an_unparsable_length_counts_as_absent() {
        let mut headers = HeaderMap::new();
        headers.insert(CONTENT_LENGTH, HeaderValue::from_static("lots"));
        assert_eq!(declared_length(&headers), None);
    }

    #[test]
    fn a_numeric_length_is_read() {
        let mut headers = HeaderMap::new();
        headers.insert(CONTENT_LENGTH, HeaderValue::from_static("65537"));
        assert_eq!(declared_length(&headers), Some(65_537));
    }
}

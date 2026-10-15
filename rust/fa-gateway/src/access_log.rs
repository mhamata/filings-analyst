//! One structured access-log line per request, written when the response ends.
//!
//! Fields: `method`, `path` (no query string, `sk-` keys redacted), `status`,
//! `ttfb_ms` (time to response headers), `duration_ms` (until the body ended or the
//! client left), `bytes` (response body bytes sent), `request_id` and `outcome`:
//!
//! * `complete`: the body ended normally;
//! * `client_closed`: the client went away first (an answer keeps running upstream);
//! * `upstream_idle_timeout`: the app was silent for the idle timeout;
//! * `upstream_error`: the app's connection broke mid-body.
//!
//! Headers, bodies, query strings and client addresses are never logged.

use std::pin::Pin;
use std::task::{Context, Poll};

use axum::body::Body;
use axum::extract::Request;
use axum::middleware::Next;
use axum::response::Response;
use bytes::Bytes;
use http::{Method, StatusCode};
use http_body::{Body as HttpBody, Frame, SizeHint};
use tokio::time::Instant;

use crate::logging::redact;
use crate::request_id::RequestId;
use crate::upstream::UpstreamBodyError;

pub const TARGET: &str = "fa_gateway::access";

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Outcome {
    Complete,
    ClientClosed,
    UpstreamIdleTimeout,
    UpstreamError,
}

impl Outcome {
    pub fn as_str(self) -> &'static str {
        match self {
            Outcome::Complete => "complete",
            Outcome::ClientClosed => "client_closed",
            Outcome::UpstreamIdleTimeout => "upstream_idle_timeout",
            Outcome::UpstreamError => "upstream_error",
        }
    }

    fn of_error(error: &axum::Error) -> Outcome {
        let mut source: Option<&(dyn std::error::Error + 'static)> = Some(error);
        while let Some(current) = source {
            if let Some(UpstreamBodyError::IdleTimeout(_)) = current.downcast_ref::<UpstreamBodyError>() {
                return Outcome::UpstreamIdleTimeout;
            }
            source = current.source();
        }
        Outcome::UpstreamError
    }
}

struct Entry {
    method: Method,
    path: String,
    status: StatusCode,
    request_id: String,
    started: Instant,
    ttfb_ms: f64,
}

impl Entry {
    fn emit(&self, bytes: u64, outcome: Outcome) {
        let duration_ms = millis(self.started.elapsed());
        tracing::info!(
            target: TARGET,
            method = %self.method,
            path = %self.path,
            status = self.status.as_u16(),
            ttfb_ms = self.ttfb_ms,
            duration_ms,
            bytes,
            request_id = %self.request_id,
            outcome = outcome.as_str(),
            "request"
        );
    }
}

fn millis(duration: std::time::Duration) -> f64 {
    (duration.as_secs_f64() * 1_000_000.0).round() / 1_000.0
}

pub async fn record(request: Request, next: Next) -> Response {
    let started = Instant::now();
    let method = request.method().clone();
    let path = redact(request.uri().path()).into_owned();
    let request_id = request.extensions().get::<RequestId>().map(|id| id.as_str().to_owned()).unwrap_or_default();
    let response = next.run(request).await;
    let entry = Entry {
        method,
        path,
        status: response.status(),
        request_id,
        started,
        ttfb_ms: millis(started.elapsed()),
    };
    response.map(|body| Body::new(LoggedBody { inner: body, entry: Some(entry), bytes: 0 }))
}

/// Passes frames through untouched and writes the log line exactly once.
struct LoggedBody {
    inner: Body,
    entry: Option<Entry>,
    bytes: u64,
}

impl LoggedBody {
    fn finish(&mut self, outcome: Outcome) {
        if let Some(entry) = self.entry.take() {
            entry.emit(self.bytes, outcome);
        }
    }
}

impl HttpBody for LoggedBody {
    type Data = Bytes;
    type Error = axum::Error;

    fn poll_frame(mut self: Pin<&mut Self>, cx: &mut Context<'_>) -> Poll<Option<Result<Frame<Bytes>, Self::Error>>> {
        let this = &mut *self;
        let polled = Pin::new(&mut this.inner).poll_frame(cx);
        match &polled {
            Poll::Ready(Some(Ok(frame))) => {
                if let Some(data) = frame.data_ref() {
                    this.bytes += data.len() as u64;
                }
            }
            Poll::Ready(Some(Err(error))) => {
                let outcome = Outcome::of_error(error);
                this.finish(outcome);
            }
            Poll::Ready(None) => this.finish(Outcome::Complete),
            Poll::Pending => {}
        }
        polled
    }

    fn is_end_stream(&self) -> bool {
        self.inner.is_end_stream()
    }

    fn size_hint(&self) -> SizeHint {
        self.inner.size_hint()
    }
}

impl Drop for LoggedBody {
    fn drop(&mut self) {
        // A body hyper never needed to read (HEAD, 204, 304, an empty body) is complete;
        // anything else dropped early means the client left.
        let outcome = if self.inner.is_end_stream() { Outcome::Complete } else { Outcome::ClientClosed };
        self.finish(outcome);
    }
}

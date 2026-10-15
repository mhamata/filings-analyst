//! Responses the gateway writes itself.
//!
//! Upstream failures wear the app's error envelope (`{"error": {"code", "message",
//! "service"?}}`, api/main.py) so the SPA's existing error path renders them. The
//! 413 copies Starlette's plain-text body byte for byte, because that is what the
//! app answers today (inventory section 1.9).
//!
//! Every response built here carries a [`GatewayError`] extension, so an outer
//! layer can tell a gateway-made failure from a status the app chose.

use std::time::Duration;

use axum::body::Body;
use axum::response::Response;
use http::header::{CONTENT_TYPE, RETRY_AFTER};
use http::{HeaderValue, StatusCode};

/// Marks a response the gateway produced because the upstream did not answer.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum GatewayError {
    /// Could not connect (after the one permitted GET retry): the app is down or restarting.
    UpstreamUnavailable,
    /// The upstream sent no response headers within the idle timeout.
    UpstreamTimeout,
    /// The connection failed after it was opened, before response headers arrived.
    BadGateway,
}

/// Seconds a client should wait before retrying while the app restarts.
pub const RETRY_AFTER_SECONDS: u32 = 5;
pub const CONTENT_TOO_LARGE_BODY: &str = "Content Too Large";

pub fn for_error(error: GatewayError) -> Response {
    match error {
        GatewayError::UpstreamUnavailable => {
            let mut response = envelope(
                StatusCode::SERVICE_UNAVAILABLE,
                serde_json::json!({
                    "code": "unavailable",
                    "service": "gateway",
                    "message": "The service is restarting or unavailable. Please retry shortly.",
                }),
            );
            response.headers_mut().insert(RETRY_AFTER, HeaderValue::from(RETRY_AFTER_SECONDS));
            mark(response, error)
        }
        GatewayError::UpstreamTimeout => mark(
            envelope(
                StatusCode::GATEWAY_TIMEOUT,
                serde_json::json!({
                    "code": "upstream_timeout",
                    "message": "The service took too long to respond. Please retry.",
                }),
            ),
            error,
        ),
        GatewayError::BadGateway => mark(
            envelope(
                StatusCode::BAD_GATEWAY,
                serde_json::json!({
                    "code": "bad_gateway",
                    "message": "The service closed the connection before answering. Please retry.",
                }),
            ),
            error,
        ),
    }
}

/// The app's own 429 body, byte for byte: `require_write_budget` (api/session.py)
/// raises `{"error": {"code": "rate_limited", "message": WRITE_LIMITED_MESSAGE}}`,
/// which `JSONResponse` serializes without spaces.
pub const RATE_LIMITED_BODY: &str =
    r#"{"error":{"code":"rate_limited","message":"Too many requests. Wait a minute and try again."}}"#;

/// Marks a 429 the gateway's edge limits produced.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct EdgeLimited;

/// 429 in the app's envelope, with `Retry-After` in whole seconds (at least 1).
pub fn rate_limited(retry_after: Duration) -> Response {
    let mut response = Response::new(Body::from(RATE_LIMITED_BODY));
    *response.status_mut() = StatusCode::TOO_MANY_REQUESTS;
    response.headers_mut().insert(CONTENT_TYPE, HeaderValue::from_static("application/json"));
    response
        .headers_mut()
        .insert(RETRY_AFTER, HeaderValue::from(crate::limits::retry_after_seconds(retry_after)));
    response.extensions_mut().insert(EdgeLimited);
    response
}

/// Starlette's `PlainTextResponse("Content Too Large", status_code=413)`.
pub fn content_too_large() -> Response {
    let mut response = Response::new(Body::from(CONTENT_TOO_LARGE_BODY));
    *response.status_mut() = StatusCode::PAYLOAD_TOO_LARGE;
    response.headers_mut().insert(CONTENT_TYPE, HeaderValue::from_static("text/plain; charset=utf-8"));
    response
}

fn envelope(status: StatusCode, error: serde_json::Value) -> Response {
    let body = serde_json::json!({ "error": error }).to_string();
    let mut response = Response::new(Body::from(body));
    *response.status_mut() = status;
    response.headers_mut().insert(CONTENT_TYPE, HeaderValue::from_static("application/json"));
    response
}

fn mark(mut response: Response, error: GatewayError) -> Response {
    response.extensions_mut().insert(error);
    response
}

//! Forward one request to the app and stream the answer back unchanged.
//!
//! Nothing here reads or rewrites a body: request bytes go up as the client sends
//! them, response frames come down as the app writes them, and the response head is
//! returned (and flushed by hyper) before the first body frame exists. That is what
//! keeps `POST /api/answers` and `POST .../ingest` streaming (inventory section 5).

use std::net::SocketAddr;

use axum::body::Body;
use axum::extract::{ConnectInfo, Request};
use axum::response::Response;
use http::header::HOST;
use http::{Extensions, Version};

use crate::app::AppState;
use crate::errors::{self, GatewayError};
use crate::forwarding;
use crate::logging::redact;
use crate::request_id::{self, RequestId};
use crate::upstream::{error_chain, IdleTimeoutBody, UpstreamFailure};

pub async fn forward(state: &AppState, request: Request) -> Response {
    let (mut parts, body) = request.into_parts();
    let peer = parts.extensions.get::<ConnectInfo<SocketAddr>>().map(|info| info.0.ip());
    let request_id = parts.extensions.get::<RequestId>().cloned();
    let host = forwarding::effective_host(&parts.headers, &parts.uri);

    forwarding::strip_hop_by_hop(&mut parts.headers);
    if let Some(host) = &host {
        parts.headers.insert(HOST, host.clone());
    }
    forwarding::apply_forwarded(&mut parts.headers, host.as_ref(), peer);
    // Re-assert the id in case the client listed X-Request-Id in `Connection`.
    if let Some(id) = &request_id {
        parts.headers.insert(request_id::HEADER, id.0.clone());
    }
    parts.uri = state.upstream.uri_for(&parts.uri);
    parts.version = Version::HTTP_11;
    parts.extensions = Extensions::new();

    let outcome = state.upstream.send(Request::from_parts(parts, body)).await;
    match outcome {
        Ok(response) => {
            let (mut head, incoming) = response.into_parts();
            forwarding::strip_hop_by_hop(&mut head.headers);
            let body = Body::new(IdleTimeoutBody::new(incoming, state.upstream.idle_timeout()));
            Response::from_parts(head, body)
        }
        Err(failure) => {
            let (error, detail) = match &failure {
                UpstreamFailure::Connect(cause) => (GatewayError::UpstreamUnavailable, error_chain(cause.as_ref())),
                UpstreamFailure::Timeout => (GatewayError::UpstreamTimeout, "no response headers in time".to_owned()),
                UpstreamFailure::Broken(cause) => (GatewayError::BadGateway, error_chain(cause.as_ref())),
            };
            tracing::warn!(
                target: "fa_gateway::upstream",
                request_id = request_id.as_ref().map(RequestId::as_str).unwrap_or(""),
                error = ?error,
                detail = %redact(&detail),
                "upstream did not answer"
            );
            errors::for_error(error)
        }
    }
}

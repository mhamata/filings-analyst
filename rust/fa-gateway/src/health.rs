//! Native `GET /api/health/live`.
//!
//! The body is byte-identical to FastAPI's `LiveOut()` (`{"status":"ok"}`,
//! `application/json`). The gateway answers it itself so the platform check keeps
//! passing while the app machine restarts behind it.
//!
//! One wrinkle until the gateway mints sessions (next slice): the SPA's first
//! request is this one, and Python mints the `fa_session` cookie on first contact.
//! So in passthrough mode a request that carries no `fa_session` cookie goes to the
//! app, and is answered natively only if the app cannot answer.

use axum::body::Body;
use axum::extract::Request;
use axum::response::Response;
use http::header::{CONTENT_TYPE, COOKIE};
use http::{HeaderMap, HeaderValue};

use crate::app::AppState;
use crate::config::SessionsMode;
use crate::errors::GatewayError;
use crate::proxy;

pub const LIVE_PATH: &str = "/api/health/live";
/// FastAPI's serialization of `LiveOut()` (api/schemas.py).
pub const LIVE_BODY: &str = r#"{"status":"ok"}"#;
pub const SESSION_COOKIE: &str = "fa_session";

pub fn live_response() -> Response {
    let mut response = Response::new(Body::from(LIVE_BODY));
    response.headers_mut().insert(CONTENT_TYPE, HeaderValue::from_static("application/json"));
    response
}

/// True when any `Cookie` header names a non-empty `fa_session`.
pub fn holds_session_cookie(headers: &HeaderMap) -> bool {
    headers
        .get_all(COOKIE)
        .iter()
        .filter_map(|value| value.to_str().ok())
        .flat_map(|value| value.split(';'))
        .filter_map(|pair| pair.trim().split_once('='))
        .any(|(name, value)| name.trim() == SESSION_COOKIE && !value.trim().is_empty())
}

pub async fn live(state: &AppState, request: Request) -> Response {
    let needs_python_cookie =
        state.effective.sessions == SessionsMode::Passthrough && !holds_session_cookie(request.headers());
    if !needs_python_cookie {
        return live_response();
    }
    let response = proxy::forward(state, request).await;
    if response.extensions().get::<GatewayError>().is_some() {
        // The gateway is alive even when the app is not.
        return live_response();
    }
    response
}

#[cfg(test)]
mod tests {
    use super::*;

    fn cookies(value: &'static str) -> HeaderMap {
        let mut headers = HeaderMap::new();
        headers.insert(COOKIE, HeaderValue::from_static(value));
        headers
    }

    #[test]
    fn finds_the_session_cookie_among_others() {
        assert!(holds_session_cookie(&cookies("theme=dark; fa_session=abc.def")));
    }

    #[test]
    fn an_empty_or_differently_named_cookie_does_not_count() {
        assert!(!holds_session_cookie(&cookies("fa_session=")));
        assert!(!holds_session_cookie(&cookies("fa_session_old=abc")));
        assert!(!holds_session_cookie(&HeaderMap::new()));
    }
}

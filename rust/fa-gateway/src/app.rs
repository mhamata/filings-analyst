//! The request pipeline: one ordered layer stack in front of one dispatch function.
//!
//! On the way in a request meets, in order:
//!
//! 1. [`request_id::assign`]: one id for the logs, the app and the response.
//! 2. [`access_log::record`]: sees every final status, including the gateway's own.
//! 3. *Slice 2, sessions:* verify or mint `fa_session` and add `Set-Cookie` to every
//!    response, including the 413 and native ones; replaces the passthrough check
//!    in [`health::live`].
//! 4. *Slice 2, edge limits:* per-IP and per-session buckets; needs the session id
//!    from (3) and the client IP rule from `GATEWAY_TRUST_FLY_HEADERS`.
//! 5. [`body_cap::enforce`]: the 64 KB cap.
//! 6. *Slice 3, edge cache:* quotes, filings, events. Inside (3), so a stored response
//!    can never hold the gateway's `Set-Cookie`.
//! 7. [`dispatch`]: native liveness, otherwise [`proxy::forward`].
//!
//! Each later slice adds one `.layer(...)` at its numbered position and gates itself
//! on [`crate::config::Effective`], whose fallback is pure proxying.

use std::sync::Arc;

use axum::extract::{Request, State};
use axum::middleware::{from_fn, from_fn_with_state};
use axum::response::Response;
use axum::Router;
use http::Method;

use crate::config::{Config, Effective};
use crate::upstream::Upstream;
use crate::{access_log, body_cap, health, proxy, request_id};

#[derive(Clone)]
pub struct AppState {
    pub config: Arc<Config>,
    pub effective: Effective,
    pub upstream: Upstream,
}

pub fn router(state: AppState) -> Router {
    // `.layer` wraps everything added before it: the last call is the outermost layer.
    Router::new()
        .fallback(dispatch)
        // (6) slice 3: edge cache goes here.
        .layer(from_fn_with_state(state.clone(), body_cap::enforce))
        // (4) slice 2: edge limits go here.
        // (3) slice 2: sessions go here.
        .layer(from_fn(access_log::record))
        .layer(from_fn(request_id::assign))
        .with_state(state)
}

/// Routes are matched here, explicitly, rather than through axum's router: axum
/// would answer `HEAD` with a `GET` handler and other methods with its own 405,
/// where the app answers both itself.
async fn dispatch(State(state): State<AppState>, request: Request) -> Response {
    if state.effective.native_health && request.method() == Method::GET && request.uri().path() == health::LIVE_PATH {
        return health::live(&state, request).await;
    }
    proxy::forward(&state, request).await
}

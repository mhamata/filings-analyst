//! The request pipeline: one ordered layer stack in front of one dispatch function.
//!
//! On the way in a request meets, in order:
//!
//! 1. [`request_id::assign`]: one id for the logs, the app and the response.
//! 2. [`access_log::record`]: sees every final status, including the gateway's own.
//! 3. [`session::layer`]: verify or mint `fa_session`, hand the app exactly one
//!    verified cookie, and add `Set-Cookie` to every response for a new visitor,
//!    including the 413, the 429 and native liveness.
//! 4. [`limits::layer`]: per-IP and per-session buckets on the write routes (the
//!    per-IP mint cap is consulted by (3)).
//! 5. [`body_cap::enforce`]: the 64 KB cap.
//! 6. [`cache::layer`]: quotes, filings, calendars. Inside (3), so a stored response
//!    can never hold the gateway's `Set-Cookie`.
//! 7. [`dispatch`]: native liveness, otherwise [`proxy::forward`].
//!
//! Each native layer gates itself on [`crate::config::Effective`] (or its own state),
//! and its fallback is pure proxying.

use std::sync::Arc;

use axum::extract::{Request, State};
use axum::middleware::{from_fn, from_fn_with_state};
use axum::response::Response;
use axum::Router;
use http::Method;

use crate::cache::EdgeCache;
use crate::config::{Config, Effective};
use crate::limits::EdgeLimits;
use crate::session::SessionState;
use crate::upstream::Upstream;
use crate::{access_log, body_cap, cache, health, limits, proxy, request_id, session};

#[derive(Clone)]
pub struct AppState {
    pub config: Arc<Config>,
    pub effective: Effective,
    pub upstream: Upstream,
    pub sessions: Arc<SessionState>,
    pub limits: Arc<EdgeLimits>,
    pub cache: Arc<EdgeCache>,
}

impl AppState {
    pub fn new(config: Config, upstream: Upstream) -> Self {
        let effective = config.effective();
        let sessions = Arc::new(SessionState::new(&config, effective.sessions));
        let limits = Arc::new(EdgeLimits::new(effective.limits, config.limit_settings.clone(), config.trust_fly_headers));
        let cache = Arc::new(EdgeCache::new(&config));
        AppState { config: Arc::new(config), effective, upstream, sessions, limits, cache }
    }
}

pub fn router(state: AppState) -> Router {
    // `.layer` wraps everything added before it: the last call is the outermost layer.
    Router::new()
        .fallback(dispatch)
        .layer(from_fn_with_state(state.clone(), cache::layer))
        .layer(from_fn_with_state(state.clone(), body_cap::enforce))
        .layer(from_fn_with_state(state.clone(), limits::layer))
        .layer(from_fn_with_state(state.clone(), session::layer))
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

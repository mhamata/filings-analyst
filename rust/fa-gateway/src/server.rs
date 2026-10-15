//! The listener, per-connection serving and the graceful drain.
//!
//! On shutdown the gateway stops accepting, asks every connection to finish its
//! current response and close (HTTP/1) or sends GOAWAY (HTTP/2), and waits up to
//! `GATEWAY_DRAIN_SECONDS` (default 100 s, longer than uvicorn's 95 s) for in-flight
//! streams to end on their own. Whatever is still open at the deadline is closed and
//! the process exits.

use std::convert::Infallible;
use std::net::SocketAddr;
use std::sync::Arc;
use std::time::Duration;

use axum::extract::ConnectInfo;
use axum::response::Response;
use axum::Router;
use hyper::body::Incoming;
use hyper_util::rt::{TokioExecutor, TokioIo, TokioTimer};
use hyper_util::server::conn::auto;
use hyper_util::server::graceful::GracefulShutdown;
use tokio::io::{AsyncRead, AsyncWrite};
use tokio::net::TcpListener;
use tokio::task::JoinSet;
use tower::Service;

use crate::app::{self, AppState};
use crate::config::Config;
use crate::upstream::{Upstream, UpstreamStats};

/// A client must finish sending request headers within this time.
pub const HEADER_READ_TIMEOUT: Duration = Duration::from_secs(30);

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum DrainOutcome {
    /// Every connection finished inside the drain window.
    Drained,
    /// The window ended first; the remaining connections were closed.
    DeadlineReached,
}

pub struct Gateway {
    state: AppState,
    router: Router,
    builder: auto::Builder<TokioExecutor>,
}

impl Gateway {
    /// A gateway proxying to `config.upstream` over TCP.
    pub fn new(config: Config) -> Self {
        let upstream = Upstream::tcp(config.upstream.clone(), config.connect_timeout, config.idle_timeout);
        Self::with_upstream(config, upstream)
    }

    pub fn with_upstream(config: Config, upstream: Upstream) -> Self {
        let state = AppState::new(config, upstream);
        let router = app::router(state.clone());
        let mut builder = auto::Builder::new(TokioExecutor::new());
        builder.http1().timer(TokioTimer::new()).header_read_timeout(HEADER_READ_TIMEOUT);
        builder.http2().timer(TokioTimer::new());
        Gateway { state, router, builder }
    }

    pub fn config(&self) -> &Config {
        &self.state.config
    }

    pub fn upstream_stats(&self) -> Arc<UpstreamStats> {
        self.state.upstream.stats()
    }

    pub fn cache(&self) -> Arc<crate::cache::EdgeCache> {
        self.state.cache.clone()
    }

    pub fn limits(&self) -> Arc<crate::limits::EdgeLimits> {
        self.state.limits.clone()
    }

    pub fn sessions(&self) -> Arc<crate::session::SessionState> {
        self.state.sessions.clone()
    }

    /// Serve one already-accepted connection until it closes (used by tests that
    /// carry connections over in-memory pipes).
    pub fn connection<I>(&self, io: I, peer: SocketAddr) -> impl std::future::Future<Output = ()> + Send + 'static
    where
        I: AsyncRead + AsyncWrite + Unpin + Send + 'static,
    {
        let connection = self
            .builder
            .serve_connection(TokioIo::new(io), PeerService { router: self.router.clone(), peer })
            .into_owned();
        async move {
            if let Err(error) = connection.await {
                tracing::debug!(target: "fa_gateway::server", error = %error, "connection ended with an error");
            }
        }
    }

    /// Accept until `shutdown` resolves, then drain.
    pub async fn serve<F>(self, listener: TcpListener, shutdown: F) -> DrainOutcome
    where
        F: std::future::Future<Output = ()> + Send,
    {
        let graceful = GracefulShutdown::new();
        let mut tasks = JoinSet::new();
        tokio::pin!(shutdown);
        loop {
            tokio::select! {
                biased;
                () = &mut shutdown => break,
                Some(joined) = tasks.join_next(), if !tasks.is_empty() => {
                    if let Err(error) = joined {
                        if error.is_panic() {
                            tracing::error!(target: "fa_gateway::server", "a connection task panicked");
                        }
                    }
                }
                accepted = listener.accept() => match accepted {
                    Ok((stream, peer)) => {
                        // SSE frames are small; never hold one back for coalescing.
                        let _ = stream.set_nodelay(true);
                        let connection = self
                            .builder
                            .serve_connection(TokioIo::new(stream), PeerService { router: self.router.clone(), peer })
                            .into_owned();
                        let watched = graceful.watch(connection);
                        tasks.spawn(async move {
                            let _ = watched.await;
                        });
                    }
                    Err(error) => {
                        // Usually descriptor exhaustion: back off instead of spinning.
                        tracing::warn!(target: "fa_gateway::server", error = %error, "accept failed");
                        tokio::time::sleep(Duration::from_millis(50)).await;
                    }
                },
            }
        }
        drop(listener);
        let drain = self.state.config.drain;
        tracing::info!(
            target: "fa_gateway::server",
            open_connections = graceful.count(),
            drain_seconds = drain.as_secs_f64(),
            "shutdown requested; no longer accepting, draining"
        );
        let outcome = match tokio::time::timeout(drain, graceful.shutdown()).await {
            Ok(()) => DrainOutcome::Drained,
            Err(_) => {
                tracing::warn!(
                    target: "fa_gateway::server",
                    remaining = tasks.len(),
                    "drain window ended; closing the remaining connections"
                );
                tasks.abort_all();
                DrainOutcome::DeadlineReached
            }
        };
        while tasks.join_next().await.is_some() {}
        let cache = self.state.cache.stats.counts();
        let limits = &self.state.limits.stats;
        tracing::info!(
            target: "fa_gateway::server",
            outcome = ?outcome,
            cache_hits = cache.hits,
            cache_misses = cache.misses,
            cache_coalesced = cache.coalesced,
            cache_bypasses = cache.bypasses,
            limits_exceeded = limits.exceeded.load(std::sync::atomic::Ordering::Relaxed),
            limits_enforced = limits.enforced.load(std::sync::atomic::Ordering::Relaxed),
            sessions_native_at_exit = self.state.sessions.is_native(),
            "stopped"
        );
        outcome
    }
}

/// One line describing what this process will do; never includes the secret.
pub fn log_startup(config: &Config, bound: SocketAddr) {
    let effective = config.effective();
    tracing::info!(
        target: "fa_gateway::config",
        listen = %bound,
        upstream = %config.upstream,
        sessions_requested = ?config.sessions,
        sessions_effective = ?effective.sessions,
        session_secret_set = config.session_secret.is_some(),
        limits_requested = ?config.limits,
        limits_effective = ?effective.limits,
        cache_requested = ?config.cache,
        cache_effective = ?effective.cache,
        app_mode = config.app_mode.as_str(),
        native_health = effective.native_health,
        trust_fly_headers = config.trust_fly_headers,
        drain_seconds = config.drain.as_secs_f64(),
        max_body_bytes = config.max_body_bytes,
        connect_timeout_seconds = config.connect_timeout.as_secs_f64(),
        idle_timeout_seconds = config.idle_timeout.as_secs_f64(),
        "gateway starting"
    );
    if config.sessions == crate::config::SessionsMode::Native && config.session_secret.is_none() {
        tracing::warn!(
            target: "fa_gateway::config",
            "GATEWAY_SESSIONS=native needs SESSION_SECRET (shared with the app); cookies pass through to Python"
        );
    }
    if config.cache == crate::config::CacheMode::On && effective.cache == crate::config::CacheMode::Off {
        tracing::info!(
            target: "fa_gateway::config",
            app_mode = config.app_mode.as_str(),
            "edge cache off: APP_MODE is not demo or live, so the runtime mode can change underneath it"
        );
    }
    if config.drain_is_shorter_than_upstream() {
        tracing::warn!(
            target: "fa_gateway::config",
            drain_seconds = config.drain.as_secs_f64(),
            "GATEWAY_DRAIN_SECONDS is shorter than uvicorn's 95 s graceful window; streams the app would finish may be cut"
        );
    }
}

/// Hands each request the peer address of its connection, then the router.
#[derive(Clone)]
struct PeerService {
    router: Router,
    peer: SocketAddr,
}

impl hyper::service::Service<http::Request<Incoming>> for PeerService {
    type Response = Response;
    type Error = Infallible;
    type Future = axum::routing::future::RouteFuture<Infallible>;

    fn call(&self, mut request: http::Request<Incoming>) -> Self::Future {
        request.extensions_mut().insert(ConnectInfo(self.peer));
        // Router::poll_ready is always ready, so calling it directly is sound.
        self.router.clone().call(request)
    }
}

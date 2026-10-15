//! Edge gateway for Filings Analyst: a Rust front for the FastAPI app.
//!
//! See docs/rust/PHASE2-SPEC.md for the decisions and docs/rust/gateway-inventory.md
//! for the API surface it must preserve. The gateway adds request ids, a redacted
//! access log, the 64 KB body cap, native liveness, SSE passthrough and a graceful
//! drain (G1), plus native `fa_session` sessions, edge rate limits and a short edge
//! cache for quotes, filings and calendars (G2). [`app`] documents the layer stack.

pub mod access_log;
pub mod app;
pub mod body_cap;
pub mod cache;
pub mod client_ip;
pub mod config;
pub mod errors;
pub mod forwarding;
pub mod health;
pub mod limits;
pub mod logging;
pub mod proxy;
pub mod request_id;
pub mod route;
pub mod server;
pub mod session;
pub mod upstream;

pub use config::Config;
pub use server::{DrainOutcome, Gateway};

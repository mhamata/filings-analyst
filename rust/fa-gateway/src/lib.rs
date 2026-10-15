//! Edge gateway for Filings Analyst: a Rust front for the FastAPI app.
//!
//! See docs/rust/PHASE2-SPEC.md for the decisions and docs/rust/gateway-inventory.md
//! for the API surface it must preserve. This slice is a pure proxy with edge
//! behaviour: request ids, a redacted access log, the 64 KB body cap, native
//! liveness, SSE passthrough and a graceful drain. [`app`] documents the layer stack
//! and where sessions, edge limits and caches plug in.

pub mod access_log;
pub mod app;
pub mod body_cap;
pub mod config;
pub mod errors;
pub mod forwarding;
pub mod health;
pub mod logging;
pub mod proxy;
pub mod request_id;
pub mod server;
pub mod upstream;

pub use config::Config;
pub use server::{DrainOutcome, Gateway};

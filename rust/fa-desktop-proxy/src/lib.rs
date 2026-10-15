//! The loopback proxy inside the Filings Analyst desktop app (docs/desktop/PHASE-6-SPEC.md).
//!
//! The webview opens `http://127.0.0.1:<port>/terminal`. This crate answers that origin:
//!
//! * [`static_files`] serves the bundled `web/dist` with an SPA fallback (D6.1);
//! * [`forward`] sends `/api/*` to the upstream API, streaming both ways, rewriting
//!   `Set-Cookie` for the local origin and enforcing the Host, Origin and body-size
//!   rules (D6.3);
//! * [`cache`] keeps read-only, session-independent `GET` responses in SQLite and
//!   serves them with an offline marker when the upstream cannot be reached (D6.4);
//!   [`routes`] is the allowlist of what may be cached;
//! * [`notifier`] polls the alert inbox with the in-memory session cookies and hands
//!   each new alert to an OS-notification callback (D6.5).
//!
//! It has no webview dependencies, so it builds, tests and lints on Linux CI.

pub mod cache;
pub mod cookies;
pub mod forward;
pub mod notifier;
pub mod routes;
pub mod server;
pub mod static_files;
pub mod timefmt;

pub use cache::{Cache, CacheLimits};
pub use cookies::SessionCookies;
pub use server::{start, ProxyConfig, ProxyStats, RunningProxy};
pub use static_files::{DirFiles, MemoryFiles, StaticFiles};

/// The upstream the desktop app uses when neither `FA_DESKTOP_UPSTREAM` nor
/// `settings.json` names another one (D6.1).
pub const DEFAULT_UPSTREAM: &str = "https://filings-analyst.fly.dev";

/// The response header that marks a page served from the local cache while offline.
pub const CACHE_HEADER: &str = "x-fa-desktop-cache";

/// Install the ring crypto provider for rustls once per process. reqwest is built
/// with `rustls-no-provider`, so a client cannot be created before this runs.
pub fn install_crypto_provider() {
    // An error means a provider is already installed, which is what we want.
    let _ = rustls::crypto::ring::default_provider().install_default();
}

/// The HTTP client used for the upstream: no redirects followed (the browser sees
/// them), no system proxy surprises in tests, no automatic decompression.
pub fn upstream_client(connect_timeout: std::time::Duration) -> reqwest::Client {
    install_crypto_provider();
    reqwest::Client::builder()
        .redirect(reqwest::redirect::Policy::none())
        .connect_timeout(connect_timeout)
        .pool_idle_timeout(std::time::Duration::from_secs(30))
        .build()
        .expect("the rustls client builds once a crypto provider is installed")
}

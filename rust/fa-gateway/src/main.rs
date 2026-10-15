//! `fa-gateway`: configuration from the environment, JSON logs on stdout, and a
//! graceful drain on SIGTERM or SIGINT. See docs/rust/PHASE2-SPEC.md.

use std::process::ExitCode;

use fa_gateway::{logging, server, Config, Gateway};
use tokio::net::TcpListener;

#[tokio::main]
async fn main() -> ExitCode {
    logging::install_panic_hook();
    let filter = std::env::var("GATEWAY_LOG").unwrap_or_else(|_| "info".to_owned());
    if tracing::subscriber::set_global_default(logging::subscriber(std::io::stdout, &filter)).is_err() {
        eprintln!("fa-gateway: a log subscriber was already installed");
    }

    let config = match Config::from_env() {
        Ok(config) => config,
        Err(error) => {
            tracing::error!(target: "fa_gateway::config", error = %error, "invalid configuration");
            return ExitCode::from(2);
        }
    };
    let listener = match TcpListener::bind(config.listen).await {
        Ok(listener) => listener,
        Err(error) => {
            tracing::error!(target: "fa_gateway::server", listen = %config.listen, error = %error, "cannot listen");
            return ExitCode::from(1);
        }
    };
    let bound = listener.local_addr().unwrap_or(config.listen);
    server::log_startup(&config, bound);
    Gateway::new(config).serve(listener, shutdown_signal()).await;
    ExitCode::SUCCESS
}

/// Resolves on the first SIGTERM (Fly's stop signal) or SIGINT (Ctrl-C).
async fn shutdown_signal() {
    #[cfg(unix)]
    {
        use tokio::signal::unix::{signal, SignalKind};
        let mut terminate = signal(SignalKind::terminate()).expect("SIGTERM handler installs");
        let mut interrupt = signal(SignalKind::interrupt()).expect("SIGINT handler installs");
        tokio::select! {
            _ = terminate.recv() => {}
            _ = interrupt.recv() => {}
        }
    }
    #[cfg(not(unix))]
    {
        let _ = tokio::signal::ctrl_c().await;
    }
}

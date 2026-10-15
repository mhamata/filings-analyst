//! `fa-desktop-proxy`: run the desktop proxy without the webview.
//!
//! ```text
//! fa-desktop-proxy --dist web/dist --upstream http://127.0.0.1:8531 --port 0 --cache-dir /tmp/fa-cache
//! ```
//!
//! Prints `fa-desktop-proxy listening on http://127.0.0.1:<port>` on stdout once
//! bound, then serves until Ctrl-C. `RUST_LOG=fa_desktop_proxy=info` logs requests.

use std::path::PathBuf;
use std::process::ExitCode;
use std::sync::Arc;

use fa_desktop_proxy::{start, Cache, CacheLimits, DirFiles, ProxyConfig, DEFAULT_UPSTREAM};

const USAGE: &str =
    "usage: fa-desktop-proxy --dist <dir> [--upstream <url>] [--port <n>] [--cache-dir <dir>]";

struct Args {
    dist: PathBuf,
    upstream: String,
    port: u16,
    cache_dir: Option<PathBuf>,
}

fn parse(mut raw: impl Iterator<Item = String>) -> Result<Args, String> {
    let mut dist = None;
    let mut upstream =
        std::env::var("FA_DESKTOP_UPSTREAM").unwrap_or_else(|_| DEFAULT_UPSTREAM.to_owned());
    let mut port = 0u16;
    let mut cache_dir = None;
    while let Some(flag) = raw.next() {
        let mut value = || {
            raw.next()
                .ok_or_else(|| format!("{flag} needs a value\n{USAGE}"))
        };
        match flag.as_str() {
            "--dist" => dist = Some(PathBuf::from(value()?)),
            "--upstream" => upstream = value()?,
            "--port" => {
                port = value()?
                    .parse()
                    .map_err(|_| format!("--port must be a number\n{USAGE}"))?
            }
            "--cache-dir" => cache_dir = Some(PathBuf::from(value()?)),
            "-h" | "--help" => return Err(USAGE.to_owned()),
            other => return Err(format!("unknown argument {other}\n{USAGE}")),
        }
    }
    let dist = dist.ok_or_else(|| format!("--dist is required\n{USAGE}"))?;
    if !dist.join("index.html").is_file() {
        return Err(format!(
            "{} has no index.html (build web/ first)",
            dist.display()
        ));
    }
    Ok(Args {
        dist,
        upstream,
        port,
        cache_dir,
    })
}

#[tokio::main]
async fn main() -> ExitCode {
    tracing_subscriber::fmt()
        .with_env_filter(
            tracing_subscriber::EnvFilter::try_from_default_env()
                .unwrap_or_else(|_| "fa_desktop_proxy=info".into()),
        )
        .with_writer(std::io::stderr)
        .init();
    let args = match parse(std::env::args().skip(1)) {
        Ok(args) => args,
        Err(message) => {
            eprintln!("{message}");
            return ExitCode::from(2);
        }
    };
    let mut config = ProxyConfig::new(&args.upstream, Arc::new(DirFiles::new(args.dist)));
    config.port = args.port;
    if let Some(dir) = &args.cache_dir {
        match Cache::open(dir, CacheLimits::default()) {
            Ok(cache) => config.cache = Some(cache),
            Err(error) => {
                eprintln!("cannot open the cache in {}: {error}", dir.display());
                return ExitCode::from(1);
            }
        }
    }
    let proxy = match start(config).await {
        Ok(proxy) => proxy,
        Err(error) => {
            eprintln!("cannot bind: {error}");
            return ExitCode::from(1);
        }
    };
    println!("fa-desktop-proxy listening on {}", proxy.origin());
    let _ = tokio::signal::ctrl_c().await;
    proxy.shutdown().await;
    ExitCode::SUCCESS
}

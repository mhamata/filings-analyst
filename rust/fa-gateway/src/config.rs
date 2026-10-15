//! Gateway configuration from the environment (docs/rust/PHASE2-SPEC.md, "Configuration").
//!
//! Every value is parsed once at startup. An invalid value stops the process with
//! a message naming the variable, so a typo never silently changes behaviour. The
//! session secret is held in [`Secret`], whose `Debug` output never shows it.
//!
//! The spec's switches (`GATEWAY_SESSIONS`, `GATEWAY_LIMITS`, `GATEWAY_CACHE`) are
//! parsed and validated here, but this build implements none of those native
//! behaviours yet. [`Config::effective`] reports what the gateway actually does, so
//! the startup log shows both the requested and the effective mode.

use std::fmt;
use std::net::SocketAddr;
use std::time::Duration;

use http::Uri;

pub const DEFAULT_LISTEN: &str = "0.0.0.0:8080";
pub const DEFAULT_UPSTREAM: &str = "http://127.0.0.1:8530";
/// Longer than uvicorn's `--timeout-graceful-shutdown 95` (fly.toml, Dockerfile) so a
/// stream the app would finish is not cut by the gateway first.
pub const DEFAULT_DRAIN_SECONDS: f64 = 100.0;
pub const UPSTREAM_GRACEFUL_SECONDS: f64 = 95.0;
/// Python's `RequestBodyLimitMiddleware(max_body_size=64 * 1024)` (api/main.py `MAX_BODY_BYTES`).
pub const MAX_BODY_BYTES: u64 = 64 * 1024;
/// Time allowed to open a TCP connection to the upstream.
pub const CONNECT_TIMEOUT: Duration = Duration::from_secs(5);
/// Longest upstream silence tolerated, both while waiting for response headers and
/// between body frames. The app sends an SSE keepalive after 15 s of silence
/// (api/streaming.py `KEEPALIVE_SECONDS`), so four keepalives fit inside it.
pub const IDLE_TIMEOUT: Duration = Duration::from_secs(60);
/// Pooled upstream connections are dropped before uvicorn's default 5 s keep-alive
/// closes them, so a request is not handed a connection the server is closing.
pub const POOL_IDLE_TIMEOUT: Duration = Duration::from_secs(4);

/// Who owns the `fa_session` cookie.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum SessionsMode {
    /// The gateway verifies and mints the cookie (next slice).
    Native,
    /// Cookies pass through opaquely and Python mints them.
    Passthrough,
}

/// Edge rate limits on writes and session minting.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum LimitsMode {
    Off,
    /// Log what would be limited (the spec's default).
    Log,
    /// Answer 429 with the error envelope and `Retry-After`.
    Enforce,
}

/// Edge response caches for quotes, filings and events.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum CacheMode {
    On,
    Off,
}

/// A value that must never reach a log line.
#[derive(Clone, PartialEq, Eq)]
pub struct Secret(String);

impl Secret {
    pub fn expose(&self) -> &str {
        &self.0
    }
}

impl fmt::Debug for Secret {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str("Secret([redacted])")
    }
}

/// What the gateway does with each switch in this build.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Effective {
    pub sessions: SessionsMode,
    pub limits: LimitsMode,
    pub cache: CacheMode,
    pub native_health: bool,
}

#[derive(Clone, Debug)]
pub struct Config {
    pub listen: SocketAddr,
    /// `http://host:port` of the FastAPI app; no path.
    pub upstream: Uri,
    pub session_secret: Option<Secret>,
    pub session_cookie_secure: bool,
    pub sessions: SessionsMode,
    pub limits: LimitsMode,
    pub cache: CacheMode,
    pub trust_fly_headers: bool,
    pub drain: Duration,
    /// `GATEWAY_NATIVE_HEALTH=on|off`: answer `GET /api/health/live` in the gateway.
    pub native_health: bool,
    pub max_body_bytes: u64,
    pub connect_timeout: Duration,
    pub idle_timeout: Duration,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ConfigError {
    pub variable: &'static str,
    pub reason: String,
}

impl fmt::Display for ConfigError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{}: {}", self.variable, self.reason)
    }
}

impl std::error::Error for ConfigError {}

impl Config {
    /// Defaults for everything, pointing at `upstream`. Tests and embedders start here.
    pub fn for_upstream(upstream: Uri) -> Self {
        Config {
            listen: DEFAULT_LISTEN.parse().expect("default listen address parses"),
            upstream,
            session_secret: None,
            session_cookie_secure: false,
            sessions: SessionsMode::Passthrough,
            limits: LimitsMode::Log,
            cache: CacheMode::On,
            trust_fly_headers: false,
            drain: Duration::from_secs_f64(DEFAULT_DRAIN_SECONDS),
            native_health: true,
            max_body_bytes: MAX_BODY_BYTES,
            connect_timeout: CONNECT_TIMEOUT,
            idle_timeout: IDLE_TIMEOUT,
        }
    }

    pub fn from_env() -> Result<Self, ConfigError> {
        Self::from_lookup(|name| std::env::var(name).ok())
    }

    /// Parse from any variable source; `lookup` returns `None` for an unset variable.
    pub fn from_lookup(lookup: impl Fn(&str) -> Option<String>) -> Result<Self, ConfigError> {
        let get = |name: &str| lookup(name).map(|value| value.trim().to_owned()).filter(|value| !value.is_empty());

        let listen_text = get("GATEWAY_LISTEN").unwrap_or_else(|| DEFAULT_LISTEN.to_owned());
        let listen = listen_text.parse::<SocketAddr>().map_err(|_| ConfigError {
            variable: "GATEWAY_LISTEN",
            reason: format!("expected host:port such as 0.0.0.0:8080 or [::]:8080, got {listen_text:?}"),
        })?;

        let upstream_text = get("GATEWAY_UPSTREAM").unwrap_or_else(|| DEFAULT_UPSTREAM.to_owned());
        let upstream = parse_upstream(&upstream_text)?;

        let session_secret = lookup("SESSION_SECRET").filter(|value| !value.is_empty()).map(Secret);
        // Python: os.environ.get("SESSION_COOKIE_SECURE", "0") == "1"; anything else is false.
        let session_cookie_secure = lookup("SESSION_COOKIE_SECURE").as_deref() == Some("1");

        let sessions = match get("GATEWAY_SESSIONS").as_deref() {
            None if session_secret.is_some() => SessionsMode::Native,
            None => SessionsMode::Passthrough,
            Some("native") => SessionsMode::Native,
            Some("passthrough") => SessionsMode::Passthrough,
            Some(other) => return Err(invalid("GATEWAY_SESSIONS", "native|passthrough", other)),
        };
        let limits = match get("GATEWAY_LIMITS").as_deref() {
            None | Some("log") => LimitsMode::Log,
            Some("off") => LimitsMode::Off,
            Some("enforce") => LimitsMode::Enforce,
            Some(other) => return Err(invalid("GATEWAY_LIMITS", "off|log|enforce", other)),
        };
        let cache = match get("GATEWAY_CACHE").as_deref() {
            None | Some("on") => CacheMode::On,
            Some("off") => CacheMode::Off,
            Some(other) => return Err(invalid("GATEWAY_CACHE", "on|off", other)),
        };
        let trust_fly_headers = match get("GATEWAY_TRUST_FLY_HEADERS").as_deref() {
            None | Some("0") => false,
            Some("1") => true,
            Some(other) => return Err(invalid("GATEWAY_TRUST_FLY_HEADERS", "0|1", other)),
        };
        let native_health = match get("GATEWAY_NATIVE_HEALTH").as_deref() {
            None | Some("on") => true,
            Some("off") => false,
            Some(other) => return Err(invalid("GATEWAY_NATIVE_HEALTH", "on|off", other)),
        };
        let drain = match get("GATEWAY_DRAIN_SECONDS") {
            None => Duration::from_secs_f64(DEFAULT_DRAIN_SECONDS),
            Some(text) => match text.parse::<f64>() {
                Ok(seconds) if seconds.is_finite() && seconds >= 0.0 => Duration::from_secs_f64(seconds),
                _ => return Err(invalid("GATEWAY_DRAIN_SECONDS", "a non-negative number of seconds", &text)),
            },
        };

        Ok(Config {
            listen,
            upstream,
            session_secret,
            session_cookie_secure,
            sessions,
            limits,
            cache,
            trust_fly_headers,
            drain,
            native_health,
            ..Config::for_upstream(Uri::from_static(DEFAULT_UPSTREAM))
        })
    }

    /// What this build does with the requested switches. Sessions, limits and caches
    /// arrive in later slices; until then each falls back to pure proxying, which is
    /// also the per-route escape hatch the spec requires (decision 8).
    pub fn effective(&self) -> Effective {
        Effective {
            sessions: SessionsMode::Passthrough,
            limits: LimitsMode::Off,
            cache: CacheMode::Off,
            native_health: self.native_health,
        }
    }

    /// True when the drain window is shorter than the upstream's graceful window.
    pub fn drain_is_shorter_than_upstream(&self) -> bool {
        self.drain.as_secs_f64() < UPSTREAM_GRACEFUL_SECONDS
    }
}

fn invalid(variable: &'static str, expected: &str, got: &str) -> ConfigError {
    ConfigError { variable, reason: format!("expected {expected}, got {got:?}") }
}

fn parse_upstream(text: &str) -> Result<Uri, ConfigError> {
    let error = |reason: &str| ConfigError { variable: "GATEWAY_UPSTREAM", reason: format!("{reason}, got {text:?}") };
    let uri: Uri = text.parse().map_err(|_| error("expected a URL such as http://127.0.0.1:8530"))?;
    if uri.scheme_str() != Some("http") {
        return Err(error("only http:// upstreams are supported (the app is on the private network)"));
    }
    if uri.authority().is_none() {
        return Err(error("the URL needs a host"));
    }
    if uri.path_and_query().map(|value| value.as_str()).is_some_and(|value| value != "/" && !value.is_empty()) {
        return Err(error("the URL must not carry a path or query"));
    }
    Ok(uri)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::HashMap;

    fn parse(pairs: &[(&str, &str)]) -> Result<Config, ConfigError> {
        let map: HashMap<String, String> = pairs.iter().map(|(k, v)| (k.to_string(), v.to_string())).collect();
        Config::from_lookup(|name| map.get(name).cloned())
    }

    #[test]
    fn defaults_match_the_spec() {
        let config = parse(&[]).unwrap();
        assert_eq!(config.listen.to_string(), "0.0.0.0:8080");
        assert_eq!(config.upstream.to_string(), "http://127.0.0.1:8530/");
        assert_eq!(config.sessions, SessionsMode::Passthrough);
        assert_eq!(config.limits, LimitsMode::Log);
        assert_eq!(config.cache, CacheMode::On);
        assert!(!config.trust_fly_headers);
        assert_eq!(config.drain, Duration::from_secs(100));
        assert_eq!(config.max_body_bytes, 65_536);
        assert_eq!(config.connect_timeout, Duration::from_secs(5));
        assert_eq!(config.idle_timeout, Duration::from_secs(60));
    }

    #[test]
    fn sessions_default_to_native_when_a_secret_is_set() {
        let config = parse(&[("SESSION_SECRET", "s3cret")]).unwrap();
        assert_eq!(config.sessions, SessionsMode::Native);
    }

    #[test]
    fn this_build_falls_back_to_pure_proxying_for_every_native_switch() {
        let config = parse(&[("SESSION_SECRET", "x"), ("GATEWAY_LIMITS", "enforce"), ("GATEWAY_CACHE", "on")]).unwrap();
        let effective = config.effective();
        assert_eq!(effective.sessions, SessionsMode::Passthrough);
        assert_eq!(effective.limits, LimitsMode::Off);
        assert_eq!(effective.cache, CacheMode::Off);
    }

    #[test]
    fn invalid_switch_values_name_the_variable() {
        let error = parse(&[("GATEWAY_LIMITS", "sometimes")]).unwrap_err();
        assert_eq!(error.variable, "GATEWAY_LIMITS");
    }

    #[test]
    fn https_upstreams_are_refused() {
        assert_eq!(parse(&[("GATEWAY_UPSTREAM", "https://app.internal:8080")]).unwrap_err().variable, "GATEWAY_UPSTREAM");
    }

    #[test]
    fn upstreams_with_a_path_are_refused() {
        assert!(parse(&[("GATEWAY_UPSTREAM", "http://127.0.0.1:8530/api")]).is_err());
    }

    #[test]
    fn ipv6_listen_addresses_parse() {
        assert_eq!(parse(&[("GATEWAY_LISTEN", "[::]:8080")]).unwrap().listen.to_string(), "[::]:8080");
    }

    #[test]
    fn the_secure_cookie_flag_follows_python_only_on_exactly_one() {
        assert!(parse(&[("SESSION_COOKIE_SECURE", "1")]).unwrap().session_cookie_secure);
        assert!(!parse(&[("SESSION_COOKIE_SECURE", "true")]).unwrap().session_cookie_secure);
    }

    #[test]
    fn the_secret_never_appears_in_debug_output() {
        let config = parse(&[("SESSION_SECRET", "do-not-print-me")]).unwrap();
        assert!(!format!("{config:?}").contains("do-not-print-me"));
    }

    #[test]
    fn drain_seconds_accept_fractions_and_reject_negatives() {
        assert_eq!(parse(&[("GATEWAY_DRAIN_SECONDS", "0.5")]).unwrap().drain, Duration::from_millis(500));
        assert!(parse(&[("GATEWAY_DRAIN_SECONDS", "-1")]).is_err());
    }

    #[test]
    fn a_drain_shorter_than_uvicorns_is_flagged() {
        assert!(parse(&[("GATEWAY_DRAIN_SECONDS", "30")]).unwrap().drain_is_shorter_than_upstream());
        assert!(!parse(&[]).unwrap().drain_is_shorter_than_upstream());
    }
}

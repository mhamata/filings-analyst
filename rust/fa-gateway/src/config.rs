//! Gateway configuration from the environment (docs/rust/PHASE2-SPEC.md, "Configuration").
//!
//! Every value is parsed once at startup. An invalid value stops the process with
//! a message naming the variable, so a typo never silently changes behaviour. The
//! session secret is held in [`Secret`], whose `Debug` output never shows it.
//!
//! The spec's switches (`GATEWAY_SESSIONS`, `GATEWAY_LIMITS`, `GATEWAY_CACHE`) are
//! parsed and validated here. [`Config::effective`] reports what the gateway actually
//! does with them (native sessions need `SESSION_SECRET`; the cache needs `APP_MODE`
//! to be `demo` or `live`), so the startup log shows both the requested and the
//! effective mode. Edge-limit rates (`GATEWAY_LIMIT_*`) and cache TTLs
//! (`GATEWAY_CACHE_TTL_*`) are tunable; a TTL above Python's for that route is refused.

use std::fmt;
use std::net::SocketAddr;
use std::time::Duration;

use http::Uri;

use crate::cache::{CacheSettings, CachedRoute};
use crate::limits::{LimitSettings, RouteClass};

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

/// Python's `configured_mode()` (api/runtime.py): `APP_MODE`, default `auto`, stripped
/// and lower-cased. Any other value stops the app; the gateway just disables its cache.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum AppMode {
    Demo,
    Live,
    Auto,
    Invalid,
}

impl AppMode {
    pub fn parse(raw: Option<&str>) -> AppMode {
        match raw.map(|value| value.trim().to_lowercase()).as_deref() {
            None | Some("auto") => AppMode::Auto,
            Some("demo") => AppMode::Demo,
            Some("live") => AppMode::Live,
            Some(_) => AppMode::Invalid,
        }
    }

    pub fn as_str(self) -> &'static str {
        match self {
            AppMode::Demo => "demo",
            AppMode::Live => "live",
            AppMode::Auto => "auto",
            AppMode::Invalid => "invalid",
        }
    }
}

/// `count` events per `per`: a token bucket of `count` tokens refilled continuously.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Rate {
    pub count: u32,
    pub per: Duration,
}

impl Rate {
    pub const fn per_minute(count: u32) -> Rate {
        Rate { count, per: Duration::from_secs(60) }
    }

    pub fn per_second(self) -> f64 {
        f64::from(self.count) / self.per.as_secs_f64()
    }

    /// Time to refill `tokens` tokens.
    pub fn time_for(self, tokens: f64) -> Duration {
        Duration::from_secs_f64((tokens.max(0.0) / self.per_second()).min(1e9))
    }

    /// `<count>/<seconds>`, for example `30/60`; count at least 1, seconds above 0.
    pub fn parse(text: &str) -> Option<Rate> {
        let (count, seconds) = text.split_once('/')?;
        let count: u32 = count.trim().parse().ok().filter(|count| *count >= 1)?;
        let seconds: f64 = seconds.trim().parse().ok().filter(|seconds: &f64| seconds.is_finite() && *seconds > 0.0)?;
        Some(Rate { count, per: Duration::from_secs_f64(seconds) })
    }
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
    /// `APP_MODE`, read the way Python reads it; part of every cache key.
    pub app_mode: AppMode,
    pub limit_settings: LimitSettings,
    pub cache_settings: CacheSettings,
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
            app_mode: AppMode::Auto,
            limit_settings: LimitSettings::default(),
            cache_settings: CacheSettings::default(),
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

        // Python reads APP_MODE raw (an empty value is an error there, not "auto").
        let app_mode = AppMode::parse(lookup("APP_MODE").as_deref());

        let mut limit_settings = LimitSettings::default();
        let rate = |variable: &'static str, default: Rate| -> Result<Rate, ConfigError> {
            match get(variable) {
                None => Ok(default),
                Some(text) => Rate::parse(&text).ok_or_else(|| invalid(variable, "<count>/<seconds> such as 30/60", &text)),
            }
        };
        for class in RouteClass::ALL {
            limit_settings.ip[class as usize] = rate(class.ip_env(), class.default_ip())?;
            limit_settings.session[class as usize] = rate(class.session_env(), class.default_session())?;
        }
        limit_settings.mint_ip = rate("GATEWAY_LIMIT_MINT_IP", limit_settings.mint_ip)?;
        if let Some(text) = get("GATEWAY_LIMIT_MAX_KEYS") {
            limit_settings.max_keys = positive(&text).ok_or_else(|| invalid("GATEWAY_LIMIT_MAX_KEYS", "a positive integer", &text))?;
        }

        let mut cache_settings = CacheSettings::default();
        for route in CachedRoute::ALL {
            let variable = route.ttl_env();
            let Some(text) = get(variable) else { continue };
            let seconds = text.parse::<f64>().ok().filter(|seconds| seconds.is_finite() && *seconds >= 0.0);
            let Some(seconds) = seconds else {
                return Err(invalid(variable, "a non-negative number of seconds (0 turns this route's cache off)", &text));
            };
            let ttl = Duration::from_secs_f64(seconds);
            if ttl > route.python_ttl() {
                return Err(ConfigError {
                    variable,
                    reason: format!(
                        "{seconds} s is above Python's {} s for this route ({}); the edge may not keep data longer",
                        route.python_ttl().as_secs(),
                        route.python_source()
                    ),
                });
            }
            cache_settings.ttl[route.index()] = ttl;
        }
        if let Some(text) = get("GATEWAY_CACHE_MAX_BYTES") {
            cache_settings.max_bytes = positive(&text).ok_or_else(|| invalid("GATEWAY_CACHE_MAX_BYTES", "a positive integer", &text))?;
        }
        if let Some(text) = get("GATEWAY_CACHE_MAX_ENTRY_BYTES") {
            cache_settings.max_entry_bytes =
                positive(&text).ok_or_else(|| invalid("GATEWAY_CACHE_MAX_ENTRY_BYTES", "a positive integer", &text))?;
        }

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
            app_mode,
            limit_settings,
            cache_settings,
            ..Config::for_upstream(Uri::from_static(DEFAULT_UPSTREAM))
        })
    }

    /// What the gateway does with the requested switches. Each switch's off value is
    /// pure proxying, the per-feature escape hatch the spec requires (decision 8):
    ///
    /// * sessions are native only with `SESSION_SECRET` set (Python's fallback secret is
    ///   random per process, so no one else can verify its cookies);
    /// * limits are as requested;
    /// * the cache is on only when `APP_MODE` is `demo` or `live` (see [`crate::cache`]).
    pub fn effective(&self) -> Effective {
        let sessions = if self.sessions == SessionsMode::Native && self.session_secret.is_some() {
            SessionsMode::Native
        } else {
            SessionsMode::Passthrough
        };
        let cache = if self.cache == CacheMode::On && matches!(self.app_mode, AppMode::Demo | AppMode::Live) {
            CacheMode::On
        } else {
            CacheMode::Off
        };
        Effective { sessions, limits: self.limits, cache, native_health: self.native_health }
    }

    /// True when the drain window is shorter than the upstream's graceful window.
    pub fn drain_is_shorter_than_upstream(&self) -> bool {
        self.drain.as_secs_f64() < UPSTREAM_GRACEFUL_SECONDS
    }
}

fn positive(text: &str) -> Option<usize> {
    text.parse::<usize>().ok().filter(|value| *value > 0)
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

    // G1 pinned "every native switch falls back to pure proxying" because no native
    // behaviour existed yet. G2 implements them, so the durable half of that test is
    // kept below: each switch's off value still means pure proxying (decision 8).
    #[test]
    fn every_native_switch_falls_back_to_pure_proxying_when_turned_off() {
        let config = parse(&[
            ("SESSION_SECRET", "x"),
            ("APP_MODE", "live"),
            ("GATEWAY_SESSIONS", "passthrough"),
            ("GATEWAY_LIMITS", "off"),
            ("GATEWAY_CACHE", "off"),
        ])
        .unwrap();
        let effective = config.effective();
        assert_eq!(effective.sessions, SessionsMode::Passthrough);
        assert_eq!(effective.limits, LimitsMode::Off);
        assert_eq!(effective.cache, CacheMode::Off);
    }

    #[test]
    fn requested_native_modes_take_effect_when_they_can_be_honoured() {
        let config = parse(&[("SESSION_SECRET", "x"), ("APP_MODE", "live"), ("GATEWAY_LIMITS", "enforce")]).unwrap();
        let effective = config.effective();
        assert_eq!(effective.sessions, SessionsMode::Native);
        assert_eq!(effective.limits, LimitsMode::Enforce);
        assert_eq!(effective.cache, CacheMode::On);
    }

    #[test]
    fn native_sessions_without_a_secret_stay_passthrough() {
        let config = parse(&[("GATEWAY_SESSIONS", "native")]).unwrap();
        assert_eq!(config.effective().sessions, SessionsMode::Passthrough);
    }

    #[test]
    fn the_cache_stays_off_unless_app_mode_is_demo_or_live() {
        for (value, on) in [("demo", true), (" LIVE ", true), ("auto", false), ("", false), ("staging", false)] {
            let config = parse(&[("APP_MODE", value)]).unwrap();
            assert_eq!(config.effective().cache == CacheMode::On, on, "APP_MODE={value:?}");
        }
        assert_eq!(parse(&[]).unwrap().effective().cache, CacheMode::Off, "unset means auto");
    }

    #[test]
    fn limit_rates_parse_and_bad_ones_name_the_variable() {
        let config = parse(&[("GATEWAY_LIMIT_ANSWERS_IP", "5/30"), ("GATEWAY_LIMIT_MINT_IP", "10/3600")]).unwrap();
        assert_eq!(config.limit_settings.ip[0], Rate { count: 5, per: Duration::from_secs(30) });
        assert_eq!(config.limit_settings.mint_ip, Rate { count: 10, per: Duration::from_secs(3600) });
        for bad in ["0/60", "5", "5/0", "x/60", "5/-1"] {
            assert_eq!(parse(&[("GATEWAY_LIMIT_KEYS_SESSION", bad)]).unwrap_err().variable, "GATEWAY_LIMIT_KEYS_SESSION");
        }
    }

    #[test]
    fn a_cache_ttl_above_pythons_is_refused() {
        assert!(parse(&[("GATEWAY_CACHE_TTL_QUOTE", "120")]).is_ok());
        assert_eq!(parse(&[("GATEWAY_CACHE_TTL_QUOTE", "121")]).unwrap_err().variable, "GATEWAY_CACHE_TTL_QUOTE");
        assert_eq!(parse(&[("GATEWAY_CACHE_TTL_FILINGS_FEED", "61")]).unwrap_err().variable, "GATEWAY_CACHE_TTL_FILINGS_FEED");
        assert_eq!(parse(&[("GATEWAY_CACHE_TTL_CALENDAR", "0")]).unwrap().cache_settings.ttl[3], Duration::ZERO);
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

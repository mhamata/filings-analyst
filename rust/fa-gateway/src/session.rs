//! Native `fa_session` cookies, byte-compatible with `api/session.py` (spec decision 2).
//!
//! **Token.** `<32 lowercase hex id>.<first 32 hex chars of HMAC-SHA256(secret, id)>`,
//! where the key is the `SESSION_SECRET` string's UTF-8 bytes (not hex-decoded) and
//! the comparison is constant-time. [`parse_token`] mirrors `parse_token` step for step.
//!
//! **Reading the cookie.** Python reads `request.cookies`, which Starlette 1.6 builds
//! from every `Cookie` header in order, splitting each on `;`, stripping keys and
//! values with `str.strip()` (latin-1 decoded), unquoting with
//! `http.cookies._unquote`, and letting a later `fa_session` overwrite an earlier one.
//! [`session_cookie_value`] does exactly that on the raw bytes, so the gateway and
//! the app always agree on which value a request carries.
//!
//! **Writing the cookie.** The `Set-Cookie` value is Starlette's
//! `set_cookie(..., max_age=2592000, httponly=True, samesite="lax", secure=..., path="/")`
//! byte for byte. `Secure` is computed as `_secure_cookie` computes it behind this
//! gateway: the first `X-Forwarded-Proto` header's first comma-separated value,
//! stripped, equals `https`, or `SESSION_COOKIE_SECURE` is exactly `1`. (Python's
//! `request.url.scheme == "https"` cannot add anything: the gateway listens on plain
//! http, and uvicorn only rewrites the scheme from that same header.)
//!
//! **One session per visitor.** The layer verifies or mints on every path, then
//! rewrites the request's cookies so the app sees exactly one `fa_session`, the
//! verified token. The app therefore never mints a second one, and the response
//! carries at most one session `Set-Cookie`. If the app mints anyway, the two sides
//! disagree on `SESSION_SECRET` (or the app has none and uses a random one); that
//! would give every request a fresh session and silently void the question quota,
//! so the gateway logs an error once and falls back to passthrough for good.
//!
//! **Escape hatch.** With `SESSION_SECRET` unset or `GATEWAY_SESSIONS=passthrough`
//! the layer does nothing: cookies pass through opaquely and Python mints.
//!
//! Tokens, ids and the secret are never logged.

use std::borrow::Cow;
use std::fmt;
use std::sync::atomic::{AtomicBool, Ordering};

use axum::extract::{Request, State};
use axum::middleware::Next;
use axum::response::Response;
use hmac::{Hmac, Mac};
use http::header::{COOKIE, SET_COOKIE};
use http::{HeaderMap, HeaderName, HeaderValue};
use sha2::Sha256;
use subtle::ConstantTimeEq;

use crate::app::AppState;
use crate::client_ip::client_ip;
use crate::config::{Config, SessionsMode};
use crate::limits::MintDecision;
use crate::request_id::RequestId;

pub const COOKIE_NAME: &str = "fa_session";
/// `SESSION_MAX_AGE = 30 * 24 * 3600` (api/session.py).
pub const MAX_AGE_SECONDS: u32 = 30 * 24 * 3600;
pub const SESSION_ID_LENGTH: usize = 32;
pub const SIGNATURE_LENGTH: usize = 32;
const X_FORWARDED_PROTO: HeaderName = HeaderName::from_static("x-forwarded-proto");

/// `_signature`: the first 32 hex characters of HMAC-SHA256(secret, id).
pub fn signature(secret: &[u8], session_id: &str) -> String {
    let mut mac = Hmac::<Sha256>::new_from_slice(secret).expect("HMAC accepts a key of any length");
    mac.update(session_id.as_bytes());
    let mut hex = hex::encode(mac.finalize().into_bytes());
    hex.truncate(SIGNATURE_LENGTH);
    hex
}

/// `session_token`: the cookie value, `<id>.<signature>`.
pub fn session_token(secret: &[u8], session_id: &str) -> String {
    format!("{session_id}.{}", signature(secret, session_id))
}

/// `_valid_session_id`: exactly 32 characters, each in `0123456789abcdef`.
pub fn valid_session_id(value: &[u8]) -> bool {
    value.len() == SESSION_ID_LENGTH && value.iter().all(|byte| matches!(byte, b'0'..=b'9' | b'a'..=b'f'))
}

/// `new_session_id`: `secrets.token_hex(16)`, 128 random bits as lowercase hex.
pub fn new_session_id() -> String {
    let mut bytes = [0u8; 16];
    getrandom::fill(&mut bytes).expect("the operating system provides randomness");
    hex::encode(bytes)
}

/// `parse_token` on a cookie value (latin-1 bytes): the session id, or `None` for
/// anything unsigned, tampered with or malformed.
///
/// One deliberate difference: Python's `hmac.compare_digest` raises `TypeError` when
/// the signature holds a non-ASCII character, which escapes the session middleware as
/// a 500. The gateway rejects such a value and mints a fresh session instead, so the
/// app never sees it.
pub fn parse_token(secret: &[u8], value: &[u8]) -> Option<String> {
    if value.is_empty() {
        return None;
    }
    let dot = value.iter().position(|byte| *byte == b'.')?;
    let (session_id, given) = (&value[..dot], &value[dot + 1..]);
    if !valid_session_id(session_id) {
        return None;
    }
    if !given.is_ascii() {
        return None;
    }
    let session_id = std::str::from_utf8(session_id).ok()?;
    let expected = signature(secret, session_id);
    // Slices of different lengths compare unequal, as compare_digest does.
    bool::from(given.ct_eq(expected.as_bytes())).then(|| session_id.to_owned())
}

/// Python's `str.isspace()` for a latin-1 character (Starlette decodes headers as latin-1).
pub fn is_python_space(byte: u8) -> bool {
    matches!(byte, b'\t' | b'\n' | 0x0b | 0x0c | b'\r' | 0x1c..=0x1f | b' ' | 0x85 | 0xa0)
}

/// Python's `str.strip()` on latin-1 bytes.
pub fn python_strip(bytes: &[u8]) -> &[u8] {
    let start = bytes.iter().position(|byte| !is_python_space(*byte)).unwrap_or(bytes.len());
    let end = bytes.iter().rposition(|byte| !is_python_space(*byte)).map_or(start, |last| last + 1);
    &bytes[start..end]
}

/// `http.cookies._unquote`: a value wrapped in double quotes loses them, and inside it
/// `\ooo` (first digit 0-3) becomes that byte and `\c` becomes `c` (any `c` but newline).
pub fn python_unquote(value: &[u8]) -> Cow<'_, [u8]> {
    if value.len() < 2 || value[0] != b'"' || value[value.len() - 1] != b'"' {
        return Cow::Borrowed(value);
    }
    let inner = &value[1..value.len() - 1];
    let octal = |byte: u8| (b'0'..=b'7').contains(&byte);
    let mut out = Vec::with_capacity(inner.len());
    let mut index = 0;
    while index < inner.len() {
        if inner[index] == b'\\' {
            if index + 4 <= inner.len()
                && (b'0'..=b'3').contains(&inner[index + 1])
                && octal(inner[index + 2])
                && octal(inner[index + 3])
            {
                let digits = &inner[index + 1..index + 4];
                out.push((digits[0] - b'0') * 64 + (digits[1] - b'0') * 8 + (digits[2] - b'0'));
                index += 4;
                continue;
            }
            if index + 1 < inner.len() && inner[index + 1] != b'\n' {
                out.push(inner[index + 1]);
                index += 2;
                continue;
            }
        }
        out.push(inner[index]);
        index += 1;
    }
    Cow::Owned(out)
}

/// Starlette's `cookie_parser` for one chunk: `(key, value)` stripped, or `None` for
/// a chunk Starlette ignores (both empty).
fn cookie_pair(chunk: &[u8]) -> Option<(&[u8], &[u8])> {
    let (key, value) = match chunk.iter().position(|byte| *byte == b'=') {
        Some(equals) => (&chunk[..equals], &chunk[equals + 1..]),
        None => (&b""[..], chunk),
    };
    let (key, value) = (python_strip(key), python_strip(value));
    (!key.is_empty() || !value.is_empty()).then_some((key, value))
}

/// The `fa_session` value Starlette's `request.cookies` holds: the last one across
/// every `Cookie` header, stripped and unquoted.
pub fn session_cookie_value(headers: &HeaderMap) -> Option<Vec<u8>> {
    let mut found = None;
    for header in headers.get_all(COOKIE) {
        for chunk in header.as_bytes().split(|byte| *byte == b';') {
            if let Some((key, value)) = cookie_pair(chunk) {
                if key == COOKIE_NAME.as_bytes() {
                    found = Some(python_unquote(value).into_owned());
                }
            }
        }
    }
    found
}

/// The session id Python would accept for these request headers.
pub fn session_from_headers(secret: &[u8], headers: &HeaderMap) -> Option<String> {
    session_cookie_value(headers).and_then(|value| parse_token(secret, &value))
}

/// `_secure_cookie` as Python computes it behind the gateway (see the module notes).
pub fn cookie_secure(headers: &HeaderMap, secure_setting: bool) -> bool {
    let first = headers.get(X_FORWARDED_PROTO).map(HeaderValue::as_bytes).unwrap_or(b"");
    let proto = first.split(|byte| *byte == b',').next().unwrap_or(b"");
    python_strip(proto) == b"https" || secure_setting
}

/// Starlette's `Set-Cookie` for the session, attribute order and case included.
pub fn set_cookie_value(token: &str, secure: bool) -> String {
    let secure = if secure { "; Secure" } else { "" };
    format!("{COOKIE_NAME}={token}; HttpOnly; Max-Age={MAX_AGE_SECONDS}; Path=/; SameSite=lax{secure}")
}

/// Rewrite the request's cookies so the app reads exactly one `fa_session`: `token`.
/// Every other cookie is kept, in order, in a single `Cookie` header.
pub fn inject_cookie(headers: &mut HeaderMap, token: &str) {
    let mut joined: Vec<u8> = Vec::new();
    for header in headers.get_all(COOKIE) {
        for chunk in header.as_bytes().split(|byte| *byte == b';') {
            let Some((key, _)) = cookie_pair(chunk) else { continue };
            if key == COOKIE_NAME.as_bytes() {
                continue;
            }
            joined.extend_from_slice(python_strip(chunk));
            joined.extend_from_slice(b"; ");
        }
    }
    joined.extend_from_slice(COOKIE_NAME.as_bytes());
    joined.push(b'=');
    joined.extend_from_slice(token.as_bytes());
    headers.remove(COOKIE);
    if let Ok(value) = HeaderValue::from_bytes(&joined) {
        headers.insert(COOKIE, value);
    }
}

/// True when any `Set-Cookie` sets `fa_session`.
pub fn sets_session_cookie(headers: &HeaderMap) -> bool {
    headers.get_all(SET_COOKIE).iter().any(|value| {
        let bytes = value.as_bytes();
        let name = bytes.split(|byte| *byte == b'=').next().unwrap_or(b"");
        python_strip(name) == COOKIE_NAME.as_bytes()
    })
}

/// The verified session of a request, handed to the edge limits.
#[derive(Clone, PartialEq, Eq)]
pub struct Session {
    pub id: String,
    /// The gateway created this session on this request.
    pub minted: bool,
}

impl fmt::Debug for Session {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("Session").field("id", &"[redacted]").field("minted", &self.minted).finish()
    }
}

/// Who owns sessions right now, and the key when the gateway does.
pub struct SessionState {
    secret: Option<Vec<u8>>,
    secure_setting: bool,
    native: AtomicBool,
}

impl fmt::Debug for SessionState {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("SessionState")
            .field("secret_set", &self.secret.is_some())
            .field("secure_setting", &self.secure_setting)
            .field("native", &self.is_native())
            .finish()
    }
}

impl SessionState {
    /// `mode` is the effective mode: native only when a secret is configured.
    pub fn new(config: &Config, mode: SessionsMode) -> Self {
        let secret = config.session_secret.as_ref().map(|secret| secret.expose().as_bytes().to_vec());
        let native = mode == SessionsMode::Native && secret.is_some();
        SessionState { secret, secure_setting: config.session_cookie_secure, native: AtomicBool::new(native) }
    }

    /// True while the gateway verifies and mints.
    pub fn is_native(&self) -> bool {
        self.native.load(Ordering::SeqCst)
    }

    /// Give sessions back to the app for the rest of this process. True the first time.
    fn fall_back_to_passthrough(&self) -> bool {
        self.native.swap(false, Ordering::SeqCst)
    }
}

pub async fn layer(State(state): State<AppState>, mut request: Request, next: Next) -> Response {
    let sessions = state.sessions.clone();
    let secret = match (&sessions.secret, sessions.is_native()) {
        (Some(secret), true) => secret.clone(),
        _ => return next.run(request).await,
    };
    let secure = cookie_secure(request.headers(), sessions.secure_setting);
    let (session_id, set_cookie) = match session_from_headers(&secret, request.headers()) {
        Some(session_id) => (session_id, false),
        None => {
            let ip = client_ip(request.headers(), request.extensions(), state.config.trust_fly_headers);
            match state.limits.admit_mint(&request, ip) {
                MintDecision::Mint => (new_session_id(), true),
                // Over the per-IP cap under enforcement: the app still sees a valid
                // session (so it does not mint one itself), but the visitor gets no cookie.
                MintDecision::Ephemeral => (new_session_id(), false),
                MintDecision::Refuse(response) => return response,
            }
        }
    };
    let token = session_token(&secret, &session_id);
    inject_cookie(request.headers_mut(), &token);
    request.extensions_mut().insert(Session { id: session_id, minted: set_cookie });
    let request_id = request.extensions().get::<RequestId>().cloned();

    let mut response = next.run(request).await;
    if sets_session_cookie(response.headers()) {
        // The app rejected a token signed with the gateway's secret.
        if sessions.fall_back_to_passthrough() {
            tracing::error!(
                target: "fa_gateway::session",
                request_id = request_id.as_ref().map(RequestId::as_str).unwrap_or(""),
                "the app minted a session although the gateway sent a verified one: SESSION_SECRET differs \
                 between the gateway and the app; sessions fall back to passthrough until restart"
            );
        }
        return response;
    }
    if set_cookie {
        if let Ok(value) = HeaderValue::from_str(&set_cookie_value(&token, secure)) {
            response.headers_mut().append(SET_COOKIE, value);
        }
    }
    response
}

#[cfg(test)]
mod tests {
    use super::*;

    const SECRET: &[u8] = b"unit-test-secret";

    fn headers(pairs: &[(&'static str, &[u8])]) -> HeaderMap {
        let mut map = HeaderMap::new();
        for (name, value) in pairs {
            map.append(HeaderName::from_static(name), HeaderValue::from_bytes(value).unwrap());
        }
        map
    }

    #[test]
    fn a_token_is_the_id_a_dot_and_32_hex_characters() {
        let id = "0123456789abcdef0123456789abcdef";
        let token = session_token(SECRET, id);
        assert_eq!(token.len(), 65);
        assert!(token.starts_with("0123456789abcdef0123456789abcdef."));
        assert!(token[33..].bytes().all(|byte| byte.is_ascii_hexdigit() && !byte.is_ascii_uppercase()));
    }

    #[test]
    fn minted_ids_are_32_lowercase_hex_and_distinct() {
        let (one, two) = (new_session_id(), new_session_id());
        assert!(valid_session_id(one.as_bytes()));
        assert_ne!(one, two);
    }

    #[test]
    fn a_valid_token_parses_and_a_tampered_one_does_not() {
        let id = "ffffffffffffffffffffffffffffffff";
        let token = session_token(SECRET, id);
        assert_eq!(parse_token(SECRET, token.as_bytes()).as_deref(), Some(id));
        let mut tampered = token.into_bytes();
        let last = tampered.len() - 1;
        tampered[last] = if tampered[last] == b'0' { b'1' } else { b'0' };
        assert_eq!(parse_token(SECRET, &tampered), None);
    }

    #[test]
    fn a_non_ascii_signature_is_rejected_where_python_raises() {
        let mut value = b"0123456789abcdef0123456789abcdef.".to_vec();
        value.push(0xe9);
        assert_eq!(parse_token(SECRET, &value), None);
    }

    #[test]
    fn the_last_session_cookie_wins_as_in_starlette() {
        let token = session_token(SECRET, "0123456789abcdef0123456789abcdef");
        let first = format!("fa_session={token}");
        let map = headers(&[("cookie", first.as_bytes()), ("cookie", b"fa_session=junk")]);
        assert_eq!(session_from_headers(SECRET, &map), None);
    }

    #[test]
    fn quoted_values_are_unquoted_with_octal_escapes() {
        assert_eq!(&*python_unquote(br#""a\142c""#), b"abc");
        assert_eq!(&*python_unquote(br#""a\"b""#), b"a\"b");
        assert_eq!(&*python_unquote(br#""ab\""#), b"ab\\");
        assert_eq!(&*python_unquote(b"\"x"), b"\"x");
    }

    #[test]
    fn python_strip_removes_latin1_whitespace() {
        assert_eq!(python_strip(b"\xa0 https\t\x85"), b"https");
        assert_eq!(python_strip(b"  "), b"");
    }

    #[test]
    fn injection_leaves_one_session_cookie_and_keeps_the_rest() {
        let mut map = headers(&[("cookie", b"theme=dark; fa_session=old"), ("cookie", b"fa_session=older;lang=en")]);
        inject_cookie(&mut map, "new.token");
        assert_eq!(map.get_all(COOKIE).iter().count(), 1);
        assert_eq!(map.get(COOKIE).unwrap(), "theme=dark; lang=en; fa_session=new.token");
    }

    #[test]
    fn injection_without_cookies_adds_just_the_session() {
        let mut map = HeaderMap::new();
        inject_cookie(&mut map, "t");
        assert_eq!(map.get(COOKIE).unwrap(), "fa_session=t");
    }

    #[test]
    fn secure_follows_the_first_forwarded_proto_value_or_the_setting() {
        assert!(cookie_secure(&headers(&[("x-forwarded-proto", b" https , http")]), false));
        assert!(!cookie_secure(&headers(&[("x-forwarded-proto", b"http"), ("x-forwarded-proto", b"https")]), false));
        assert!(!cookie_secure(&headers(&[("x-forwarded-proto", b"HTTPS")]), false));
        assert!(cookie_secure(&HeaderMap::new(), true));
    }

    #[test]
    fn the_set_cookie_value_matches_starlette() {
        assert_eq!(set_cookie_value("a.b", false), "fa_session=a.b; HttpOnly; Max-Age=2592000; Path=/; SameSite=lax");
        assert!(set_cookie_value("a.b", true).ends_with("; SameSite=lax; Secure"));
    }

    #[test]
    fn a_session_set_cookie_is_recognised_among_others() {
        let map = headers(&[("set-cookie", b"theme=dark; Path=/"), ("set-cookie", b"fa_session=x.y; HttpOnly")]);
        assert!(sets_session_cookie(&map));
        assert!(!sets_session_cookie(&headers(&[("set-cookie", b"fa_session_old=x")])));
    }

    #[test]
    fn debug_output_never_shows_the_id() {
        let session = Session { id: "0123456789abcdef0123456789abcdef".into(), minted: true };
        assert!(!format!("{session:?}").contains("0123"));
    }
}

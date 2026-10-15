//! Header rules for a request crossing the gateway (inventory sections 1.9, 5 #13, 6).
//!
//! * Hop-by-hop headers are removed in both directions: `Connection` and every header
//!   it names, `Keep-Alive`, `TE`, `Trailer`, `Transfer-Encoding`, `Upgrade` and any
//!   `Proxy-*`. hyper re-frames the body itself.
//! * `Host` is preserved, so FastAPI's trailing-slash redirects keep pointing at the
//!   visitor's host.
//! * `X-Forwarded-For` gains the socket peer; `X-Forwarded-Proto` and `-Host` are set
//!   only when absent. Fly's proxy already sends `X-Forwarded-Proto: https`, and
//!   api/session.py reads its first value for the cookie's `Secure` flag, so an
//!   existing value must survive.

use std::net::IpAddr;

use http::header::{CONNECTION, HOST};
use http::{HeaderMap, HeaderName, HeaderValue, Uri};

pub const X_FORWARDED_FOR: HeaderName = HeaderName::from_static("x-forwarded-for");
pub const X_FORWARDED_PROTO: HeaderName = HeaderName::from_static("x-forwarded-proto");
pub const X_FORWARDED_HOST: HeaderName = HeaderName::from_static("x-forwarded-host");

/// Headers that describe one connection, not the message.
pub fn is_hop_by_hop(name: &HeaderName) -> bool {
    matches!(
        name.as_str(),
        "connection" | "keep-alive" | "te" | "trailer" | "transfer-encoding" | "upgrade"
    ) || name.as_str().starts_with("proxy-")
}

/// Remove hop-by-hop headers, including those listed in `Connection`. `Host` is never
/// removed, even if a client lists it.
pub fn strip_hop_by_hop(headers: &mut HeaderMap) {
    let listed: Vec<HeaderName> = headers
        .get_all(CONNECTION)
        .iter()
        .filter_map(|value| value.to_str().ok())
        .flat_map(|value| value.split(','))
        .filter_map(|token| HeaderName::from_bytes(token.trim().as_bytes()).ok())
        .filter(|name| name != HOST)
        .collect();
    for name in listed {
        headers.remove(&name);
    }
    let hop: Vec<HeaderName> = headers.keys().filter(|name| is_hop_by_hop(name)).cloned().collect();
    for name in hop {
        headers.remove(&name);
    }
}

/// The visitor's host: the `Host` header, or the HTTP/2 `:authority`.
pub fn effective_host(headers: &HeaderMap, uri: &Uri) -> Option<HeaderValue> {
    headers
        .get(HOST)
        .cloned()
        .or_else(|| uri.authority().and_then(|authority| HeaderValue::from_str(authority.as_str()).ok()))
}

/// Set `X-Forwarded-*` for the upstream. `peer` is the socket address the request
/// arrived from (Fly's proxy in production).
pub fn apply_forwarded(headers: &mut HeaderMap, host: Option<&HeaderValue>, peer: Option<IpAddr>) {
    if let Some(peer) = peer {
        let mut chain: Vec<u8> = Vec::new();
        for value in headers.get_all(&X_FORWARDED_FOR) {
            if !chain.is_empty() {
                chain.extend_from_slice(b", ");
            }
            chain.extend_from_slice(value.as_bytes());
        }
        if !chain.is_empty() {
            chain.extend_from_slice(b", ");
        }
        chain.extend_from_slice(peer.to_canonical().to_string().as_bytes());
        if let Ok(value) = HeaderValue::from_bytes(&chain) {
            headers.insert(X_FORWARDED_FOR, value);
        }
    }
    if !headers.contains_key(&X_FORWARDED_PROTO) {
        // The gateway listens on plain http; TLS ends at Fly's edge, which sets the header.
        headers.insert(X_FORWARDED_PROTO, HeaderValue::from_static("http"));
    }
    if !headers.contains_key(&X_FORWARDED_HOST) {
        if let Some(host) = host {
            headers.insert(X_FORWARDED_HOST, host.clone());
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn headers(pairs: &[(&'static str, &'static str)]) -> HeaderMap {
        let mut map = HeaderMap::new();
        for (name, value) in pairs {
            map.append(HeaderName::from_static(name), HeaderValue::from_static(value));
        }
        map
    }

    #[test]
    fn standard_hop_by_hop_headers_are_removed() {
        let mut map = headers(&[
            ("connection", "keep-alive"),
            ("keep-alive", "timeout=5"),
            ("transfer-encoding", "chunked"),
            ("te", "trailers"),
            ("trailer", "x-checksum"),
            ("upgrade", "h2c"),
            ("proxy-authorization", "Basic eA=="),
            ("proxy-connection", "keep-alive"),
            ("content-type", "text/event-stream; charset=utf-8"),
            ("cache-control", "no-cache, no-transform"),
            ("x-accel-buffering", "no"),
        ]);
        strip_hop_by_hop(&mut map);
        let mut left: Vec<&str> = map.keys().map(|name| name.as_str()).collect();
        left.sort();
        assert_eq!(left, ["cache-control", "content-type", "x-accel-buffering"]);
    }

    #[test]
    fn headers_named_in_connection_are_removed() {
        let mut map = headers(&[("connection", "close, X-Hop"), ("x-hop", "1"), ("x-keep", "1")]);
        strip_hop_by_hop(&mut map);
        assert!(map.get("x-hop").is_none());
        assert_eq!(map.get("x-keep").unwrap(), "1");
    }

    #[test]
    fn host_survives_being_listed_in_connection() {
        let mut map = headers(&[("connection", "host"), ("host", "filings.example")]);
        strip_hop_by_hop(&mut map);
        assert_eq!(map.get(HOST).unwrap(), "filings.example");
    }

    #[test]
    fn forwarded_for_appends_the_peer_to_an_existing_chain() {
        let mut map = headers(&[("x-forwarded-for", "203.0.113.7")]);
        apply_forwarded(&mut map, None, Some("10.0.0.2".parse().unwrap()));
        assert_eq!(map.get(X_FORWARDED_FOR).unwrap(), "203.0.113.7, 10.0.0.2");
    }

    #[test]
    fn repeated_forwarded_for_headers_are_joined_in_order() {
        let mut map = headers(&[("x-forwarded-for", "203.0.113.7"), ("x-forwarded-for", "198.51.100.1")]);
        apply_forwarded(&mut map, None, Some("10.0.0.2".parse().unwrap()));
        assert_eq!(map.get_all(X_FORWARDED_FOR).iter().count(), 1);
        assert_eq!(map.get(X_FORWARDED_FOR).unwrap(), "203.0.113.7, 198.51.100.1, 10.0.0.2");
    }

    #[test]
    fn ipv4_mapped_peers_are_written_as_ipv4() {
        let mut map = HeaderMap::new();
        apply_forwarded(&mut map, None, Some("::ffff:192.0.2.1".parse().unwrap()));
        assert_eq!(map.get(X_FORWARDED_FOR).unwrap(), "192.0.2.1");
    }

    #[test]
    fn an_existing_forwarded_proto_is_kept_for_the_secure_cookie_flag() {
        let mut map = headers(&[("x-forwarded-proto", "https")]);
        apply_forwarded(&mut map, None, None);
        assert_eq!(map.get(X_FORWARDED_PROTO).unwrap(), "https");
    }

    #[test]
    fn missing_forwarded_proto_and_host_are_filled_in() {
        let mut map = HeaderMap::new();
        apply_forwarded(&mut map, Some(&HeaderValue::from_static("filings.example")), None);
        assert_eq!(map.get(X_FORWARDED_PROTO).unwrap(), "http");
        assert_eq!(map.get(X_FORWARDED_HOST).unwrap(), "filings.example");
    }

    #[test]
    fn the_http2_authority_stands_in_for_a_missing_host() {
        let uri: Uri = "http://filings.example:8443/api/runtime".parse().unwrap();
        assert_eq!(effective_host(&HeaderMap::new(), &uri).unwrap(), "filings.example:8443");
    }
}

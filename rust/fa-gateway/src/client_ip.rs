//! Which client a request comes from, for the edge limits (spec decision 3).
//!
//! The socket peer is used unless `GATEWAY_TRUST_FLY_HEADERS=1`, in which case a
//! well-formed `Fly-Client-IP` wins. Trust it only when the gateway is reachable
//! solely through Fly's proxy: anyone who can reach the listener directly can write
//! that header. IPv6 clients are bucketed by their /64, because one subscriber
//! usually holds a whole /64 and can rotate addresses inside it at will.

use std::net::{IpAddr, SocketAddr};

use axum::extract::ConnectInfo;
use http::{Extensions, HeaderMap, HeaderName};

pub const FLY_CLIENT_IP: HeaderName = HeaderName::from_static("fly-client-ip");

/// The client address for limits: `Fly-Client-IP` when trusted and parsable, else the
/// socket peer. IPv4-mapped IPv6 addresses are reported as IPv4.
pub fn client_ip(headers: &HeaderMap, extensions: &Extensions, trust_fly_headers: bool) -> Option<IpAddr> {
    if trust_fly_headers {
        let from_fly = headers
            .get(&FLY_CLIENT_IP)
            .and_then(|value| value.to_str().ok())
            .and_then(|text| text.trim().parse::<IpAddr>().ok());
        if let Some(address) = from_fly {
            return Some(address.to_canonical());
        }
    }
    extensions.get::<ConnectInfo<SocketAddr>>().map(|info| info.0.ip().to_canonical())
}

/// The bucket an address belongs to: the whole IPv4 address, or the IPv6 /64.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum IpKey {
    V4(u32),
    V6Prefix(u64),
}

pub fn ip_key(address: IpAddr) -> IpKey {
    match address.to_canonical() {
        IpAddr::V4(v4) => IpKey::V4(u32::from(v4)),
        IpAddr::V6(v6) => IpKey::V6Prefix((u128::from(v6) >> 64) as u64),
    }
}

impl IpKey {
    pub fn to_bytes(self) -> Vec<u8> {
        match self {
            IpKey::V4(value) => [b"4".as_slice(), &value.to_be_bytes()].concat(),
            IpKey::V6Prefix(value) => [b"6".as_slice(), &value.to_be_bytes()].concat(),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use http::HeaderValue;

    fn with_peer(peer: &str) -> Extensions {
        let mut extensions = Extensions::new();
        extensions.insert(ConnectInfo(peer.parse::<SocketAddr>().unwrap()));
        extensions
    }

    fn fly(value: &'static str) -> HeaderMap {
        let mut headers = HeaderMap::new();
        headers.insert(FLY_CLIENT_IP, HeaderValue::from_static(value));
        headers
    }

    #[test]
    fn the_fly_header_is_ignored_unless_trusted() {
        let ip = client_ip(&fly("203.0.113.9"), &with_peer("10.0.0.2:5000"), false);
        assert_eq!(ip, Some("10.0.0.2".parse().unwrap()));
    }

    #[test]
    fn a_trusted_fly_header_wins_over_the_peer() {
        let ip = client_ip(&fly(" 203.0.113.9 "), &with_peer("10.0.0.2:5000"), true);
        assert_eq!(ip, Some("203.0.113.9".parse().unwrap()));
    }

    #[test]
    fn a_malformed_fly_header_falls_back_to_the_peer() {
        let ip = client_ip(&fly("203.0.113.9, 10.0.0.1"), &with_peer("10.0.0.2:5000"), true);
        assert_eq!(ip, Some("10.0.0.2".parse().unwrap()));
    }

    #[test]
    fn ipv6_addresses_in_one_slash_64_share_a_key() {
        let one = ip_key("2001:db8:1:2::1".parse().unwrap());
        let two = ip_key("2001:db8:1:2:ffff:ffff:ffff:ffff".parse().unwrap());
        let other = ip_key("2001:db8:1:3::1".parse().unwrap());
        assert_eq!(one, two);
        assert_ne!(one, other);
    }

    #[test]
    fn ipv4_mapped_addresses_key_as_ipv4() {
        assert_eq!(ip_key("::ffff:192.0.2.1".parse().unwrap()), ip_key("192.0.2.1".parse().unwrap()));
    }
}

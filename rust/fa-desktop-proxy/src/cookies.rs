//! Session cookies for the local origin (D6.3).
//!
//! The upstream sets its cookies for its own host and, in production, with
//! `Secure`. The webview talks plain HTTP to `127.0.0.1`, so [`rewrite_set_cookie`]
//! drops `Domain` and `Secure` and keeps every other attribute. The newest
//! `fa_session` and `fa_owner` values are kept in memory only, so the notifier can
//! poll as the same visitor. Nothing here touches the disk.

use std::sync::{Arc, RwLock};

/// The cookies the notifier needs, by name.
pub const TRACKED: [&str; 2] = ["fa_session", "fa_owner"];

#[derive(Clone, Default, Debug)]
pub struct SessionCookies {
    inner: Arc<RwLock<Vec<(String, String)>>>,
}

impl SessionCookies {
    pub fn new() -> Self {
        Self::default()
    }

    /// Remember a tracked cookie; an empty value forgets it.
    pub fn set(&self, name: &str, value: &str) {
        if !TRACKED.contains(&name) {
            return;
        }
        let mut jar = self.inner.write().expect("cookie lock");
        jar.retain(|(existing, _)| existing != name);
        if !value.is_empty() {
            jar.push((name.to_owned(), value.to_owned()));
        }
    }

    pub fn get(&self, name: &str) -> Option<String> {
        let jar = self.inner.read().expect("cookie lock");
        jar.iter()
            .find(|(existing, _)| existing == name)
            .map(|(_, value)| value.clone())
    }

    /// The owner cookie; without it the notifier stays idle.
    pub fn owner(&self) -> Option<String> {
        self.get("fa_owner")
    }

    /// A `Cookie` header with the tracked cookies, if any are known.
    pub fn cookie_header(&self) -> Option<String> {
        let jar = self.inner.read().expect("cookie lock");
        if jar.is_empty() {
            return None;
        }
        Some(
            jar.iter()
                .map(|(name, value)| format!("{name}={value}"))
                .collect::<Vec<_>>()
                .join("; "),
        )
    }

    /// Learn tracked values from a request's `Cookie` header (the webview's own jar).
    pub fn observe_request(&self, header: &str) {
        for pair in header.split(';') {
            if let Some((name, value)) = pair.trim().split_once('=') {
                if TRACKED.contains(&name.trim()) {
                    self.set(name.trim(), value.trim());
                }
            }
        }
    }

    /// Learn from an upstream `Set-Cookie`; `Max-Age=0` or an empty value forgets.
    pub fn observe_set_cookie(&self, header: &str) {
        let mut parts = header.split(';');
        let Some((name, value)) = parts.next().and_then(|first| first.trim().split_once('='))
        else {
            return;
        };
        let expired = parts.any(|attribute| {
            let attribute = attribute.trim().to_ascii_lowercase();
            attribute == "max-age=0" || attribute.starts_with("max-age=-")
        });
        self.set(name.trim(), if expired { "" } else { value.trim() });
    }
}

/// Rewrite an upstream `Set-Cookie` for `http://127.0.0.1:<port>`: drop `Domain` and
/// `Secure`; keep `HttpOnly`, `SameSite`, `Path`, `Max-Age`, `Expires` and the rest.
pub fn rewrite_set_cookie(header: &str) -> String {
    let mut parts = header.split(';');
    let mut out = vec![parts.next().unwrap_or("").trim().to_owned()];
    for attribute in parts {
        let trimmed = attribute.trim();
        let name = trimmed
            .split('=')
            .next()
            .unwrap_or("")
            .trim()
            .to_ascii_lowercase();
        if name == "domain" || name == "secure" || trimmed.is_empty() {
            continue;
        }
        out.push(trimmed.to_owned());
    }
    out.join("; ")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rewrite_drops_domain_and_secure_only() {
        let rewritten = rewrite_set_cookie(
            "fa_session=abc.def; Domain=filings-analyst.fly.dev; Path=/; Max-Age=2592000; Expires=Wed, 21 Oct 2026 07:28:00 GMT; HttpOnly; Secure; SameSite=Lax",
        );
        assert_eq!(
            rewritten,
            "fa_session=abc.def; Path=/; Max-Age=2592000; Expires=Wed, 21 Oct 2026 07:28:00 GMT; HttpOnly; SameSite=Lax"
        );
    }

    #[test]
    fn jar_tracks_only_session_and_owner() {
        let jar = SessionCookies::new();
        jar.observe_request("theme=dark; fa_session=s1; fa_owner=o1");
        assert_eq!(
            jar.cookie_header().as_deref(),
            Some("fa_session=s1; fa_owner=o1")
        );
        jar.observe_set_cookie("fa_owner=; Max-Age=0; Path=/");
        assert_eq!(jar.owner(), None);
        jar.observe_set_cookie("fa_owner=o2; Path=/; HttpOnly");
        assert_eq!(jar.owner().as_deref(), Some("o2"));
    }
}

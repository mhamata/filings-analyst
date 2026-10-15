//! Which `GET` routes the desktop cache may keep (D6.4).
//!
//! Every `GET` route in the API's OpenAPI document is listed here with a decision,
//! so a new route is uncached until someone classifies it (the test in
//! `tests/routes.rs` fails on an unlisted route). Only read-only routes whose answer
//! does not depend on the session, the owner or a key are cached. A route the table
//! does not know, and anything under [`NEVER_PREFIXES`], is never cached.
//!
//! `/api/runtime` is [`Decision::OfflineOnly`] (D6.4 amendment, 2026-10-15): the web
//! app renders nothing until it succeeds, so its last `200` is stored and served
//! only when the upstream is unreachable, never as an online cache hit.

/// A cache decision for one OpenAPI path template.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Decision {
    /// Read-only and session-independent: cached, served offline.
    Cache,
    /// Never cached, with the reason.
    Never(&'static str),
    /// Stored, but served only under the offline conditions (connect error,
    /// timeout, upstream 502/503/504) and never as an online cache hit.
    OfflineOnly(&'static str),
}

use Decision::{Cache, Never, OfflineOnly};

/// Classification of every `GET` route in `web/openapi.json` (2026-10-15, after the
/// phase 7 work and phase 8 alert routes landed).
pub const GET_ROUTES: &[(&str, Decision)] = &[
    (
        "/api/alerts/inbox",
        Never("alerts: owner-scoped, and the notifier must see them live"),
    ),
    ("/api/alerts/rules", Never("alerts: owner-scoped")),
    (
        "/api/alerts/rules/{rule_id}/changes",
        Never("alerts: owner-scoped"),
    ),
    ("/api/alerts/watchlists", Never("alerts: owner-scoped")),
    (
        "/api/alerts/watchlists/{watchlist_id}",
        Never("alerts: owner-scoped"),
    ),
    (
        "/api/status",
        Never("status page: must reflect the live service"),
    ),
    (
        "/api/work/export/investigations",
        Never("work: owner-scoped, served no-store"),
    ),
    (
        "/api/work/owner",
        Never("work: owner-scoped, served no-store"),
    ),
    (
        "/api/work/records",
        Never("work: owner-scoped, served no-store"),
    ),
    (
        "/api/work/records/{record_id}",
        Never("work: owner-scoped, served no-store"),
    ),
    (
        "/api/work/records/{record_id}/export",
        Never("work: owner-scoped, served no-store"),
    ),
    ("/api/calendar", Cache),
    ("/api/calendar/earnings/reported", Cache),
    ("/api/calendar/economic/mentions", Cache),
    ("/api/calendar/economic/releases", Cache),
    (
        "/api/calendar/economic/sources/{capture_id}",
        Never("retained source captures are served private, no-store"),
    ),
    (
        "/api/calendar/economic/sources/{capture_id}/original",
        Never("exact original downloads are served private, no-store"),
    ),
    ("/api/companies/ingested", Cache),
    ("/api/companies/{ticker}", Cache),
    ("/api/companies/{ticker}/activity/{kind}", Cache),
    ("/api/companies/{ticker}/changes", Cache),
    ("/api/companies/{ticker}/coverage", Cache),
    ("/api/companies/{ticker}/disclosures", Cache),
    ("/api/companies/{ticker}/filings", Cache),
    ("/api/companies/{ticker}/financials", Cache),
    ("/api/companies/{ticker}/metrics", Cache),
    ("/api/companies/{ticker}/metrics/{metric}", Cache),
    ("/api/companies/{ticker}/overview", Cache),
    ("/api/companies/{ticker}/ownership", Cache),
    ("/api/companies/{ticker}/valuation-performance", Cache),
    ("/api/documents/{ticker}/latest", Cache),
    ("/api/documents/{ticker}/{accession}", Cache),
    ("/api/documents/{ticker}/{accession}/find", Cache),
    ("/api/filings/recent", Cache),
    ("/api/grid", Cache),
    (
        "/api/health/live",
        Never("health probe: must reflect the live upstream"),
    ),
    (
        "/api/health/ready",
        Never("health probe: must reflect the live upstream"),
    ),
    ("/api/market/{ticker}/bars", Cache),
    ("/api/market/{ticker}/history", Cache),
    ("/api/market/{ticker}/quote", Cache),
    ("/api/market/{ticker}/stats", Cache),
    (
        "/api/runtime",
        OfflineOnly(
            "runtime: server mode and availability only; the web renders nothing without it",
        ),
    ),
    ("/api/search", Cache),
    ("/api/symbols", Cache),
    ("/api/watchlist", Cache),
    ("/api/watchlist/feed", Cache),
];

/// Families that are never cached whatever the table says: answers, keys, work,
/// alerts (D6.4), plus the console and health probes. Runtime is offline-only.
pub const NEVER_PREFIXES: &[&str] = &[
    "/api/answers",
    "/api/keys",
    "/api/work",
    "/api/alerts",
    "/api/console",
    "/api/health",
];

/// Does `template` (with `{name}` placeholders) match `path` segment by segment?
pub fn template_matches(template: &str, path: &str) -> bool {
    let mut template_segments = template.split('/');
    let mut path_segments = path.split('/');
    loop {
        match (template_segments.next(), path_segments.next()) {
            (None, None) => return true,
            (Some(t), Some(p)) => {
                let placeholder = t.starts_with('{') && t.ends_with('}');
                if placeholder {
                    if p.is_empty() {
                        return false;
                    }
                } else if t != p {
                    return false;
                }
            }
            _ => return false,
        }
    }
}

/// The decision for a request path: the most specific matching template (fewest
/// placeholders) wins; an unknown path is never cached.
pub fn decision_for(path: &str) -> Decision {
    if NEVER_PREFIXES
        .iter()
        .any(|prefix| path == *prefix || path.starts_with(&format!("{prefix}/")))
    {
        return Never("never-cached family");
    }
    GET_ROUTES
        .iter()
        .filter(|(template, _)| template_matches(template, path))
        .min_by_key(|(template, _)| template.matches('{').count())
        .map(|(_, decision)| *decision)
        .unwrap_or(Never("not classified"))
}

/// May a `GET` to `path` be cached?
pub fn is_cacheable(path: &str) -> bool {
    decision_for(path) == Cache
}

/// Is `path` stored for offline use only (never served while the upstream answers)?
pub fn is_offline_only(path: &str) -> bool {
    matches!(decision_for(path), OfflineOnly(_))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn literal_routes_beat_placeholders() {
        assert!(template_matches(
            "/api/companies/{ticker}",
            "/api/companies/ingested"
        ));
        assert_eq!(decision_for("/api/companies/ingested"), Cache);
        assert!(is_cacheable("/api/companies/AAPL/filings"));
        assert!(!is_cacheable("/api/calendar/economic/sources/abc/original"));
        assert!(!is_cacheable("/api/companies/AAPL/ingest"));
        assert!(!is_cacheable("/api/alerts/inbox"));
        assert!(!is_cacheable("/api/runtime"));
        assert!(is_offline_only("/api/runtime"));
        assert!(!is_offline_only("/api/runtime/extra"));
        assert!(!is_offline_only("/api/symbols"));
        assert!(!is_cacheable("/api/companies//filings"));
    }
}

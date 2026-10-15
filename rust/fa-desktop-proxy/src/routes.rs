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
/// phase 7 work, phase 8 alert and phase 9 team-space routes landed). Team-space
/// routes are never cached: a revoked member must lose access on the next request.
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
    (
        "/api/alerts/spaces/{space_id}/rules",
        Never("team space: membership is re-checked on every request"),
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
    (
        "/api/work/spaces",
        Never("team space: membership is re-checked on every request"),
    ),
    (
        "/api/work/spaces/{space_id}",
        Never("team space: membership is re-checked on every request"),
    ),
    (
        "/api/work/spaces/{space_id}/events",
        Never("team space: membership is re-checked on every request"),
    ),
    (
        "/api/work/spaces/{space_id}/invites",
        Never("team space: membership is re-checked on every request"),
    ),
    (
        "/api/work/spaces/{space_id}/items",
        Never("team space: membership is re-checked on every request"),
    ),
    (
        "/api/work/spaces/{space_id}/items/{item_id}",
        Never("team space: membership is re-checked on every request"),
    ),
    (
        "/api/work/spaces/{space_id}/items/{item_id}/export",
        Never("team space: membership is re-checked on every request"),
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

/// The path an `/api` request is classified by, or `None` when it must be refused
/// with `400` and never forwarded (S3 security review, finding 7).
///
/// The upstream routes a normalised and percent-decoded path: reqwest's URL parser
/// removes dot segments (including `%2e` forms) and uvicorn decodes `%2F` before
/// Starlette matches a route. So a path is refused when it holds a backslash, an
/// encoded `/`, `\`, `.` or `%` (the last catches double encoding), a decoded
/// control character, or a segment that ends in `.` (covers `.`, `..` and trailing
/// dots). What is left decodes without changing its segments, and the decoded path
/// is the one the cache table is matched against.
pub fn normalised_api_path(raw: &str) -> Option<String> {
    let lower = raw.to_ascii_lowercase();
    if raw.contains('\\')
        || ["%2f", "%5c", "%2e", "%25"]
            .iter()
            .any(|encoded| lower.contains(encoded))
    {
        return None;
    }
    let decoded = percent_decode(raw)?;
    if decoded.chars().any(|c| c.is_control() || c == '\\') {
        return None;
    }
    if decoded.split('/').any(|segment| segment.ends_with('.')) {
        return None;
    }
    Some(decoded)
}

/// Decode `%XX` escapes once; a malformed escape or invalid UTF-8 gives `None`.
fn percent_decode(raw: &str) -> Option<String> {
    let bytes = raw.as_bytes();
    let mut out = Vec::with_capacity(bytes.len());
    let mut index = 0;
    while index < bytes.len() {
        if bytes[index] != b'%' {
            out.push(bytes[index]);
            index += 1;
            continue;
        }
        let high = (*bytes.get(index + 1)? as char).to_digit(16)?;
        let low = (*bytes.get(index + 2)? as char).to_digit(16)?;
        out.push((high * 16 + low) as u8);
        index += 3;
    }
    String::from_utf8(out).ok()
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

    #[test]
    fn the_review_path_is_refused_rather_than_classified_as_a_document() {
        assert_eq!(
            decision_for("/api/documents/%2e%2e/work%2Fowner"),
            Cache,
            "the raw path matches the document template, which is why it must be refused"
        );
        assert_eq!(
            normalised_api_path("/api/documents/%2e%2e/work%2Fowner"),
            None
        );
        assert_eq!(normalised_api_path("/api/documents/%252e%252e/x"), None);
        assert_eq!(normalised_api_path("/api/documents/a/%2E"), None);
        assert_eq!(normalised_api_path("/api/companies/AAPL./filings"), None);
        assert_eq!(normalised_api_path("/api/companies/AAPL\\x"), None);
        assert_eq!(normalised_api_path("/api/companies/AAPL%zz"), None);
        assert_eq!(normalised_api_path("/api/companies/AAPL%ff"), None);
    }

    #[test]
    fn classification_uses_the_decoded_path() {
        let decoded = normalised_api_path("/api/%61lerts/inbox").unwrap();
        assert_eq!(decoded, "/api/alerts/inbox");
        assert!(!is_cacheable(&decoded));
        let decoded = normalised_api_path("/api/companies/BRK.B/%66ilings").unwrap();
        assert_eq!(decoded, "/api/companies/BRK.B/filings");
        assert!(is_cacheable(&decoded));
    }

    #[test]
    fn team_space_routes_are_never_cached() {
        let space = "/api/work/spaces/0b9a7c1e-55d4-4c47-8f0e-2b0c9d1e3f4a";
        let item = "items/5d1c2b3a-4e5f-4a6b-8c7d-9e0f1a2b3c4d";
        for path in [
            "/api/work/spaces".to_string(),
            space.to_string(),
            format!("{space}/events"),
            format!("{space}/invites"),
            format!("{space}/items"),
            format!("{space}/{item}"),
            format!("{space}/{item}/export"),
            "/api/alerts/spaces/0b9a7c1e-55d4-4c47-8f0e-2b0c9d1e3f4a/rules".to_string(),
        ] {
            assert!(!is_cacheable(&path), "{path} must never be cached");
            assert!(
                !is_offline_only(&path),
                "{path} must never be served offline"
            );
            assert!(
                matches!(decision_for(&path), Never(_)),
                "{path} is classified Never"
            );
        }
    }
}

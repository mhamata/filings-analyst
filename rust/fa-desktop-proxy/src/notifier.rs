//! The alert notifier (D6.5).
//!
//! While the app runs, poll `GET /api/alerts/inbox?status=unseen` with the visitor's
//! in-memory cookies. Each alert not notified before (in memory, and in the cache
//! database's `notified` table across runs) goes to the `show` callback, which the
//! Tauri app wires to `tauri-plugin-notification`. After a notification is shown,
//! `POST /api/alerts/events/{id}/shown` with `{"channel": "os"}` and the CSRF header.
//! No owner cookie, or a `404` (the alert routes are phase 8 and may not exist
//! upstream yet), leaves the notifier idle.
//!
//! The inbox shape is phase 8 D8.4 (docs/monitoring/PHASE-8-SPEC.md):
//! `{events: [{event_id, ticker, title, body, ...}]}`, with `title` and `body` shown
//! as plain text. It is read tolerantly: a bare array, `items` or `alerts` instead of
//! `events`, `id` instead of `event_id` (string or number), and `headline`,
//! `summary`, `detail` or `message` as fallbacks for the text. A `401` (no owner
//! upstream) is treated like a missing owner cookie.

use std::collections::HashSet;
use std::sync::Arc;
use std::time::Duration;

use serde_json::Value;

use crate::cache::Cache;
use crate::cookies::SessionCookies;

pub const INBOX_PATH: &str = "/api/alerts/inbox?status=unseen";
pub const POLL_INTERVAL: Duration = Duration::from_secs(60);
const CSRF_HEADER: (&str, &str) = ("X-Requested-With", "filings-analyst");

/// One alert to show.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Alert {
    pub id: String,
    pub title: String,
    pub body: String,
    pub ticker: Option<String>,
}

impl Alert {
    /// Where a click on this alert should take the window.
    pub fn path(&self) -> String {
        format!("/terminal?alert={}", encode_component(&self.id))
    }
}

/// What one poll did.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum PollOutcome {
    /// No `fa_owner` cookie yet: nothing to poll as.
    NoOwner,
    /// The upstream has no alert inbox (`404`).
    NotAvailable,
    /// The inbox answered; these ids were notified now.
    Notified(Vec<String>),
    /// The inbox could not be read (network, status, or JSON).
    Failed(String),
}

/// Show one alert; an `Err` means it was not shown (permission denied, plugin error),
/// so it is not reported as shown upstream.
pub type ShowFn = dyn Fn(&Alert) -> Result<(), String> + Send + Sync;

pub struct Notifier {
    client: reqwest::Client,
    upstream: String,
    cookies: SessionCookies,
    cache: Option<Cache>,
    seen: HashSet<String>,
}

impl Notifier {
    pub fn new(upstream: &str, cookies: SessionCookies, cache: Option<Cache>) -> Self {
        Notifier {
            client: crate::upstream_client(Duration::from_secs(5)),
            upstream: upstream.trim_end_matches('/').to_owned(),
            cookies,
            cache,
            seen: HashSet::new(),
        }
    }

    /// One poll of the inbox.
    pub async fn poll_once(&mut self, show: &ShowFn) -> PollOutcome {
        if self.cookies.owner().is_none() {
            return PollOutcome::NoOwner;
        }
        let Some(cookie) = self.cookies.cookie_header() else {
            return PollOutcome::NoOwner;
        };
        let response = match self
            .client
            .get(format!("{}{}", self.upstream, INBOX_PATH))
            .header("Cookie", &cookie)
            .header("Accept", "application/json")
            .timeout(Duration::from_secs(20))
            .send()
            .await
        {
            Ok(response) => response,
            Err(error) => return PollOutcome::Failed(error.to_string()),
        };
        if response.status() == reqwest::StatusCode::NOT_FOUND {
            return PollOutcome::NotAvailable;
        }
        if response.status() == reqwest::StatusCode::UNAUTHORIZED {
            return PollOutcome::NoOwner;
        }
        if !response.status().is_success() {
            return PollOutcome::Failed(format!("inbox answered {}", response.status()));
        }
        let value: Value = match response
            .bytes()
            .await
            .map_err(|e| e.to_string())
            .and_then(|bytes| serde_json::from_slice(&bytes).map_err(|e| e.to_string()))
        {
            Ok(value) => value,
            Err(error) => return PollOutcome::Failed(error),
        };
        let mut notified = Vec::new();
        for alert in parse_inbox(&value) {
            if self.seen.contains(&alert.id) {
                continue;
            }
            self.seen.insert(alert.id.clone());
            if self
                .cache
                .as_ref()
                .is_some_and(|cache| cache.was_notified(&alert.id))
            {
                continue;
            }
            if let Err(error) = show(&alert) {
                tracing::warn!(target: "fa_desktop_proxy::notifier", id = %alert.id, %error, "notification not shown");
                continue;
            }
            if let Some(cache) = &self.cache {
                cache.mark_notified(&alert.id);
            }
            self.report_shown(&alert.id, &cookie).await;
            notified.push(alert.id);
        }
        PollOutcome::Notified(notified)
    }

    async fn report_shown(&self, id: &str, cookie: &str) {
        let url = format!(
            "{}/api/alerts/events/{}/shown",
            self.upstream,
            encode_component(id)
        );
        let sent = self
            .client
            .post(url)
            .header("Cookie", cookie)
            .header(CSRF_HEADER.0, CSRF_HEADER.1)
            .header("Content-Type", "application/json")
            .body(r#"{"channel":"os"}"#)
            .timeout(Duration::from_secs(20))
            .send()
            .await;
        if let Err(error) = sent.and_then(|response| response.error_for_status()) {
            tracing::warn!(target: "fa_desktop_proxy::notifier", %id, %error, "could not record the alert as shown");
        }
    }

    /// Poll forever at `interval`.
    pub async fn run(mut self, interval: Duration, show: Arc<ShowFn>) {
        loop {
            let outcome = self.poll_once(show.as_ref()).await;
            tracing::debug!(target: "fa_desktop_proxy::notifier", ?outcome, "alert poll");
            tokio::time::sleep(interval).await;
        }
    }
}

/// Read alerts from an inbox document (see the module docs for the accepted shapes).
pub fn parse_inbox(value: &Value) -> Vec<Alert> {
    let items = match value {
        Value::Array(items) => items.as_slice(),
        Value::Object(map) => ["events", "items", "alerts"]
            .iter()
            .find_map(|name| map.get(*name).and_then(Value::as_array))
            .map(Vec::as_slice)
            .unwrap_or(&[]),
        _ => &[],
    };
    let text = |item: &Value, names: &[&str]| {
        names
            .iter()
            .find_map(|name| item.get(*name).and_then(Value::as_str))
            .map(str::to_owned)
    };
    items
        .iter()
        .filter_map(|item| {
            let id = match item.get("event_id").or_else(|| item.get("id"))? {
                Value::String(id) if !id.is_empty() => id.clone(),
                Value::Number(id) => id.to_string(),
                _ => return None,
            };
            let ticker = text(item, &["ticker"]);
            let title = text(item, &["title", "headline", "rule_name"]).unwrap_or_else(|| {
                ticker
                    .clone()
                    .map(|t| format!("{t} alert"))
                    .unwrap_or_else(|| "Filings Analyst alert".into())
            });
            let body = text(item, &["body", "summary", "detail", "message"]).unwrap_or_default();
            Some(Alert {
                id,
                title,
                body,
                ticker,
            })
        })
        .collect()
}

/// Percent-encode everything but unreserved characters.
fn encode_component(value: &str) -> String {
    let mut out = String::with_capacity(value.len());
    for byte in value.bytes() {
        if byte.is_ascii_alphanumeric() || matches!(byte, b'-' | b'_' | b'.' | b'~') {
            out.push(byte as char);
        } else {
            out.push_str(&format!("%{byte:02X}"));
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn parses_the_accepted_inbox_shapes() {
        let object = json!({"events": [{"id": "e1", "title": "AAPL 8-K", "summary": "Item 2.02", "ticker": "AAPL"}, {"id": 7}, {"title": "no id"}]});
        let alerts = parse_inbox(&object);
        assert_eq!(alerts.len(), 2);
        assert_eq!(alerts[0].title, "AAPL 8-K");
        assert_eq!(alerts[1].id, "7");
        assert_eq!(parse_inbox(&json!([{"id": "x"}])).len(), 1);
        assert_eq!(alerts[0].path(), "/terminal?alert=e1");
        assert_eq!(
            Alert {
                id: "a b/c".into(),
                title: String::new(),
                body: String::new(),
                ticker: None
            }
            .path(),
            "/terminal?alert=a%20b%2Fc"
        );
    }
}

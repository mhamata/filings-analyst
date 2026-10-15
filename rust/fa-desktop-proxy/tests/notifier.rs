//! E7: the alert notifier against a mock upstream (D6.5).

mod common;

use std::sync::atomic::Ordering;
use std::sync::{Arc, Mutex};

use common::*;
use fa_desktop_proxy::notifier::{Alert, Notifier, PollOutcome};
use fa_desktop_proxy::{CacheLimits, SessionCookies};
use serde_json::json;

type Shown = Arc<Mutex<Vec<Alert>>>;

fn recorder() -> (Shown, impl Fn(&Alert) -> Result<(), String> + Send + Sync) {
    let shown = Arc::new(Mutex::new(Vec::new()));
    let sink = shown.clone();
    (shown, move |alert: &Alert| {
        sink.lock().unwrap().push(alert.clone());
        Ok(())
    })
}

fn owner_cookies() -> SessionCookies {
    let cookies = SessionCookies::new();
    cookies.set("fa_session", "sess");
    cookies.set("fa_owner", "own");
    cookies
}

#[tokio::test]
async fn without_an_owner_cookie_the_notifier_stays_idle() {
    let mock = mock_upstream().await;
    let mut notifier = Notifier::new(&mock.origin(), SessionCookies::new(), None);
    let (shown, show) = recorder();
    assert_eq!(notifier.poll_once(&show).await, PollOutcome::NoOwner);
    assert_eq!(mock.state.inbox_hits.load(Ordering::SeqCst), 0);
    assert!(
        mock.state.seen.lock().unwrap().is_empty(),
        "no request is sent"
    );
    assert!(shown.lock().unwrap().is_empty());
}

#[tokio::test]
async fn a_404_inbox_leaves_the_notifier_idle() {
    let mock = mock_upstream().await;
    mock.state.no_alerts.store(true, Ordering::SeqCst);
    let mut notifier = Notifier::new(&mock.origin(), owner_cookies(), None);
    let (shown, show) = recorder();
    assert_eq!(notifier.poll_once(&show).await, PollOutcome::NotAvailable);
    assert!(shown.lock().unwrap().is_empty());
}

#[tokio::test]
async fn each_new_alert_is_notified_once_and_reported_shown_on_the_os_channel() {
    let mock = mock_upstream().await;
    *mock.state.inbox.lock().unwrap() = json!({"events": [
        {"event_id": "ev-1", "rule_id": "r1", "kind": "8k_items", "ticker": "AAPL", "title": "AAPL filed an 8-K", "body": "Item 2.02", "form": "8-K"},
        {"event_id": "ev-2", "title": "MSFT guidance changed", "body": ""}
    ]});
    let (_dir, cache) = temp_cache(CacheLimits::default());
    let mut notifier = Notifier::new(&mock.origin(), owner_cookies(), Some(cache.clone()));
    let (shown, show) = recorder();

    assert_eq!(
        notifier.poll_once(&show).await,
        PollOutcome::Notified(vec!["ev-1".into(), "ev-2".into()])
    );
    assert_eq!(
        notifier.poll_once(&show).await,
        PollOutcome::Notified(vec![]),
        "deduplicated in memory"
    );
    assert_eq!(shown.lock().unwrap().len(), 2);
    assert_eq!(shown.lock().unwrap()[0].path(), "/terminal?alert=ev-1");

    let (_, inbox_headers) = mock.state.seen.lock().unwrap()[0].clone();
    assert_eq!(inbox_headers["cookie"], "fa_session=sess; fa_owner=own");

    let reports = mock.state.shown.lock().unwrap().clone();
    assert_eq!(reports.len(), 2);
    for (index, (id, body, csrf, cookie)) in reports.iter().enumerate() {
        assert_eq!(id, &format!("ev-{}", index + 1));
        assert_eq!(
            serde_json::from_str::<serde_json::Value>(body).unwrap(),
            json!({"channel": "os"})
        );
        assert_eq!(csrf.as_deref(), Some("filings-analyst"));
        assert_eq!(cookie.as_deref(), Some("fa_session=sess; fa_owner=own"));
    }

    // A restarted app (fresh memory, same database) does not notify again.
    let mut restarted = Notifier::new(&mock.origin(), owner_cookies(), Some(cache.clone()));
    let (again, show_again) = recorder();
    assert_eq!(
        restarted.poll_once(&show_again).await,
        PollOutcome::Notified(vec![])
    );
    assert!(again.lock().unwrap().is_empty());

    // A later alert is still notified.
    mock.state.inbox.lock().unwrap()["events"]
        .as_array_mut()
        .unwrap()
        .push(json!({"id": 3, "title": "New"}));
    assert_eq!(
        restarted.poll_once(&show_again).await,
        PollOutcome::Notified(vec!["3".into()])
    );
}

#[tokio::test]
async fn an_alert_that_could_not_be_shown_is_not_reported_shown() {
    let mock = mock_upstream().await;
    *mock.state.inbox.lock().unwrap() = json!([{"id": "ev-9", "title": "x"}]);
    let (_dir, cache) = temp_cache(CacheLimits::default());
    let mut notifier = Notifier::new(&mock.origin(), owner_cookies(), Some(cache.clone()));
    let refuse = |_: &Alert| Err("notification permission denied".to_owned());
    assert_eq!(
        notifier.poll_once(&refuse).await,
        PollOutcome::Notified(vec![])
    );
    assert!(mock.state.shown.lock().unwrap().is_empty());
    assert!(!cache.was_notified("ev-9"));
}

"""The alerts API through the real application on the memory stores (M1 over HTTP, demo mode)."""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from api import session
from api.main import create_app
from api.routes import alerts, status as status_route, work
from fa.alerts.store import MemoryAlertStore
from fa.user_work.models import Limits
from fa.user_work.store import MemoryWorkStore

CSRF = {"X-Requested-With": "filings-analyst"}


@pytest.fixture(autouse=True)
def stores(monkeypatch):
    monkeypatch.setenv("APP_MODE", "demo")
    alert_store = MemoryAlertStore()
    work.configure_store(MemoryWorkStore(Limits()))
    alerts.configure_store(alert_store)
    status_route.reset_cache()
    for limiter in (session.write_limiter, work.link_session_limiter, work.link_address_limiter):
        limiter.clear()
    yield alert_store
    work.configure_store(None)
    alerts.configure_store(None)
    status_route.reset_cache()


@pytest.fixture(scope="module")
def app():
    return create_app()


def owner_client(app) -> TestClient:
    browser = TestClient(app)
    assert browser.post("/api/work/owner", headers=CSRF).status_code == 201
    return browser


def owner_of(browser) -> str:
    claim = work._signer().parse(browser.cookies.get("fa_owner"))
    return str(claim.owner_id)


def create_rule(browser, **overrides):
    body = {"ticker": "AAPL", "kind": "8k_items", "params": {"items": ["2.02"]}, **overrides}
    return browser.post("/api/alerts/rules", json=body, headers=CSRF)


def test_rules_need_a_research_account(app):
    assert TestClient(app).get("/api/alerts/rules").status_code == 401


def test_the_inbox_needs_a_research_account(app):
    assert TestClient(app).get("/api/alerts/inbox").json()["error"]["code"] == "no_owner"


def test_creating_a_rule_needs_the_csrf_header(app):
    browser = owner_client(app)
    assert browser.post("/api/alerts/rules", json={"ticker": "AAPL", "kind": "guidance_disclosure"}).status_code == 403


def test_a_created_rule_resolves_the_cik(app):
    response = create_rule(owner_client(app))
    assert (response.status_code, response.json()["cik"], response.json()["version"]) == (201, 320193, 1)


def test_an_unknown_ticker_is_rejected(app):
    response = create_rule(owner_client(app), ticker="ZZZZZ")
    assert (response.status_code, response.json()["error"]["code"]) == (422, "invalid_alert_request")


def test_an_unknown_kind_is_rejected(app):
    assert create_rule(owner_client(app), kind="estimate_revision").status_code == 422


def test_alert_responses_are_never_stored(app):
    assert owner_client(app).get("/api/alerts/rules").headers["cache-control"] == "no-store"


def test_alert_errors_are_never_stored(app):
    assert TestClient(app).get("/api/alerts/rules").headers["cache-control"] == "no-store"


def test_the_demo_store_says_it_is_not_durable(app):
    assert owner_client(app).get("/api/alerts/rules").json()["durable"] is False


def test_a_stale_edit_conflicts(app):
    browser = owner_client(app)
    rule_id = create_rule(browser).json()["rule_id"]
    browser.put(f"/api/alerts/rules/{rule_id}", json={"version": 1, "params": {"items": ["5.02"]}}, headers=CSRF)
    response = browser.put(f"/api/alerts/rules/{rule_id}", json={"version": 1, "params": {"items": ["1.01"]}},
                           headers=CSRF)
    assert (response.status_code, response.json()["error"]["code"]) == (409, "version_conflict")


def test_pause_resume_withdraw_and_audit(app):
    browser = owner_client(app)
    rule_id = create_rule(browser).json()["rule_id"]
    statuses = [browser.post(f"/api/alerts/rules/{rule_id}/{action}", headers=CSRF).json()["status"]
                for action in ("pause", "resume", "withdraw")]
    actions = [c["action"] for c in browser.get(f"/api/alerts/rules/{rule_id}/changes").json()["changes"]]
    assert (statuses, actions) == (["paused", "active", "withdrawn"], ["create", "pause", "resume", "withdraw"])


def test_a_versioned_action_with_a_stale_version_conflicts(app):
    browser = owner_client(app)
    rule_id = create_rule(browser).json()["rule_id"]
    browser.post(f"/api/alerts/rules/{rule_id}/pause", headers=CSRF)
    assert browser.post(f"/api/alerts/rules/{rule_id}/resume", json={"version": 1}, headers=CSRF).status_code == 409


def test_another_owners_rule_is_not_found(app):
    rule_id = create_rule(owner_client(app)).json()["rule_id"]
    assert owner_client(app).post(f"/api/alerts/rules/{rule_id}/pause", headers=CSRF).status_code == 404


def test_watchlists_are_versioned(app):
    browser = owner_client(app)
    list_id = str(uuid.uuid4())
    created = browser.put(f"/api/alerts/watchlists/{list_id}", json={"name": "Core", "tickers": ["aapl"]},
                          headers=CSRF).json()
    stale = browser.put(f"/api/alerts/watchlists/{list_id}", json={"name": "Core", "tickers": [], "version": 0},
                        headers=CSRF)
    assert ((created["version"], created["tickers"]), stale.status_code) == ((1, ["AAPL"]), 409)


def test_another_owners_watchlist_is_not_found(app):
    list_id = str(uuid.uuid4())
    owner_client(app).put(f"/api/alerts/watchlists/{list_id}", json={"name": "Core", "tickers": []}, headers=CSRF)
    assert owner_client(app).get(f"/api/alerts/watchlists/{list_id}").status_code == 404


def add_event(stores, browser, rule_id, n=1):
    return stores.add_event(owner_of(browser), {
        "rule_id": rule_id, "kind": "8k_items", "ticker": "AAPL", "title": f"AAPL 8-K {n}", "body": "plain text",
        "accession": f"0000320193-26-{n:06d}", "form": "8-K", "items": ["2.02"],
        "accepted_at": "2026-10-15T17:27:28Z", "discovered_at": "2026-10-15T17:28:01Z", "source_url": None,
        "explanation": {"rule": {}, "filing": {}, "matched": {}, "checked": "x", "checked_at": "y"}})["event_id"]


def test_the_inbox_returns_events_with_the_contract_fields(app, stores):
    browser = owner_client(app)
    add_event(stores, browser, create_rule(browser).json()["rule_id"])
    event = browser.get("/api/alerts/inbox").json()["events"][0]
    assert {"event_id", "rule_id", "kind", "ticker", "title", "body", "accession", "form", "items", "accepted_at",
            "discovered_at", "created_at", "shown_at", "read_at", "source_url", "explanation"} <= set(event)


def test_shown_records_the_first_channel_only(app, stores):
    browser = owner_client(app)
    event_id = add_event(stores, browser, create_rule(browser).json()["rule_id"])
    browser.post(f"/api/alerts/events/{event_id}/shown", json={"channel": "os"}, headers=CSRF)
    again = browser.post(f"/api/alerts/events/{event_id}/shown", json={"channel": "web"}, headers=CSRF).json()
    assert again["shown_channel"] == "os"


def test_an_unknown_shown_channel_is_rejected(app, stores):
    browser = owner_client(app)
    event_id = add_event(stores, browser, create_rule(browser).json()["rule_id"])
    assert browser.post(f"/api/alerts/events/{event_id}/shown", json={"channel": "email"},
                        headers=CSRF).status_code == 422


def test_read_marks_the_event_and_the_unread_filter_drops_it(app, stores):
    browser = owner_client(app)
    event_id = add_event(stores, browser, create_rule(browser).json()["rule_id"])
    browser.post(f"/api/alerts/events/{event_id}/read", headers=CSRF)
    assert browser.get("/api/alerts/inbox?status=unread").json()["events"] == []


def test_another_owners_event_is_not_found(app, stores):
    browser = owner_client(app)
    event_id = add_event(stores, browser, create_rule(browser).json()["rule_id"])
    assert owner_client(app).post(f"/api/alerts/events/{event_id}/read", headers=CSRF).status_code == 404


def test_a_malformed_event_id_is_rejected(app):
    assert owner_client(app).post("/api/alerts/events/not-an-id/read", headers=CSRF).status_code == 422


def test_the_status_page_is_public_on_the_real_application(app):
    response = TestClient(app).get("/api/status")
    assert (response.status_code, response.headers["cache-control"]) == (200, "public, max-age=30")


def test_the_status_page_sets_no_cookie_on_the_real_application(app):
    assert "fa_session" not in TestClient(app).get("/api/status").headers.get("set-cookie", "")


def test_deleting_the_account_in_demo_mode_clears_its_alert_data(app, stores):
    """S3 security review finding 9: the memory alert store has no cascade."""
    browser = owner_client(app)
    owner = owner_of(browser)
    create_rule(browser)
    browser.put(f"/api/alerts/watchlists/{uuid.uuid4()}", json={"name": "Core", "tickers": ["AAPL"]}, headers=CSRF)
    stores.add_event(owner, {"rule_id": str(uuid.uuid4()), "kind": "filing", "ticker": "AAPL", "title": "t",
                             "body": "b", "explanation": {}})
    deleted = browser.request("DELETE", "/api/work/owner", json={"confirm": "delete all my saved research"},
                              headers=CSRF)
    left = (stores.rules, [c for c in stores.changes if c["owner_id"] == owner], stores.watchlists, stores.events)
    assert (deleted.status_code, left) == (200, ({}, [], {}, {}))


def test_an_inbox_cursor_without_a_zone_is_a_client_error(app, stores):
    """S3 security review finding 10: a naive cursor time is 422, not a 500."""
    import base64

    browser = owner_client(app)
    stores.add_event(owner_of(browser), {"rule_id": str(uuid.uuid4()), "kind": "filing", "ticker": "AAPL",
                                         "title": "t", "body": "b", "explanation": {}})
    cursor = base64.urlsafe_b64encode(f"2026-01-01T00:00:00|{uuid.uuid4()}".encode()).decode().rstrip("=")
    response = browser.get("/api/alerts/inbox", params={"cursor": cursor})
    assert (response.status_code, response.json()["error"]["code"]) == (422, "invalid_alert_request")

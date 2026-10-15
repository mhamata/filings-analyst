"""Alerts through the real application on the disposable Postgres (M1, M2, M6)."""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import psycopg
import pytest
from fastapi.testclient import TestClient

from api import deps, session
from api.main import create_app
from api.routes import alerts, work
from fa.alerts import __main__ as cli
from fa.alerts import discovery
from fa.alerts.discovery import Discovered
from fa.alerts.store import PostgresAlertStore
from fa.user_work.postgres import PostgresWorkStore

from test_alerts_support import alert_db  # noqa: F401  (fixture)

pytestmark = pytest.mark.integration
CSRF = {"X-Requested-With": "filings-analyst"}


@pytest.fixture
def app(alert_db, monkeypatch):
    # Demo mode keeps ticker resolution offline (the demo directory); the stores are Postgres.
    monkeypatch.setenv("APP_MODE", "demo")
    work.configure_store(PostgresWorkStore(alert_db, pooled=False))
    alerts.configure_store(PostgresAlertStore(lambda: psycopg.connect(alert_db)))
    for limiter in (session.write_limiter, work.link_session_limiter, work.link_address_limiter):
        limiter.clear()
    yield create_app()
    work.configure_store(None)
    alerts.configure_store(None)


def owner_client(app) -> TestClient:
    browser = TestClient(app)
    assert browser.post("/api/work/owner", headers=CSRF).status_code == 201
    return browser


def count(url: str, table: str) -> int:
    with psycopg.connect(url) as connection:
        return connection.execute(f"select count(*) from {table}").fetchone()[0]


def test_rules_audit_and_versions_persist_in_postgres(app, alert_db):
    browser = owner_client(app)
    rule = browser.post("/api/alerts/rules", json={"ticker": "AAPL", "kind": "filing", "params": {"forms": ["10-Q"]}},
                        headers=CSRF).json()
    browser.post(f"/api/alerts/rules/{rule['rule_id']}/pause", headers=CSRF)
    stale = browser.put(f"/api/alerts/rules/{rule['rule_id']}", json={"version": 1, "params": {"forms": ["10-K"]}},
                        headers=CSRF)
    assert (stale.status_code, count(alert_db, "alert_rule_changes"),
            browser.get("/api/alerts/rules").json()["rules"][0]["status"]) == (409, 2, "paused")


def test_another_owner_gets_404_on_postgres(app):
    rule_id = owner_client(app).post("/api/alerts/rules", json={"ticker": "AAPL", "kind": "guidance_disclosure"},
                                     headers=CSRF).json()["rule_id"]
    assert owner_client(app).get(f"/api/alerts/rules/{rule_id}/changes").status_code == 404


def test_the_cli_creates_events_with_no_web_session_that_the_inbox_returns(app, alert_db, monkeypatch):
    browser = owner_client(app)
    browser.post("/api/alerts/rules", json={"ticker": "AAPL", "kind": "8k_items", "params": {"items": ["2.02"]}},
                 headers=CSRF)
    accepted = datetime.now(timezone.utc) + timedelta(seconds=5)
    with psycopg.connect(alert_db) as connection:
        discovery.record_discovered(connection, [Discovered(
            accession="0000320193-26-000099", cik=320193, form="8-K", items=("2.02", "9.01"), accepted_at=accepted,
            ciks=(320193,))], discovery.SOURCE_FEED)
    monkeypatch.setenv("WORK_DATABASE_URL", alert_db)
    assert cli.main(["run", "--once", "--no-discovery", "--no-corpus"]) == 0
    events = browser.get("/api/alerts/inbox?status=unseen").json()["events"]
    shown = browser.post(f"/api/alerts/events/{events[0]['event_id']}/shown", json={"channel": "web"}, headers=CSRF)
    assert ([e["accession"] for e in events], shown.json()["shown_channel"],
            browser.get("/api/alerts/inbox?status=unseen").json()["events"]) == (["0000320193-26-000099"], "web", [])


def test_deleting_the_research_account_removes_alert_data(app, alert_db):
    browser = owner_client(app)
    browser.post("/api/alerts/rules", json={"ticker": "AAPL", "kind": "guidance_disclosure"}, headers=CSRF)
    browser.put("/api/alerts/watchlists/6f1d3c55-2a5e-4f7b-9d0e-7b3a3f0c6a11", json={"name": "Core", "tickers": ["AAPL"]},
                headers=CSRF)
    deleted = browser.request("DELETE", "/api/work/owner", json={"confirm": "delete all my saved research"},
                              headers=CSRF)
    assert (deleted.status_code, count(alert_db, "alert_rules"), count(alert_db, "alert_rule_changes"),
            count(alert_db, "watchlists")) == (200, 0, 0, 0)


def _identity_backend():
    import hashlib

    from fa import privacy

    def usage_identity(key, *, operator_funded, session_id=""):
        # Mirrors fa.pipeline._usage_identity; test_the_payer_identity_matches_the_pipeline checks it.
        if operator_funded:
            return "operator-session:" + privacy.stable_session_identifier(session_id).split(":")[-1]
        return "byok:" + hashlib.sha256(key.encode("utf-8")).hexdigest()

    return SimpleNamespace(_effective_key=lambda api_key: api_key or "sk-operator",
                           _operator_key_is_in_use=lambda api_key: not api_key,
                           _usage_identity=usage_identity)


def test_an_answer_with_an_owner_cookie_links_the_payer(app, alert_db, monkeypatch):
    monkeypatch.setattr(deps, "_backend", _identity_backend())
    monkeypatch.setattr(deps, "_loaded", True)
    browser = owner_client(app)
    browser.post("/api/answers", json={"question": "What changed?", "conversation_id": "conv-12345678"},
                 headers={**CSRF, "X-OpenAI-Key": "sk-test-user-key"})
    deadline = time.monotonic() + 5
    while count(alert_db, "work_owner_payers") == 0 and time.monotonic() < deadline:
        time.sleep(0.05)
    with psycopg.connect(alert_db) as connection:
        payer = connection.execute("select payer_hash from work_owner_payers").fetchone()[0]
    assert payer.startswith("byok:")


def test_an_answer_without_an_owner_cookie_links_nothing(app, alert_db, monkeypatch):
    monkeypatch.setattr(deps, "_backend", _identity_backend())
    monkeypatch.setattr(deps, "_loaded", True)
    TestClient(app).post("/api/answers", json={"question": "What changed?", "conversation_id": "conv-12345678"},
                         headers=CSRF)
    time.sleep(0.3)
    assert count(alert_db, "work_owner_payers") == 0


def test_the_payer_identity_matches_the_pipeline():
    from fa import pipeline

    mirror = _identity_backend()._usage_identity
    assert ([mirror("sk-x", operator_funded=f, session_id="s:c") for f in (True, False)] ==
            [pipeline._usage_identity("sk-x", operator_funded=f, session_id="s:c") for f in (True, False)])

"""Research-account abuse limits (S3 security review findings 1 and 5).

A client that never returns ``fa_session`` gets a fresh per-session budget on
every request, so owner creation and owner writes are also limited per client
address, process-wide and per owner. ``Fly-Client-IP`` counts only on Fly.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from api import session
from api.limits import RateLimiter
from api.main import create_app
from api.routes import alerts, work
from fa.alerts.store import MemoryAlertStore
from fa.user_work.models import Limits
from fa.user_work.store import MemoryWorkStore

CSRF = {"X-Requested-With": "filings-analyst"}


@pytest.fixture(autouse=True)
def stores(monkeypatch):
    monkeypatch.setenv("APP_MODE", "demo")
    monkeypatch.delenv("FLY_APP_NAME", raising=False)
    store = MemoryWorkStore(Limits())
    work.configure_store(store)
    alerts.configure_store(MemoryAlertStore())
    session.write_limiter.clear()
    yield store
    work.configure_store(None)
    alerts.configure_store(None)
    session.write_limiter.clear()


@pytest.fixture(scope="module")
def app():
    return create_app()


def fresh_create(app, **headers) -> int:
    """One owner creation from a client that never returns any cookie."""
    return TestClient(app).post("/api/work/owner", headers={**CSRF, **headers}).status_code


def note(record_id: str) -> dict:
    return {"record_id": record_id, "kind": "note_version", "subject": "GOLD", "lineage_id": "note-gold",
            "parent_ids": [], "schema_version": 2, "body": '{"version":2,"ticker":"GOLD","text":"Margins"}'}


def test_owner_creation_is_limited_per_address_without_a_session_cookie(app, stores):
    codes = [fresh_create(app) for _ in range(7)]
    assert codes == [201] * 5 + [429] * 2


def test_a_refused_owner_creation_keeps_the_error_shape_and_no_store(app):
    for _ in range(5):
        fresh_create(app)
    response = TestClient(app).post("/api/work/owner", headers=CSRF)
    assert (response.status_code, response.json()["error"]["code"], response.headers["cache-control"]) == (
        429, "rate_limited", "no-store")


def test_owner_creation_has_a_process_wide_hourly_ceiling(app, monkeypatch):
    monkeypatch.setattr(work, "owner_creation_limiter", RateLimiter(3, 3600))
    monkeypatch.setenv("FLY_APP_NAME", "filings-analyst")
    codes = [fresh_create(app, **{"Fly-Client-IP": f"198.51.100.{n}"}) for n in range(5)]
    assert codes == [201, 201, 201, 429, 429]


def test_a_spoofed_fly_client_ip_is_ignored_off_fly(app):
    codes = [fresh_create(app, **{"Fly-Client-IP": f"203.0.113.{n}"}) for n in range(6)]
    assert codes[-1] == 429


def test_fly_client_ip_names_the_client_on_fly(app, monkeypatch):
    monkeypatch.setenv("FLY_APP_NAME", "filings-analyst")
    codes = [fresh_create(app, **{"Fly-Client-IP": f"203.0.113.{n}"}) for n in range(6)]
    assert codes == [201] * 6


def test_the_link_address_limit_ignores_a_spoofed_fly_client_ip_off_fly(app, monkeypatch):
    monkeypatch.setattr(work, "link_address_limiter", RateLimiter(3, 3600))
    codes = [TestClient(app).post("/api/work/owner/link", json={"recovery_key": "fa1_" + "d" * 52},
                                  headers={**CSRF, "Fly-Client-IP": f"203.0.113.{n}"}).status_code for n in range(4)]
    assert codes == [401, 401, 401, 429]


def owner_cookie(app) -> str:
    browser = TestClient(app)
    assert browser.post("/api/work/owner", headers=CSRF).status_code == 201
    return browser.cookies.get("fa_owner")


def test_record_writes_are_limited_per_owner_without_a_session_cookie(app, monkeypatch):
    monkeypatch.setattr(work, "owner_write_limiter", RateLimiter(4, 60))
    cookie = owner_cookie(app)
    codes = []
    for n in range(5):
        browser = TestClient(app)
        browser.cookies.set("fa_owner", cookie)
        codes.append(browser.post("/api/work/records", json=note(f"note-{n}"), headers=CSRF).status_code)
    assert codes == [201] * 4 + [429]


def test_alert_rule_and_watchlist_writes_are_limited_per_owner(app, monkeypatch):
    monkeypatch.setattr(work, "owner_write_limiter", RateLimiter(2, 60))
    cookie = owner_cookie(app)
    codes = []
    for n in range(3):
        browser = TestClient(app)
        browser.cookies.set("fa_owner", cookie)
        watchlist = f"00000000-0000-4000-8000-00000000000{n}"
        codes.append(browser.put(f"/api/alerts/watchlists/{watchlist}", json={"name": "Core", "tickers": ["AAPL"]},
                                 headers=CSRF).status_code)
    browser = TestClient(app)
    browser.cookies.set("fa_owner", cookie)
    rule = browser.post("/api/alerts/rules", json={"ticker": "AAPL", "kind": "guidance_disclosure"}, headers=CSRF)
    assert (codes, rule.status_code) == ([200, 200, 429], 429)

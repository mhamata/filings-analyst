"""Regression tests for the phase 9 security review fixes (docs/collaboration/S9-SECURITY-REVIEW.md F1-F10).

Memory stores through the real application, as tests/test_spaces_api.py does. The Postgres races
are in tests/integration/test_spaces_s9_fixes_database.py.
"""
from __future__ import annotations

import csv
import io
import json
import uuid

import pytest
from fastapi.testclient import TestClient

from api import session
from api.main import create_app
from api.routes import alerts, spaces as spaces_routes, status as status_route, work
from fa.alerts.store import MemoryAlertStore
from fa.user_work.models import Limits
from fa.user_work.spaces import DELETE_SPACE_CONFIRMATION
from fa.user_work.store import MemoryWorkStore

CSRF = {"X-Requested-With": "filings-analyst"}


def fresh_limits() -> None:
    for limiter in (session.write_limiter, work.link_session_limiter, work.link_address_limiter):
        limiter.clear()
    work.reset_limits()
    spaces_routes.reset_limits()


@pytest.fixture(autouse=True)
def stores(monkeypatch):
    monkeypatch.setenv("APP_MODE", "demo")
    work_store = MemoryWorkStore(Limits())
    alert_store = MemoryAlertStore()
    work.configure_store(work_store)
    alerts.configure_store(alert_store)
    status_route.reset_cache()
    fresh_limits()
    yield work_store, alert_store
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


def call(browser, method: str, path: str, body=None):
    fresh_limits()
    if method == "GET":
        return browser.get(path)
    return browser.request(method, path, json=body, headers=CSRF)


def create_space(browser, name: str = "Desk", display_name: str = "Ada") -> str:
    response = call(browser, "POST", "/api/work/spaces", {"name": name, "display_name": display_name})
    assert response.status_code == 201, response.text
    return response.json()["space_id"]


def invite(browser, space_id: str, role: str) -> str:
    response = call(browser, "POST", f"/api/work/spaces/{space_id}/invites", {"role": role})
    assert response.status_code == 201, response.text
    return response.json()["code"]


def join(browser, code: str, display_name: str):
    return call(browser, "POST", "/api/work/spaces/join", {"code": code, "display_name": display_name})


def investigation(record_id: str, lineage: str = "inv-1", title: str = "Margins") -> dict:
    body = {"id": record_id, "investigationId": lineage, "ticker": "AAPL", "parentVersionIds": [], "schemaVersion": 1,
            "generation": 1, "createdAt": "2026-10-15T10:00:00Z",
            "content": {"title": title, "question": "Are margins holding?", "workingView": "View",
                        "attachments": []}}
    return {"record_id": record_id, "kind": "investigation_version", "subject": "AAPL", "lineage_id": lineage,
            "parent_ids": [], "schema_version": 1, "body": json.dumps(body)}


def save(browser, record: dict) -> str:
    response = call(browser, "POST", "/api/work/records", record)
    assert response.status_code in (200, 201), response.text
    return response.json()["sha256"]


def share(browser, space_id: str, record_id: str, sha: str):
    return call(browser, "POST", f"/api/work/spaces/{space_id}/items", {"record_id": record_id, "expected_sha256": sha})


def error_code(response) -> str:
    return response.json()["error"]["code"]


# ---------------------------------------------------------------- F1 --

def test_outsiders_cannot_spend_a_spaces_write_budget(app):
    admin = owner_client(app)
    space_id = create_space(admin)
    outsiders = [owner_client(app), owner_client(app)]
    statuses = []
    fresh_limits()
    for outsider in outsiders:
        cookie = outsider.cookies.get("fa_owner")
        for _ in range(60):
            fresh_session = TestClient(app)  # no fa_session cookie: a new session budget every request
            fresh_session.cookies.set("fa_owner", cookie)
            statuses.append(fresh_session.post(f"/api/work/spaces/{space_id}/leave", headers=CSRF).status_code)
    session.write_limiter.clear()
    work.reset_limits()  # the session and owner budgets reset; the per-space budget keeps what it counted
    admin_write = admin.post(f"/api/work/spaces/{space_id}/invites", json={"role": "viewer"}, headers=CSRF)
    assert statuses == [404] * 120
    assert admin_write.status_code == 201, admin_write.text


def test_a_revoked_member_cannot_spend_the_spaces_write_budget(app):
    admin, vic = owner_client(app), owner_client(app)
    space_id = create_space(admin)
    member_id = join(vic, invite(admin, space_id, "viewer"), "Vic").json()["me"]["member_id"]
    assert call(admin, "POST", f"/api/work/spaces/{space_id}/members/{member_id}/revoke").status_code == 200
    spaces_routes.reset_limits()
    for _ in range(120):
        session.write_limiter.clear()
        work.reset_limits()
        assert vic.post(f"/api/work/spaces/{space_id}/leave", headers=CSRF).status_code == 404
    session.write_limiter.clear()
    work.reset_limits()
    assert admin.post(f"/api/work/spaces/{space_id}/invites", json={"role": "viewer"}, headers=CSRF).status_code == 201


def test_active_members_still_share_the_120_a_minute_space_budget(app):
    admin = owner_client(app)
    space_id = create_space(admin)
    spaces_routes.reset_limits()
    statuses = []
    for _ in range(121):
        session.write_limiter.clear()
        work.reset_limits()
        statuses.append(admin.post(f"/api/work/spaces/{space_id}/leave", headers=CSRF).status_code)
    assert statuses[:120] == [409] * 120 and statuses[120] == 429


# ---------------------------------------------------------------- F3 --

def test_deleting_spaces_does_not_reset_the_daily_creation_limit(app):
    admin = owner_client(app)
    for number in range(10):
        space_id = create_space(admin, name=f"Desk {number}")
        deleted = call(admin, "DELETE", f"/api/work/spaces/{space_id}", {"confirm": DELETE_SPACE_CONFIRMATION})
        assert deleted.status_code == 200, deleted.text
    eleventh = call(admin, "POST", "/api/work/spaces", {"name": "Desk 11", "display_name": "Ada"})
    assert (eleventh.status_code, error_code(eleventh)) == (413, "space_limit")

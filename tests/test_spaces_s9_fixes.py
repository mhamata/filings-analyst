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


# ---------------------------------------------------------------- F2 --

def _service_record(record_id: str):
    from fa.user_work.models import RecordInput

    record = investigation(record_id)
    return RecordInput(record_id=record_id, kind=record["kind"], subject=record["subject"],
                       lineage_id=record["lineage_id"], parent_ids=(), schema_version=1, client_created_at=None,
                       body=record["body"])


def test_copies_shared_across_spaces_count_against_the_owners_record_limit():
    from fa.user_work.spaces import SpaceError

    store = MemoryWorkStore(Limits(owner_max_records=3))
    ann = store.create_owner(b"k" * 32).owner_id
    sha = store.put_record(ann, _service_record("v1")).meta.sha256.hex()
    store.put_record(ann, _service_record("v2"))
    first, second = (store.spaces.create(ann, f"Desk {n}", "Ann")["space_id"] for n in (1, 2))
    assert store.spaces.share(ann, first, "v1", sha)[1] is True  # 2 records + 1 shared copy = 3
    with pytest.raises(SpaceError) as refused:
        store.spaces.share(ann, second, "v1", sha)
    assert (refused.value.status, refused.value.code) == (413, "quota_exceeded")


def test_copies_shared_across_spaces_count_against_the_owners_character_limit():
    from fa.user_work.spaces import SpaceError

    probe = MemoryWorkStore(Limits())
    chars = probe.put_record(probe.create_owner(b"p" * 32).owner_id, _service_record("v1")).meta.chars
    store = MemoryWorkStore(Limits(record_max_chars=chars, owner_max_chars=chars * 5 // 2))
    ann = store.create_owner(b"k" * 32).owner_id
    sha = store.put_record(ann, _service_record("v1")).meta.sha256.hex()
    first, second = (store.spaces.create(ann, f"Desk {n}", "Ann")["space_id"] for n in (1, 2))
    store.spaces.share(ann, first, "v1", sha)
    with pytest.raises(SpaceError) as refused:
        store.spaces.share(ann, second, "v1", sha)
    assert (refused.value.status, refused.value.code) == (413, "quota_exceeded")


def test_space_rules_created_by_one_owner_are_capped_at_the_personal_rule_cap(monkeypatch):
    from fa.alerts import store as alert_store_module

    monkeypatch.setattr(alert_store_module, "MAX_RULES_PER_OWNER", 2)
    store, rules = MemoryWorkStore(Limits()), MemoryAlertStore()
    rules.bind_spaces(store.spaces)
    ann = store.create_owner(b"k" * 32).owner_id
    first, second = (store.spaces.create(ann, f"Desk {n}", "Ann")["space_id"] for n in (1, 2))
    made = rules.create_space_rule(str(ann), first, ticker="AAPL", cik=320193, kind="filing", params={})
    rules.create_space_rule(str(ann), second, ticker="MSFT", cik=789019, kind="filing", params={})
    with pytest.raises(alert_store_module.TooMany) as refused:
        rules.create_space_rule(str(ann), second, ticker="NVDA", cik=1045810, kind="filing", params={})
    assert refused.value.status == 413
    rules.change_space_rule_status(str(ann), first, made["rule_id"], "withdraw")
    assert rules.create_space_rule(str(ann), second, ticker="NVDA", cik=1045810, kind="filing", params={})


# ---------------------------------------------------------------- F4 --

def _decide(browser, space_id: str, item: dict):
    seq = call(browser, "GET", f"/api/work/spaces/{space_id}/events").json()["latest_seq"]
    return call(browser, "POST", f"/api/work/spaces/{space_id}/items/{item['item_id']}/decisions",
                {"decision": "approved", "expected_sha256": item["sha256"], "seen_seq": seq})


def test_a_sharer_who_rejoins_under_a_new_name_cannot_approve_their_own_item(app):
    admin, ann = owner_client(app), owner_client(app)
    space_id = create_space(admin)
    assert join(ann, invite(admin, space_id, "author"), "Ann").status_code == 201
    item = share(ann, space_id, "v1", save(ann, investigation("v1"))).json()
    assert call(ann, "POST", f"/api/work/spaces/{space_id}/leave").status_code == 200
    assert join(ann, invite(admin, space_id, "reviewer"), "Bob").status_code == 201
    decision = _decide(ann, space_id, item)
    assert (decision.status_code, error_code(decision)) == (403, "self_review")


def test_an_item_whose_sharer_deleted_their_account_can_still_be_reviewed(app):
    admin, ann, rev = owner_client(app), owner_client(app), owner_client(app)
    space_id = create_space(admin)
    assert join(ann, invite(admin, space_id, "author"), "Ann").status_code == 201
    assert join(rev, invite(admin, space_id, "reviewer"), "Rev").status_code == 201
    item = share(ann, space_id, "v1", save(ann, investigation("v1"))).json()
    assert call(ann, "DELETE", "/api/work/owner", {"confirm": work.DELETE_CONFIRMATION}).status_code == 200
    assert _decide(rev, space_id, item).status_code == 201


# ---------------------------------------------------------------- F8 --

def test_the_sole_member_of_a_space_without_an_admin_can_delete_it(app):
    admin, vic = owner_client(app), owner_client(app)
    space_id = create_space(admin)
    assert join(vic, invite(admin, space_id, "viewer"), "Vic").status_code == 201
    assert call(admin, "DELETE", "/api/work/owner", {"confirm": work.DELETE_CONFIRMATION}).status_code == 200
    deleted = call(vic, "DELETE", f"/api/work/spaces/{space_id}", {"confirm": DELETE_SPACE_CONFIRMATION})
    assert deleted.status_code == 200, deleted.text
    assert call(vic, "GET", f"/api/work/spaces/{space_id}").status_code == 404


def test_without_an_admin_a_member_deletes_only_after_the_others_leave(app):
    admin, vic, ann = owner_client(app), owner_client(app), owner_client(app)
    space_id = create_space(admin)
    assert join(vic, invite(admin, space_id, "viewer"), "Vic").status_code == 201
    assert join(ann, invite(admin, space_id, "author"), "Ann").status_code == 201
    assert call(admin, "DELETE", "/api/work/owner", {"confirm": work.DELETE_CONFIRMATION}).status_code == 200
    refused = call(vic, "DELETE", f"/api/work/spaces/{space_id}", {"confirm": DELETE_SPACE_CONFIRMATION})
    assert (refused.status_code, error_code(refused)) == (403, "role_forbidden")
    assert call(ann, "POST", f"/api/work/spaces/{space_id}/leave").status_code == 200
    assert call(vic, "DELETE", f"/api/work/spaces/{space_id}", {"confirm": DELETE_SPACE_CONFIRMATION}).status_code == 200


def test_a_non_admin_cannot_delete_a_space_that_has_an_admin(app):
    admin, vic = owner_client(app), owner_client(app)
    space_id = create_space(admin)
    assert join(vic, invite(admin, space_id, "viewer"), "Vic").status_code == 201
    refused = call(vic, "DELETE", f"/api/work/spaces/{space_id}", {"confirm": DELETE_SPACE_CONFIRMATION})
    assert (refused.status_code, error_code(refused)) == (403, "role_forbidden")


# ---------------------------------------------------------------- I2 --

def test_sharing_the_bytes_of_a_retracted_item_again_says_it_was_retracted(app):
    admin = owner_client(app)
    space_id = create_space(admin)
    sha = save(admin, investigation("v1"))
    item = share(admin, space_id, "v1", sha).json()
    assert call(admin, "POST", f"/api/work/spaces/{space_id}/items/{item['item_id']}/retract").status_code == 200
    again = share(admin, space_id, "v1", sha)
    assert (again.status_code, error_code(again)) == (409, "item_retracted")


# ----------------------------------------------------------- F6, F7 --

@pytest.mark.parametrize("name", [
    "Adaㅤ",          # Hangul filler: invisible as a suffix
    "ㅤ",             # Hangul filler alone: a blank name
    "⠀",             # braille blank
    "́",             # a combining accent with nothing to sit on
    "Ada​",          # zero-width space (Cf)
    "Ada‮",          # right-to-left override (Cf)
    "Ada (000000)",       # the short-id suffix the UI shows
    "Ada (A1b2C3)",
    "Ada （abcdef）",  # the same with full-width brackets
])
def test_display_names_that_are_blank_invisible_or_fake_a_short_id_are_refused(app, name):
    admin, other = owner_client(app), owner_client(app)
    space_id = create_space(admin)
    joined = join(other, invite(admin, space_id, "viewer"), name)
    assert joined.status_code == 422, joined.text


@pytest.mark.parametrize("name", ["ADA", "Ａda", "ada"])
def test_display_names_are_unique_after_compatibility_and_case_folding(app, name):
    admin, other = owner_client(app), owner_client(app)
    space_id = create_space(admin, display_name="Ada")
    joined = join(other, invite(admin, space_id, "viewer"), name)
    assert (joined.status_code, error_code(joined)) == (409, "name_taken")


@pytest.mark.parametrize("name", ["Ada Lovelace", "José", "李雷", "Ada \U0001f680", "Ada (desk)"])
def test_ordinary_display_names_are_still_accepted(app, name):
    admin, other = owner_client(app), owner_client(app)
    space_id = create_space(admin, display_name="Someone else")
    assert join(other, invite(admin, space_id, "viewer"), name).status_code == 201


def _shared_item(app):
    admin = owner_client(app)
    space_id = create_space(admin)
    item = share(admin, space_id, "v1", save(admin, investigation("v1"))).json()
    return admin, f"/api/work/spaces/{space_id}/items/{item['item_id']}"


@pytest.mark.parametrize("control", ["‮", "‪", "⁦", "⁩", "‏", "؜"])
def test_comments_with_direction_controls_are_refused(app, control):
    admin, path = _shared_item(app)
    refused = call(admin, "POST", f"{path}/comments", {"text": f"Approved {control}gnirb ok"})
    assert refused.status_code == 422, refused.text


def test_comments_keep_ordinary_text_and_emoji(app):
    admin, path = _shared_item(app)
    text = "Looks right \U0001f44d\U0001f3fd — family \U0001f468‍\U0001f469‍\U0001f467, שלום"
    posted = call(admin, "POST", f"{path}/comments", {"text": text})
    assert posted.status_code == 201, posted.text
    assert posted.json()["text"] == text


# ---------------------------------------------------------------- F9 --

def test_every_error_from_the_work_and_alert_routes_is_no_store(app):
    admin = owner_client(app)
    space_id = create_space(admin)
    fresh_limits()
    responses = {
        "403 csrf space": admin.post(f"/api/work/spaces/{space_id}/invites", json={"role": "viewer"}),
        "403 csrf record": admin.post("/api/work/records", json={}),
        "403 csrf alerts": admin.post(f"/api/alerts/spaces/{space_id}/rules", json={}),
        "422 body": admin.post(f"/api/work/spaces/{space_id}/invites", json={"role": "boss"}, headers=CSRF),
        "422 path": admin.get("/api/work/spaces/not-a-uuid"),
        "422 query": admin.get(f"/api/work/spaces/{space_id}/items/{uuid.uuid4()}/export?format=pdf"),
        "422 alerts path": admin.get("/api/alerts/spaces/not-a-uuid/rules"),
        "404 item": admin.get(f"/api/work/spaces/{space_id}/items/{uuid.uuid4()}"),
    }
    caching = {name: (r.status_code, r.headers.get("cache-control")) for name, r in responses.items()}
    assert all(header == "no-store" for _, header in caching.values()), caching
    assert all(status >= 400 for status, _ in caching.values()), caching


def test_errors_outside_the_work_and_alert_routes_keep_their_headers(app):
    for path in ("/api/no-such-route", "/api/workspace", "/api/alertsx"):
        response = TestClient(app).get(path)
        assert response.status_code == 404 and "cache-control" not in response.headers, path


# --------------------------------------------------------------- F10 --

def _with_figures(record_id: str) -> dict:
    record = investigation(record_id)
    body = json.loads(record["body"])
    citations = [{"n": number, "metric": label, "value": value, "unit": "USD", "period": "FY2025", "form": "10-K",
                  "accession": "0000320193-25-000079", "filed": "2025-10-31", "ticker": "AAPL"}
                 for number, label, value in ((1, "Revenue", 416161), (2, "=Net income", 112010))]
    body["content"]["attachments"] = [{"id": "a1", "stance": "supports", "note": "n",
                                       "snapshot": {"kind": "pin", "pin": {"ticker": "AAPL",
                                                                           "bundle": {"citations": citations}}}}]
    record["body"] = json.dumps(body)
    return record


def test_space_csv_exports_carry_the_provenance_on_every_row(app):
    from fa.user_work import export_lint, exports

    admin, rev = owner_client(app), owner_client(app)
    space_id = create_space(admin, name="Margin desk")
    assert join(rev, invite(admin, space_id, "reviewer"), "Rev").status_code == 201
    item = share(admin, space_id, "v1", save(admin, _with_figures("v1"))).json()
    assert _decide(rev, space_id, item).status_code == 201
    exported = call(rev, "GET", f"/api/work/spaces/{space_id}/items/{item['item_id']}/export?format=csv")
    assert exported.status_code == 200, exported.text
    text = exported.content.decode("utf-8")
    reader = csv.DictReader(io.StringIO(text.removeprefix("﻿")))
    assert tuple(reader.fieldnames) == exports.CSV_COLUMNS + exports.SPACE_PROVENANCE_COLUMNS
    rows = list(reader)
    assert len(rows) == 2
    admin_ref = call(admin, "GET", f"/api/work/spaces/{space_id}").json()["me"]
    for row in rows:
        assert row["space"] == "Margin desk"
        assert (row["shared_by"], row["shared_by_short_id"]) == ("Ada", admin_ref["short_id"])
        assert (row["item_id"], row["item_sha256"]) == (item["item_id"], item["sha256"])
        assert (row["review_status"], row["reviewed_by"]) == ("approved", "Rev")
        assert row["reviewed_by_short_id"] and row["reviewed_at"].startswith("20")
    assert rows[1]["label"].startswith("'=")  # the existing formula guard still applies
    assert not any("export columns" in error for error in export_lint.lint_csv(text).errors)


def test_personal_csv_exports_keep_their_columns():
    from fa.user_work import export_lint, exports

    text = exports.render_csv([])
    assert text.removeprefix("﻿").splitlines()[0] == ",".join(exports.CSV_COLUMNS)
    assert export_lint.lint_csv(text).ok

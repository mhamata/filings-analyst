"""Team spaces through the real application on the memory stores (PHASE-9-SPEC T1-T7, T9 over HTTP).

Each research account is its own TestClient (its own cookies and session).
The Postgres behaviour (immutability, the evaluator's fan-out, concurrency)
is in tests/integration/test_spaces_database.py.
"""
from __future__ import annotations

import json
import logging
import pathlib
import re
import uuid

import pytest
from fastapi.testclient import TestClient

from api import redaction, session
from api.main import create_app
from api.routes import alerts, spaces as spaces_routes, status as status_route, work
from fa.alerts.store import MemoryAlertStore
from fa.user_work.models import Limits
from fa.user_work.spaces import DELETE_SPACE_CONFIRMATION, SpaceLimits
from fa.user_work.store import MemoryWorkStore

CSRF = {"X-Requested-With": "filings-analyst"}
ROOT = pathlib.Path(__file__).resolve().parents[1]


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


def investigation(record_id: str, lineage: str = "inv-1", parents=(), view: str = "SECRET-VIEW") -> dict:
    body = {"id": record_id, "investigationId": lineage, "ticker": "AAPL", "parentVersionIds": list(parents),
            "schemaVersion": 1, "generation": 1 + len(parents), "createdAt": "2026-10-15T10:00:00Z",
            "content": {"title": "Margins", "question": "Are margins holding?", "workingView": view}}
    return {"record_id": record_id, "kind": "investigation_version", "subject": "AAPL", "lineage_id": lineage,
            "parent_ids": list(parents), "schema_version": 1, "body": json.dumps(body)}


def save(browser, record: dict) -> str:
    response = call(browser, "POST", "/api/work/records", record)
    assert response.status_code in (200, 201), response.text
    return response.json()["sha256"]


def note(record_id: str) -> dict:
    return {"record_id": record_id, "kind": "note_version", "subject": "AAPL", "lineage_id": f"lin-{record_id}",
            "parent_ids": [], "schema_version": 1, "body": json.dumps({"text": record_id})}


def create_space(browser, name="Desk", display_name="Ada"):
    response = call(browser, "POST", "/api/work/spaces", {"name": name, "display_name": display_name})
    assert response.status_code == 201, response.text
    return response.json()


def invite(admin, sid, role="viewer"):
    response = call(admin, "POST", f"/api/work/spaces/{sid}/invites", {"role": role})
    assert response.status_code == 201, response.text
    return response.json()


def join(browser, code, name):
    return call(browser, "POST", "/api/work/spaces/join", {"code": code, "display_name": name})


def team(app):
    """A space with admin (Ada), viewer, author, reviewer and an outsider."""
    admin = owner_client(app)
    sid = create_space(admin)["space_id"]
    people = {"admin": admin}
    ids = {"admin": None}
    for role, name in (("viewer", "Vic"), ("author", "Aut"), ("reviewer", "Rev")):
        browser = owner_client(app)
        joined = join(browser, invite(admin, sid, role)["code"], name)
        assert joined.status_code == 201, joined.text
        people[role] = browser
        ids[role] = joined.json()["me"]["member_id"]
    ids["admin"] = call(admin, "GET", f"/api/work/spaces/{sid}").json()["me"]["member_id"]
    return sid, people, ids, owner_client(app)


def share(browser, sid, record: dict, **extra):
    sha = save(browser, record)
    return call(browser, "POST", f"/api/work/spaces/{sid}/items",
                {"record_id": record["record_id"], "expected_sha256": sha, **extra})


def latest_seq(browser, sid) -> int:
    return call(browser, "GET", f"/api/work/spaces/{sid}/events").json()["latest_seq"]


# --------------------------------------------------------------------- T1 --

def test_a_creator_is_the_first_admin_and_can_list_read_and_delete_the_space(app):
    ada = owner_client(app)
    space = create_space(ada, "Credit desk", "  Ada  ")
    assert (space["me"]["role"], space["me"]["display_name"], space["capabilities"]) == (
        "admin", "Ada", ["read", "export", "contribute", "review", "manage"])
    assert space["me"]["short_id"] == space["me"]["member_id"].replace("-", "")[:6]
    listed = call(ada, "GET", "/api/work/spaces").json()["spaces"]
    assert [(s["space_id"], s["role"], s["has_admin"], s["sole_member"]) for s in listed] == [
        (space["space_id"], "admin", True, True)]
    sid = space["space_id"]
    assert call(ada, "DELETE", f"/api/work/spaces/{sid}", {"confirm": "yes"}).json()["error"]["code"] == "confirmation_required"
    assert call(ada, "DELETE", f"/api/work/spaces/{sid}", {"confirm": DELETE_SPACE_CONFIRMATION}).status_code == 200
    assert call(ada, "GET", f"/api/work/spaces/{sid}").json()["error"]["code"] == "space_not_found"
    assert call(ada, "GET", "/api/work/spaces").json()["spaces"] == []


def test_spaces_need_a_research_account(app):
    assert TestClient(app).get("/api/work/spaces").json()["error"]["code"] == "no_owner"


def test_space_limits_are_enforced(app, stores):
    work_store, _ = stores
    work_store.spaces.limits = SpaceLimits(spaces_per_owner_per_day=2, pending_invites_per_space=1,
                                           members_per_space=2, items_per_space=1)
    ada = owner_client(app)
    sid = create_space(ada, "One")["space_id"]
    create_space(ada, "Two")
    assert call(ada, "POST", "/api/work/spaces", {"name": "Three", "display_name": "Ada"}).json()["error"]["code"] == "space_limit"
    code = invite(ada, sid)["code"]
    assert call(ada, "POST", f"/api/work/spaces/{sid}/invites", {"role": "viewer"}).json()["error"]["code"] == "space_limit"
    assert join(owner_client(app), code, "Bo").status_code == 201
    third = invite(ada, sid)["code"]
    assert join(owner_client(app), third, "Cy").json()["error"]["code"] == "space_limit"
    assert share(ada, sid, note("n-1")).status_code == 201
    assert share(ada, sid, note("n-2")).json()["error"]["code"] == "space_limit"


def test_names_are_trimmed_normalised_bounded_and_unique_among_active_members(app):
    ada = owner_client(app)
    sid = create_space(ada)["space_id"]
    assert call(ada, "POST", "/api/work/spaces", {"name": "x" * 81, "display_name": "Ada"}).status_code == 422
    assert call(ada, "POST", "/api/work/spaces", {"name": "ok", "display_name": "bad\u0007name"}).status_code == 422
    response = join(owner_client(app), invite(ada, sid)["code"], "ADA")
    assert (response.status_code, response.json()["error"]["code"]) == (409, "name_taken")


# --------------------------------------------------------------------- T2 --

def _setup_matrix(app):
    sid, people, ids, outsider = team(app)
    item = share(people["author"], sid, investigation("inv-v1")).json()
    pending = invite(people["admin"], sid, "viewer")
    rule = call(people["admin"], "POST", f"/api/alerts/spaces/{sid}/rules",
                {"ticker": "AAPL", "kind": "8k_items", "params": {"items": ["2.02"]}})
    assert rule.status_code == 201, rule.text
    for role in ("author", "reviewer", "admin"):
        save(people[role], note(f"own-{role}"))
    save(people["viewer"], note("own-viewer"))
    save(outsider, note("own-outsider"))
    return sid, people, ids, outsider, item, pending["invite_id"], rule.json()["rule_id"]


ALL = {"viewer", "author", "reviewer", "admin"}
CONTRIBUTE = {"author", "reviewer", "admin"}


def _endpoints(sid, ids, item, invite_id, rule_id, caller_role):
    base, iid = f"/api/work/spaces/{sid}", item["item_id"]
    own = f"own-{caller_role}"
    return [
        ("GET", base, None, ALL),
        ("DELETE", base, {"confirm": DELETE_SPACE_CONFIRMATION}, {"admin"}),
        ("POST", f"{base}/invites", {"role": "viewer"}, {"admin"}),
        ("GET", f"{base}/invites", None, {"admin"}),
        ("POST", f"{base}/invites/{invite_id}/revoke", None, {"admin"}),
        ("POST", f"{base}/members/{ids['viewer']}/role", {"role": "author"}, {"admin"}),
        ("POST", f"{base}/members/{ids['viewer']}/revoke", None, {"admin"}),
        ("POST", f"{base}/leave", None, ALL),
        ("POST", f"{base}/items", {"record_id": own, "expected_sha256": "SHA"}, CONTRIBUTE),
        ("GET", f"{base}/items", None, ALL),
        ("GET", f"{base}/items/{iid}", None, ALL),
        ("POST", f"{base}/items/{iid}/retract", None, {"author", "admin"}),
        ("POST", f"{base}/items/{iid}/review-requests", {}, {"author"}),
        ("POST", f"{base}/items/{iid}/comments", {"text": "Looks right"}, CONTRIBUTE),
        ("POST", f"{base}/items/{iid}/decisions",
         {"decision": "approved", "expected_sha256": item["sha256"], "seen_seq": 10**6}, {"reviewer", "admin"}),
        ("GET", f"{base}/events", None, ALL),
        ("GET", f"{base}/items/{iid}/export", None, ALL),
        ("GET", f"/api/alerts/spaces/{sid}/rules", None, ALL),
        ("POST", f"/api/alerts/spaces/{sid}/rules", {"ticker": "MSFT", "kind": "filing", "params": {}}, {"admin"}),
        ("POST", f"/api/alerts/spaces/{sid}/rules/{rule_id}/pause", None, {"admin"}),
        ("POST", f"/api/alerts/spaces/{sid}/rules/{rule_id}/withdraw", None, {"admin"}),
    ]


ENDPOINT_COUNT = 21


@pytest.mark.parametrize("index", range(ENDPOINT_COUNT))
@pytest.mark.parametrize("caller", ["viewer", "author", "reviewer", "admin", "outsider"])
def test_the_role_matrix_holds_for_every_endpoint(app, index, caller):
    sid, people, ids, outsider, item, invite_id, rule_id = _setup_matrix(app)
    method, path, body, allowed = _endpoints(sid, ids, item, invite_id, rule_id, caller)[index]
    browser = outsider if caller == "outsider" else people[caller]
    if body and body.get("expected_sha256") == "SHA":
        record = call(browser, "GET", f"/api/work/records/{body['record_id']}").json()
        body = {**body, "expected_sha256": record["sha256"]}
    response = call(browser, method, path, body)
    assert response.headers.get("cache-control") == "no-store", (method, path)
    if caller == "outsider":
        assert (response.status_code, response.json()["error"]["code"]) == (404, "space_not_found"), (method, path)
    elif caller in allowed:
        ok = response.status_code < 400 or (response.status_code == 409
                                             and response.json()["error"]["code"] == "last_admin")
        assert ok, (method, path, caller, response.status_code, response.text)
    else:
        assert (response.status_code, response.json()["error"]["code"]) == (403, "role_forbidden"), (
            method, path, caller, response.text)


def test_the_matrix_lists_every_space_route(app):
    listed = {(m, re.sub(r"[0-9a-f-]{36}", "{}", p)) for m, p, _, _ in _endpoints(
        str(uuid.UUID(int=1)), {"viewer": str(uuid.UUID(int=2))}, {"item_id": str(uuid.UUID(int=3)), "sha256": ""},
        str(uuid.UUID(int=4)), str(uuid.UUID(int=5)), "viewer")}
    paths = owner_client(app).app.openapi()["paths"]
    routes = {(method.upper(), re.sub(r"\{[a-z_]+\}", "{}", path)) for path, operations in paths.items()
              if path.startswith(("/api/work/spaces/{space_id}", "/api/alerts/spaces")) for method in operations}
    resume = ("POST", "/api/alerts/spaces/{}/rules/{}/resume")  # covered by the pause/resume test below
    assert routes - listed == {resume}


def test_the_last_admin_cannot_leave_demote_or_be_revoked_and_the_sole_member_deletes_instead(app):
    ada = owner_client(app)
    sid = create_space(ada)["space_id"]
    me = call(ada, "GET", f"/api/work/spaces/{sid}").json()["me"]["member_id"]
    assert call(ada, "POST", f"/api/work/spaces/{sid}/leave").json()["error"]["code"] == "delete_space_instead"
    assert call(ada, "POST", f"/api/work/spaces/{sid}/members/{me}/role", {"role": "viewer"}).json()["error"]["code"] == "last_admin"
    bo = owner_client(app)
    bo_id = join(bo, invite(ada, sid, "admin")["code"], "Bo").json()["me"]["member_id"]
    assert call(ada, "POST", f"/api/work/spaces/{sid}/members/{bo_id}/role", {"role": "viewer"}).status_code == 200
    assert call(ada, "POST", f"/api/work/spaces/{sid}/leave").json()["error"]["code"] == "last_admin"
    assert call(ada, "POST", f"/api/work/spaces/{sid}/members/{me}/revoke").json()["error"]["code"] == "last_admin"
    assert call(bo, "POST", f"/api/work/spaces/{sid}/leave").status_code == 200


def test_an_admins_pending_invites_are_revoked_when_the_admin_role_ends(app):
    sid, people, ids, _ = team(app)
    rev = people["reviewer"]
    call(people["admin"], "POST", f"/api/work/spaces/{sid}/members/{ids['reviewer']}/role", {"role": "admin"})
    code = invite(rev, sid)["code"]
    call(people["admin"], "POST", f"/api/work/spaces/{sid}/members/{ids['reviewer']}/role", {"role": "reviewer"})
    assert join(owner_client(app), code, "Late").json()["error"]["code"] == "invite_not_found"


def test_space_rules_pause_resume_and_withdraw_write_the_trail_and_refuse_thesis_rules(app):
    sid, people, _, _ = team(app)
    admin = people["admin"]
    assert call(admin, "POST", f"/api/alerts/spaces/{sid}/rules",
                {"ticker": "AAPL", "kind": "thesis_check_changed", "params": {}}).status_code == 422
    rule = call(admin, "POST", f"/api/alerts/spaces/{sid}/rules", {"ticker": "AAPL", "kind": "filing", "params": {}}).json()
    assert rule["space_id"] == sid
    for action in ("pause", "resume", "withdraw"):
        assert call(admin, "POST", f"/api/alerts/spaces/{sid}/rules/{rule['rule_id']}/{action}").status_code == 200
    kinds = [e["kind"] for e in call(admin, "GET", f"/api/work/spaces/{sid}/events?limit=200").json()["events"]]
    assert kinds[-4:] == ["rule_created", "rule_paused", "rule_resumed", "rule_withdrawn"]
    assert call(admin, "GET", "/api/alerts/rules").json()["rules"] == []  # space rules are not personal rules


# --------------------------------------------------------------- invites --

def test_every_unusable_code_answers_the_same_404(app):
    ada = owner_client(app)
    sid = create_space(ada)["space_id"]
    used, revoked = invite(ada, sid)["code"], invite(ada, sid)
    assert join(owner_client(app), used, "Bo").status_code == 201
    call(ada, "POST", f"/api/work/spaces/{sid}/invites/{revoked['invite_id']}/revoke")
    unknown = "fai1_" + "a" * 52
    for code in ("not-a-code", unknown, used, revoked["code"]):
        response = join(owner_client(app), code, "Cy")
        assert (response.status_code, response.json()["error"]["code"]) == (404, "invite_not_found")
    listed = call(ada, "GET", f"/api/work/spaces/{sid}/invites").json()["invites"]
    assert {i["status"] for i in listed} == {"used", "revoked"} and all("code" not in i for i in listed)


def test_an_expired_code_answers_404_and_an_active_member_gets_already_member(app, stores):
    work_store, _ = stores
    ada = owner_client(app)
    sid = create_space(ada)["space_id"]
    created = invite(ada, sid)
    state = work_store._space_state
    stored = state.invites[uuid.UUID(created["invite_id"])]
    assert created["code"] not in repr(state.invites)  # only the hash is kept
    from dataclasses import replace
    from datetime import timedelta
    state.invites[stored.invite_id] = replace(stored, expires_at=stored.created_at - timedelta(seconds=1))
    assert join(owner_client(app), created["code"], "Bo").json()["error"]["code"] == "invite_not_found"
    assert join(ada, invite(ada, sid)["code"], "Ada2").json()["error"]["code"] == "already_member"


def test_join_attempts_share_the_link_budget(app):
    bo = owner_client(app)
    session.write_limiter.clear()
    codes = [bo.post("/api/work/spaces/join", json={"code": "fai1_x", "display_name": "Bo"}, headers=CSRF).status_code
             for _ in range(6)]
    assert codes == [404] * 5 + [429]


# --------------------------------------------------------------------- T3 --

def test_a_shared_item_is_the_exact_version_and_survives_everything_the_sharer_does(app):
    sid, people, _, _ = team(app)
    author, reviewer = people["author"], people["reviewer"]
    record = investigation("inv-v1")
    sha = save(author, record)
    wrong = call(author, "POST", f"/api/work/spaces/{sid}/items", {"record_id": "inv-v1", "expected_sha256": "0" * 64})
    assert (wrong.status_code, wrong.json()["error"]["code"]) == (409, "version_mismatch")
    item = call(author, "POST", f"/api/work/spaces/{sid}/items", {"record_id": "inv-v1", "expected_sha256": sha})
    assert item.status_code == 201
    again = call(author, "POST", f"/api/work/spaces/{sid}/items", {"record_id": "inv-v1", "expected_sha256": sha})
    assert (again.status_code, again.json()["item_id"]) == (200, item.json()["item_id"])
    path = f"/api/work/spaces/{sid}/items/{item.json()['item_id']}"
    before = call(reviewer, "GET", path).json()
    assert (before["body"], before["sha256"]) == (record["body"], sha)
    save(author, investigation("inv-v2", parents=("inv-v1",)))
    assert call(author, "POST", "/api/work/records/inv-v1/withdraw").status_code in (200, 201)
    assert call(author, "POST", "/api/work/owner/rotate", {"sign_out_other_devices": True}).status_code == 200
    assert call(author, "DELETE", "/api/work/owner", {"confirm": "delete all my saved research"}).status_code == 200
    after = call(reviewer, "GET", path).json()
    assert (after["body"], after["sha256"]) == (record["body"], sha)
    assert (after["shared_by"]["display_name"], after["shared_by"]["deleted"]) == ("Deleted member", True)


def test_withdrawn_and_unshareable_records_cannot_be_shared(app):
    sid, people, _, _ = team(app)
    author = people["author"]
    sha = save(author, note("n-1"))
    call(author, "POST", "/api/work/records/n-1/withdraw")
    response = call(author, "POST", f"/api/work/spaces/{sid}/items", {"record_id": "n-1", "expected_sha256": sha})
    assert response.json()["error"]["code"] == "record_withdrawn"
    layout = {"record_id": "lay-1", "kind": "workspace_layout", "parent_ids": [], "schema_version": 1, "body": "{}"}
    assert share(author, sid, layout).status_code == 422
    other = owner_client(app)  # another account's record id is just "not found"
    save(other, note("theirs"))
    assert call(author, "POST", f"/api/work/spaces/{sid}/items",
                {"record_id": "theirs", "expected_sha256": "0" * 64}).status_code == 404


# --------------------------------------------------------------------- T5 --

def test_a_new_version_never_inherits_the_earlier_approval(app):
    sid, people, _, _ = team(app)
    author, reviewer = people["author"], people["reviewer"]
    v1 = share(author, sid, investigation("inv-v1")).json()
    call(author, "POST", f"/api/work/spaces/{sid}/items/{v1['item_id']}/review-requests", {})
    decided = call(reviewer, "POST", f"/api/work/spaces/{sid}/items/{v1['item_id']}/decisions",
                   {"decision": "approved", "expected_sha256": v1["sha256"], "seen_seq": latest_seq(reviewer, sid)})
    assert decided.status_code == 201
    assert (decided.json()["actor"]["display_name"], decided.json()["item_sha256"]) == ("Rev", v1["sha256"])
    v2 = share(author, sid, investigation("inv-v2", parents=("inv-v1",)), supersedes_item_id=v1["item_id"]).json()
    assert v2["review"]["status"] == "not_submitted"
    listed = {i["item_id"]: i for i in call(reviewer, "GET", f"/api/work/spaces/{sid}/items").json()["items"]}
    assert listed[v1["item_id"]]["review"]["status"] == "approved"
    assert listed[v1["item_id"]]["review"]["decision_sha256"] == v1["sha256"]
    assert listed[v1["item_id"]]["superseded_by"] == v2["item_id"]
    assert (listed[v2["item_id"]]["review"]["approved_version_is_older"],
            listed[v2["item_id"]]["review"]["approved_item_id"]) == (True, v1["item_id"])


def test_supersedes_must_name_the_same_members_item_in_the_same_lineage(app):
    sid, people, _, _ = team(app)
    v1 = share(people["author"], sid, investigation("inv-v1")).json()
    other = share(people["reviewer"], sid, investigation("rev-v2", lineage="inv-1"), supersedes_item_id=v1["item_id"])
    assert other.status_code == 422
    unrelated = share(people["author"], sid, investigation("x-v1", lineage="inv-x"), supersedes_item_id=v1["item_id"])
    assert unrelated.status_code == 422


def test_decisions_check_the_version_staleness_self_review_and_retraction(app):
    sid, people, _, _ = team(app)
    author, reviewer, admin = people["author"], people["reviewer"], people["admin"]
    item = share(author, sid, investigation("inv-v1")).json()
    path = f"/api/work/spaces/{sid}/items/{item['item_id']}"
    seen = latest_seq(reviewer, sid)
    call(author, "POST", f"{path}/comments", {"text": "Updated the margin note"})
    stale = call(reviewer, "POST", f"{path}/decisions", {"decision": "approved", "expected_sha256": item["sha256"],
                                                         "seen_seq": seen})
    assert (stale.status_code, stale.json()["error"]["code"], stale.json()["error"]["latest_seq"]) == (
        409, "stale_review", seen + 1)
    mismatch = call(reviewer, "POST", f"{path}/decisions", {"decision": "approved", "expected_sha256": "0" * 64,
                                                            "seen_seq": seen + 1})
    assert mismatch.json()["error"]["code"] == "version_mismatch"
    own = share(admin, sid, note("admin-note")).json()
    self_review = call(admin, "POST", f"/api/work/spaces/{sid}/items/{own['item_id']}/decisions",
                       {"decision": "approved", "expected_sha256": own["sha256"], "seen_seq": 99})
    assert (self_review.status_code, self_review.json()["error"]["code"]) == (403, "self_review")
    call(author, "POST", f"{path}/retract")
    retracted = call(reviewer, "POST", f"{path}/decisions", {"decision": "approved", "expected_sha256": item["sha256"],
                                                             "seen_seq": 99})
    assert retracted.json()["error"]["code"] == "item_retracted"
    assert call(reviewer, "GET", path).json()["body"] is None


def test_comments_are_bounded(app):
    sid, people, _, _ = team(app)
    item = share(people["author"], sid, note("n-1")).json()
    path = f"/api/work/spaces/{sid}/items/{item['item_id']}/comments"
    assert call(people["author"], "POST", path, {"text": "x" * 4001}).status_code == 422


# --------------------------------------------------------------------- T6 --

def test_revocation_stops_access_and_alerts_and_rejoining_gives_a_new_member_id(app, stores):
    _, alert_store = stores
    sid, people, ids, _ = team(app)
    admin, viewer = people["admin"], people["viewer"]
    item = share(people["author"], sid, investigation("inv-v1")).json()
    rule = call(admin, "POST", f"/api/alerts/spaces/{sid}/rules", {"ticker": "AAPL", "kind": "filing", "params": {}}).json()
    event = {"dedupe_key": "filing:1", "kind": "filing", "ticker": "AAPL", "title": "AAPL filed a 10-Q", "body": "b",
             "explanation": {}}
    assert alert_store.add_space_event(sid, rule["rule_id"], event) == 4
    inbox = call(viewer, "GET", "/api/alerts/inbox").json()["events"]
    assert [(e["space_id"], e["space_name"]) for e in inbox] == [(sid, "Desk")]
    earlier = inbox[0]["event_id"]
    assert call(admin, "POST", f"/api/work/spaces/{sid}/members/{ids['viewer']}/revoke").status_code == 200
    base = f"/api/work/spaces/{sid}"
    for path in (base, f"{base}/items", f"{base}/items/{item['item_id']}", f"{base}/events",
                 f"{base}/items/{item['item_id']}/export", f"/api/alerts/spaces/{sid}/rules"):
        response = call(viewer, "GET", path)
        assert (response.status_code, response.json()["error"]["code"]) == (404, "space_not_found"), path
    assert call(viewer, "GET", "/api/work/spaces").json()["spaces"] == []
    assert call(viewer, "GET", "/api/alerts/inbox").json()["events"] == []
    assert call(viewer, "POST", f"/api/alerts/events/{earlier}/shown", {"channel": "os"}).status_code == 404
    assert call(viewer, "POST", f"/api/alerts/events/{earlier}/read").status_code == 404
    assert alert_store.add_space_event(sid, rule["rule_id"], {**event, "dedupe_key": "filing:2"}) == 3
    assert call(viewer, "GET", "/api/alerts/inbox").json()["events"] == []
    rejoined = join(viewer, invite(admin, sid)["code"], "Vic")
    assert rejoined.status_code == 201 and rejoined.json()["me"]["member_id"] != ids["viewer"]
    assert call(viewer, "GET", "/api/alerts/inbox").json()["events"] == []  # the old period's alerts stay hidden
    kinds = [e["kind"] for e in call(admin, "GET", f"{base}/events?limit=200").json()["events"]]
    assert kinds[-2:] == ["invite_created", "member_joined"] and "member_revoked" in kinds


# --------------------------------------------------------------------- T7 --

def test_ids_from_another_space_answer_404_through_this_spaces_paths(app):
    sid_a, people_a, ids_a, _ = team(app)
    sid_b, people_b, ids_b, _ = team(app)
    item_b = share(people_b["author"], sid_b, investigation("inv-b")).json()
    invite_b = invite(people_b["admin"], sid_b)
    rule_b = call(people_b["admin"], "POST", f"/api/alerts/spaces/{sid_b}/rules",
                  {"ticker": "AAPL", "kind": "filing", "params": {}}).json()
    admin_a, base = people_a["admin"], f"/api/work/spaces/{sid_a}"
    cases = [
        ("GET", f"{base}/items/{item_b['item_id']}", None, "item_not_found"),
        ("GET", f"{base}/items/{item_b['item_id']}/export", None, "item_not_found"),
        ("GET", f"{base}/events?item_id={item_b['item_id']}", None, "item_not_found"),
        ("POST", f"{base}/items/{item_b['item_id']}/comments", {"text": "x"}, "item_not_found"),
        ("POST", f"{base}/items/{item_b['item_id']}/retract", None, "item_not_found"),
        ("POST", f"{base}/invites/{invite_b['invite_id']}/revoke", None, "invite_not_found"),
        ("POST", f"{base}/members/{ids_b['viewer']}/role", {"role": "author"}, "member_not_found"),
        ("POST", f"{base}/members/{ids_b['viewer']}/revoke", None, "member_not_found"),
        ("POST", f"/api/alerts/spaces/{sid_a}/rules/{rule_b['rule_id']}/pause", None, "not_found"),
    ]
    for method, path, body, code in cases:
        response = call(admin_a, method, path, body)
        assert (response.status_code, response.json()["error"]["code"]) == (404, code), path
    for method, path in (("GET", f"/api/work/spaces/{sid_b}"), ("GET", f"/api/alerts/spaces/{sid_b}/rules")):
        assert call(admin_a, method, path).json()["error"]["code"] == "space_not_found"
    assert call(admin_a, "GET", f"/api/work/spaces/{uuid.uuid4()}").json()["error"]["code"] == "space_not_found"


def test_exports_by_anyone_but_the_sharer_are_forced_to_the_client_audience_with_provenance(app):
    sid, people, _, _ = team(app)
    item = share(people["author"], sid, investigation("inv-v1")).json()
    path = f"/api/work/spaces/{sid}/items/{item['item_id']}/export"
    mine = call(people["author"], "GET", f"{path}?audience=private&include=question,judgment")
    assert (mine.headers["x-export-audience"], "SECRET-VIEW" in mine.text) == ("private", True)
    theirs = call(people["viewer"], "GET", f"{path}?audience=private&include=question,judgment,notes")
    assert (theirs.status_code, theirs.headers["x-export-audience"], "SECRET-VIEW" in theirs.text) == (200, "client", False)
    assert "## Provenance" in theirs.text and item["sha256"] in theirs.text and "Team space: Desk" in theirs.text
    assert "Shared by Aut" in theirs.text and "Review status: not submitted" in theirs.text
    assert theirs.headers["cache-control"] == "no-store"


def test_only_the_work_store_spaces_and_alerts_code_reference_the_space_tables():
    pattern = re.compile(r"\b(work_spaces|space_members|space_invites|space_items|space_events)\b")
    allowed = {"fa/user_work/spaces.py", "fa/user_work/spaces_postgres.py", "fa/user_work/spaces_memory.py",
               "fa/user_work/postgres.py", "fa/alerts/store.py", "fa/alerts/evaluator.py"}
    found = {str(path.relative_to(ROOT)) for folder in ("fa", "api") for path in (ROOT / folder).rglob("*.py")
             if pattern.search(path.read_text(encoding="utf-8"))}
    assert found <= allowed, found - allowed


def test_invitation_codes_are_redacted_from_logs(app, caplog):
    code = "fai1_" + "abcdefghijklmnopqrstuvwxyz234567" + "a" * 20
    assert redaction.redact(f"join failed for {code}") == "join failed for fai1_***"
    redaction.install()
    with caplog.at_level(logging.WARNING):
        logging.getLogger("spaces-test").warning("code %s", code)
    assert code not in caplog.text


# --------------------------------------------------------------------- T9 --

def test_items_and_events_carry_attribution_and_time(app):
    sid, people, ids, _ = team(app)
    item = share(people["author"], sid, note("n-1")).json()
    assert (item["shared_by"]["member_id"], item["shared_by"]["display_name"], item["shared_by"]["name_verified"]) == (
        ids["author"], "Aut", False)
    events = call(people["viewer"], "GET", f"/api/work/spaces/{sid}/events?limit=200").json()
    seqs = [e["seq"] for e in events["events"]]
    assert seqs == list(range(1, len(seqs) + 1)) and events["latest_seq"] == seqs[-1]
    for event in events["events"]:
        assert event["at"] and event["actor"]["member_id"] and event["actor"]["short_id"]
    shared = [e for e in events["events"] if e["kind"] == "item_shared"][0]
    assert (shared["item_id"], shared["item_sha256"], shared["actor"]["display_name"]) == (
        item["item_id"], item["sha256"], "Aut")


def test_account_deletion_purges_a_sole_member_space_and_leaves_others_without_an_admin(app):
    ada = owner_client(app)
    solo = create_space(ada, "Solo")["space_id"]
    shared = create_space(ada, "Shared")["space_id"]
    bo = owner_client(app)
    join(bo, invite(ada, shared, "author")["code"], "Bo")
    share(ada, shared, note("ada-note"))
    summary = {s["name"]: s for s in call(ada, "GET", "/api/work/spaces").json()["spaces"]}
    assert (summary["Solo"]["sole_member"], summary["Shared"]["sole_admin"], summary["Shared"]["my_item_count"]) == (
        True, True, 1)
    assert call(ada, "DELETE", "/api/work/owner", {"confirm": "delete all my saved research"}).status_code == 200
    space = call(bo, "GET", f"/api/work/spaces/{shared}").json()
    assert space["has_admin"] is False
    gone = [m for m in space["members"] if m["status"] == "removed"]
    assert [(m["display_name"], m["deleted"]) for m in gone] == [("Deleted member", True)]
    items = call(bo, "GET", f"/api/work/spaces/{shared}/items").json()["items"]
    assert [i["shared_by"]["display_name"] for i in items] == ["Deleted member"]
    assert call(bo, "GET", f"/api/work/spaces/{solo}").json()["error"]["code"] == "space_not_found"
    assert call(bo, "POST", f"/api/work/spaces/{shared}/invites", {"role": "viewer"}).json()["error"]["code"] == "role_forbidden"

"""The research-account API (W1 and W2 through HTTP, W4 and W5 routes).

Runs the real application (session middleware, CSRF, body limits, error
envelope) on the memory store; the Postgres contract runs in
tests/integration.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from api import redaction, session
from api.limits import RateLimiter
from api.main import create_app
from api.routes import work
from api.services import company_metrics
from fa.user_work.models import Limits
from fa.user_work.store import MemoryWorkStore

FIXTURES = Path(__file__).parent / "fixtures" / "user_work"
PARITY = Path(__file__).resolve().parents[1] / "web" / "tests" / "fixtures" / "user_work" / "thesis-parity.json"
CSRF = {"X-Requested-With": "filings-analyst"}
V1 = (FIXTURES / "investigation-v1.json").read_text(encoding="utf-8")
V2 = (FIXTURES / "investigation-v2.json").read_text(encoding="utf-8")
ANSWER = (FIXTURES / "answer-snapshot.json").read_text(encoding="utf-8")
PIN = (FIXTURES / "pin-snapshot.json").read_text(encoding="utf-8")


@pytest.fixture(autouse=True)
def memory_store():
    store = MemoryWorkStore(Limits(record_max_chars=4_000_000, owner_max_records=50, owner_max_chars=10_000_000))
    work.configure_store(store)
    for limiter in (session.write_limiter, work.link_session_limiter, work.link_address_limiter):
        limiter.clear()
    yield store
    work.configure_store(None)


@pytest.fixture(scope="module")
def app():
    return create_app()


def client(app) -> TestClient:
    return TestClient(app)


def create(browser: TestClient) -> str:
    response = browser.post("/api/work/owner", headers=CSRF)
    assert response.status_code == 201
    return response.json()["recovery_key"]


def version_body(text: str) -> dict:
    value = json.loads(text)
    return {"record_id": value["id"], "kind": "investigation_version", "subject": value["ticker"],
            "lineage_id": value["investigationId"], "parent_ids": value["parentVersionIds"],
            "schema_version": value["schemaVersion"], "client_created_at": value["createdAt"], "body": text}


def note_body(record_id: str = "note-1", text: str = '{"version":2,"ticker":"GOLD","text":"Margins"}') -> dict:
    return {"record_id": record_id, "kind": "note_version", "subject": "GOLD", "lineage_id": "note-gold",
            "parent_ids": [], "schema_version": 2, "body": text}


@pytest.fixture
def owned(app):
    browser = client(app)
    key = create(browser)
    return browser, key


# ------------------------------------------------------------------ owner --

def test_creating_an_owner_returns_the_key_once_and_sets_a_signed_http_only_cookie(owned):
    browser, key = owned
    status = browser.get("/api/work/owner")
    assert key.startswith("fa1_") and key not in status.text
    assert status.json()["linked"] is True and status.headers["cache-control"] == "no-store"


def test_the_owner_cookie_has_the_specified_attributes(app):
    browser = client(app)
    response = browser.post("/api/work/owner", headers=CSRF)
    cookie = response.headers["set-cookie"].lower()
    assert all(part in cookie for part in ("fa_owner=", "httponly", "samesite=lax", "path=/", "max-age=34560000"))


def test_a_second_owner_cannot_be_created_on_a_linked_device(owned):
    browser, _key = owned
    assert browser.post("/api/work/owner", headers=CSRF).status_code == 409


def test_status_without_an_owner_is_unlinked_and_never_errors(app):
    assert client(app).get("/api/work/owner").json() == {
        "enabled": True, "durable": False, "linked": False, "created_at": None, "record_count": 0, "stored_chars": 0}


def test_status_says_when_the_server_has_no_work_store(app, monkeypatch):
    monkeypatch.setattr(work, "current_store", lambda: None)
    assert client(app).get("/api/work/owner").json()["enabled"] is False
    assert client(app).post("/api/work/owner", headers=CSRF).status_code == 503


@pytest.mark.parametrize(("method", "path"), [
    ("post", "/api/work/owner"), ("post", "/api/work/owner/link"), ("post", "/api/work/owner/rotate"),
    ("post", "/api/work/owner/unlink"), ("delete", "/api/work/owner"), ("post", "/api/work/records"),
    ("post", "/api/work/records/note-1/withdraw"), ("post", "/api/work/thesis/grade")])
def test_every_write_needs_the_csrf_header(app, method, path):
    response = client(app).request(method.upper(), path, json={})
    assert (response.status_code, response.json()["error"]["code"]) == (403, "csrf")


def test_another_device_links_with_the_key_and_reads_the_same_records(app, owned):
    browser, key = owned
    browser.post("/api/work/records", json=version_body(V1), headers=CSRF)
    other = client(app)
    linked = other.post("/api/work/owner/link", json={"recovery_key": key}, headers=CSRF)
    record_id = json.loads(V1)["id"]
    assert (linked.status_code, other.get(f"/api/work/records/{record_id}").json()["body"]) == (204, V1)


@pytest.mark.parametrize("wrong", ["fa1_" + "a" * 52, "not a key", "fa1_short"])
def test_a_wrong_key_gets_one_generic_401(app, owned, wrong):
    response = client(app).post("/api/work/owner/link", json={"recovery_key": wrong}, headers=CSRF)
    assert (response.status_code, response.json()["error"]) == (401, {"code": "invalid_key", "message": "That recovery key was not accepted."})


def test_link_attempts_are_limited_to_five_a_minute_per_session(app):
    browser = client(app)
    codes = [browser.post("/api/work/owner/link", json={"recovery_key": "fa1_" + "b" * 52}, headers=CSRF).status_code for _ in range(6)]
    assert codes == [401] * 5 + [429]


def test_link_attempts_are_limited_per_client_address(app, monkeypatch):
    monkeypatch.setattr(work, "link_address_limiter", RateLimiter(3, 3600))
    codes = [client(app).post("/api/work/owner/link", json={"recovery_key": "fa1_" + "c" * 52},
                              headers={**CSRF, "Fly-Client-IP": "203.0.113.9"}).status_code for _ in range(4)]
    assert codes == [401, 401, 401, 429]


def test_a_tampered_owner_cookie_is_rejected(app, owned):
    browser, _key = owned
    value = browser.cookies.get("fa_owner")
    browser.cookies.set("fa_owner", value[:-1] + ("0" if value[-1] != "0" else "1"))
    assert browser.get("/api/work/records").status_code == 401


def test_a_session_cookie_value_is_rejected_as_an_owner_cookie(app):
    browser = client(app)
    browser.cookies.set("fa_owner", session.session_token(session.new_session_id()))
    assert browser.get("/api/work/records").status_code == 401


def test_rotating_with_sign_out_invalidates_other_devices_and_the_old_key(app, owned):
    browser, old_key = owned
    other = client(app)
    other.post("/api/work/owner/link", json={"recovery_key": old_key}, headers=CSRF)
    rotated = browser.post("/api/work/owner/rotate", json={"sign_out_other_devices": True}, headers=CSRF)
    new_key = rotated.json()["recovery_key"]
    third = client(app)
    assert (other.get("/api/work/records").status_code, browser.get("/api/work/records").status_code,
            third.post("/api/work/owner/link", json={"recovery_key": old_key}, headers=CSRF).status_code,
            third.post("/api/work/owner/link", json={"recovery_key": new_key}, headers=CSRF).status_code) == (401, 200, 401, 204)


def test_rotating_without_sign_out_keeps_other_devices_linked(app, owned):
    browser, key = owned
    other = client(app)
    other.post("/api/work/owner/link", json={"recovery_key": key}, headers=CSRF)
    browser.post("/api/work/owner/rotate", json={"sign_out_other_devices": False}, headers=CSRF)
    assert other.get("/api/work/records").status_code == 200


def test_unlink_clears_this_devices_cookie(owned):
    browser, _key = owned
    assert browser.post("/api/work/owner/unlink", headers=CSRF).status_code == 204
    assert browser.get("/api/work/owner").json()["linked"] is False


def test_deleting_needs_the_exact_confirmation(owned):
    browser, _key = owned
    response = browser.request("DELETE", "/api/work/owner", json={"confirm": "yes"}, headers=CSRF)
    assert (response.status_code, response.json()["error"]["code"]) == (422, "confirmation_required")


def test_deleting_removes_the_owner_and_every_record(app, owned, memory_store):
    browser, key = owned
    browser.post("/api/work/records", json=note_body(), headers=CSRF)
    deleted = browser.request("DELETE", "/api/work/owner", json={"confirm": "delete all my saved research"}, headers=CSRF)
    relink = client(app).post("/api/work/owner/link", json={"recovery_key": key}, headers=CSRF)
    assert (deleted.json(), relink.status_code, browser.get("/api/work/owner").json()["linked"]) == ({"deleted_records": 1}, 401, False)


def test_keys_and_owner_cookies_never_reach_the_logs(app, caplog):
    redaction.install()
    caplog.set_level(logging.DEBUG)
    browser = client(app)
    key = create(browser)
    client(app).post("/api/work/owner/link", json={"recovery_key": key}, headers=CSRF)
    rotated = browser.post("/api/work/owner/rotate", json={"sign_out_other_devices": True}, headers=CSRF).json()["recovery_key"]
    cookie = browser.cookies.get("fa_owner")
    logging.getLogger("fa.test").error("a stray line with %s and %s and cookie %s", key, rotated, cookie)
    assert caplog.records and not any(secret in caplog.text for secret in (key, rotated, cookie))


# ---------------------------------------------------------------- records --

def test_a_saved_version_reads_back_byte_for_byte_with_its_sha256(owned):
    browser, _key = owned
    saved = browser.post("/api/work/records", json=version_body(V1), headers=CSRF)
    read = browser.get(f"/api/work/records/{saved.json()['record_id']}")
    digest = hashlib.sha256(V1.encode("utf-8")).hexdigest()
    assert (saved.status_code, saved.json()["sha256"], read.json()["body"], read.json()["sha256"]) == (201, digest, V1, digest)


def test_a_retry_is_existing_and_different_bytes_are_a_conflict(owned):
    browser, _key = owned
    first = browser.post("/api/work/records", json=note_body(), headers=CSRF)
    again = browser.post("/api/work/records", json=note_body(), headers=CSRF)
    changed = browser.post("/api/work/records", json=note_body(text='{"text":"other"}'), headers=CSRF)
    assert (first.json()["status"], again.status_code, again.json()["status"], changed.status_code) == ("created", 200, "existing", 409)


def test_a_record_over_the_bound_is_413(app, memory_store, monkeypatch):
    work.configure_store(MemoryWorkStore(Limits(record_max_chars=100, owner_max_records=5, owner_max_chars=500)))
    browser = client(app)
    create(browser)
    response = browser.post("/api/work/records", json=note_body(text=json.dumps({"text": "x" * 200})), headers=CSRF)
    assert (response.status_code, response.json()["error"]["code"]) == (413, "record_too_large")


def test_a_full_investigation_body_passes_the_larger_record_limit(owned):
    browser, _key = owned
    body = json.dumps({"version": 2, "ticker": "GOLD", "text": "x" * 1_000_000})
    assert browser.post("/api/work/records", json=note_body(text=body), headers=CSRF).status_code == 201


def test_other_routes_keep_the_application_body_limit(app):
    response = client(app).post("/api/work/owner/link", json={"recovery_key": "x" * 100_000}, headers=CSRF)
    assert response.status_code == 413


def test_an_investigation_version_must_match_its_metadata(owned):
    browser, _key = owned
    body = {**version_body(V1), "lineage_id": "investigation-other"}
    assert browser.post("/api/work/records", json=body, headers=CSRF).status_code == 422


def test_another_owners_record_is_404_and_no_owner_is_401(app, owned):
    browser, _key = owned
    browser.post("/api/work/records", json=note_body(), headers=CSRF)
    stranger = client(app)
    create(stranger)
    assert (stranger.get("/api/work/records/note-1").status_code, client(app).get("/api/work/records/note-1").status_code) == (404, 401)


def test_errors_from_owner_routes_are_not_cached(app):
    assert client(app).get("/api/work/records").headers["cache-control"] == "no-store"


def test_withdrawing_writes_one_tombstone_and_hides_the_record(owned):
    browser, _key = owned
    browser.post("/api/work/records", json=note_body(), headers=CSRF)
    first = browser.post("/api/work/records/note-1/withdraw", headers=CSRF)
    again = browser.post("/api/work/records/note-1/withdraw", headers=CSRF)
    hidden = browser.get("/api/work/records", params={"kind": "note_version"}).json()["records"]
    shown = browser.get("/api/work/records", params={"kind": "note_version", "include_withdrawn": True}).json()["records"]
    assert (first.json()["status"], again.json()["status"], hidden, [item["withdrawn"] for item in shown]) == ("created", "existing", [], [True])


def test_listing_pages_newest_first_with_a_cursor(owned):
    browser, _key = owned
    for index in range(3):
        browser.post("/api/work/records", json=note_body(f"note-{index}", json.dumps({"n": index})), headers=CSRF)
    first = browser.get("/api/work/records", params={"limit": 2}).json()
    second = browser.get("/api/work/records", params={"limit": 2, "cursor": first["next_cursor"]}).json()
    ids = [item["record_id"] for item in first["records"] + second["records"]]
    assert (sorted(ids), second["next_cursor"], "body" in first["records"][0]) == (["note-0", "note-1", "note-2"], None, False)


# ---------------------------------------------------------------- exports --

def test_the_restore_envelope_holds_every_saved_update_of_the_investigation(owned):
    browser, _key = owned
    for text in (V1, V2):
        browser.post("/api/work/records", json=version_body(text), headers=CSRF)
    response = browser.get("/api/work/export/investigations", params={"ids": json.loads(V1)["investigationId"]})
    envelope = response.json()
    assert (envelope["format"], len(envelope["records"]), envelope["warnings"], response.headers["cache-control"]) == (
        "filings-analyst-investigations", 2, [], "no-store")
    assert f'"record":{V1},' in response.text and f'"record":{V2},' in response.text


def test_the_restore_envelope_refuses_an_investigation_the_owner_does_not_have(owned):
    browser, _key = owned
    assert browser.get("/api/work/export/investigations", params={"ids": "investigation-unknown"}).status_code == 404


@pytest.mark.parametrize(("audience", "judgment"), [("private", True), ("client", False)])
def test_the_memo_export_passes_the_lint_and_respects_the_audience(owned, audience, judgment):
    browser, _key = owned
    record_id = browser.post("/api/work/records", json=version_body(V2), headers=CSRF).json()["record_id"]
    response = browser.get(f"/api/work/records/{record_id}/export", params={"format": "md", "audience": audience})
    assert (response.headers["x-export-lint"].startswith("pass"), "## Author's judgment" in response.text,
            response.headers["content-type"]) == (True, judgment, "text/markdown; charset=utf-8")


def test_the_html_memo_and_csv_table_export(owned):
    browser, _key = owned
    record_id = browser.post("/api/work/records", json=version_body(V2), headers=CSRF).json()["record_id"]
    html = browser.get(f"/api/work/records/{record_id}/export", params={"format": "html", "audience": "client"})
    table = browser.get(f"/api/work/records/{record_id}/export", params={"format": "csv"})
    assert (html.headers["x-export-lint"].startswith("pass"), table.content.startswith(b"\xef\xbb\xbflabel,value,unit"),
            "attachment" in table.headers["content-disposition"]) == (True, True, True)
    assert re.fullmatch(r"pass; rows=\d+; errors=0", table.headers["x-export-lint"])


def test_the_table_lint_header_reports_a_failing_row(owned):
    browser, _key = owned
    pin = json.loads(PIN)
    pin["bundle"]["citations"][1]["filed_date"] = None
    browser.post("/api/work/records", json={"record_id": pin["id"], "kind": "pin_snapshot", "subject": "GOLD", "lineage_id": None,
                                            "parent_ids": [], "schema_version": 2, "body": json.dumps(pin)}, headers=CSRF)
    table = browser.get(f"/api/work/records/{pin['id']}/export", params={"format": "csv"})
    assert table.headers["x-export-lint"] == "fail; rows=3; errors=1"


def test_the_cited_answer_export(owned):
    browser, _key = owned
    answer = json.loads(ANSWER)
    body = {"record_id": answer["id"], "kind": "answer_snapshot", "subject": answer["ticker"], "lineage_id": None,
            "parent_ids": [], "schema_version": 1, "body": ANSWER}
    browser.post("/api/work/records", json=body, headers=CSRF)
    response = browser.get(f"/api/work/records/{answer['id']}/export", params={"format": "md"})
    assert (response.headers["x-export-lint"].startswith("pass"), "[D606]" in response.text) == (True, True)


def test_an_unsupported_export_is_422(owned):
    browser, _key = owned
    browser.post("/api/work/records", json=note_body(), headers=CSRF)
    assert browser.get("/api/work/records/note-1/export", params={"format": "html"}).status_code == 422


# ----------------------------------------------------------------- thesis --

@pytest.fixture
def stub_metrics(monkeypatch):
    metrics = json.loads(PARITY.read_text(encoding="utf-8"))["metrics"]["base"]
    monkeypatch.setattr(company_metrics, "metrics_view", lambda ticker, mode="quarterly", peers=None: SimpleNamespace(
        model_dump=lambda mode="json": metrics))
    return metrics


def grade(browser: TestClient, **extra) -> dict:
    checks = [{"id": "rev", "metric": "revenue_yoy", "comparator": ">=", "threshold": 5},
              {"id": "eps", "metric": "eps_yoy", "comparator": ">=", "threshold": 0},
              {"id": "cons", "metric": "eps_vs_consensus", "comparator": ">=", "threshold": 0},
              {"id": "unit", "metric": "eps", "comparator": ">=", "threshold": 1, "unit": "%"}]
    response = browser.post("/api/work/thesis/grade", json={"ticker": "AAPL", "checks": checks, **extra}, headers=CSRF)
    assert response.status_code == 200, response.text
    return response.json()


def test_grading_returns_verdicts_with_evidence_period_and_filing(app, stub_metrics):
    results = {item["id"]: item for item in grade(client(app))["results"]}
    assert [results[key]["verdict"] for key in ("rev", "eps", "cons", "unit")] == ["met", "missed", "cannot_grade", "cannot_grade"]
    assert (results["rev"]["evidence_id"], results["rev"]["period_end"], results["rev"]["filed_at"], results["rev"]["accession"]) == (
        "DR", "2026-06-27", "2026-08-01", "0000320193-26-000070")


def test_a_grading_run_is_saved_as_a_grade_linked_to_its_checklist(stub_metrics, owned):
    browser, _key = owned
    browser.post("/api/work/records", json={"record_id": "thesis-1", "kind": "thesis_version", "subject": "AAPL",
                                            "lineage_id": "thesis-aapl", "parent_ids": [], "schema_version": 1,
                                            "body": '{"checks":[]}'}, headers=CSRF)
    result = grade(browser, save_as={"record_id": "grade-1", "thesis_version_id": "thesis-1"})
    stored = browser.get("/api/work/records/grade-1").json()
    assert (result["saved"]["status"], stored["kind"], stored["parent_ids"], json.loads(stored["body"])["results"]) == (
        "created", "thesis_grade", ["thesis-1"], result["results"])


def test_saving_a_grade_needs_an_owner(app, stub_metrics):
    response = client(app).post("/api/work/thesis/grade", json={
        "ticker": "AAPL", "checks": [{"id": "rev", "metric": "revenue_yoy", "comparator": ">=", "threshold": 5}],
        "save_as": {"record_id": "grade-1", "thesis_version_id": "thesis-1"}}, headers=CSRF)
    assert response.status_code == 401


def test_a_retry_with_the_same_body_and_other_metadata_is_a_conflict(owned):
    """S3 security review finding 6: the client must not believe metadata was saved that was not."""
    browser, _key = owned
    assert browser.post("/api/work/records", json=note_body(), headers=CSRF).status_code == 201
    retry = browser.post("/api/work/records", json={**note_body(), "subject": "MSFT", "lineage_id": "note-msft",
                                                    "schema_version": 3}, headers=CSRF)
    assert (retry.status_code, retry.json()["error"]["code"]) == (409, "record_conflict")


def test_a_record_planted_under_the_tombstone_id_makes_withdraw_a_conflict(owned, memory_store):
    browser, _key = owned
    browser.post("/api/work/records", json=note_body("note-1"), headers=CSRF)
    owner = memory_store.owner(work._signer().parse(browser.cookies.get("fa_owner")).owner_id)
    planted = {**note_body(work._tombstone_id(owner, "note-1"), '{"withdraws":"note-1"}')}
    assert browser.post("/api/work/records", json=planted, headers=CSRF).status_code == 201
    withdrawn = browser.post("/api/work/records/note-1/withdraw", headers=CSRF)
    assert (withdrawn.status_code, browser.get("/api/work/records/note-1").json()["withdrawn"]) == (409, False)


def test_withdraw_refuses_a_tombstone_id_that_holds_something_else(monkeypatch, owned, memory_store):
    """The route checks the returned record itself, whatever the store answered."""
    from fa.user_work.models import PutResult

    browser, _key = owned
    browser.post("/api/work/records", json=note_body("note-1"), headers=CSRF)
    browser.post("/api/work/records", json=note_body("note-2"), headers=CSRF)
    monkeypatch.setattr(memory_store, "put_record", lambda owner_id, record: PutResult(
        meta=memory_store.get_record(owner_id, "note-2").meta, status="existing"))
    withdrawn = browser.post("/api/work/records/note-1/withdraw", headers=CSRF)
    assert (withdrawn.status_code, withdrawn.json()["error"]["code"]) == (409, "record_conflict")


def test_a_record_cursor_without_a_zone_is_a_client_error(owned):
    """S3 security review finding 10: a naive cursor time is 422 invalid_cursor, not a 500."""
    import base64

    browser, _key = owned
    browser.post("/api/work/records", json=note_body(), headers=CSRF)
    cursor = base64.urlsafe_b64encode(json.dumps(["2026-01-01T00:00:00", "x"]).encode()).decode().rstrip("=")
    response = browser.get("/api/work/records", params={"cursor": cursor})
    assert (response.status_code, response.json()["error"]["code"]) == (422, "invalid_cursor")

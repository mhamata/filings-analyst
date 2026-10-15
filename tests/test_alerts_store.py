"""Alert store contract (M1), on memory and, with TEST_DATABASE_URL, on Postgres."""
from __future__ import annotations

import importlib.util
import secrets
import uuid
from pathlib import Path

import psycopg
import pytest

from fa.alerts import store as alert_store

SUPPORT = Path(__file__).resolve().parent / "integration" / "test_alerts_support.py"


def _support():
    spec = importlib.util.spec_from_file_location("alerts_support_for_store", SUPPORT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Backend:
    def __init__(self, store, new_owner, delete_owner, add_event):
        self.store, self.new_owner, self.delete_owner, self.add_event = store, new_owner, delete_owner, add_event


def _memory_backend():
    memory = alert_store.MemoryAlertStore()

    def add_event(owner, rule_id, n):
        return memory.add_event(owner, {"rule_id": rule_id, "kind": "8k_items", "ticker": "WABC",
                                        "title": f"event {n}", "body": "b", "accession": f"0000000000-26-{n:06d}",
                                        "form": "8-K", "items": ["2.02"], "accepted_at": None, "discovered_at": None,
                                        "source_url": None, "explanation": {}})["event_id"]
    return Backend(memory, lambda: str(uuid.uuid4()), memory.delete_owner, add_event)


@pytest.fixture(params=["memory", pytest.param("postgres", marks=pytest.mark.integration)])
def backend(request):
    if request.param == "memory":
        yield _memory_backend()
        return
    support = _support()
    base = support.disposable_url()
    schema, url, _ = support.create_alert_schema(base)
    try:
        def new_owner():
            with psycopg.connect(url) as connection:
                return support.new_owner(connection)

        def delete_owner(owner):
            with psycopg.connect(url) as connection:
                # Owner deletion is the purge path (sql/work/019); it sets the flag like the stores do.
                connection.execute("select set_config('fa.work_purge', 'on', true)")
                connection.execute("delete from work_owners where owner_id = %s", (owner,))

        def add_event(owner, rule_id, n):
            with psycopg.connect(url) as connection:
                return connection.execute(
                    """insert into alert_events (owner_id, rule_id, dedupe_key, kind, ticker, title, body,
                                                 accession, form, items, explanation, created_at)
                       values (%s, %s, %s, '8k_items', 'WABC', %s, 'b', %s, '8-K', '{2.02}', '{}'::jsonb,
                               now() + make_interval(secs => %s))
                       returning event_id::text""",
                    (owner, rule_id, f"filing:{n}", f"event {n}", f"0000000000-26-{n:06d}", n)).fetchone()[0]

        yield Backend(alert_store.PostgresAlertStore(lambda: psycopg.connect(url)), new_owner, delete_owner, add_event)
    finally:
        support.drop_schema(base, schema)


def rule(backend, owner, kind="8k_items", params=None):
    return backend.store.create_rule(owner, ticker="wabc", cik=311094, kind=kind,
                                     params=params if params is not None else {"items": ["2.02"]})


def test_a_created_rule_is_active_at_version_one(backend):
    created = rule(backend, backend.new_owner())
    assert (created["ticker"], created["status"], created["version"], created["params"]) == (
        "WABC", "active", 1, {"items": ["2.02"]})


def test_rules_are_listed_for_their_owner_only(backend):
    mine, theirs = backend.new_owner(), backend.new_owner()
    rule(backend, mine)
    assert (len(backend.store.list_rules(mine)), backend.store.list_rules(theirs)) == (1, [])


def test_an_invalid_rule_is_rejected(backend):
    with pytest.raises(alert_store.Invalid):
        rule(backend, backend.new_owner(), params={"items": ["2.2"]})


def test_an_edit_with_the_current_version_bumps_it(backend):
    owner = backend.new_owner()
    created = rule(backend, owner)
    edited = backend.store.edit_rule(owner, created["rule_id"], version=1, params={"items": ["5.02"]})
    assert (edited["version"], edited["params"]) == (2, {"items": ["5.02"]})


def test_an_edit_with_a_stale_version_conflicts(backend):
    owner = backend.new_owner()
    created = rule(backend, owner)
    backend.store.edit_rule(owner, created["rule_id"], version=1, params={"items": ["5.02"]})
    with pytest.raises(alert_store.Conflict):
        backend.store.edit_rule(owner, created["rule_id"], version=1, params={"items": ["1.01"]})


def test_pause_resume_and_withdraw_move_the_status(backend):
    owner = backend.new_owner()
    rule_id = rule(backend, owner)["rule_id"]
    states = [backend.store.change_status(owner, rule_id, action)["status"]
              for action in ("pause", "resume", "withdraw")]
    assert states == ["paused", "active", "withdrawn"]


def test_a_withdrawn_rule_cannot_be_resumed(backend):
    owner = backend.new_owner()
    rule_id = rule(backend, owner)["rule_id"]
    backend.store.change_status(owner, rule_id, "withdraw")
    with pytest.raises(alert_store.Conflict):
        backend.store.change_status(owner, rule_id, "resume")


def test_resuming_an_active_rule_conflicts(backend):
    owner = backend.new_owner()
    with pytest.raises(alert_store.Conflict):
        backend.store.change_status(owner, rule(backend, owner)["rule_id"], "resume")


def test_every_change_is_audited_in_order(backend):
    owner = backend.new_owner()
    rule_id = rule(backend, owner)["rule_id"]
    backend.store.edit_rule(owner, rule_id, version=1, params={"items": ["5.02"]})
    backend.store.change_status(owner, rule_id, "pause")
    backend.store.change_status(owner, rule_id, "withdraw")
    assert [c["action"] for c in backend.store.rule_changes(owner, rule_id)] == ["create", "edit", "pause", "withdraw"]


def test_the_audit_keeps_before_and_after(backend):
    owner = backend.new_owner()
    rule_id = rule(backend, owner)["rule_id"]
    backend.store.change_status(owner, rule_id, "pause")
    change = backend.store.rule_changes(owner, rule_id)[-1]
    assert (change["before"]["status"], change["after"]["status"]) == ("active", "paused")


def test_another_owners_rule_is_not_found(backend):
    owner, other = backend.new_owner(), backend.new_owner()
    rule_id = rule(backend, owner)["rule_id"]
    with pytest.raises(alert_store.NotFound):
        backend.store.change_status(other, rule_id, "pause")


def test_another_owners_rule_audit_is_not_found(backend):
    owner, other = backend.new_owner(), backend.new_owner()
    rule_id = rule(backend, owner)["rule_id"]
    with pytest.raises(alert_store.NotFound):
        backend.store.rule_changes(other, rule_id)


def test_a_malformed_id_is_not_found(backend):
    with pytest.raises(alert_store.NotFound):
        backend.store.change_status(backend.new_owner(), "not-a-uuid", "pause")


def test_a_watchlist_is_created_then_updated_with_its_version(backend):
    owner, list_id = backend.new_owner(), str(uuid.uuid4())
    backend.store.put_watchlist(owner, list_id, name="Core", tickers=["aapl", "msft"], version=None)
    updated = backend.store.put_watchlist(owner, list_id, name="Core", tickers=["AAPL"], version=1)
    assert (updated["version"], updated["tickers"]) == (2, ["AAPL"])


def test_a_stale_watchlist_version_conflicts(backend):
    owner, list_id = backend.new_owner(), str(uuid.uuid4())
    backend.store.put_watchlist(owner, list_id, name="Core", tickers=["AAPL"], version=None)
    backend.store.put_watchlist(owner, list_id, name="Core", tickers=["MSFT"], version=1)
    with pytest.raises(alert_store.Conflict):
        backend.store.put_watchlist(owner, list_id, name="Core", tickers=["NVDA"], version=1)


def test_another_owners_watchlist_is_not_found(backend):
    owner, list_id = backend.new_owner(), str(uuid.uuid4())
    backend.store.put_watchlist(owner, list_id, name="Core", tickers=["AAPL"], version=None)
    with pytest.raises(alert_store.NotFound):
        backend.store.get_watchlist(backend.new_owner(), list_id)


def test_a_watchlist_rejects_a_bad_ticker(backend):
    with pytest.raises(alert_store.Invalid):
        backend.store.put_watchlist(backend.new_owner(), str(uuid.uuid4()), name="x", tickers=["not a ticker"],
                                    version=None)


def test_the_inbox_is_newest_first_and_pages_by_cursor(backend):
    owner = backend.new_owner()
    rule_id = rule(backend, owner)["rule_id"]
    for n in (1, 2, 3):
        backend.add_event(owner, rule_id, n)
    first = backend.store.inbox(owner, limit=2)
    second = backend.store.inbox(owner, limit=2, cursor=first["next_cursor"])
    assert ([e["title"] for e in first["events"]], [e["title"] for e in second["events"]],
            second["next_cursor"]) == (["event 3", "event 2"], ["event 1"], None)


def test_shown_records_only_the_first_time_and_channel(backend):
    owner = backend.new_owner()
    event_id = backend.add_event(owner, rule(backend, owner)["rule_id"], 1)
    first = backend.store.mark_shown(owner, event_id, "os")
    again = backend.store.mark_shown(owner, event_id, "web")
    assert (again["shown_at"], again["shown_channel"]) == (first["shown_at"], "os")


def test_unseen_and_unread_filters(backend):
    owner = backend.new_owner()
    rule_id = rule(backend, owner)["rule_id"]
    seen, unseen = backend.add_event(owner, rule_id, 1), backend.add_event(owner, rule_id, 2)
    backend.store.mark_shown(owner, seen, "web")
    backend.store.mark_read(owner, unseen)
    assert ([e["event_id"] for e in backend.store.inbox(owner, status="unseen")["events"]],
            [e["event_id"] for e in backend.store.inbox(owner, status="unread")["events"]]) == ([unseen], [seen])


def test_another_owners_event_is_not_found(backend):
    owner = backend.new_owner()
    event_id = backend.add_event(owner, rule(backend, owner)["rule_id"], 1)
    with pytest.raises(alert_store.NotFound):
        backend.store.mark_read(backend.new_owner(), event_id)


def test_an_unknown_inbox_status_is_invalid(backend):
    with pytest.raises(alert_store.Invalid):
        backend.store.inbox(backend.new_owner(), status="everything")


def test_deleting_the_owner_removes_rules_watchlists_and_events(backend):
    owner = backend.new_owner()
    backend.add_event(owner, rule(backend, owner)["rule_id"], 1)
    backend.store.put_watchlist(owner, str(uuid.uuid4()), name="Core", tickers=["AAPL"], version=None)
    backend.delete_owner(owner)
    assert (backend.store.list_rules(owner), backend.store.list_watchlists(owner),
            backend.store.inbox(owner)["events"]) == ([], [], [])


def test_the_rule_quota_is_enforced(backend, monkeypatch):
    monkeypatch.setattr(alert_store, "MAX_RULES_PER_OWNER", 1)
    owner = backend.new_owner()
    rule(backend, owner)
    with pytest.raises(alert_store.TooMany):
        rule(backend, owner)


def test_a_cursor_that_is_not_ours_is_invalid():
    with pytest.raises(alert_store.Invalid):
        alert_store.decode_cursor(secrets.token_urlsafe(12))

"""Team spaces on Postgres (PHASE-9-SPEC T1, T3-T9, sql/work/020).

Each test gets a throwaway schema in ``filings_analyst_test`` with
sql/work/017-020 applied (test_alerts_support), and drops it afterwards.
Space alerts go through the evaluator's real insert statement.
"""
from __future__ import annotations

import json
import secrets
import threading
import uuid
from types import SimpleNamespace

import psycopg
import pytest
from psycopg.types.json import Jsonb

import test_alerts_support as support
from fa.alerts import evaluator
from fa.alerts.store import NotFound, PostgresAlertStore
from fa.user_work.models import RecordInput
from fa.user_work.postgres import PostgresWorkStore
from fa.user_work.spaces import SpaceError, SpaceLimits, SpaceNotFound

pytestmark = pytest.mark.integration


@pytest.fixture
def db():
    base = support.disposable_url()
    schema, url, used_017 = support.create_alert_schema(base)
    assert used_017
    try:
        yield SimpleNamespace(url=url, work=PostgresWorkStore(url, pooled=False),
                              alerts=PostgresAlertStore(lambda: psycopg.connect(url)))
    finally:
        support.drop_schema(base, schema)


def new_owner(db) -> uuid.UUID:
    return db.work.create_owner(secrets.token_bytes(32)).owner_id


def save(db, owner_id, record_id, *, kind="investigation_version", lineage="inv-1", parents=(), body=None) -> str:
    if body is None and kind == "investigation_version":
        body = json.dumps({"id": record_id, "investigationId": lineage, "ticker": "AAPL",
                           "parentVersionIds": list(parents), "schemaVersion": 1, "content": {"title": "T"}})
    record = RecordInput(record_id=record_id, kind=kind, subject="AAPL", lineage_id=lineage, parent_ids=tuple(parents),
                         schema_version=1, client_created_at=None, body=body or json.dumps({"text": record_id}))
    return db.work.put_record(owner_id, record).meta.sha256.hex()


def team(db):
    spaces = db.work.spaces
    admin = new_owner(db)
    sid = spaces.create(admin, "Desk", "Ada")["space_id"]
    owners, members = {"admin": admin}, {}
    for role, name in (("viewer", "Vic"), ("author", "Aut"), ("reviewer", "Rev")):
        owners[role] = new_owner(db)
        members[role] = spaces.join(owners[role], spaces.create_invite(admin, sid, role)["code"], name)["me"]["member_id"]
    members["admin"] = spaces.get(admin, sid)["me"]["member_id"]
    return sid, owners, members


def share(db, owner_id, sid, record_id, **kwargs):
    sha = save(db, owner_id, record_id, **kwargs)
    return db.work.spaces.share(owner_id, sid, record_id, sha)[0]


def code_of(call) -> str:
    with pytest.raises(SpaceError) as caught:
        call()
    return caught.value.code


# --------------------------------------------------------------------- T1 --

def test_spaces_are_created_listed_read_and_deleted_on_postgres(db):
    spaces = db.work.spaces
    ada = new_owner(db)
    created = spaces.create(ada, "Desk", "Ada")
    sid = created["space_id"]
    assert (created["me"]["role"], [s["space_id"] for s in spaces.list_mine(ada)]) == ("admin", [sid])
    assert spaces.get(ada, sid)["name"] == "Desk"
    assert spaces.delete(ada, sid) == 0
    assert code_of(lambda: spaces.get(ada, sid)) == "space_not_found"
    with psycopg.connect(db.url) as connection:
        assert connection.execute("select count(*) from space_events").fetchone()[0] == 0


def test_the_daily_space_limit_holds_on_postgres(db):
    db.work.spaces.limits = SpaceLimits(spaces_per_owner_per_day=1)
    ada = new_owner(db)
    db.work.spaces.create(ada, "One", "Ada")
    assert code_of(lambda: db.work.spaces.create(ada, "Two", "Ada")) == "space_limit"


# --------------------------------------------------------------------- T3 --

def test_a_shared_item_is_byte_identical_whatever_the_sharer_does_later(db):
    sid, owners, members = team(db)
    author = owners["author"]
    sha = save(db, author, "inv-v1")
    source = db.work.get_record(author, "inv-v1")
    assert code_of(lambda: db.work.spaces.share(author, sid, "inv-v1", "0" * 64)) == "version_mismatch"
    item, created = db.work.spaces.share(author, sid, "inv-v1", sha)
    again, created_again = db.work.spaces.share(author, sid, "inv-v1", sha)
    assert created and not created_again and again["item_id"] == item["item_id"]
    save(db, author, "inv-v2", parents=("inv-v1",))
    db.work.put_record(author, RecordInput(record_id="tomb-1", kind="tombstone", subject="AAPL", lineage_id="inv-1",
                                           parent_ids=("inv-v1",), schema_version=1, client_created_at=None,
                                           body='{"withdraws":"inv-v1"}'))
    db.work.rotate_key(author, secrets.token_bytes(32), sign_out_other_devices=True)
    db.work.delete_owner(author)
    read = db.work.spaces.get_item(owners["reviewer"], sid, item["item_id"])
    assert (read["body"], read["sha256"]) == (source.body, sha)
    assert (read["shared_by"]["member_id"], read["shared_by"]["display_name"]) == (members["author"], "Deleted member")


# --------------------------------------------------------------------- T4 --

@pytest.mark.parametrize("table", ["space_events", "space_items"])
@pytest.mark.parametrize("statement", ["update {t} set space_id = space_id", "delete from {t}", "truncate {t} cascade"])
def test_the_trail_and_items_reject_direct_sql_changes_outside_the_purge_flag(db, table, statement):
    sid, owners, _ = team(db)
    share(db, owners["author"], sid, "inv-v1")
    with psycopg.connect(db.url) as connection:
        with pytest.raises(psycopg.Error):
            connection.execute(statement.format(t=table))
        connection.rollback()
        if statement.startswith("update"):
            connection.execute("select set_config('fa.work_purge', 'on', true)")
            with pytest.raises(psycopg.Error):  # UPDATE is rejected even under the flag
                connection.execute(statement.format(t=table))
            connection.rollback()
        else:
            connection.execute("select set_config('fa.work_purge', 'on', true)")
            connection.execute(statement.format(t=table))
            connection.rollback()


def test_a_space_row_is_removed_only_by_a_purge(db):
    sid, _, _ = team(db)
    with psycopg.connect(db.url) as connection:
        with pytest.raises(psycopg.Error):
            connection.execute("delete from work_spaces where space_id = %s", (sid,))


def test_every_write_appends_exactly_one_event_with_the_next_seq(db):
    spaces = db.work.spaces
    sid, owners, members = team(db)  # create + 3 x (invite, join) = 7 writes
    item = share(db, owners["author"], sid, "inv-v1")
    spaces.request_review(owners["author"], sid, item["item_id"])
    spaces.comment(owners["reviewer"], sid, item["item_id"], "Checked the margin bridge")
    seen = spaces.events(owners["reviewer"], sid)["latest_seq"]
    spaces.decide(owners["reviewer"], sid, item["item_id"], "approved", item["sha256"], seen)
    spaces.change_role(owners["admin"], sid, members["viewer"], "author")
    spaces.revoke_member(owners["admin"], sid, members["viewer"])
    with psycopg.connect(db.url) as connection:
        seqs = [r[0] for r in connection.execute("select seq from space_events where space_id = %s order by seq",
                                                 (sid,)).fetchall()]
        next_seq = connection.execute("select next_seq from work_spaces where space_id = %s", (sid,)).fetchone()[0]
    assert seqs == list(range(1, 14)) and next_seq == 14


# --------------------------------------------------------------------- T5 --

def test_a_new_version_starts_unreviewed_on_postgres(db):
    spaces = db.work.spaces
    sid, owners, _ = team(db)
    v1 = share(db, owners["author"], sid, "inv-v1")
    spaces.decide(owners["reviewer"], sid, v1["item_id"], "approved", v1["sha256"], 99)
    sha2 = save(db, owners["author"], "inv-v2", parents=("inv-v1",))
    v2, _ = spaces.share(owners["author"], sid, "inv-v2", sha2, v1["item_id"])
    listed = {i["item_id"]: i for i in spaces.list_items(owners["viewer"], sid)[0]}
    assert listed[v2["item_id"]]["review"]["status"] == "not_submitted"
    assert listed[v1["item_id"]]["review"]["status"] == "approved"
    assert listed[v2["item_id"]]["review"]["approved_version_is_older"] is True


# --------------------------------------------------------------------- T6 --

def _insert(connection, rule_id: str, key: str) -> int:
    with connection.cursor() as cursor:
        cursor.execute(evaluator._INSERT_EVENT, {
            "rule_id": rule_id, "dedupe_key": key, "accession": "0000320193-26-000001", "form": "10-Q", "items": [],
            "accepted_at": None, "discovered_at": None, "title": "AAPL filed a 10-Q", "body": "b",
            "explanation": Jsonb({}), "source_url": None, "run_id": None})
        return len(cursor.fetchall())


def test_revocation_stops_space_alert_delivery_through_the_evaluator_insert(db):
    sid, owners, members = team(db)
    rule = db.alerts.create_space_rule(str(owners["admin"]), sid, ticker="AAPL", cik=320193, kind="filing", params={})
    with psycopg.connect(db.url) as connection:
        assert _insert(connection, rule["rule_id"], "filing:1") == 4
        assert _insert(connection, rule["rule_id"], "filing:1") == 0
        connection.commit()
    viewer = str(owners["viewer"])
    inbox = db.alerts.inbox(viewer)["events"]
    assert [(e["space_id"], e["space_name"]) for e in inbox] == [(sid, "Desk")]
    earlier = inbox[0]["event_id"]
    db.work.spaces.revoke_member(owners["admin"], sid, members["viewer"])
    with psycopg.connect(db.url) as connection:
        assert _insert(connection, rule["rule_id"], "filing:2") == 3
        connection.commit()
        delivered = {r[0] for r in connection.execute(
            "select owner_id::text from alert_events where dedupe_key = 'filing:2'").fetchall()}
    assert viewer not in delivered
    assert db.alerts.inbox(viewer)["events"] == []
    for mark in (lambda: db.alerts.mark_shown(viewer, earlier, "os"), lambda: db.alerts.mark_read(viewer, earlier)):
        with pytest.raises(NotFound):
            mark()
    assert len(db.alerts.inbox(str(owners["author"]))["events"]) == 2
    code = db.work.spaces.create_invite(owners["admin"], sid, "viewer")["code"]
    rejoined = db.work.spaces.join(owners["viewer"], code, "Vic")
    assert rejoined["me"]["member_id"] != members["viewer"]
    assert db.alerts.inbox(viewer)["events"] == []


def test_personal_rules_still_write_one_event_per_dedupe_key(db):
    with psycopg.connect(db.url) as connection:
        owner = support.new_owner(connection)
        rule_id = support.new_rule(connection, owner, "filing", {})
        assert (_insert(connection, rule_id, "k"), _insert(connection, rule_id, "k")) == (1, 0)


def test_a_space_rule_is_never_a_thesis_rule_and_has_exactly_one_principal(db):
    sid, owners, _ = team(db)
    with psycopg.connect(db.url) as connection:
        for owner_id, space_id, kind in ((None, sid, "thesis_check_changed"), (str(owners["admin"]), sid, "filing"),
                                         (None, None, "filing")):
            with pytest.raises(psycopg.errors.CheckViolation):
                connection.execute("insert into alert_rules (rule_id, owner_id, space_id, ticker, cik, kind) "
                                   "values (%s, %s, %s, 'AAPL', 320193, %s)", (uuid.uuid4(), owner_id, space_id, kind))
            connection.rollback()


# --------------------------------------------------------------------- T7 --

def test_ids_from_another_space_are_not_found_on_postgres(db):
    sid_a, owners_a, _ = team(db)
    sid_b, owners_b, members_b = team(db)
    item_b = share(db, owners_b["author"], sid_b, "inv-b")
    rule_b = db.alerts.create_space_rule(str(owners_b["admin"]), sid_b, ticker="AAPL", cik=320193, kind="filing",
                                         params={})
    spaces, admin_a = db.work.spaces, owners_a["admin"]
    assert code_of(lambda: spaces.get_item(admin_a, sid_a, item_b["item_id"])) == "item_not_found"
    assert code_of(lambda: spaces.revoke_member(admin_a, sid_a, members_b["viewer"])) == "member_not_found"
    assert code_of(lambda: spaces.get(admin_a, sid_b)) == "space_not_found"
    with pytest.raises(NotFound):
        db.alerts.change_space_rule_status(str(admin_a), sid_a, rule_b["rule_id"], "pause")
    with pytest.raises(SpaceNotFound):
        db.alerts.list_space_rules(str(admin_a), sid_b)


# --------------------------------------------------------------------- T8 --

def _race(*calls):
    barrier = threading.Barrier(len(calls))
    results: list = [None] * len(calls)

    def run(index, call):
        barrier.wait()
        try:
            results[index] = call()
        except SpaceError as error:
            results[index] = error

    threads = [threading.Thread(target=run, args=(i, c)) for i, c in enumerate(calls)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    return results


def test_concurrent_decisions_are_serialised_and_a_stale_one_is_refused_until_reread(db):
    spaces = db.work.spaces
    sid, owners, _ = team(db)
    item = share(db, owners["author"], sid, "inv-v1")
    seen = spaces.events(owners["viewer"], sid)["latest_seq"]
    results = _race(lambda: spaces.decide(owners["reviewer"], sid, item["item_id"], "approved", item["sha256"], seen),
                    lambda: spaces.decide(owners["admin"], sid, item["item_id"], "changes_requested", item["sha256"], seen))
    refused = [r for r in results if isinstance(r, SpaceError)]
    assert len(refused) == 1 and refused[0].code == "stale_review" and refused[0].extra["latest_seq"] == seen + 1
    loser = owners["reviewer"] if isinstance(results[0], SpaceError) else owners["admin"]
    decision = "approved" if loser == owners["reviewer"] else "changes_requested"
    retried = spaces.decide(loser, sid, item["item_id"], decision, item["sha256"], refused[0].extra["latest_seq"])
    recorded = [e for e in spaces.events(owners["viewer"], sid, item_id=item["item_id"])["events"]
                if e["kind"] in ("approved", "changes_requested")]
    assert len(recorded) == 2 and recorded[0]["seq"] < recorded[1]["seq"] == retried["seq"]
    status = spaces.get_item(owners["viewer"], sid, item["item_id"])["review"]["status"]
    assert status == decision


def test_a_revocation_racing_writes_never_leaves_a_write_after_it(db):
    spaces = db.work.spaces
    sid, owners, members = team(db)
    item = share(db, owners["admin"], sid, "inv-admin")
    stop = threading.Event()

    def keep_commenting():
        for n in range(200):
            try:
                spaces.comment(owners["author"], sid, item["item_id"], f"note {n}")
            except SpaceNotFound:
                stop.set()
                return

    writer = threading.Thread(target=keep_commenting)
    writer.start()
    spaces.comment(owners["admin"], sid, item["item_id"], "start")
    spaces.revoke_member(owners["admin"], sid, members["author"])
    writer.join(60)
    assert stop.is_set()
    with psycopg.connect(db.url) as connection:
        revoked_at = connection.execute("select seq from space_events where space_id = %s and kind = 'member_revoked'",
                                        (sid,)).fetchone()[0]
        later = connection.execute("select count(*) from space_events where space_id = %s and actor_member_id = %s "
                                   "and seq > %s", (sid, members["author"], revoked_at)).fetchone()[0]
    assert later == 0


# --------------------------------------------------------------------- T9 --

def test_account_deletion_purges_sole_member_spaces_and_scrubs_names_elsewhere(db):
    spaces = db.work.spaces
    sid, owners, members = team(db)
    solo = spaces.create(owners["author"], "Solo", "Aut")["space_id"]
    share(db, owners["author"], solo, "inv-solo")
    item = share(db, owners["author"], sid, "inv-v1")
    db.work.delete_owner(owners["author"])
    with psycopg.connect(db.url) as connection:
        assert connection.execute("select count(*) from work_spaces where space_id = %s", (solo,)).fetchone()[0] == 0
        assert connection.execute("select count(*) from space_members where owner_id = %s",
                                  (owners["author"],)).fetchone()[0] == 0
    trail = spaces.events(owners["viewer"], sid, limit=200)["events"]
    removed = [e for e in trail if e["kind"] == "member_removed"]
    assert [(e["actor"]["member_id"], e["actor"]["display_name"]) for e in removed] == [
        (members["author"], "Deleted member")]
    listed = spaces.list_items(owners["viewer"], sid)[0]
    assert [(i["item_id"], i["shared_by"]["display_name"]) for i in listed] == [(item["item_id"], "Deleted member")]

"""Regression tests on Postgres for the phase 9 security review fixes (S9-SECURITY-REVIEW F2-F5, F8).

Each test gets a throwaway schema with sql/work/017-021 applied (the ``db`` fixture of
test_spaces_database), and drops it afterwards.
"""
from __future__ import annotations

import threading
import time
import uuid
from types import SimpleNamespace

import psycopg
import pytest
from psycopg.types.json import Jsonb

from fa.alerts import evaluator
from fa.alerts.store import TooMany
from fa.user_work.models import Limits
from fa.user_work.spaces import DELETE_SPACE_CONFIRMATION, SpaceLimits, Spaces, remove_owner
from fa.user_work.spaces_postgres import PostgresSpaceTx
from test_spaces_database import code_of, db, new_owner, save, share  # noqa: F401  (db is a fixture)

pytestmark = pytest.mark.integration


# ---------------------------------------------------------------- F3 --

def test_deleting_spaces_does_not_reset_the_daily_creation_limit(db):
    spaces = db.work.spaces
    spaces.limits = SpaceLimits(spaces_per_owner_per_day=3)
    admin = new_owner(db)
    for number in range(3):
        space_id = spaces.create(admin, f"Desk {number}", "Ada")["space_id"]
        spaces.delete(admin, space_id)
    assert code_of(lambda: spaces.create(admin, "Desk 4", "Ada")) == "space_limit"


def test_the_creation_log_goes_with_the_research_account(db):
    admin = new_owner(db)
    db.work.spaces.create(admin, "Desk", "Ada")
    db.work.delete_owner(admin)
    with psycopg.connect(db.url) as connection:
        assert connection.execute("select count(*) from space_creations where owner_id = %s",
                                  (admin,)).fetchone()[0] == 0


# ---------------------------------------------------------------- F2 --

def _limited_store(db, **limits):
    from fa.user_work.postgres import PostgresWorkStore

    return PostgresWorkStore(db.url, Limits(**limits), pooled=False)


def test_copies_shared_across_spaces_count_against_the_owners_record_limit(db):
    store = _limited_store(db, owner_max_records=3)
    ann = new_owner(db)
    sha = save(db, ann, "v1")
    save(db, ann, "v2", lineage="inv-2")
    first, second = (store.spaces.create(ann, f"Desk {n}", "Ann")["space_id"] for n in (1, 2))
    store.spaces.share(ann, first, "v1", sha)
    assert code_of(lambda: store.spaces.share(ann, second, "v1", sha)) == "quota_exceeded"


def test_concurrent_shares_into_different_spaces_respect_the_owner_limit(db):
    store = _limited_store(db, owner_max_records=3)
    ann = new_owner(db)
    sha = save(db, ann, "v1")
    space_ids = [store.spaces.create(ann, f"Desk {n}", "Ann")["space_id"] for n in range(4)]
    barrier, outcomes = threading.Barrier(4), []

    def attempt(space_id):
        barrier.wait()
        try:
            store.spaces.share(ann, space_id, "v1", sha)
            outcomes.append("ok")
        except Exception as error:  # noqa: BLE001  (the outcome is the assertion)
            outcomes.append(getattr(error, "code", type(error).__name__))

    threads = [threading.Thread(target=attempt, args=(space_id,)) for space_id in space_ids]
    [thread.start() for thread in threads]
    [thread.join() for thread in threads]
    assert sorted(outcomes) == ["ok", "ok", "quota_exceeded", "quota_exceeded"]


def test_space_rules_created_by_one_owner_are_capped_at_the_personal_rule_cap(db, monkeypatch):
    from fa.alerts import store as alert_store_module

    monkeypatch.setattr(alert_store_module, "MAX_RULES_PER_OWNER", 2)
    ann = new_owner(db)
    first, second = (db.work.spaces.create(ann, f"Desk {n}", "Ann")["space_id"] for n in (1, 2))
    made = db.alerts.create_space_rule(str(ann), first, ticker="AAPL", cik=320193, kind="filing", params={})
    db.alerts.create_space_rule(str(ann), second, ticker="MSFT", cik=789019, kind="filing", params={})
    with pytest.raises(TooMany):
        db.alerts.create_space_rule(str(ann), second, ticker="NVDA", cik=1045810, kind="filing", params={})
    db.alerts.change_space_rule_status(str(ann), first, made["rule_id"], "withdraw")
    assert db.alerts.create_space_rule(str(ann), second, ticker="NVDA", cik=1045810, kind="filing", params={})


# ----------------------------------------------------------- F4, F8 --

def test_a_sharer_who_rejoins_under_a_new_name_cannot_approve_their_own_item(db):
    spaces = db.work.spaces
    admin, ann = new_owner(db), new_owner(db)
    space_id = spaces.create(admin, "Desk", "Ada")["space_id"]
    spaces.join(ann, spaces.create_invite(admin, space_id, "author")["code"], "Ann")
    item = share(db, ann, space_id, "v1")
    spaces.leave(ann, space_id)
    spaces.join(ann, spaces.create_invite(admin, space_id, "reviewer")["code"], "Bob")
    seq = spaces.events(ann, space_id)["latest_seq"]
    assert code_of(lambda: spaces.decide(ann, space_id, item["item_id"], "approved", item["sha256"], seq)) == "self_review"


def test_the_sole_member_of_a_space_without_an_admin_can_delete_it(db):
    spaces = db.work.spaces
    admin, vic = new_owner(db), new_owner(db)
    space_id = spaces.create(admin, "Desk", "Ada")["space_id"]
    spaces.join(vic, spaces.create_invite(admin, space_id, "viewer")["code"], "Vic")
    db.work.delete_owner(admin)
    assert spaces.delete(vic, space_id) == 0
    assert code_of(lambda: spaces.get(vic, space_id)) == "space_not_found"


# ---------------------------------------------------------------- F5 --

def _draft(rule_id: str, dedupe_key: str = "k1"):
    return SimpleNamespace(rule=SimpleNamespace(rule_id=rule_id), dedupe_key=dedupe_key,
                           accession="0000320193-26-000001", form="10-Q", items=(), accepted_at=None,
                           discovered_at=None, title="t", body="b", explanation={}, source_url=None)


def _race_deletion_with_fan_out(db, monkeypatch, victim_role: str, *, evaluator_deadlock_timeout: str | None):
    """Account deletion locks its owner row, then the evaluator's fan-out insert starts, then the deletion
    goes on to lock the space: the order that deadlocked in the review's probe R5."""
    import fa.user_work.postgres as work_postgres

    spaces = db.work.spaces
    first, second = new_owner(db), new_owner(db)
    space_id = spaces.create(first, "Desk", "first")["space_id"]
    spaces.join(second, spaces.create_invite(first, space_id, "admin")["code"], "second")
    survivor, victim = (first, second) if victim_role == "joined" else (second, first)
    rule = db.alerts.create_space_rule(str(first), space_id, ticker="AAPL", cik=320193, kind="filing", params={})
    started, outcome = threading.Event(), {}
    real_remove_owner, calls = work_postgres.remove_owner, []

    def remove_owner_after_the_insert_starts(tx, owner_id):
        calls.append(owner_id)
        if len(calls) == 1:
            tx.lock_owner(owner_id)
            started.set()
            time.sleep(0.7)
        return real_remove_owner(tx, owner_id)

    def evaluate():
        started.wait(5)
        with psycopg.connect(db.url) as connection:
            if evaluator_deadlock_timeout:
                connection.execute(f"set deadlock_timeout = '{evaluator_deadlock_timeout}'")
            try:
                outcome["created"] = evaluator.insert_events(connection, [_draft(rule["rule_id"])], None)
                connection.commit()
            except Exception as error:  # noqa: BLE001  (the outcome is the assertion)
                outcome["error"] = type(error).__name__

    monkeypatch.setattr(work_postgres, "remove_owner", remove_owner_after_the_insert_starts)
    thread = threading.Thread(target=evaluate)
    thread.start()
    try:
        db.work.delete_owner(victim)
        outcome["deletion"] = "committed"
    except Exception as error:  # noqa: BLE001
        outcome["deletion"] = type(error).__name__
    thread.join()
    with psycopg.connect(db.url) as connection:
        owners = [row[0] for row in connection.execute(
            "select owner_id from alert_events where rule_id = %s", (rule["rule_id"],)).fetchall()]
        rerun = evaluator.insert_events(connection, [_draft(rule["rule_id"])], None)
        connection.commit()
    return outcome, owners, rerun, survivor


@pytest.mark.parametrize("victim_role", ["joined", "creator"])
def test_account_deletion_racing_the_fan_out_neither_deadlocks_nor_fails_the_batch(db, monkeypatch, victim_role):
    outcome, owners, rerun, survivor = _race_deletion_with_fan_out(db, monkeypatch, victim_role,
                                                                   evaluator_deadlock_timeout=None)
    assert outcome.get("deletion") == "committed" and "error" not in outcome, outcome
    assert owners == [survivor]  # the survivor's event, once; none for the deleted account
    assert rerun == 0  # a rerun of the batch duplicates nothing


def test_account_deletion_chosen_as_the_deadlock_victim_is_retried(db, monkeypatch):
    with psycopg.connect(db.url) as connection:
        if connection.execute("select current_setting('is_superuser')").fetchone()[0] != "on":
            pytest.skip("setting deadlock_timeout per session needs a superuser on the disposable server")
    outcome, owners, rerun, survivor = _race_deletion_with_fan_out(db, monkeypatch, "joined",
                                                                   evaluator_deadlock_timeout="10s")
    assert outcome.get("deletion") == "committed" and "error" not in outcome, outcome
    assert owners == [survivor] and rerun == 0

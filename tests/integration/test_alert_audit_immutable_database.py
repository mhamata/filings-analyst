"""sql/work/019: the alert-rule audit is append-only against cascades and TRUNCATE (S3 review finding 4).

Runs on a fresh schema in the disposable ``filings_analyst_test`` database
(test_alerts_support), with 017, 018 and 019 applied.
"""
from __future__ import annotations

import psycopg
import pytest

from fa.alerts.store import PostgresAlertStore
from fa.user_work.postgres import PostgresWorkStore

from test_alerts_support import alert_db, new_owner  # noqa: F401  (fixture)

pytestmark = pytest.mark.integration
REJECTED = (psycopg.errors.RaiseException, psycopg.errors.RestrictViolation)


@pytest.fixture
def audited(alert_db):
    """One owner with no work_records, one rule and its audit rows (create and withdraw)."""
    with psycopg.connect(alert_db) as connection:
        owner = new_owner(connection)
        connection.commit()
    store = PostgresAlertStore(lambda: psycopg.connect(alert_db))
    rule = store.create_rule(owner, ticker="AAPL", cik=320193, kind="guidance_disclosure", params={})
    store.change_status(owner, rule["rule_id"], "withdraw")
    return alert_db, owner, rule["rule_id"]


def audit_rows(url: str) -> int:
    with psycopg.connect(url) as connection:
        return connection.execute("select count(*) from alert_rule_changes").fetchone()[0]


@pytest.mark.parametrize("statement", [
    "delete from alert_rules",
    "truncate alert_rules cascade",
    "truncate alert_rule_changes",
    "delete from work_owners",
    "truncate work_owners cascade",
])
def test_the_rule_audit_cannot_be_erased_outside_owner_deletion(audited, statement):
    url, _owner, _rule = audited
    with psycopg.connect(url) as connection:
        with pytest.raises(REJECTED):
            connection.execute(statement)
    assert audit_rows(url) == 2


def test_the_rule_audit_still_rejects_an_update_under_the_purge_flag(audited):
    url, _owner, _rule = audited
    with psycopg.connect(url) as connection:
        connection.execute("select set_config('fa.work_purge', 'on', true)")
        with pytest.raises(psycopg.errors.RaiseException):
            connection.execute("update alert_rule_changes set action = 'edit'")


def test_owner_deletion_removes_an_owner_with_rules_and_no_records(audited):
    url, owner, _rule = audited
    removed = PostgresWorkStore(url, pooled=False).delete_owner(owner)
    with psycopg.connect(url) as connection:
        left = connection.execute(
            "select (select count(*) from alert_rules), (select count(*) from alert_rule_changes), "
            "(select count(*) from work_owners)").fetchone()
    assert (removed, left) == (0, (0, 0, 0))

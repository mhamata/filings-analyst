"""Alert evaluation against the disposable Postgres database (sql/018)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import psycopg
import pytest

from fa.alerts import __main__ as cli
from fa.alerts import discovery, evaluator
from fa.alerts.discovery import Discovered

from test_alerts_support import alert_db, new_owner, new_rule  # noqa: F401  (fixture)

pytestmark = pytest.mark.integration
T0 = datetime(2026, 10, 15, 17, 27, 28, tzinfo=timezone.utc)


def filing(n: int, *, form: str = "8-K", items=("2.02", "9.01"), cik: int = 311094) -> Discovered:
    return Discovered(accession=f"0001171843-26-{n:06d}", cik=cik, form=form, items=tuple(items),
                      accepted_at=T0 + timedelta(minutes=n), ciks=(cik,))


FEED = b"""<?xml version="1.0" encoding="ISO-8859-1" ?>
<feed xmlns="http://www.w3.org/2005/Atom">
<entry>
<title>8-K - WESTAMERICA BANCORPORATION (0000311094) (Filer)</title>
<link rel="alternate" type="text/html" href="https://www.sec.gov/Archives/edgar/data/311094/000117184326006660/0001171843-26-006660-index.htm"/>
<summary type="html"> &lt;b&gt;Filed:&lt;/b&gt; 2026-10-15 &lt;b&gt;AccNo:&lt;/b&gt; 0001171843-26-006660
&lt;br&gt;Item 2.02: Results of Operations and Financial Condition
&lt;br&gt;Item 9.01: Financial Statements and Exhibits</summary>
<updated>2026-10-15T13:27:28-04:00</updated>
<category scheme="https://www.sec.gov/" label="form type" term="8-K"/>
<id>urn:tag:sec.gov,2008:accession-number=0001171843-26-006660</id>
</entry>
</feed>"""


class FakeFeedClient:
    """The feed shows one WABC 8-K for every form prefix; submissions are empty."""

    def get(self, url, ttl_seconds=None, retries=4):
        return FEED

    def get_json(self, url, ttl_seconds=None):
        return {"filings": {"recent": {"accessionNumber": []}}}


def events(connection, rule_id: str | None = None) -> list[tuple]:
    sql = "select rule_id::text, dedupe_key from alert_events"
    if rule_id:
        return connection.execute(sql + " where rule_id = %s order by dedupe_key", (rule_id,)).fetchall()
    return connection.execute(sql + " order by dedupe_key").fetchall()


def setup_rules(connection):
    owner = new_owner(connection)
    items = new_rule(connection, owner, "8k_items", {"items": ["2.02"]}, effective_from=T0 - timedelta(days=1))
    forms = new_rule(connection, owner, "filing", {"forms": ["10-Q"], "include_amendments": True},
                     effective_from=T0 - timedelta(days=1))
    connection.commit()
    return owner, items, forms


def test_matching_filings_create_one_event_per_rule(alert_db):
    with psycopg.connect(alert_db) as connection:
        _, items, forms = setup_rules(connection)
        discovery.record_discovered(connection, [filing(1), filing(2, items=("5.02",)), filing(3, form="10-Q", items=())],
                                    discovery.SOURCE_FEED)
        connection.commit()
        evaluator.evaluate_discovered(connection)
        assert (len(events(connection, items)), len(events(connection, forms))) == (1, 1)


def test_a_rerun_creates_nothing(alert_db):
    with psycopg.connect(alert_db) as connection:
        setup_rules(connection)
        discovery.record_discovered(connection, [filing(1), filing(3, form="10-Q", items=())], discovery.SOURCE_FEED)
        connection.commit()
        evaluator.evaluate_discovered(connection)
        connection.execute("update alert_cursors set position = 0 where name = 'discovered_seq'")
        connection.commit()
        assert evaluator.evaluate_discovered(connection)[1] == 0


def test_the_same_accession_from_both_sources_is_one_ledger_row(alert_db):
    with psycopg.connect(alert_db) as connection:
        inserted = discovery.record_discovered(connection, [filing(1)], discovery.SOURCE_FEED)
        inserted += discovery.record_discovered(connection, [filing(1)], discovery.SOURCE_SUBMISSIONS)
        sources = connection.execute("select sources from discovered_filings").fetchall()
        assert (inserted, sources) == (1, [(["current_feed", "submissions"],)])


def test_first_sight_time_is_kept_when_submissions_confirm_a_filing(alert_db):
    with psycopg.connect(alert_db) as connection:
        discovery.record_discovered(connection, [filing(1)], discovery.SOURCE_FEED,
                                    discovered_at=T0 + timedelta(seconds=30))
        discovery.record_discovered(connection, [filing(1)], discovery.SOURCE_SUBMISSIONS)
        seen = connection.execute("select discovered_at from discovered_filings").fetchone()[0]
        assert seen == T0 + timedelta(seconds=30)


def test_submissions_override_the_acceptance_time(alert_db):
    with psycopg.connect(alert_db) as connection:
        discovery.record_discovered(connection, [filing(1)], discovery.SOURCE_FEED)
        corrected = Discovered(accession=filing(1).accession, cik=311094, form="8-K", items=("2.02",),
                               accepted_at=T0, ciks=(311094,))
        discovery.record_discovered(connection, [corrected], discovery.SOURCE_SUBMISSIONS)
        row = connection.execute("select accepted_at, items from discovered_filings").fetchone()
        assert row == (T0, ["2.02"])


def test_a_paused_rule_creates_no_later_events(alert_db):
    with psycopg.connect(alert_db) as connection:
        _, items, _ = setup_rules(connection)
        discovery.record_discovered(connection, [filing(1)], discovery.SOURCE_FEED)
        connection.commit()
        evaluator.evaluate_discovered(connection)
        connection.execute("update alert_rules set status = 'paused' where rule_id = %s", (items,))
        discovery.record_discovered(connection, [filing(2)], discovery.SOURCE_FEED)
        connection.commit()
        evaluator.evaluate_discovered(connection)
        assert [key for _, key in events(connection, items)] == [f"filing:{filing(1).accession}"]


def test_a_stopped_evaluator_creates_exactly_the_skipped_events_on_restart(alert_db):
    with psycopg.connect(alert_db) as connection:
        _, items, _ = setup_rules(connection)
        discovery.record_discovered(connection, [filing(n) for n in range(1, 8)], discovery.SOURCE_FEED)
        connection.commit()
        evaluator.evaluate_discovered(connection, batch_size=3, stop_after_batches=1)
        first = len(events(connection, items))
        evaluator.evaluate_discovered(connection, batch_size=3)
        assert (first, len(events(connection, items))) == (3, 7)


def test_an_owner_deletion_removes_rules_events_and_audit(alert_db):
    with psycopg.connect(alert_db) as connection:
        owner, items, _ = setup_rules(connection)
        connection.execute(
            """insert into alert_rule_changes (owner_id, rule_id, action, after)
               values (%s, %s, 'create', '{}'::jsonb)""", (owner, items))
        discovery.record_discovered(connection, [filing(1)], discovery.SOURCE_FEED)
        connection.commit()
        evaluator.evaluate_discovered(connection)
        # Owner deletion runs with the purge flag (PostgresWorkStore.delete_owner); since
        # sql/work/019 a delete without it is rejected (test_alert_audit_immutable_database).
        connection.execute("select set_config('fa.work_purge', 'on', true)")
        connection.execute("delete from work_owners where owner_id = %s", (owner,))
        connection.commit()
        counts = connection.execute(
            """select (select count(*) from alert_rules), (select count(*) from alert_events),
                      (select count(*) from alert_rule_changes)""").fetchone()
        assert counts == (0, 0, 0)


def test_the_rule_audit_rejects_updates(alert_db):
    with psycopg.connect(alert_db) as connection:
        owner, items, _ = setup_rules(connection)
        connection.execute(
            """insert into alert_rule_changes (owner_id, rule_id, action, after)
               values (%s, %s, 'create', '{}'::jsonb)""", (owner, items))
        connection.commit()
        with pytest.raises(psycopg.errors.RaiseException):
            connection.execute("update alert_rule_changes set action = 'edit'")


def test_the_rule_audit_rejects_a_direct_delete(alert_db):
    with psycopg.connect(alert_db) as connection:
        owner, items, _ = setup_rules(connection)
        connection.execute(
            """insert into alert_rule_changes (owner_id, rule_id, action, after)
               values (%s, %s, 'create', '{}'::jsonb)""", (owner, items))
        connection.commit()
        with pytest.raises(psycopg.errors.RaiseException):
            connection.execute("delete from alert_rule_changes")


def test_the_cli_evaluates_without_a_web_session(alert_db, monkeypatch, capsys):
    with psycopg.connect(alert_db) as connection:
        _, items, _ = setup_rules(connection)
        discovery.record_discovered(connection, [filing(1)], discovery.SOURCE_FEED)
        connection.commit()
    monkeypatch.setenv("WORK_DATABASE_URL", alert_db)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert cli.main(["run", "--once", "--no-discovery", "--no-corpus"]) == 0
    with psycopg.connect(alert_db) as connection:
        run = connection.execute("select finished_at is not null, events_created from alert_runs").fetchone()
        assert run == (True, 1)


def test_poll_mode_refuses_unless_alerts_are_enabled(alert_db, monkeypatch):
    monkeypatch.setenv("WORK_DATABASE_URL", alert_db)
    monkeypatch.delenv("ALERTS_ENABLED", raising=False)
    assert cli.main(["run", "--poll", "--no-discovery", "--no-corpus"]) == 3


def test_a_run_with_a_fake_feed_discovers_then_evaluates(alert_db, monkeypatch):
    monkeypatch.setenv("WORK_DATABASE_URL", alert_db)
    settings = __import__("fa.alerts.settings", fromlist=["load"]).load()
    with psycopg.connect(alert_db) as connection:
        owner = new_owner(connection)
        new_rule(connection, owner, "8k_items", {"items": ["2.02"]}, effective_from=T0 - timedelta(days=1))
        connection.commit()
        result = evaluator.run_once(connection, settings=settings, client=FakeFeedClient())
        assert (result.events_created, result.sec_requests, result.errors) == (1, 4, [])



def test_the_migrate_command_applies_017_and_018_once(monkeypatch):
    from test_alerts_support import disposable_url, drop_schema, schema_url
    import secrets as _secrets

    base = disposable_url()
    schema = f"s8_migrate_{_secrets.token_hex(5)}"
    with psycopg.connect(base, autocommit=True) as admin:
        admin.execute(f"create schema {schema}")
    try:
        monkeypatch.setenv("WORK_DATABASE_URL", schema_url(base, schema))
        assert (cli.main(["migrate"]), cli.main(["migrate"])) == (0, 0)
        with psycopg.connect(schema_url(base, schema)) as connection:
            names = [r[0] for r in connection.execute("select name from schema_migrations order by name").fetchall()]
        assert names == ["017_user_work.sql", "018_alerts.sql", "019_alert_audit_immutable.sql", "020_spaces.sql",
                         "021_space_creations.sql"]
    finally:
        drop_schema(base, schema)


class SeedCorpus:
    def execute(self, sql, params=None):
        class Result:
            def fetchall(self):
                return [("AAPL", 320193), ("BRK.B", 1067983), ("bad ticker!", 1)]
        return Result()

    def rollback(self):
        pass


def test_seeding_the_universe_creates_an_owner_and_one_rule_per_company(alert_db):
    with psycopg.connect(alert_db) as connection:
        key, created = cli.seed_universe(connection, SeedCorpus(), "filing", {"forms": ["8-K"]})
        audit = connection.execute("select count(*) from alert_rule_changes").fetchone()[0]
    assert (key.startswith("fa1_"), created, audit) == (True, 2, 2)

"""A real lost connection mid-run: the poller continues and the next run creates the missed events once."""
from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone

import psycopg
import pytest

from fa.alerts import __main__ as cli
from fa.alerts import discovery, evaluator, slo
from fa.alerts.discovery import Discovered
from fa.alerts.settings import AlertSettings

from test_alerts_support import alert_db, new_owner, new_rule  # noqa: F401  (fixture)

pytestmark = pytest.mark.integration
T0 = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(minutes=10)


def settings(url: str) -> AlertSettings:
    return AlertSettings(enabled=True, work_database_url=url, corpus_database_url="", poll_seconds=60,
                         submissions_seconds=900, feed_forms=("8-K",), cache_dir="/nonexistent")


def terminate(base_url: str, pid: int) -> None:
    with psycopg.connect(base_url, autocommit=True) as admin:
        admin.execute("select pg_terminate_backend(%s)", (pid,))


def prepare(url: str) -> str:
    with psycopg.connect(url) as connection:
        owner = new_owner(connection)
        rule = new_rule(connection, owner, "8k_items", {"items": ["2.02"]}, effective_from=T0 - timedelta(days=1))
        discovery.record_discovered(connection, [
            Discovered(accession=f"0000311094-26-00000{n}", cik=311094, form="8-K", items=("2.02",),
                       accepted_at=T0 + timedelta(minutes=n), ciks=(311094,)) for n in (1, 2)],
            discovery.SOURCE_FEED)
    return rule


def events(url: str, rule: str) -> list[str]:
    with psycopg.connect(url) as connection:
        return [r[0] for r in connection.execute(
            "select accession from alert_events where rule_id = %s order by accession", (rule,)).fetchall()]


def failed_runs(url: str) -> list:
    with psycopg.connect(url) as connection:
        return connection.execute(
            """select errors -> 0 ->> 'stage', errors -> 0 ->> 'error' from alert_runs
               where finished_at is null and jsonb_array_length(errors) > 0""").fetchall()


@pytest.fixture
def lose_once(monkeypatch):
    """Terminate the work connection's backend the first time evaluation starts."""
    monkeypatch.setattr(cli, "BACKOFF_START_SECONDS", 0.01)
    original = evaluator.evaluate_discovered
    state = {"killed": False}

    def install(base_url: str):
        def evaluate(connection, **kwargs):
            if not state["killed"]:
                state["killed"] = True
                terminate(base_url, connection.info.backend_pid)
            return original(connection, **kwargs)
        monkeypatch.setattr(evaluator, "evaluate_discovered", evaluate)
    return install


def test_the_poller_survives_a_lost_connection_and_creates_missed_events_once(alert_db, lose_once):
    from test_alerts_support import disposable_url

    rule = prepare(alert_db)
    lose_once(disposable_url())
    runs = cli.poll_loop(settings(alert_db), client=None, corpus=None, hook=None, stop=threading.Event(),
                         max_runs=2)
    assert (runs, events(alert_db, rule)) == (2, ["0000311094-26-000001", "0000311094-26-000002"])


def test_the_failed_run_is_recorded_and_shown_by_status(alert_db, lose_once):
    from test_alerts_support import disposable_url

    prepare(alert_db)
    lose_once(disposable_url())
    cli.poll_loop(settings(alert_db), client=None, corpus=None, hook=None, stop=threading.Event(), max_runs=2)
    with psycopg.connect(alert_db) as connection:
        component = slo.alert_components(connection, datetime.now(timezone.utc))["alert_evaluator"]
    assert (failed_runs(alert_db), component["state"], component["value"]["failed_runs_24h"]) == (
        [("connection", "AdminShutdown")], "ok", 1)


class KillingClient:
    """Feed with one WABC 8-K; the first submissions request kills the work connection."""

    def __init__(self, base_url: str, holder: dict):
        self.base_url, self.holder, self.killed = base_url, holder, False

    def get(self, url, ttl_seconds=None, retries=4):
        from test_alerts_evaluator_database import FEED
        return FEED

    def get_json(self, url, ttl_seconds=None):
        if not self.killed:
            self.killed = True
            terminate(self.base_url, self.holder["pid"])
        return {"name": "WABC", "filings": {"recent": {
            "accessionNumber": ["0001171843-26-006661"], "form": ["8-K"],
            "filingDate": [datetime.now(timezone.utc).date().isoformat()],
            "acceptanceDateTime": [datetime.now(timezone.utc).isoformat()], "items": ["2.02"],
            "primaryDocument": ["x.htm"]}}}


def test_a_connection_lost_during_the_submissions_sweep_does_not_stop_polling(alert_db, monkeypatch):
    from test_alerts_support import disposable_url

    monkeypatch.setattr(cli, "BACKOFF_START_SECONDS", 0.01)
    with psycopg.connect(alert_db) as connection:
        rule = new_rule(connection, new_owner(connection), "8k_items", {"items": ["2.02"]},
                        effective_from=datetime(2026, 1, 1, tzinfo=timezone.utc))
    holder: dict = {}

    def connect():
        connection = psycopg.connect(alert_db, autocommit=False)
        holder["pid"] = connection.info.backend_pid
        return connection

    client = KillingClient(disposable_url(), holder)
    runs = cli.poll_loop(settings(alert_db), client=client, corpus=None, hook=None, stop=threading.Event(),
                         max_runs=2, connect=connect)
    assert (runs, events(alert_db, rule), len(failed_runs(alert_db))) == (
        2, ["0001171843-26-006660", "0001171843-26-006661"], 1)

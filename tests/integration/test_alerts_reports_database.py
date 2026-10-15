"""Delivery report, cost report and status alert components on Postgres (M4 tooling, M5, M6)."""
from __future__ import annotations

import importlib.util
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import psycopg
import pytest
from psycopg.types.json import Jsonb

from fa.alerts import cost, discovery, evaluator, slo
from fa.alerts.discovery import Discovered

from test_alerts_support import alert_db, new_owner, new_rule  # noqa: F401  (fixture)

pytestmark = pytest.mark.integration
SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
NOW = datetime.now(timezone.utc).replace(microsecond=0)


def script(name: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def seeded(connection) -> tuple[str, str]:
    owner = new_owner(connection)
    rule = new_rule(connection, owner, "8k_items", {"items": ["2.02"]}, effective_from=NOW - timedelta(days=1))
    accepted = NOW - timedelta(minutes=30)
    filing = Discovered(accession="0000311094-26-000001", cik=311094, form="8-K", items=("2.02",),
                        accepted_at=accepted, ciks=(311094,))
    discovery.record_discovered(connection, [filing], discovery.SOURCE_FEED, discovered_at=accepted + timedelta(minutes=1))
    connection.commit()
    evaluator.evaluate_discovered(connection)
    connection.execute("update alert_events set created_at = %s, shown_at = %s, shown_channel = 'web'",
                       (accepted + timedelta(minutes=3), accepted + timedelta(minutes=4)))
    connection.commit()
    return owner, rule


def test_the_delivery_report_measures_each_stage(alert_db):
    with psycopg.connect(alert_db) as connection:
        seeded(connection)
    report = script("alert_delivery_report").build(alert_db, NOW - timedelta(hours=2), NOW + timedelta(minutes=1))
    stages = report["groups"]["8-K"]["stages"]
    assert [stages[s]["p50_minutes"] for s in ("accepted_to_discovered", "discovered_to_created",
                                               "created_to_shown", "accepted_to_shown")] == [1.0, 2.0, 1.0, 4.0]


def test_status_alert_components_read_the_work_database(alert_db):
    with psycopg.connect(alert_db) as connection:
        seeded(connection)
        evaluator.run_once(connection, settings=__import__("fa.alerts.settings", fromlist=["x"]).AlertSettings(
            enabled=False, work_database_url=alert_db, corpus_database_url="", poll_seconds=60,
            submissions_seconds=900, feed_forms=("8-K",), cache_dir="/nonexistent"))
        components = slo.alert_components(connection, datetime.now(timezone.utc))
    assert ({name: c["state"] for name, c in components.items()},
            components["alert_creation"]["value"]["p95_minutes"]) == (
        {"alert_evaluator": "ok", "alert_cursor_lag": "ok", "alert_creation": "ok", "alert_display": "ok"}, 3.0)


def test_status_alert_display_is_unmeasured_when_nothing_was_shown(alert_db):
    with psycopg.connect(alert_db) as connection:
        seeded(connection)
        connection.execute("update alert_events set shown_at = null, shown_channel = null")
        connection.commit()
        components = slo.alert_components(connection, datetime.now(timezone.utc))
    assert components["alert_display"]["value"] == "unmeasured"


def test_the_cost_report_attributes_usage_alert_work_and_records(alert_db):
    payer, stranger = "operator-session:" + "a" * 64, "byok:" + "f" * 64
    today = datetime.now(timezone.utc).date()
    with psycopg.connect(alert_db) as connection:
        owner, _ = seeded(connection)
        connection.execute(
            """create table session_usage (session_id text not null, window_start timestamptz not null,
                 question_count int not null default 0, token_count bigint not null default 0,
                 cost_usd numeric not null default 0, updated_at timestamptz not null default now(),
                 primary key (session_id, window_start))""")
        window = datetime.combine(today, datetime.min.time(), tzinfo=timezone.utc)
        connection.execute("insert into session_usage values (%s, %s, 2, 900, 0.03, now()), (%s, %s, 1, 50, 0.004, now())",
                           (payer, window, stranger, window))
        cost.link_owner_payer(connection, owner, payer, today)
        connection.execute("insert into alert_runs (sec_requests, evaluation_ms, owner_rules) values (8, 120, %s)",
                           (Jsonb({owner: 1}),))
        connection.commit()
    report = script("cost_report").build(alert_db, alert_db, today - timedelta(days=1), today)
    mine = next(r for r in report["rows"] if r["owner"] == owner)
    other = next(r for r in report["rows"] if r["owner"] == cost.NO_ACCOUNT)
    assert (mine["answers"]["cost_usd"], mine["alert_work"]["sec_requests"], other["answers"]["questions"]) == (
        "0.030000", 8, 1)


def test_a_payer_link_is_recorded_once_per_day(alert_db):
    with psycopg.connect(alert_db) as connection:
        owner = new_owner(connection)
        connection.commit()
        first = cost.link_owner_payer(connection, owner, "byok:" + "1" * 64, date(2026, 10, 15))
        second = cost.link_owner_payer(connection, owner, "byok:" + "1" * 64, date(2026, 10, 15))
    assert (first, second) == (True, False)


def test_a_raw_key_is_never_accepted_as_a_payer(alert_db):
    with psycopg.connect(alert_db) as connection:
        owner = new_owner(connection)
        connection.commit()
        with pytest.raises(psycopg.errors.CheckViolation):
            cost.link_owner_payer(connection, owner, "sk-live-key-0000", date(2026, 10, 15))

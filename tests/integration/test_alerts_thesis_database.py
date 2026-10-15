"""thesis_check_changed: saved checklists re-graded when new periodic filings are ingested."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone

import psycopg
import pytest

from api.work_schemas import ThesisCheckIn
from fa.alerts import thesis
from fa.user_work.models import RecordInput, RecordQuery
from fa.user_work.postgres import PostgresWorkStore

from test_alerts_support import alert_db, new_rule  # noqa: F401  (fixture)

pytestmark = pytest.mark.integration
T0 = datetime(2026, 10, 1, tzinfo=timezone.utc)
CHECKLIST = json.dumps({"checks": [{"id": "rev", "metric": "revenue_yoy", "op": ">=", "threshold": 5},
                                   {"id": "eps", "metric": "eps_yoy", "comparator": ">=", "threshold": 0}]})


class Corpus:
    def __init__(self):
        self.filings: list[tuple] = []

    def execute(self, sql, params=None):
        rows = ([f for f in self.filings if f[3] > params[1]] if "order by ingested_at" in sql
                else [(max((f[3] for f in self.filings), default=T0),)])

        class Result:
            def fetchone(self):
                return rows[0]

            def fetchall(self):
                return rows
        return Result()

    def rollback(self):
        pass

    def add(self, n: int, minutes: int):
        self.filings.append((f"0000320193-26-{n:06d}", 320193, "10-Q", T0 + timedelta(minutes=minutes),
                             T0 + timedelta(minutes=minutes - 30)))


class Grader:
    def __init__(self):
        self.verdicts = {"rev": "met", "eps": "met"}

    def metrics_for(self, ticker):
        return {"snapshot_at": "2026-10-01T00:00:00Z"}, None

    def grade_one(self, check, metrics, unavailable):
        return {"id": check.id, "metric": check.metric, "verdict": self.verdicts[check.id], "value": 1.0,
                "unit": "%", "period_end": "2026-06-30", "accession": "0000320193-26-000070", "form": "10-Q",
                "filed_at": "2026-08-01", "evidence_id": "DR", "reason": None}

    def tuple(self):
        return self.metrics_for, self.grade_one, ThesisCheckIn


@pytest.fixture
def setup(alert_db):
    store = PostgresWorkStore(alert_db, pooled=False)
    owner = store.create_owner(hashlib.sha256(b"thesis-test").digest())
    store.put_record(owner.owner_id, RecordInput(
        record_id="thesis-1", kind="thesis_version", subject="AAPL", lineage_id="thesis-aapl", parent_ids=(),
        schema_version=1, client_created_at=None, body=CHECKLIST))
    with psycopg.connect(alert_db) as connection:
        new_rule(connection, str(owner.owner_id), "thesis_check_changed", {"thesis_lineage_id": "thesis-aapl"},
                 ticker="AAPL", cik=320193, effective_from=T0 - timedelta(days=1))
        connection.commit()
    return alert_db, store, owner, Corpus(), Grader()


def run(url, corpus, store, grader):
    with psycopg.connect(url) as work:
        return thesis.evaluate_thesis_rules(work, corpus, None, datetime.now(timezone.utc), store=store,
                                            grader=grader.tuple())


def grades(store, owner):
    return store.list_records(owner.owner_id, RecordQuery(kind="thesis_grade", limit=50)).records


def test_the_first_run_only_starts_the_cursor(setup):
    url, store, owner, corpus, grader = setup
    assert (run(url, corpus, store, grader), grades(store, owner)) == (0, [])


def test_a_first_grade_is_saved_as_the_baseline_without_an_event(setup):
    url, store, owner, corpus, grader = setup
    run(url, corpus, store, grader)
    corpus.add(1, 60)
    assert (run(url, corpus, store, grader), len(grades(store, owner))) == (0, 1)


def test_a_changed_verdict_fires_and_saves_the_new_grade(setup):
    url, store, owner, corpus, grader = setup
    run(url, corpus, store, grader)
    corpus.add(1, 60)
    run(url, corpus, store, grader)
    grader.verdicts["eps"] = "missed"
    corpus.add(2, 120)
    assert (run(url, corpus, store, grader), len(grades(store, owner))) == (1, 2)


def test_the_event_names_both_verdicts_and_both_grades(setup):
    url, store, owner, corpus, grader = setup
    run(url, corpus, store, grader)
    corpus.add(1, 60)
    run(url, corpus, store, grader)
    grader.verdicts["eps"] = "missed"
    corpus.add(2, 120)
    run(url, corpus, store, grader)
    with psycopg.connect(url) as connection:
        matched = connection.execute("select explanation -> 'matched' from alert_events").fetchone()[0]
    change = matched["changes"][0]
    assert ((change["id"], change["previous_verdict"], change["verdict"]), matched["thesis_version_id"],
            matched["previous_grade_id"] is not None, matched["new_grade_id"].startswith("grade-alert-")) == (
        ("eps", "met", "missed"), "thesis-1", True, True)


def test_unchanged_verdicts_save_and_fire_nothing(setup):
    url, store, owner, corpus, grader = setup
    run(url, corpus, store, grader)
    corpus.add(1, 60)
    run(url, corpus, store, grader)
    corpus.add(2, 120)
    assert (run(url, corpus, store, grader), len(grades(store, owner))) == (0, 1)


def test_a_rerun_over_the_same_filing_creates_nothing(setup):
    url, store, owner, corpus, grader = setup
    run(url, corpus, store, grader)
    corpus.add(1, 60)
    run(url, corpus, store, grader)
    grader.verdicts["rev"] = "missed"
    corpus.add(2, 120)
    run(url, corpus, store, grader)
    with psycopg.connect(url) as connection:
        connection.execute("update alert_cursors set position_at = %s where name = 'corpus_ingested'",
                           (T0 + timedelta(minutes=90),))
    assert run(url, corpus, store, grader) == 0

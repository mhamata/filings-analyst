from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import pytest

from fa.operations import health_snapshot, record_event, serving_readiness_snapshot


@dataclass
class _Result:
    rows: list[tuple]

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0] if self.rows else None


class _HealthConnection:
    def __init__(self, *, failures=0, chunks=20, facts=30):
        self.failures = failures
        self.chunks = chunks
        self.facts = facts
        self.closed = False

    def execute(self, statement):
        if "from schema_migrations" in statement:
            return _Result([("001_schema.sql",), ("002_indexes.sql",), ("003.sql",)])
        return _Result(
            [(2, 4, self.failures, self.chunks, self.facts, 3, 0, date(2026, 8, 29), 7)]
        )

    def close(self):
        self.closed = True


class _RecordingConnection:
    def __init__(self):
        self.executions = []

    def execute(self, statement, params):
        self.executions.append((statement, params))


def test_health_is_ready_when_schema_and_corpus_are_available():
    connection = _HealthConnection()

    result = health_snapshot(lambda: connection, expected_migrations=[
        "001_schema.sql", "002_indexes.sql", "003.sql"
    ])

    assert result.ready is True
    assert result.corpus_version == 7
    assert connection.closed is True


def test_health_is_degraded_when_a_filing_failed():
    result = health_snapshot(
        lambda: _HealthConnection(failures=2),
        expected_migrations=["001_schema.sql", "002_indexes.sql", "003.sql"],
    )

    assert result.status == "degraded"
    assert result.reasons == ("2 filing ingestion failures need attention",)


def test_health_hides_connection_details_when_database_is_unavailable():
    def unavailable():
        raise RuntimeError("postgresql://secret:password@private-host/database")

    result = health_snapshot(unavailable)

    assert result.status == "unavailable"
    assert "secret" not in " ".join(result.reasons)


class _ServingConnection:
    def __init__(self, row=(True, True, True, True, False)):
        self.row = row
        self.statements = []
        self.closed = False

    def execute(self, statement):
        self.statements.append(" ".join(statement.lower().split()))
        if "from schema_migrations" in statement:
            return _Result([("001.sql",), ("002.sql",)])
        return _Result([self.row])

    def close(self):
        self.closed = True


def test_serving_readiness_uses_existence_checks_instead_of_corpus_counts():
    connection = _ServingConnection()

    result = serving_readiness_snapshot(
        lambda: connection, expected_migrations=["001.sql", "002.sql"]
    )

    assert result.ready is True
    assert "exists(select 1 from chunks" in connection.statements[1]
    assert "count(" not in connection.statements[1]
    assert connection.closed is True


def test_serving_readiness_keeps_failures_as_nonfatal_warnings():
    result = serving_readiness_snapshot(
        lambda: _ServingConnection((True, True, True, True, True)),
        expected_migrations=["001.sql", "002.sql"],
    )

    assert (result.ready, result.status) == (True, "ready_with_warnings")


@pytest.mark.parametrize(
    "detail",
    [
        {"api_key": "sk-sensitive"},
        {"openai_api_key": "sk-sensitive"},
        {"nested": {"token": "sensitive"}},
        {"nested": {"raw_prompt": "sensitive"}},
        {"attempts": [{"prompt": "the user's raw prompt"}]},
        {"question": "What did the filing say?"},
    ],
)
def test_operational_events_reject_credentials_and_raw_prompts(detail):
    connection = _RecordingConnection()

    with pytest.raises(ValueError, match="detail field .* is forbidden"):
        record_event(connection, "watcher.failed", detail=detail)

    assert connection.executions == []


def test_operational_events_accept_class_only_error_telemetry():
    connection = _RecordingConnection()

    record_event(
        connection,
        "watcher.failed",
        detail={
            "ticker": "ACME",
            "error_code": "TimeoutError",
            "token_count": 42,
            "prompt_version": "answer-v2",
        },
    )

    assert len(connection.executions) == 1

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from fa.operations import health_snapshot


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

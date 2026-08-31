"""Retry, advisory-lock, and readiness behavior for ingestion workers."""
from __future__ import annotations

from dataclasses import dataclass

from fa import ingest
from fa.ingestion_jobs import (
    IngestionError,
    ReadinessState,
    company_readiness,
    mark_filing_failed,
    public_ingestion_enabled,
    try_claim_filing,
)


class Result:
    def __init__(self, row=None, rows=None, rowcount: int = 0) -> None:
        self._row = row
        self._rows = rows or []
        self.rowcount = rowcount

    def fetchone(self):
        return self._row

    def fetchall(self):
        return self._rows


@dataclass
class SharedDatabase:
    status: str = "failed"
    lock_available: bool = True
    facts: int = 0


class FakeConnection:
    def __init__(self, database: SharedDatabase) -> None:
        self.database = database
        self.closed = False

    def execute(self, sql: str, params=()):
        normalized = " ".join(sql.split()).lower()
        if "pg_try_advisory_lock" in normalized:
            if not self.database.lock_available:
                return Result((False,))
            self.database.lock_available = False
            return Result((True,))
        if "pg_advisory_unlock" in normalized:
            self.database.lock_available = True
            return Result((True,))
        if normalized.startswith("update filings set status = 'processing'"):
            if self.database.status not in {"pending", "failed", "processing"}:
                return Result(None)
            self.database.status = "processing"
            return Result((params[0],), rowcount=1)
        if "select accession from filings" in normalized:
            rows = [("0001-00-000001",)] if self.database.status in {"pending", "failed"} else []
            return Result(rows=rows)
        if normalized.startswith("update filings set status = 'failed'"):
            self.database.status = "failed"
            return Result(rowcount=1)
        if "count(*) filter (where status = 'ingested')" in normalized:
            ingested = int(self.database.status == "ingested")
            processing = int(self.database.status == "processing")
            failed = int(self.database.status == "failed")
            chunks = ingested
            return Result((ingested, processing, failed, chunks, self.database.facts))
        if normalized.startswith("insert into companies"):
            return Result(rowcount=1)
        if normalized.startswith("insert into company_tickers"):
            return Result(rowcount=1)
        raise AssertionError(f"unexpected SQL: {normalized}")

    def commit(self) -> None:
        pass

    def rollback(self) -> None:
        pass

    def close(self) -> None:
        self.closed = True


class FakeEdgarClient:
    def ticker_map(self):
        return {"ACME": {"cik": 42, "name": "Acme Corp"}}

    def submissions(self, _cik: int):
        return {"fiscalYearEnd": "1231"}

    def iter_filings(self, *_args, **_kwargs):
        return iter(())


def test_failed_filing_is_claimable_for_retry() -> None:
    conn = FakeConnection(SharedDatabase(status="failed"))

    claimed = try_claim_filing(conn, "0001-00-000001")

    assert claimed is True
    assert conn.database.status == "processing"


def test_duplicate_worker_cannot_claim_the_same_accession() -> None:
    database = SharedDatabase(status="pending")
    first = FakeConnection(database)
    second = FakeConnection(database)

    assert try_claim_filing(first, "0001-00-000001") is True
    assert try_claim_filing(second, "0001-00-000001") is False


def test_company_row_alone_is_not_ready() -> None:
    readiness = company_readiness(FakeConnection(SharedDatabase(status="pending")), 42)

    assert readiness.state is ReadinessState.REGISTERED


def test_readiness_requires_ingested_filing_chunks_and_facts() -> None:
    readiness = company_readiness(
        FakeConnection(SharedDatabase(status="ingested", facts=1)), 42
    )

    assert readiness.ready is True


def test_public_ingestion_is_disabled_unless_explicitly_enabled() -> None:
    assert public_ingestion_enabled({}) is False


def test_ingest_ticker_retries_a_previously_failed_filing(monkeypatch) -> None:
    database = SharedDatabase(status="failed", facts=1)
    connection = FakeConnection(database)

    monkeypatch.setattr(ingest, "EdgarClient", FakeEdgarClient)
    monkeypatch.setattr(ingest, "get_embeddings", lambda api_key=None: object())
    monkeypatch.setattr(ingest, "SectionAwareSplitter", lambda: object())
    monkeypatch.setattr(ingest, "connect", lambda: connection)
    monkeypatch.setattr(ingest.facts, "load_companyfacts", lambda *_args: 1)

    def succeed_on_retry(*_args) -> int:
        database.status = "ingested"
        return 1

    monkeypatch.setattr(ingest, "ingest_filing", succeed_on_retry)

    result = ingest.ingest_ticker("acme")

    assert result["filings_ingested"] == 1
    assert result["readiness"]["ready"] is True


def test_permanent_failures_are_not_scheduled_for_another_retry() -> None:
    class RecordingConnection:
        def __init__(self):
            self.params = None

        def execute(self, _sql, params):
            self.params = params
            return Result(rowcount=1)

        def commit(self):
            pass

    connection = RecordingConnection()

    mark_filing_failed(
        connection,
        "0001-00-000001",
        IngestionError.from_exception(ValueError("document cannot be parsed")),
    )

    assert connection.params[2] is False
    assert connection.params[4] is False


def test_rate_limit_failures_are_classified_as_retryable() -> None:
    class ProviderError(RuntimeError):
        status_code = 429

    result = IngestionError.from_exception(ProviderError("slow down"))

    assert result.transient is True


def test_claim_rolls_back_before_unlocking_after_a_database_error() -> None:
    class FailingConnection:
        def __init__(self):
            self.events = []

        def execute(self, sql, _params=()):
            if "pg_try_advisory_lock" in sql:
                return Result((True,))
            if sql.lstrip().startswith("update filings"):
                raise RuntimeError("database write failed")
            if "pg_advisory_unlock" in sql:
                self.events.append("unlock")
                return Result((True,))
            raise AssertionError(sql)

        def rollback(self):
            self.events.append("rollback")

    connection = FailingConnection()

    try:
        try_claim_filing(connection, "0001-00-000001")
    except RuntimeError:
        pass

    assert connection.events == ["rollback", "unlock"]

"""Retry, advisory-lock, and readiness behavior for ingestion workers."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from types import SimpleNamespace

import pytest

from fa import ingest
from tests.ingestion_helpers import fake_budget
from fa.ingestion_jobs import (
    IngestionError,
    ProviderQuotaExhausted,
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
    attempt_count: int = 0
    retryable: bool = True
    error_code: str | None = None
    error_detail: str | None = None
    next_retry_scheduled: bool = False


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
            if (
                self.database.status not in {"pending", "failed", "processing", "skipped"}
                or (
                    self.database.status == "skipped"
                    and "status = 'skipped'" not in normalized
                )
                or not self.database.retryable
                or self.database.attempt_count >= params[0]
            ):
                return Result(None)
            self.database.status = "processing"
            self.database.attempt_count += 1
            self.database.error_code = None
            self.database.error_detail = None
            return Result((params[0],), rowcount=1)
        if "select accession from filings" in normalized:
            rows = (
                [("0001-00-000001",)]
                if self.database.status in {"pending", "failed", "skipped"}
                and (
                    self.database.status != "skipped"
                    or "status = 'skipped'" in normalized
                )
                and self.database.retryable
                and self.database.attempt_count < 3
                else []
            )
            return Result(rows=rows)
        if normalized.startswith("update filings set status = 'failed'"):
            self.database.status = "failed"
            self.database.error_code = params[0]
            self.database.error_detail = params[1]
            self.database.retryable = params[2]
            self.database.next_retry_scheduled = params[2] and self.database.attempt_count < params[3]
            return Result(rowcount=1)
        if normalized.startswith("update filings set status = 'skipped'"):
            self.database.status = "skipped"
            self.database.error_code = params[0]
            self.database.error_detail = params[1]
            self.database.retryable = True
            self.database.next_retry_scheduled = (
                self.database.attempt_count < params[3]
            )
            return Result(rowcount=1)
        if normalized.startswith("select f.cik, f.form"):
            return Result((
                42,
                "8-K",
                date(2026, 7, 22),
                date(2026, 6, 30),
                "issuer-20260722.htm",
                "Acme Corp",
            ))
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


def test_skipped_earnings_filing_is_claimable_for_retry() -> None:
    conn = FakeConnection(SharedDatabase(status="skipped"))

    claimed = try_claim_filing(conn, "0001-00-000001")

    assert claimed is True
    assert conn.database.status == "processing"


def test_skipped_filing_retry_respects_retryability_and_attempt_budget() -> None:
    databases = [
        SharedDatabase(status="skipped", retryable=False),
        SharedDatabase(status="skipped", attempt_count=3),
    ]

    outcomes = [
        try_claim_filing(FakeConnection(database), "0001-00-000001")
        for database in databases
    ]

    assert outcomes == [False, False]
    assert [database.status for database in databases] == ["skipped", "skipped"]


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
    monkeypatch.setattr(ingest, "get_embeddings", lambda api_key=None, max_retries=None: object())
    monkeypatch.setattr(ingest, "SectionAwareSplitter", lambda: object())
    monkeypatch.setattr(ingest, "connect", lambda: connection)
    monkeypatch.setattr(ingest.facts, "load_companyfacts", lambda *_args: 1)

    def succeed_on_retry(*_args, **_kwargs) -> int:
        database.status = "ingested"
        return 1

    monkeypatch.setattr(ingest, "ingest_filing", succeed_on_retry)

    result = ingest.ingest_ticker("acme", budget=fake_budget())

    assert result["filings_ingested"] == 1
    assert result["readiness"]["ready"] is True


def test_ingest_ticker_retries_a_previously_skipped_filing(monkeypatch) -> None:
    database = SharedDatabase(status="skipped", facts=1)
    connection = FakeConnection(database)

    monkeypatch.setattr(ingest, "EdgarClient", FakeEdgarClient)
    monkeypatch.setattr(ingest, "get_embeddings", lambda api_key=None, max_retries=None: object())
    monkeypatch.setattr(ingest, "SectionAwareSplitter", lambda: object())
    monkeypatch.setattr(ingest, "connect", lambda: connection)
    monkeypatch.setattr(ingest.facts, "load_companyfacts", lambda *_args: 1)

    def succeed_on_retry(*_args, **_kwargs) -> int:
        database.status = "ingested"
        return 1

    monkeypatch.setattr(ingest, "ingest_filing", succeed_on_retry)

    result = ingest.ingest_ticker("acme", budget=fake_budget())

    assert result["filings_ingested"] == 1
    assert result["readiness"]["ready"] is True


def test_missing_press_release_records_a_retryable_skipped_filing() -> None:
    database = SharedDatabase(status="processing", attempt_count=1)
    connection = FakeConnection(database)
    client = SimpleNamespace(find_press_release=lambda *_args: None)

    chunks = ingest.ingest_filing(
        connection,
        client,
        SimpleNamespace(),
        SimpleNamespace(),
        "0001-00-000001",
        budget=fake_budget(),
    )

    assert chunks == 0
    assert (
        database.status,
        database.retryable,
        database.error_code,
        database.error_detail,
        database.next_retry_scheduled,
    ) == (
        "skipped",
        True,
        "PressReleaseExhibitNotFound",
        "No indexable HTML earnings-release exhibit matched the SEC filing index",
        True,
    )


def test_missing_press_release_stops_scheduling_at_the_attempt_limit() -> None:
    database = SharedDatabase(status="processing", attempt_count=3)
    connection = FakeConnection(database)
    client = SimpleNamespace(find_press_release=lambda *_args: None)

    ingest.ingest_filing(
        connection,
        client,
        SimpleNamespace(),
        SimpleNamespace(),
        "0001-00-000001",
        budget=fake_budget(),
    )

    assert (database.status, database.next_retry_scheduled) == ("skipped", False)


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


@pytest.mark.parametrize("body", [
    {"code": "insufficient_quota"},
    {"type": "insufficient_quota"},
    {"error": {"code": "insufficient_quota"}},
])
def test_account_quota_errors_are_distinct_from_temporary_rate_limits(body) -> None:
    error = RuntimeError("private provider request details")
    error.status_code = 429
    error.body = body

    result = IngestionError.from_exception(error)

    assert result == IngestionError(
        "ProviderQuotaExhausted", str(ProviderQuotaExhausted()), False
    )


@pytest.mark.parametrize("message", [
    "Error code: 429, insufficient_quota",
    "You exceeded your current quota, please check your plan and billing details.",
])
def test_legacy_quota_messages_require_operator_recovery(message) -> None:
    result = IngestionError.from_exception(RuntimeError(message))
    assert (result.error_type, result.transient) == ("ProviderQuotaExhausted", False)


def test_temporary_request_quota_throttling_remains_retryable() -> None:
    error = RuntimeError("Request quota reached; slow down and retry shortly")
    error.status_code = 429
    error.code = "rate_limit_exceeded"

    assert IngestionError.from_exception(error).transient is True


def test_quota_exhaustion_stops_before_claiming_another_filing(monkeypatch, caplog) -> None:
    class MultipleFilingConnection(FakeConnection):
        def execute(self, sql, params=()):
            if "select accession from filings" in " ".join(sql.lower().split()):
                return Result(rows=[("first",), ("untouched",)])
            return super().execute(sql, params)

    database = SharedDatabase(status="pending", facts=1)
    connection = MultipleFilingConnection(database)
    claimed = []
    monkeypatch.setattr(ingest, "EdgarClient", FakeEdgarClient)
    monkeypatch.setattr(ingest, "get_embeddings", lambda api_key=None, max_retries=None: object())
    monkeypatch.setattr(ingest, "SectionAwareSplitter", lambda: object())
    monkeypatch.setattr(ingest, "connect", lambda: connection)
    monkeypatch.setattr(ingest.facts, "load_companyfacts", lambda *_args: 1)

    def claim(conn, accession):
        claimed.append(accession)
        return try_claim_filing(conn, accession)

    def rejected(*_args, **_kwargs):
        error = RuntimeError("private payload insufficient_quota")
        error.code = "insufficient_quota"
        raise error

    monkeypatch.setattr(ingest, "try_claim_filing", claim)
    monkeypatch.setattr(ingest, "ingest_filing", rejected)

    with pytest.raises(ProviderQuotaExhausted):
        ingest.ingest_ticker("ACME", budget=fake_budget())

    assert claimed == ["first"]
    assert (database.attempt_count, database.retryable, database.next_retry_scheduled) == (1, False, False)
    assert database.error_code == "ProviderQuotaExhausted"
    assert database.lock_available and connection.closed
    assert "private payload" not in caplog.text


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

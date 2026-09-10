"""Behavioral watcher tests with no SEC, OpenAI, or live database traffic."""
from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest

from fa import watcher
from tests.ingestion_helpers import fake_budget, fake_generation_budget, budget_settings
from fa.ingestion_jobs import ProviderQuotaExhausted
from fa.ingestion_budget import IngestionBudgetError
from fa.job_queue import Job, LeaseOwnershipLost


class Result:
    def __init__(self, rows=None, *, rowcount=0):
        self.rows = rows or []
        self.rowcount = rowcount

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0] if self.rows else None


class DiscoveryConnection:
    def execute(self, sql, params=()):
        normalized = " ".join(sql.lower().split())
        if normalized.startswith("select distinct entity_id from operation_events"):
            return Result([])
        if normalized.startswith("select cik, ticker from companies"):
            return Result([(42, "ACME")])
        if "from filings where cik" in normalized:
            return Result(
                [
                    (
                        "known-ingested", "ingested", "10-K",
                        date(2026, 8, 18), None, False, 1,
                    ),
                    (
                        "known-retryable", "failed", "8-K",
                        date(2026, 8, 17), None, True, 1,
                    ),
                ]
            )
        if normalized.startswith("insert into filings"):
            return Result(rowcount=1)
        if normalized.startswith("insert into corpus_versions"):
            return Result([(12,)])
        if normalized.startswith("update filings set corpus_version_id"):
            return Result(rowcount=1)
        raise AssertionError(normalized)

    def commit(self):
        pass


class FakeClient:
    def iter_filings(self, cik, forms, since):
        assert (cik, forms, since) == (
            42,
            {"10-K", "10-Q", "8-K"},
            "2026-08-01",
        )
        return iter(
            [
                {
                    "accession": "new-quarter",
                    "form": "10-Q",
                    "filing_date": "2026-08-20",
                    "items": "",
                    "acceptance_datetime": datetime(
                        2026, 8, 20, 20, 15, tzinfo=timezone.utc
                    ),
                },
                {
                    "accession": "new-non-earnings-event",
                    "form": "8-K",
                    "filing_date": "2026-08-19",
                    "items": "1.01",
                },
                {
                    "accession": "known-ingested",
                    "form": "10-K",
                    "filing_date": "2026-08-18",
                    "items": "",
                },
                {
                    "accession": "known-retryable",
                    "form": "8-K",
                    "filing_date": "2026-08-17",
                    "items": "2.02,9.01",
                },
            ]
        )


class SkippedRecoveryConnection:
    def __init__(self, *, needs_work=True):
        self.retry_query = ""
        self.needs_work = needs_work

    def execute(self, sql, params=()):
        normalized = " ".join(sql.lower().split())
        if normalized.startswith("select distinct entity_id from operation_events"):
            return Result([])
        if normalized.startswith("select cik, ticker from companies"):
            return Result([(42, "ACME")])
        if "from filings where cik" in normalized:
            self.retry_query = normalized
            return Result([
                (
                    "known-skipped",
                    "skipped",
                    "8-K",
                    date(2026, 5, 1),
                    datetime(2026, 5, 1, 20, 0, tzinfo=timezone.utc),
                    self.needs_work,
                    1,
                )
            ])
        raise AssertionError(normalized)

    def commit(self):
        pass


class SkippedRecoveryClient:
    def iter_filings(self, _cik, _forms, since):
        assert since == "2026-08-01"
        return iter(())


class RecoveryJobConnection:
    def __init__(self, *, job_status="dead", job_key=None):
        self.filing_attempt = 1
        self.job_id = 19
        self.job_status = job_status
        self.job_key = job_key or "watcher:ticker-recovery:ACME:known-skipped:2"
        self.job_attempts = 3
        self.reactivation_count = 0
        self.insertions = 0
        self.reactivations = 0
        self.reactivation_statement = ""
        self.commits = 0

    def execute(self, sql, params=()):
        normalized = " ".join(sql.lower().split())
        if "pg_advisory_xact_lock" in normalized:
            return Result([(True,)])
        if normalized.startswith("select attempt_count from filings"):
            expected_attempt = params[2]
            return Result(
                [(self.filing_attempt,)]
                if expected_attempt == self.filing_attempt
                else []
            )
        if (
            normalized.startswith("select id from ingestion_jobs")
            and "idempotency_key like" in normalized
        ):
            if self.job_status in {"queued", "retry_wait", "running"}:
                return Result([(self.job_id,)])
            return Result()
        if normalized.startswith("select id, status"):
            return Result(
                [(self.job_id, self.job_status, self.reactivation_count)]
                if self.job_status is not None and params[0] == self.job_key
                else []
            )
        if normalized.startswith("update ingestion_jobs"):
            self.reactivation_statement = normalized
            self.job_status = "queued"
            self.job_attempts = 0
            self.reactivation_count += 1
            self.reactivations += 1
            return Result([(self.job_id,)], rowcount=1)
        if normalized.startswith("insert into ingestion_jobs"):
            if self.job_status is not None:
                return Result()
            self.job_status = "queued"
            self.job_key = params[5]
            self.job_attempts = 0
            self.insertions += 1
            return Result([(self.job_id,)], rowcount=1)
        if normalized.startswith("select id from ingestion_jobs"):
            return Result([(self.job_id,)]) if self.job_status is not None else Result()
        raise AssertionError(normalized)

    def commit(self):
        self.commits += 1


class Ex99Connection:
    def __init__(self, available=None):
        self.available = ["new-release"] if available is None else list(available)
        self.pending = None
        self.completed = []
        self.statements = []

    def execute(self, sql, params=()):
        if "select distinct f.accession" in sql:
            self.statements.append(" ".join(sql.lower().split()))
            return Result([(accession,) for accession in self.available])
        if sql.lstrip().startswith("update ingestion_jobs"):
            checkpoint = params[0].obj
            self.pending = checkpoint["pending_tier2_accessions"]
            self.completed = checkpoint["completed_tier2_accessions"]
            return Result(rowcount=1)
        raise AssertionError(sql)

    def commit(self):
        pass

    def rollback(self):
        pass


class TransactionalEx99Connection:
    def __init__(self) -> None:
        self.available = ["release-a", "release-b"]
        self.pending = None
        self.completed = []
        self.staged = []
        self.durable = []

    def execute(self, sql, params=()):
        if "select distinct f.accession" in sql:
            return Result([(accession,) for accession in self.available])
        if sql.lstrip().startswith("update ingestion_jobs"):
            checkpoint = params[0].obj
            self.pending = checkpoint["pending_tier2_accessions"]
            self.completed = checkpoint["completed_tier2_accessions"]
            return Result(rowcount=1)
        raise AssertionError(sql)

    def stage_extraction(self, accession):
        self.staged.append(accession)

    def commit(self):
        self.durable.extend(self.staged)
        self.staged.clear()

    def rollback(self):
        self.staged.clear()


def _ticker_job() -> Job:
    return Job(
        id=3,
        kind="ticker",
        ticker="ACME",
        cik=42,
        accession="new-release",
        since_date=date(2026, 8, 1),
        filing_limit=None,
        idempotency_key="watcher:ticker:ACME:new-release",
        status="running",
        priority=100,
        attempts=1,
        max_attempts=3,
        lock_token="lease",
    )


def _resumable_ticker_job() -> Job:
    job = _ticker_job()
    return Job(
        **{
            **job.__dict__,
            "result": {"pending_tier2_accessions": ["new-release"]},
        }
    )


def test_discovery_queues_only_missing_or_retryable_eligible_filings(
    monkeypatch,
) -> None:
    enqueued = []
    monkeypatch.setattr(
        watcher,
        "enqueue_job",
        lambda connection, **kwargs: (len(enqueued) + 1, not enqueued.append(kwargs)),
    )
    monkeypatch.setattr(watcher, "record_event", lambda *args, **kwargs: None)

    summary = watcher.discover_filings(
        DiscoveryConnection(), FakeClient(), since=date(2026, 8, 1)
    )

    assert len(enqueued) == 1
    assert enqueued[0]["accession"] == "new-quarter"
    assert enqueued[0]["since_date"] == date(2026, 8, 17)
    assert summary.jobs_enqueued == 1
    assert summary.filings_discovered == 2
    assert summary.filings[0].acceptance_datetime == datetime(
        2026, 8, 20, 20, 15, tzinfo=timezone.utc
    )


def test_discovery_requeues_a_due_skipped_earnings_filing_once_per_attempt(
    monkeypatch,
) -> None:
    enqueued = []
    connection = SkippedRecoveryConnection()
    monkeypatch.setattr(
        watcher,
        "_enqueue_skipped_recovery_job",
        lambda _connection, **kwargs: (9, not enqueued.append(kwargs)),
    )
    monkeypatch.setattr(watcher, "record_event", lambda *args, **kwargs: None)

    summary = watcher.discover_filings(
        connection,
        SkippedRecoveryClient(),
        since=date(2026, 8, 1),
        run_id=12,
    )

    assert summary.jobs_enqueued == 1
    assert enqueued[0]["accession"] == "known-skipped"
    assert enqueued[0]["since_date"] == date(2026, 8, 1)
    assert enqueued[0]["attempt_count"] == 1
    assert summary.filings[0].acceptance_datetime == datetime(
        2026, 5, 1, 20, 0, tzinfo=timezone.utc
    )
    assert all(
        clause in connection.retry_query
        for clause in (
            "status = 'skipped' and form = '8-k'",
            "attempt_count < max_attempts",
            "next_retry_at is null or next_retry_at <= now()",
        )
    )


def test_discovery_does_not_union_a_skipped_filing_before_backoff_is_due(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        watcher,
        "_enqueue_skipped_recovery_job",
        lambda *_args, **_kwargs: pytest.fail("ineligible filing was enqueued"),
    )

    summary = watcher.discover_filings(
        SkippedRecoveryConnection(needs_work=False),
        SkippedRecoveryClient(),
        since=date(2026, 8, 1),
    )

    assert (summary.filings_discovered, summary.jobs_enqueued) == (0, 0)


def test_terminal_recovery_job_is_reactivated_then_deduplicated() -> None:
    connection = RecoveryJobConnection(job_status="dead")

    first = watcher._enqueue_skipped_recovery_job(
        connection,
        ticker="ACME",
        cik=42,
        accession="known-skipped",
        since_date=date(2026, 5, 1),
        attempt_count=1,
    )
    second = watcher._enqueue_skipped_recovery_job(
        connection,
        ticker="ACME",
        cik=42,
        accession="known-skipped",
        since_date=date(2026, 5, 1),
        attempt_count=1,
    )
    connection.job_status = "dead"
    connection.job_attempts = 3
    third = watcher._enqueue_skipped_recovery_job(
        connection,
        ticker="ACME",
        cik=42,
        accession="known-skipped",
        since_date=date(2026, 5, 1),
        attempt_count=1,
    )

    assert (first, second, third) == ((19, True), (19, False), (19, False))
    assert (
        connection.job_status,
        connection.job_attempts,
        connection.reactivations,
        connection.insertions,
        connection.reactivation_count,
    ) == ("dead", 3, 1, 0, 1)
    assert "run_after = now()" in connection.reactivation_statement
    assert "interval '1 second'" not in connection.reactivation_statement


def test_new_recovery_job_uses_the_filing_attempt_key_and_deduplicates() -> None:
    connection = RecoveryJobConnection(job_status=None)

    first = watcher._enqueue_skipped_recovery_job(
        connection,
        ticker="acme",
        cik=42,
        accession="known-skipped",
        since_date=date(2026, 5, 1),
        attempt_count=1,
    )
    second = watcher._enqueue_skipped_recovery_job(
        connection,
        ticker="ACME",
        cik=42,
        accession="known-skipped",
        since_date=date(2026, 5, 1),
        attempt_count=1,
    )

    assert (first, second) == ((19, True), (19, False))
    assert connection.job_key == "watcher:ticker-recovery:ACME:known-skipped:2"
    assert connection.insertions == 1


def test_live_company_recovery_job_blocks_a_duplicate_attempt_job() -> None:
    connection = RecoveryJobConnection(
        job_status="retry_wait",
        job_key="watcher:ticker-recovery:ACME:older-skipped:1",
    )

    result = watcher._enqueue_skipped_recovery_job(
        connection,
        ticker="ACME",
        cik=42,
        accession="known-skipped",
        since_date=date(2026, 5, 1),
        attempt_count=1,
    )

    assert result == (19, False)
    assert (connection.job_status, connection.insertions) == ("retry_wait", 0)


def test_disabled_watcher_refuses_before_opening_the_database(monkeypatch) -> None:
    monkeypatch.setattr(
        watcher, "settings", replace(watcher.settings, watcher_enabled=False)
    )
    connections = []

    with pytest.raises(RuntimeError, match="watcher is disabled"):
        watcher.run_once(
            since=date(2026, 8, 1),
            max_jobs=1,
            connect=lambda: connections.append(True),
            budget=fake_budget(),
        )

    assert connections == []


def test_failed_watcher_pass_rolls_back_and_records_a_class_only_code(
    monkeypatch,
) -> None:
    class RunConnection:
        def __init__(self):
            self.rollbacks = 0
            self.closed = False

        def rollback(self):
            self.rollbacks += 1

        def close(self):
            self.closed = True

    connection = RunConnection()
    finished = []
    monkeypatch.setattr(watcher, "_start_run", lambda *_args, **_kwargs: 7)
    monkeypatch.setattr(
        watcher,
        "discover_filings",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            TimeoutError("contains-sensitive-provider-detail")
        ),
    )
    monkeypatch.setattr(
        watcher,
        "_finish_run",
        lambda *_args, **kwargs: finished.append(kwargs),
    )

    with pytest.raises(TimeoutError):
        watcher.run_once(
            since=date(2026, 8, 1),
            max_jobs=1,
            force=True,
            connect=lambda: connection,
            budget=fake_budget(),
        )

    assert connection.rollbacks == 1
    assert connection.closed is True
    assert finished == [{"status": "failed", "error_code": "TimeoutError"}]


def test_execution_recovers_an_ingested_release_without_a_job_checkpoint() -> None:
    events = []
    connection = Ex99Connection()

    def ingest(*args, **kwargs):
        events.append("ingest")
        return {
            "failed": 0,
            "filings_registered": 1,
            "filings_ingested": 1,
            "chunks": 4,
            "fact_rows": 12,
        }

    def extract(_connection, accession, *, api_key, generation_budget):
        events.append(f"extract:{accession}:{api_key}")
        return {"stored": 2}

    def reconcile(_connection, *, cik):
        events.append(f"reconcile:{cik}")
        return {"confirmed": 2, "conflict": 0, "awaiting_tier1": 0}

    result = watcher.execute_ticker_job(
        connection,
        _ticker_job(),
        api_key="operator-key",
        ingest=ingest,
        extract=extract,
        reconcile=reconcile,
        budget=fake_budget(),
        generation_budget=fake_generation_budget(),
    )

    assert (result["tier2_accessions"], events) == (
        ["new-release"],
        ["ingest", "extract:new-release:operator-key", "reconcile:42"],
    )
    assert result["completed_tier2_accessions"] == ["new-release"]
    assert "completed_job.result" in connection.statements[0]

def test_embedding_allowance_never_authorizes_pending_tier2_generation():
    events = []
    with pytest.raises(IngestionBudgetError, match="separate generation budget"):
        watcher.execute_ticker_job(
            Ex99Connection(), _ticker_job(), api_key="operator-key", budget=fake_budget(),
            ingest=lambda *args, **kwargs: events.append("ingest"),
            extract=lambda *args, **kwargs: events.append("extract"),
            reconcile=lambda *args, **kwargs: events.append("reconcile"),
        )
    assert events == []


def test_no_key_pass_defers_persisted_tier2_before_sec_ingestion() -> None:
    events = []
    connection = Ex99Connection()

    try:
        watcher.execute_ticker_job(
            connection,
            _ticker_job(),
            api_key="",
            ingest=lambda *args, **kwargs: events.append("ingest") or {"failed": 0},
            extract=lambda *args, **kwargs: events.append("extract"),
            reconcile=lambda *args, **kwargs: events.append("reconcile") or {},
            budget=fake_budget(),
            generation_budget=fake_generation_budget(),
        )
    except watcher.Tier2KeyUnavailable as error:
        retryable = error.transient
    else:
        retryable = False

    assert (connection.pending, events, retryable) == (
        ["new-release"],
        [],
        True,
    )

def test_no_key_resumable_work_cannot_be_dead_lettered_by_an_ingest_error() -> None:
    connection = Ex99Connection(available=[])
    job = Job(**{
        **_resumable_ticker_job().__dict__,
        "attempts": 3,
        "max_attempts": 3,
    })

    with pytest.raises(watcher.Tier2KeyUnavailable):
        watcher.execute_ticker_job(
            connection,
            job,
            api_key="",
            ingest=lambda *args, **kwargs: pytest.fail(
                "durable Tier 2 work must defer before SEC ingestion"
            ),
            extract=lambda *args, **kwargs: pytest.fail(
                "missing-key work must not call the extractor"
            ),
            reconcile=lambda *args, **kwargs: {},
            budget=fake_budget(),
            generation_budget=fake_generation_budget(),
        )

    assert connection.pending == ["new-release"]

def test_execution_resumes_checkpointed_tier2_after_a_worker_failure() -> None:
    connection = Ex99Connection(available=[])
    extracted = []

    watcher.execute_ticker_job(
        connection,
        _resumable_ticker_job(),
        api_key="operator-key",
        ingest=lambda *args, **kwargs: {"failed": 0},
        extract=lambda _conn, accession, **kwargs: extracted.append(accession) or {},
        reconcile=lambda *args, **kwargs: {},
        budget=fake_budget(),
        generation_budget=fake_generation_budget(),
    )

    assert extracted == ["new-release"]

def test_two_accession_extraction_resumes_at_the_first_unfinished_accession() -> None:
    connection = TransactionalEx99Connection()
    model_calls = []

    def first_extract(deferred_connection, accession, **_kwargs):
        model_calls.append(accession)
        if accession == "release-b":
            raise TimeoutError("provider response intentionally omitted")
        deferred_connection.stage_extraction(accession)
        return {"stored": 1}

    try:
        watcher.execute_ticker_job(
            connection,
            _ticker_job(),
            api_key="operator-key",
            ingest=lambda *args, **kwargs: {"failed": 0},
            extract=first_extract,
            reconcile=lambda *args, **kwargs: {},
            budget=fake_budget(),
            generation_budget=fake_generation_budget(),
        )
    except TimeoutError:
        connection.rollback()

    resumed_job = Job(
        **{
            **_ticker_job().__dict__,
            "result": {
                "pending_tier2_accessions": list(connection.pending),
                "completed_tier2_accessions": list(connection.completed),
            },
        }
    )

    def resumed_extract(deferred_connection, accession, **_kwargs):
        model_calls.append(accession)
        deferred_connection.stage_extraction(accession)
        return {"stored": 1}

    watcher.execute_ticker_job(
        connection,
        resumed_job,
        api_key="operator-key",
        ingest=lambda *args, **kwargs: {"failed": 0},
        extract=resumed_extract,
        reconcile=lambda *args, **kwargs: {},
        budget=fake_budget(),
        generation_budget=fake_generation_budget(),
    )

    assert (model_calls, connection.durable, connection.pending) == (
        ["release-a", "release-b", "release-b"],
        ["release-a", "release-b"],
        [],
    )
    assert connection.completed == ["release-a", "release-b"]


class FakeHeartbeat:
    def __init__(self, *_args, **_kwargs):
        self.ownership_lost = False

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        pass

    def ensure_owned(self):
        if self.ownership_lost:
            raise LeaseOwnershipLost("lost")


class ProcessConnection:
    def __init__(self):
        self.rollbacks = 0

    def commit(self):
        pass

    def rollback(self):
        self.rollbacks += 1

def test_quota_failure_stops_before_claiming_another_job(monkeypatch, caplog) -> None:
    claimed = []
    failed = []
    monkeypatch.setattr(watcher, "recover_expired_leases", lambda *args, **kwargs: 0)

    def claim(*_args, **_kwargs):
        claimed.append(3)
        return _ticker_job()

    def fail(_connection, job, error, *, retryable):
        failed.append((job.id, type(error).__name__, retryable))
        return SimpleNamespace(status="dead", error_code=type(error).__name__)

    def quota_failure(*_args, **_kwargs):
        error = RuntimeError("private request details")
        error.body = {"error": {"code": "insufficient_quota"}}
        raise error

    monkeypatch.setattr(watcher, "claim_job", claim)
    monkeypatch.setattr(watcher, "fail_job", fail)
    monkeypatch.setattr(watcher, "record_event", lambda *args, **kwargs: None)

    summary = watcher.process_jobs(
        ProcessConnection(), max_jobs=3, executor=quota_failure,
        heartbeat_factory=FakeHeartbeat, heartbeat_connect=lambda: object(),
        budget=fake_budget(),
    )

    assert (claimed, failed) == ([3], [(3, "ProviderQuotaExhausted", False)])
    assert (summary.jobs_failed, summary.stopped_reason) == (1, "insufficient_quota")
    assert "private request details" not in caplog.text


def test_polling_stops_after_provider_quota_exhaustion(monkeypatch) -> None:
    passes = []
    monkeypatch.setattr(watcher, "settings", replace(budget_settings(watcher.settings), watcher_enabled=True))
    monkeypatch.setattr(watcher, "_install_stop_handlers", lambda *_args: None)

    def stopped_pass(**_kwargs):
        passes.append(True)
        raise ProviderQuotaExhausted()

    monkeypatch.setattr(watcher, "run_once", stopped_pass)

    with pytest.raises(SystemExit, match="Provider quota is exhausted"):
        watcher.main(["--poll"])

    assert passes == [True]


def test_generation_budget_is_shared_across_jobs_and_stops_before_claiming_more(monkeypatch):
    budget = fake_generation_budget(max_calls=1)
    claimed = []
    seen = []
    monkeypatch.setattr(watcher, "recover_expired_leases", lambda *_args, **_kwargs: 0)
    monkeypatch.setattr(watcher, "claim_job", lambda *_args, **_kwargs: claimed.append(True) or _ticker_job())
    monkeypatch.setattr(watcher, "complete_job", lambda *_args, **_kwargs: True)
    monkeypatch.setattr(watcher, "fail_job", lambda *_args, **_kwargs: SimpleNamespace(status="dead", error_code="Tier2BudgetExceeded"))
    monkeypatch.setattr(watcher, "record_event", lambda *_args, **_kwargs: None)

    def execute(_connection, _job, *, generation_budget, **_kwargs):
        seen.append(generation_budget)
        generation_budget.reserve([{"role": "user", "content": "Revenue."}],
                                  {"type": "function", "function": {"name": "ExtractionBatch"}})
        return {}

    summary = watcher.process_jobs(
        ProcessConnection(), max_jobs=3, executor=execute, heartbeat_factory=FakeHeartbeat,
        heartbeat_connect=lambda: object(), budget=fake_budget(), generation_budget=budget,
    )
    assert (len(claimed), seen, summary.jobs_succeeded, summary.stopped_reason) == (2, [budget, budget], 1, "generation_budget")
    assert summary.generation_budget["calls"] == 1


def test_a_generation_model_price_mismatch_stops_before_watcher_database_access(monkeypatch):
    monkeypatch.setattr(watcher, "settings", replace(watcher.settings, fast_model="gpt-5.4-mini"))
    with pytest.raises(IngestionBudgetError, match="does not match"):
        watcher.run_once(since=date(2026, 8, 1), max_jobs=1, force=True, budget=fake_budget(),
                         generation_budget=fake_generation_budget(model="gpt-5.4"),
                         connect=lambda: pytest.fail("database access is forbidden"),
                         client_factory=lambda: pytest.fail("SEC access is forbidden"))


def test_polling_retains_the_same_generation_allowance_across_passes(monkeypatch):
    configuration = replace(budget_settings(watcher.settings), watcher_enabled=True,
                            fast_model="gpt-5.4-mini", tier2_budget_model="gpt-5.4-mini",
                            tier2_budget_max_input_tokens=100_000, tier2_budget_max_calls=1,
                            tier2_budget_max_usd=1, tier2_budget_input_usd_per_million=1,
                            tier2_budget_output_usd_per_million=2)
    monkeypatch.setattr(watcher, "settings", configuration)
    monkeypatch.setattr(watcher, "_install_stop_handlers", lambda stop: monkeypatch.setattr(stop, "wait", lambda _seconds: None))
    seen = []

    def run_pass(*, generation_budget, **_kwargs):
        seen.append(generation_budget)
        generation_budget.reserve([{"role": "user", "content": "Revenue."}],
                                  {"type": "function", "function": {"name": "ExtractionBatch"}})
        return SimpleNamespace(as_dict=lambda: {})

    monkeypatch.setattr(watcher, "run_once", run_pass)
    with pytest.raises(SystemExit, match="call limit"):
        watcher.main(["--poll"])
    assert len(seen) == 2 and seen[0] is seen[1]


def test_quota_stopped_pass_retains_its_completed_and_failed_job_counts(monkeypatch) -> None:
    connection = ProcessConnection()
    connection.close = lambda: None
    execution = watcher.ExecutionSummary(
        jobs_claimed=2, jobs_succeeded=1, jobs_failed=1,
        stopped_reason="insufficient_quota",
    )
    finished = []
    monkeypatch.setattr(watcher, "_start_run", lambda *_args, **_kwargs: 7)
    monkeypatch.setattr(watcher, "discover_filings", lambda *_args, **_kwargs: watcher.DiscoverySummary())
    monkeypatch.setattr(watcher, "process_jobs", lambda *_args, **_kwargs: execution)
    monkeypatch.setattr(watcher, "_finish_run", lambda _conn, _run, _discovery, actual, **kwargs: finished.append((actual, kwargs)))

    with pytest.raises(ProviderQuotaExhausted):
        watcher.run_once(since=date(2026, 8, 1), max_jobs=3, force=True,
                         connect=lambda: connection, client_factory=lambda: object(), budget=fake_budget())

    assert finished == [(execution, {"status": "failed", "error_code": "ProviderQuotaExhausted"})]


def test_event_failure_cannot_change_a_completed_job_outcome(
    monkeypatch, caplog
) -> None:
    jobs = iter([_ticker_job(), None])
    monkeypatch.setattr(watcher, "recover_expired_leases", lambda *args, **kwargs: 0)
    monkeypatch.setattr(watcher, "claim_job", lambda *args, **kwargs: next(jobs))
    monkeypatch.setattr(watcher, "complete_job", lambda *args, **kwargs: True)
    monkeypatch.setattr(
        watcher,
        "record_event",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            RuntimeError("sk-sensitive-provider-payload")
        ),
    )

    summary = watcher.process_jobs(
        ProcessConnection(),
        max_jobs=2,
        executor=lambda *args, **kwargs: {"filings_ingested": 1},
        heartbeat_factory=FakeHeartbeat,
        heartbeat_connect=lambda: object(),
        budget=fake_budget(),
    )

    assert summary.jobs_succeeded == 1 and "sk-sensitive" not in caplog.text


def test_ownership_loss_never_marks_the_old_workers_job_complete_or_failed(
    monkeypatch,
) -> None:
    jobs = iter([_ticker_job(), None])
    failed = []
    monkeypatch.setattr(watcher, "recover_expired_leases", lambda *args, **kwargs: 0)
    monkeypatch.setattr(watcher, "claim_job", lambda *args, **kwargs: next(jobs))
    monkeypatch.setattr(watcher, "complete_job", lambda *args, **kwargs: False)
    monkeypatch.setattr(watcher, "fail_job", lambda *args, **kwargs: failed.append(True))
    monkeypatch.setattr(watcher, "record_event", lambda *args, **kwargs: None)

    summary = watcher.process_jobs(
        ProcessConnection(),
        max_jobs=2,
        executor=lambda *args, **kwargs: {},
        heartbeat_factory=FakeHeartbeat,
        heartbeat_connect=lambda: object(),
        budget=fake_budget(),
    )

    assert (summary.jobs_ownership_lost, failed) == (1, [])


def test_missing_operator_key_defers_without_using_the_failure_budget(
    monkeypatch,
) -> None:
    jobs = iter([_ticker_job(), None])
    deferred = []
    failed = []
    monkeypatch.setattr(watcher, "recover_expired_leases", lambda *args, **kwargs: 0)
    monkeypatch.setattr(watcher, "claim_job", lambda *args, **kwargs: next(jobs))
    monkeypatch.setattr(
        watcher,
        "defer_job",
        lambda _connection, job, error: deferred.append((job.id, type(error).__name__))
        or type("Disposition", (), {
            "status": "retry_wait",
            "error_code": "Tier2KeyUnavailable",
        })(),
    )
    monkeypatch.setattr(
        watcher, "fail_job", lambda *args, **kwargs: failed.append(True)
    )
    monkeypatch.setattr(watcher, "record_event", lambda *args, **kwargs: None)

    summary = watcher.process_jobs(
        ProcessConnection(),
        max_jobs=2,
        executor=lambda *args, **kwargs: (_ for _ in ()).throw(
            watcher.Tier2KeyUnavailable("operator key unavailable")
        ),
        heartbeat_factory=FakeHeartbeat,
        heartbeat_connect=lambda: object(),
        budget=fake_budget(),
    )

    assert deferred == [(3, "Tier2KeyUnavailable")]
    assert failed == []
    assert (summary.jobs_deferred, summary.jobs_retrying, summary.jobs_failed) == (
        1,
        1,
        0,
    )


def test_polling_rejects_an_interval_that_could_hammer_sec() -> None:
    parser = watcher.build_parser()

    try:
        parser.parse_args(["--poll", "--poll-seconds", "10"])
    except SystemExit as error:
        exit_code = error.code
    else:
        exit_code = 0

    assert exit_code == 2

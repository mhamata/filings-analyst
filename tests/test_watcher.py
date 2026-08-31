"""Behavioral watcher tests with no SEC, OpenAI, or live database traffic."""
from __future__ import annotations

from datetime import date, datetime, timezone

from fa import watcher
from fa.job_queue import Job, LeaseOwnershipLost


class Result:
    def __init__(self, rows=None, *, rowcount=0):
        self.rows = rows or []
        self.rowcount = rowcount

    def fetchall(self):
        return self.rows


class DiscoveryConnection:
    def execute(self, sql, params=()):
        normalized = " ".join(sql.lower().split())
        if normalized.startswith("select cik, ticker from companies"):
            return Result([(42, "ACME")])
        if "from filings where cik" in normalized:
            return Result(
                [
                    ("known-ingested", False),
                    ("known-retryable", True),
                ]
            )
        if normalized.startswith("insert into filings"):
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


class Ex99Connection:
    def __init__(self):
        self.query_count = 0
        self.pending = None

    def execute(self, sql, params=()):
        if "select distinct f.accession" in sql:
            self.query_count += 1
            rows = [("existing-release",)]
            if self.query_count > 1:
                rows.append(("new-release",))
            return Result(rows)
        if sql.lstrip().startswith("update ingestion_jobs"):
            self.pending = params[0].obj["pending_tier2_accessions"]
            return Result(rowcount=1)
        raise AssertionError(sql)

    def commit(self):
        pass

    def rollback(self):
        pass


class TransactionalEx99Connection:
    def __init__(self) -> None:
        self.query_count = 0
        self.show_new_after_ingest = True
        self.pending = None
        self.staged = []
        self.durable = []

    def execute(self, sql, params=()):
        if "select distinct f.accession" in sql:
            self.query_count += 1
            rows = [("existing-release",)]
            if self.show_new_after_ingest and self.query_count > 1:
                rows.extend([("release-a",), ("release-b",)])
            elif not self.show_new_after_ingest:
                rows.extend([("release-a",), ("release-b",)])
            return Result(rows)
        if sql.lstrip().startswith("update ingestion_jobs"):
            self.pending = params[0].obj["pending_tier2_accessions"]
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

    assert [item["accession"] for item in enqueued] == [
        "new-quarter",
        "known-retryable",
    ]
    assert summary.filings[0].acceptance_datetime == datetime(
        2026, 8, 20, 20, 15, tzinfo=timezone.utc
    )


def test_execution_extracts_tier2_only_for_new_ex99_then_reconciles() -> None:
    events = []

    def ingest(*args, **kwargs):
        events.append("ingest")
        return {
            "failed": 0,
            "filings_registered": 1,
            "filings_ingested": 1,
            "chunks": 4,
            "fact_rows": 12,
        }

    def extract(_connection, accession, *, api_key):
        events.append(f"extract:{accession}:{api_key}")
        return {"stored": 2}

    def reconcile(_connection, *, cik):
        events.append(f"reconcile:{cik}")
        return {"confirmed": 2, "conflict": 0, "awaiting_tier1": 0}

    result = watcher.execute_ticker_job(
        Ex99Connection(),
        _ticker_job(),
        api_key="operator-key",
        ingest=ingest,
        extract=extract,
        reconcile=reconcile,
    )

    assert (result["tier2_accessions"], events) == (
        ["new-release"],
        ["ingest", "extract:new-release:operator-key", "reconcile:42"],
    )


def test_no_key_pass_checkpoints_new_tier2_work_and_remains_retryable() -> None:
    events = []
    connection = Ex99Connection()

    try:
        watcher.execute_ticker_job(
            connection,
            _ticker_job(),
            api_key="",
            ingest=lambda *args, **kwargs: {"failed": 0},
            extract=lambda *args, **kwargs: events.append("extract"),
            reconcile=lambda *args, **kwargs: events.append("reconcile") or {},
        )
    except watcher.Tier2KeyUnavailable as error:
        retryable = error.transient
    else:
        retryable = False

    assert (connection.pending, events, retryable) == (
        ["new-release"],
        ["reconcile"],
        True,
    )


def test_execution_resumes_checkpointed_tier2_after_a_worker_failure() -> None:
    connection = Ex99Connection()
    connection.query_count = -1  # both snapshots contain only the existing release
    extracted = []

    watcher.execute_ticker_job(
        connection,
        _resumable_ticker_job(),
        api_key="operator-key",
        ingest=lambda *args, **kwargs: {"failed": 0},
        extract=lambda _conn, accession, **kwargs: extracted.append(accession) or {},
        reconcile=lambda *args, **kwargs: {},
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
        )
    except TimeoutError:
        connection.rollback()

    resumed_job = Job(
        **{
            **_ticker_job().__dict__,
            "result": {"pending_tier2_accessions": list(connection.pending)},
        }
    )
    connection.query_count = 0
    connection.show_new_after_ingest = False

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
    )

    assert (model_calls, connection.durable, connection.pending) == (
        ["release-a", "release-b", "release-b"],
        ["release-a", "release-b"],
        [],
    )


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
    )

    assert (summary.jobs_ownership_lost, failed) == (1, [])


def test_polling_rejects_an_interval_that_could_hammer_sec() -> None:
    parser = watcher.build_parser()

    try:
        parser.parse_args(["--poll", "--poll-seconds", "10"])
    except SystemExit as error:
        exit_code = error.code
    else:
        exit_code = 0

    assert exit_code == 2

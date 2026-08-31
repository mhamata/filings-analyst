"""Behavioral tests for the durable ingestion queue."""
from __future__ import annotations

from datetime import date
import threading

import pytest

from fa.job_queue import (
    Job,
    LeaseHeartbeat,
    LeaseOwnershipLost,
    claim_job,
    checkpoint_job,
    complete_job,
    defer_job,
    enqueue_job,
    fail_job,
    failure_disposition,
    recover_expired_leases,
    safe_result,
)


class Result:
    def __init__(self, row=None, *, rowcount: int = 0):
        self.row = row
        self.rowcount = rowcount

    def fetchone(self):
        return self.row


class EnqueueConnection:
    def __init__(self):
        self.job_id = None
        self.commits = 0

    def execute(self, sql, params):
        if sql.lstrip().startswith("insert into ingestion_jobs"):
            if self.job_id is not None:
                return Result()
            self.job_id = 7
            return Result((self.job_id,))
        if sql.lstrip().startswith("select id from ingestion_jobs"):
            return Result((self.job_id,))
        raise AssertionError(sql)

    def commit(self):
        self.commits += 1


class ClaimConnection:
    def __init__(self):
        self.statement = ""

    def execute(self, sql, params):
        self.statement = " ".join(sql.lower().split())
        return Result(
            (
                9,
                "ticker",
                "ACME",
                42,
                "0001-00-000001",
                date(2026, 8, 1),
                None,
                "watcher:ticker:ACME:0001-00-000001",
                "running",
                100,
                2,
                3,
                params[1],
                None,
            )
        )

    def commit(self):
        pass


class HeartbeatConnection:
    def __init__(self, *, owned: bool = True) -> None:
        self.owned = owned
        self.renewals = 0
        self.closed = False
        self.renewed_twice = threading.Event()

    def execute(self, sql, params):
        assert "set locked_at = now()" in sql
        self.renewals += 1
        if self.renewals >= 2:
            self.renewed_twice.set()
        return Result(rowcount=int(self.owned))

    def commit(self):
        pass

    def close(self):
        self.closed = True


class MutationConnection:
    def __init__(self, *, rowcount: int):
        self.rowcount = rowcount
        self.commits = 0
        self.rollbacks = 0
        self.statements = []

    def execute(self, sql, params):
        self.statements.append(" ".join(sql.lower().split()))
        return Result(rowcount=self.rowcount)

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


def _job(*, attempts: int, max_attempts: int = 3) -> Job:
    return Job(
        id=9,
        kind="ticker",
        ticker="ACME",
        cik=42,
        accession="0001-00-000001",
        since_date=date(2026, 8, 1),
        filing_limit=None,
        idempotency_key="watcher:ticker:ACME:0001-00-000001",
        status="running",
        priority=100,
        attempts=attempts,
        max_attempts=max_attempts,
        lock_token="lease",
    )


def test_enqueue_is_idempotent_for_the_same_filing() -> None:
    connection = EnqueueConnection()

    first = enqueue_job(
        connection,
        ticker="acme",
        cik=42,
        accession="0001-00-000001",
        since_date=date(2026, 8, 1),
    )
    second = enqueue_job(
        connection,
        ticker="ACME",
        cik=42,
        accession="0001-00-000001",
        since_date=date(2026, 8, 1),
    )

    assert (first, second) == ((7, True), (7, False))


def test_claim_uses_skip_locked_and_returns_a_lease_token() -> None:
    connection = ClaimConnection()

    job = claim_job(connection, lock_token="fixed-token")

    assert job is not None and "for update skip locked" in connection.statement


def test_transient_failure_uses_exponential_backoff_before_budget_is_spent() -> None:
    disposition = failure_disposition(
        _job(attempts=2), TimeoutError("contains-secret-key"),
        retryable=True,
        retry_base_seconds=30,
    )

    assert (disposition.status, disposition.retry_delay_seconds) == ("retry_wait", 60)


def test_failure_is_dead_when_the_attempt_budget_is_spent() -> None:
    disposition = failure_disposition(
        _job(attempts=3), TimeoutError("sensitive-provider-response"), retryable=True
    )

    assert (disposition.status, disposition.retry_delay_seconds) == ("dead", None)


def test_job_results_remove_secret_and_error_fields() -> None:
    result = safe_result(
        {
            "ticker": "ACME",
            "api_key": "sk-sensitive",
            "attempts": [{"state": "failed", "error": "raw provider error"}],
        }
    )

    assert result == {"ticker": "ACME", "attempts": [{"state": "failed"}]}


def test_heartbeat_renews_with_its_own_connection_until_work_finishes() -> None:
    connection = HeartbeatConnection()

    with LeaseHeartbeat(
        _job(attempts=1),
        connect=lambda: connection,
        lease_seconds=0.3,
        interval_seconds=0.02,
    ):
        renewed = connection.renewed_twice.wait(0.5)

    assert renewed and connection.closed and connection.renewals >= 2


def test_heartbeat_refuses_work_when_the_lease_token_no_longer_owns_the_job() -> None:
    connection = HeartbeatConnection(owned=False)

    try:
        with LeaseHeartbeat(
            _job(attempts=1),
            connect=lambda: connection,
            lease_seconds=0.3,
            interval_seconds=0.02,
        ):
            pass
    except LeaseOwnershipLost:
        ownership_was_rejected = True
    else:
        ownership_was_rejected = False

    assert ownership_was_rejected and connection.closed


@pytest.mark.parametrize(
    ("rowcount", "expected", "commits", "rollbacks"),
    [(1, True, 1, 0), (0, False, 0, 1)],
)
def test_checkpoint_commits_only_while_the_lease_is_owned(
    rowcount, expected, commits, rollbacks
) -> None:
    connection = MutationConnection(rowcount=rowcount)

    result = checkpoint_job(
        connection,
        _job(attempts=1),
        {"pending_tier2_accessions": ["0001-00-000001"]},
    )

    assert result is expected
    assert (connection.commits, connection.rollbacks) == (commits, rollbacks)


def test_completion_with_a_stale_lease_token_does_not_succeed() -> None:
    connection = MutationConnection(rowcount=0)

    completed = complete_job(connection, _job(attempts=1), {"stored": 2})

    assert completed is False
    assert connection.commits == 1


def test_expired_exhausted_leases_are_moved_to_the_dead_state() -> None:
    connection = MutationConnection(rowcount=3)

    recovered = recover_expired_leases(connection, lease_seconds=30)

    assert recovered == 3
    assert "status = 'retry_wait'" in connection.statements[0]
    assert "pending_tier2_accessions" in connection.statements[0]
    assert "status = 'dead'" in connection.statements[1]


def test_expired_final_attempt_requeues_a_durable_tier2_obligation_first() -> None:
    connection = MutationConnection(rowcount=1)

    recover_expired_leases(connection, lease_seconds=30)

    recovery = connection.statements[0]
    assert "attempts = greatest(job.attempts - 1, 0)" in recovery
    assert "filing.status = 'ingested'" in recovery
    assert "document.doc_type = 'ex99'" in recovery
    assert "completed_tier2_accessions" in recovery


def test_failure_recording_refuses_a_stale_lease_token() -> None:
    connection = MutationConnection(rowcount=0)

    with pytest.raises(LeaseOwnershipLost):
        fail_job(
            connection,
            _job(attempts=1),
            TimeoutError("provider timeout"),
            retryable=True,
        )

    assert connection.commits == 1


def test_dependency_deferral_reverses_the_claim_attempt_and_keeps_work_retryable() -> None:
    connection = MutationConnection(rowcount=1)

    disposition = defer_job(
        connection,
        _job(attempts=3, max_attempts=3),
        RuntimeError("operator key unavailable"),
        retry_after_seconds=300,
    )

    assert disposition.status == "retry_wait"
    assert disposition.retry_delay_seconds == 300
    assert "attempts = greatest(attempts - 1, 0)" in connection.statements[0]
    assert "status = 'retry_wait'" in connection.statements[0]
    assert connection.commits == 1


def test_dependency_deferral_refuses_a_stale_lease_token() -> None:
    connection = MutationConnection(rowcount=0)

    with pytest.raises(LeaseOwnershipLost):
        defer_job(
            connection,
            _job(attempts=1),
            RuntimeError("operator key unavailable"),
        )

    assert connection.commits == 1

"""Durable Postgres job queue for operator-owned ingestion work.

Workers claim jobs with ``FOR UPDATE SKIP LOCKED`` and a bounded lease. A
worker crash therefore cannot strand a job forever, while attempts and
exponential backoff prevent a poison job from spinning indefinitely.

Persisted errors and watcher logs are intentionally class-only summaries,
never exception messages. SEC and provider exceptions can contain URLs,
request identifiers, payloads, or credentials and are not emitted here.
"""
from __future__ import annotations

import re
import threading
import uuid
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Callable, Mapping

from psycopg.types.json import Jsonb

from fa.config import settings

DEFAULT_LEASE_SECONDS = 15 * 60
MAX_BACKOFF_SECONDS = 60 * 60
_SAFE_CODE = re.compile(r"[^A-Za-z0-9_.:-]+")
_SENSITIVE_KEYS = ("key", "token", "secret", "password", "credential", "error")


@dataclass(frozen=True)
class Job:
    id: int
    kind: str
    ticker: str | None
    cik: int | None
    accession: str | None
    since_date: date | None
    filing_limit: int | None
    idempotency_key: str
    status: str
    priority: int
    attempts: int
    max_attempts: int
    lock_token: str
    result: dict[str, Any] | None = None


@dataclass(frozen=True)
class FailureDisposition:
    status: str
    error_code: str
    retry_delay_seconds: int | None


class LeaseOwnershipLost(RuntimeError):
    """The worker can no longer prove it owns the durable job lease."""

    transient = True


def _job_from_row(row: tuple[Any, ...]) -> Job:
    return Job(
        id=int(row[0]),
        kind=row[1],
        ticker=row[2],
        cik=row[3],
        accession=row[4],
        since_date=row[5],
        filing_limit=row[6],
        idempotency_key=row[7],
        status=row[8],
        priority=int(row[9]),
        attempts=int(row[10]),
        max_attempts=int(row[11]),
        lock_token=row[12],
        result=row[13] if len(row) > 13 and isinstance(row[13], dict) else None,
    )


def sanitize_error_code(error: BaseException) -> str:
    """Return a bounded class identifier without persisting the exception text."""
    raw = type(error).__name__ or "JobError"
    return (_SAFE_CODE.sub("_", raw)[:80] or "JobError")


def safe_result(value: Any) -> Any:
    """Make a job result JSON-safe and remove fields likely to contain secrets."""
    if isinstance(value, Mapping):
        cleaned: dict[str, Any] = {}
        for raw_key, item in value.items():
            key = str(raw_key)[:100]
            if any(marker in key.lower() for marker in _SENSITIVE_KEYS):
                continue
            cleaned[key] = safe_result(item)
        return cleaned
    if isinstance(value, (list, tuple)):
        return [safe_result(item) for item in value[:100]]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value[:500] if isinstance(value, str) else value
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return type(value).__name__


def enqueue_job(
    connection,
    *,
    ticker: str,
    cik: int,
    accession: str,
    since_date: date,
    filing_limit: int | None = None,
    idempotency_key: str | None = None,
    priority: int = 100,
    max_attempts: int = settings.ingest_max_attempts,
) -> tuple[int, bool]:
    """Create one ticker job, returning ``(job_id, was_inserted)``.

    The accession participates in the default key even though execution uses
    the ticker ingestion path. It gives every newly observed filing one durable
    trigger while retaining ingestion's company-wide fact refresh.
    """
    if max_attempts < 1:
        raise ValueError("max_attempts must be at least one")
    if filing_limit is not None and filing_limit < 1:
        raise ValueError("filing_limit must be at least one")
    normalized_ticker = ticker.upper()
    key = idempotency_key or f"watcher:ticker:{normalized_ticker}:{accession}"
    row = connection.execute(
        """insert into ingestion_jobs
               (kind, ticker, cik, accession, since_date, filing_limit,
                idempotency_key, priority, max_attempts)
           values ('ticker', %s, %s, %s, %s, %s, %s, %s, %s)
           on conflict (idempotency_key) do nothing
           returning id""",
        (
            normalized_ticker,
            cik,
            accession,
            since_date,
            filing_limit,
            key,
            priority,
            max_attempts,
        ),
    ).fetchone()
    if row is not None:
        connection.commit()
        return int(row[0]), True
    existing = connection.execute(
        "select id from ingestion_jobs where idempotency_key = %s", (key,)
    ).fetchone()
    connection.commit()
    if existing is None:
        raise RuntimeError("idempotent ingestion job could not be resolved")
    return int(existing[0]), False


def claim_job(
    connection,
    *,
    lease_seconds: int = DEFAULT_LEASE_SECONDS,
    lock_token: str | None = None,
) -> Job | None:
    """Atomically lease the next runnable job without blocking other workers."""
    if lease_seconds < 1:
        raise ValueError("lease_seconds must be at least one")
    token = lock_token or uuid.uuid4().hex
    row = connection.execute(
        """with candidate as (
             select id
             from ingestion_jobs
             where attempts < max_attempts
               and (
                 (status in ('queued', 'retry_wait') and run_after <= now())
                 or (status = 'running'
                     and locked_at < now() - (%s * interval '1 second'))
               )
             order by priority, run_after, id
             for update skip locked
             limit 1
           )
           update ingestion_jobs as job
           set status = 'running',
               attempts = job.attempts + 1,
               lock_token = %s,
               locked_at = now(),
               error_code = null,
               error_detail = null,
               updated_at = now()
           from candidate
           where job.id = candidate.id
           returning job.id, job.kind, job.ticker, job.cik, job.accession,
                     job.since_date, job.filing_limit, job.idempotency_key,
                     job.status, job.priority, job.attempts, job.max_attempts,
                     job.lock_token, job.result""",
        (lease_seconds, token),
    ).fetchone()
    connection.commit()
    return _job_from_row(row) if row is not None else None


def renew_job_lease(connection, job: Job) -> bool:
    """Renew a lease only while its original token still owns the running job."""
    updated = connection.execute(
        """update ingestion_jobs
           set locked_at = now(), updated_at = now()
           where id = %s and status = 'running' and lock_token = %s""",
        (job.id, job.lock_token),
    )
    connection.commit()
    return updated.rowcount == 1


class LeaseHeartbeat:
    """Renew one job lease from a connection owned only by its daemon thread."""

    def __init__(
        self,
        job: Job,
        *,
        connect: Callable[[], Any],
        lease_seconds: float = DEFAULT_LEASE_SECONDS,
        interval_seconds: float | None = None,
    ) -> None:
        if lease_seconds <= 0:
            raise ValueError("lease_seconds must be positive")
        interval = interval_seconds or max(0.1, lease_seconds / 3)
        if interval <= 0 or interval >= lease_seconds:
            raise ValueError("heartbeat interval must be positive and below the lease")
        self.job = job
        self._connect = connect
        self._interval_seconds = interval
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._lost = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def ownership_lost(self) -> bool:
        return self._lost.is_set()

    def ensure_owned(self) -> None:
        if self.ownership_lost:
            raise LeaseOwnershipLost(
                f"worker no longer owns ingestion job {self.job.id}"
            )

    def _run(self) -> None:
        connection = None
        try:
            connection = self._connect()
            if self._stop.is_set():
                return
            if not renew_job_lease(connection, self.job):
                self._lost.set()
                return
            self._ready.set()
            while not self._stop.wait(self._interval_seconds):
                if not renew_job_lease(connection, self.job):
                    self._lost.set()
                    return
        except Exception:
            # A failed renewal means ownership cannot be proven. The worker
            # leaves the row running so another worker can recover it by lease.
            self._lost.set()
        finally:
            self._ready.set()
            if connection is not None:
                try:
                    connection.close()
                except Exception:
                    pass

    def __enter__(self) -> "LeaseHeartbeat":
        self._thread = threading.Thread(
            target=self._run,
            name=f"ingestion-job-{self.job.id}-heartbeat",
            daemon=True,
        )
        self._thread.start()
        startup_timeout = min(30.0, max(1.0, self._interval_seconds * 2))
        if not self._ready.wait(startup_timeout):
            self._lost.set()
            self._stop.set()
        try:
            self.ensure_owned()
        except LeaseOwnershipLost:
            self.__exit__(None, None, None)
            raise
        return self

    def __exit__(self, _exc_type, _exc, _traceback) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=min(5.0, self._interval_seconds + 1.0))


def checkpoint_job(connection, job: Job, result: Mapping[str, Any]) -> bool:
    """Persist resumable, sanitized progress while retaining the worker lease."""
    updated = connection.execute(
        """update ingestion_jobs
           set result = %s, updated_at = now()
           where id = %s and status = 'running' and lock_token = %s""",
        (Jsonb(safe_result(result)), job.id, job.lock_token),
    )
    if updated.rowcount == 1:
        connection.commit()
        return True
    # The same transaction may contain freshly extracted Tier 2 rows. Never
    # commit those rows after lease ownership has changed.
    connection.rollback()
    return False


def recover_expired_leases(
    connection, *, lease_seconds: int = DEFAULT_LEASE_SECONDS
) -> int:
    """Recover durable Tier 2 obligations, then dead-letter exhausted leases.

    Ingestion commits on a separate connection. If a worker dies immediately
    afterward, the filing can be durable while the job has no checkpoint yet.
    Such a job gets one obligation-preserving requeue even at its attempt limit;
    ordinary exhausted work still moves to the terminal state below.
    """
    if lease_seconds < 1:
        raise ValueError("lease_seconds must be at least one")
    connection.execute(
        """with recoverable as (
             select job.id, job.lock_token, job.locked_at,
                    array_agg(distinct filing.accession order by filing.accession)
                    as pending_accessions
             from ingestion_jobs job
             join filings filing on filing.cik = job.cik
             join documents document on document.accession = filing.accession
             where job.status = 'running'
               and job.kind = 'ticker'
               and job.attempts >= job.max_attempts
               and job.locked_at < now() - (%s * interval '1 second')
               and filing.form = '8-K'
               and filing.status = 'ingested'
               and document.doc_type = 'ex99'
               and not exists (
                 select 1 from pr_facts fact
                 where fact.accession = filing.accession
               )
               and not exists (
                 select 1
                 from ingestion_jobs completed_job
                 where completed_job.kind = 'ticker'
                   and completed_job.cik = filing.cik
                   and coalesce(
                         completed_job.result -> 'completed_tier2_accessions',
                         completed_job.result -> 'tier2_accessions',
                         '[]'::jsonb
                       ) ? filing.accession
               )
             group by job.id, job.lock_token, job.locked_at
           )
           update ingestion_jobs job
           set status = 'retry_wait',
               attempts = greatest(job.attempts - 1, 0),
               run_after = now(),
               lock_token = null, locked_at = null, finished_at = null,
               error_code = 'Tier2RecoveryRequired',
               error_detail = 'worker stopped after durable filing ingestion',
               result = jsonb_set(
                 coalesce(job.result, '{}'::jsonb),
                 '{pending_tier2_accessions}',
                 to_jsonb(recoverable.pending_accessions),
                 true
               ),
               updated_at = now()
           from recoverable
           where job.id = recoverable.id
             and job.status = 'running'
             and job.lock_token = recoverable.lock_token
             and job.locked_at = recoverable.locked_at""",
        (lease_seconds,),
    )
    result = connection.execute(
        """update ingestion_jobs
           set status = 'dead', lock_token = null, locked_at = null,
               error_code = 'LeaseExpired',
               error_detail = 'worker lease expired after the attempt budget',
               finished_at = now(), updated_at = now()
           where status = 'running'
             and attempts >= max_attempts
             and locked_at < now() - (%s * interval '1 second')""",
        (lease_seconds,),
    )
    connection.commit()
    return max(0, result.rowcount)


def complete_job(connection, job: Job, result: Mapping[str, Any]) -> bool:
    """Complete a currently leased job using a compare-and-set lock token."""
    updated = connection.execute(
        """update ingestion_jobs
           set status = 'succeeded', result = %s, error_code = null,
               error_detail = null, lock_token = null, locked_at = null,
               finished_at = now(), updated_at = now()
           where id = %s and status = 'running' and lock_token = %s""",
        (Jsonb(safe_result(result)), job.id, job.lock_token),
    )
    connection.commit()
    return updated.rowcount == 1


def failure_disposition(
    job: Job,
    error: BaseException,
    *,
    retryable: bool,
    retry_base_seconds: int = settings.ingest_retry_base_seconds,
) -> FailureDisposition:
    """Choose retry/dead state without inspecting or persisting error text."""
    if retry_base_seconds < 1:
        raise ValueError("retry_base_seconds must be at least one")
    can_retry = retryable and job.attempts < job.max_attempts
    delay = min(
        MAX_BACKOFF_SECONDS,
        retry_base_seconds * (2 ** max(job.attempts - 1, 0)),
    ) if can_retry else None
    return FailureDisposition(
        status="retry_wait" if can_retry else "dead",
        error_code=sanitize_error_code(error),
        retry_delay_seconds=delay,
    )


def fail_job(
    connection,
    job: Job,
    error: BaseException,
    *,
    retryable: bool,
    retry_base_seconds: int = settings.ingest_retry_base_seconds,
) -> FailureDisposition:
    """Release a failed lease into bounded backoff or the terminal dead state."""
    disposition = failure_disposition(
        job,
        error,
        retryable=retryable,
        retry_base_seconds=retry_base_seconds,
    )
    delay = disposition.retry_delay_seconds or 0
    updated = connection.execute(
        """update ingestion_jobs
           set status = %s,
               run_after = case when %s = 'retry_wait'
                 then now() + (%s * interval '1 second') else run_after end,
               error_code = %s,
               error_detail = 'job failed; inspect access-controlled worker logs',
               lock_token = null, locked_at = null,
               finished_at = case when %s = 'dead' then now() else null end,
               updated_at = now()
           where id = %s and status = 'running' and lock_token = %s""",
        (
            disposition.status,
            disposition.status,
            delay,
            disposition.error_code,
            disposition.status,
            job.id,
            job.lock_token,
        ),
    )
    connection.commit()
    if updated.rowcount != 1:
        raise LeaseOwnershipLost(
            "job lease was lost before failure could be recorded"
        )
    return disposition


def defer_job(
    connection,
    job: Job,
    reason: BaseException,
    *,
    retry_after_seconds: int = MAX_BACKOFF_SECONDS,
) -> FailureDisposition:
    """Return dependency-blocked work to the queue without spending an attempt.

    A missing operator-owned dependency is not a failed execution attempt. The
    claim increment is reversed while the same lease token is still owned, so
    the job remains durable without eventually reaching the dead-letter state.
    """
    if retry_after_seconds < 1:
        raise ValueError("retry_after_seconds must be at least one")
    disposition = FailureDisposition(
        status="retry_wait",
        error_code=sanitize_error_code(reason),
        retry_delay_seconds=retry_after_seconds,
    )
    updated = connection.execute(
        """update ingestion_jobs
           set status = 'retry_wait',
               attempts = greatest(attempts - 1, 0),
               run_after = now() + (%s * interval '1 second'),
               error_code = %s,
               error_detail = 'job deferred; required operator dependency unavailable',
               lock_token = null, locked_at = null, finished_at = null,
               updated_at = now()
           where id = %s and status = 'running' and lock_token = %s""",
        (
            retry_after_seconds,
            disposition.error_code,
            job.id,
            job.lock_token,
        ),
    )
    connection.commit()
    if updated.rowcount != 1:
        raise LeaseOwnershipLost(
            "job lease was lost before dependency deferral could be recorded"
        )
    return disposition

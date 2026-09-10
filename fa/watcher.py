"""Operator-only SEC filing watcher and durable ingestion worker.

Discovery and execution are separate so operators can reason about queue state
and tests can run without SEC, embedding, or model traffic. The watcher is off
by default and must be explicitly enabled with ``WATCHER_ENABLED=1`` or invoked
with ``--force`` for a deliberate operator test.
"""
from __future__ import annotations

import argparse
import inspect
import logging
import signal
import threading
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Iterable

from psycopg.types.json import Jsonb

from fa import db
from fa.config import settings
from fa.edgar_client import EdgarClient
from fa.ingest import ingest_ticker, register_filing
from fa.ingestion_jobs import IngestionError, ProviderQuotaExhausted, is_provider_quota_exhausted
from fa.ingestion_budget import (IngestionBudget, IngestionBudgetError, add_budget_arguments,
                                 argument_budget, configured_budget, require_budget)
from fa.tier2_budget import (Tier2GenerationBudget, Tier2BudgetError, optional_configured_budget,
                             require_tier2_budget as validate_tier2_budget)
from fa.job_queue import (
    DEFAULT_LEASE_SECONDS,
    Job,
    LeaseHeartbeat,
    LeaseOwnershipLost,
    claim_job,
    checkpoint_job,
    complete_job,
    defer_job,
    enqueue_job,
    fail_job,
    recover_expired_leases,
    safe_result,
    sanitize_error_code,
)
from fa.operations import advance_corpus_version, record_event
from fa.tier2 import extract_press_release_facts, reconcile_press_release_facts

log = logging.getLogger(__name__)

WATCH_FORMS = {"10-K", "10-Q", "8-K"}
DEFAULT_LOOKBACK_DAYS = 90
DEFAULT_POLL_SECONDS = 300
MIN_POLL_SECONDS = 60
MAX_JOBS_PER_RUN = 100
RECOVERY_JOB_KEY_PREFIX = "watcher:ticker-recovery:"


class TickerIngestionIncomplete(RuntimeError):
    """A ticker pass retained retryable filing failures."""

    transient = True


class Tier2KeyUnavailable(RuntimeError):
    """New press-release work is durable but waiting for an operator key."""

    transient = True


def require_tier2_budget(budget: Tier2GenerationBudget | None) -> Tier2GenerationBudget:
    # Generation becomes available only through its own priced allowance;
    # an embedding budget or an API key alone does not authorize it.
    return validate_tier2_budget(budget, settings.fast_model)


@dataclass(frozen=True)
class DiscoveredFiling:
    ticker: str
    cik: int
    accession: str
    form: str
    filing_date: date
    acceptance_datetime: datetime | None


@dataclass(frozen=True)
class FilingRetryState:
    status: str
    form: str
    filing_date: date
    acceptance_datetime: datetime | None
    needs_work: bool
    attempt_count: int


@dataclass
class DiscoverySummary:
    companies_checked: int = 0
    filings_discovered: int = 0
    jobs_enqueued: int = 0
    filings: list[DiscoveredFiling] = field(default_factory=list)


@dataclass
class ExecutionSummary:
    jobs_claimed: int = 0
    jobs_succeeded: int = 0
    jobs_failed: int = 0
    jobs_retrying: int = 0
    jobs_deferred: int = 0
    tier2_accessions: int = 0
    expired_jobs_marked_dead: int = 0
    jobs_ownership_lost: int = 0
    stopped_reason: str | None = None
    embedding_budget: dict | None = None
    generation_budget: dict | None = None


@dataclass(frozen=True)
class WatcherSummary:
    run_id: int
    discovery: DiscoverySummary
    execution: ExecutionSummary
    status: str

    def as_dict(self) -> dict[str, Any]:
        return safe_result(asdict(self))


def _parse_filing_date(value: str | date) -> date:
    return value if isinstance(value, date) else date.fromisoformat(value)


def _is_eligible_filing(filing: dict[str, Any]) -> bool:
    form = filing.get("form")
    if form in {"10-K", "10-Q"}:
        return True
    return form == "8-K" and "2.02" in (filing.get("items") or "")


def _record_event_best_effort(connection, event_type: str, **kwargs: Any) -> bool:
    """Record telemetry without changing the already-durable operation outcome."""
    try:
        record_event(connection, event_type, **kwargs)
        connection.commit()
        return True
    except Exception as error:
        try:
            connection.rollback()
        except Exception:
            pass
        log.warning(
            "operation event skipped event_type=%s error_code=%s",
            event_type,
            sanitize_error_code(error),
        )
        return False


def _watched_companies(connection, active_days: int) -> list[tuple[int, str]]:
    """Trading-terminal attention model: refresh only symbols someone has
    viewed in the console recently. With no view signal at all (fresh
    install, telemetry cleared), every registered company stays watched so
    freshness never silently dies."""
    companies = connection.execute(
        "select cik, ticker from companies order by cik"
    ).fetchall()
    viewed = {
        ticker
        for (ticker,) in connection.execute(
            """select distinct entity_id from operation_events
               where event_type = 'console.view'
                 and created_at > now() - make_interval(days => %s)""",
            (active_days,),
        ).fetchall()
    }
    if not viewed:
        return [(int(cik), ticker) for cik, ticker in companies]
    return [(int(cik), ticker) for cik, ticker in companies if ticker in viewed]


def _retryable_accessions(connection, cik: int) -> dict[str, FilingRetryState]:
    """Return known accessions and whether they currently need queue work."""
    rows = connection.execute(
        """select accession, status, form, filing_date, acceptance_datetime,
                  case
                    when status = 'pending' then true
                    when (status = 'failed'
                          or (status = 'skipped' and form = '8-K'))
                         and retryable
                         and attempt_count < max_attempts
                         and (next_retry_at is null or next_retry_at <= now())
                      then true
                    else false
                  end as needs_work,
                  attempt_count
           from filings where cik = %s""",
        (cik,),
    ).fetchall()
    return {
        row[0]: FilingRetryState(
            status=str(row[1]),
            form=str(row[2]),
            filing_date=_parse_filing_date(row[3]),
            acceptance_datetime=row[4],
            needs_work=bool(row[5]),
            attempt_count=int(row[6]),
        )
        for row in rows
    }


def _recovery_job_key(ticker: str, accession: str, attempt_count: int) -> str:
    return (
        f"{RECOVERY_JOB_KEY_PREFIX}{ticker.upper()}:{accession}:"
        f"{attempt_count + 1}"
    )


def _enqueue_skipped_recovery_job(
    connection,
    *,
    ticker: str,
    cik: int,
    accession: str,
    since_date: date,
    attempt_count: int,
) -> tuple[int, bool]:
    """Create or reactivate one durable job for the next filing attempt.

    The filing row is locked while eligibility is rechecked. A terminal job is
    reusable once while the skipped filing still has the same attempt count;
    live recovery work for the company always wins and is never duplicated.
    """
    normalized_ticker = ticker.upper()
    idempotency_key = _recovery_job_key(
        normalized_ticker, accession, attempt_count
    )
    connection.execute(
        "select pg_advisory_xact_lock(hashtextextended(%s, 0))",
        (f"filing-recovery:{cik}",),
    )
    eligible = connection.execute(
        """select attempt_count from filings
           where accession = %s
             and cik = %s
             and form = '8-K'
             and status = 'skipped'
             and retryable
             and attempt_count = %s
             and attempt_count < max_attempts
             and (next_retry_at is null or next_retry_at <= now())
           for update""",
        (accession, cik, attempt_count),
    ).fetchone()
    if eligible is None:
        connection.commit()
        return 0, False

    live = connection.execute(
        """select id from ingestion_jobs
           where kind = 'ticker'
             and cik = %s
             and status in ('queued', 'retry_wait', 'running')
             and idempotency_key like %s
           order by id
           limit 1
           for update""",
        (cik, f"{RECOVERY_JOB_KEY_PREFIX}%"),
    ).fetchone()
    if live is not None:
        connection.commit()
        return int(live[0]), False

    existing = connection.execute(
        """select id, status, recovery_reactivations
           from ingestion_jobs
           where idempotency_key = %s
           for update""",
        (idempotency_key,),
    ).fetchone()
    if existing is not None:
        job_id = int(existing[0])
        status = str(existing[1])
        reactivation_count = int(existing[2])
        if status in {"succeeded", "dead"} and reactivation_count < 1:
            reactivated = connection.execute(
                """update ingestion_jobs
                   set status = 'queued',
                       ticker = %s,
                       cik = %s,
                       accession = %s,
                       since_date = %s,
                       filing_limit = null,
                       priority = 100,
                       attempts = 0,
                       max_attempts = %s,
                       run_after = now(),
                       lock_token = null,
                       locked_at = null,
                       error_code = null,
                       error_detail = null,
                       result = null,
                       recovery_reactivations = recovery_reactivations + 1,
                       finished_at = null,
                       updated_at = now()
                   where id = %s
                     and status in ('succeeded', 'dead')
                     and recovery_reactivations < 1
                   returning id""",
                (
                    normalized_ticker,
                    cik,
                    accession,
                    since_date,
                    settings.ingest_max_attempts,
                    job_id,
                ),
            ).fetchone()
            connection.commit()
            return job_id, reactivated is not None
        connection.commit()
        return job_id, False

    inserted = connection.execute(
        """insert into ingestion_jobs
               (kind, ticker, cik, accession, since_date, filing_limit,
                idempotency_key, priority, max_attempts)
           values ('ticker', %s, %s, %s, %s, %s, %s, %s, %s)
           on conflict do nothing
           returning id""",
        (
            normalized_ticker,
            cik,
            accession,
            since_date,
            None,
            idempotency_key,
            100,
            settings.ingest_max_attempts,
        ),
    ).fetchone()
    if inserted is not None:
        connection.commit()
        return int(inserted[0]), True

    resolved = connection.execute(
        """select id from ingestion_jobs
           where idempotency_key = %s
              or (
                kind = 'ticker'
                and cik = %s
                and status in ('queued', 'retry_wait', 'running')
                and idempotency_key like %s
              )
           order by case when idempotency_key = %s then 0 else 1 end, id
           limit 1""",
        (
            idempotency_key,
            cik,
            f"{RECOVERY_JOB_KEY_PREFIX}%",
            idempotency_key,
        ),
    ).fetchone()
    connection.commit()
    return (int(resolved[0]), False) if resolved is not None else (0, False)


def discover_filings(
    connection,
    client: EdgarClient,
    *,
    since: date,
    force: bool = False,
    run_id: int | None = None,
    max_enqueues: int | None = None,
) -> DiscoverySummary:
    """Discover filings for registered companies and enqueue required work."""
    if max_enqueues is not None and max_enqueues < 1:
        raise ValueError("max_enqueues must be at least one")
    summary = DiscoverySummary()
    companies = _watched_companies(
        connection, settings.watcher_active_days)
    for cik, ticker in companies:
        summary.companies_checked += 1
        known = _retryable_accessions(connection, int(cik))
        candidates: list[DiscoveredFiling] = []
        candidate_accessions: set[str] = set()
        registered_accessions: list[str] = []
        for filing in client.iter_filings(
            int(cik), WATCH_FORMS, since=since.isoformat()
        ):
            if not _is_eligible_filing(filing):
                continue
            accession = filing["accession"]
            # Discovery owns the first durable record of the SEC timestamp.
            # The later ticker worker remains idempotent and may safely see it again.
            if register_filing(connection, int(cik), filing):
                registered_accessions.append(accession)
            retry_state = known.get(accession)
            if not force and retry_state is not None and not retry_state.needs_work:
                continue
            discovered = DiscoveredFiling(
                ticker=str(ticker).upper(),
                cik=int(cik),
                accession=accession,
                form=filing["form"],
                filing_date=_parse_filing_date(filing["filing_date"]),
                acceptance_datetime=filing.get("acceptance_datetime"),
            )
            summary.filings_discovered += 1
            summary.filings.append(discovered)
            candidates.append(discovered)
            candidate_accessions.add(accession)

        # Filing retries outlive the SEC polling window. Union due skipped
        # earnings rows from Postgres so age alone cannot orphan recovery work.
        for accession, retry_state in known.items():
            if (
                retry_state.status != "skipped"
                or retry_state.form != "8-K"
                or not retry_state.needs_work
                or accession in candidate_accessions
            ):
                continue
            discovered = DiscoveredFiling(
                ticker=str(ticker).upper(),
                cik=int(cik),
                accession=accession,
                form=retry_state.form,
                filing_date=retry_state.filing_date,
                acceptance_datetime=retry_state.acceptance_datetime,
            )
            summary.filings_discovered += 1
            summary.filings.append(discovered)
            candidates.append(discovered)
            candidate_accessions.add(accession)

        if registered_accessions:
            corpus_version = advance_corpus_version(
                connection,
                "watcher filing discovery",
                {"cik": int(cik), "filings_registered": len(registered_accessions)},
            )
            connection.execute(
                """update filings set corpus_version_id = %s
                   where accession = any(%s)""",
                (corpus_version, registered_accessions),
            )

        if candidates:
            anchor = max(candidates, key=lambda item: (item.filing_date, item.accession))
            earliest_date = min(item.filing_date for item in candidates)
            idempotency_key = None
            recovery_state = known.get(anchor.accession)
            if force:
                identity = run_id if run_id is not None else "manual"
                idempotency_key = f"watcher-force:{identity}:{anchor.ticker}"
            if (
                not force
                and recovery_state is not None
                and recovery_state.status == "skipped"
            ):
                job_id, inserted = _enqueue_skipped_recovery_job(
                    connection,
                    ticker=anchor.ticker,
                    cik=anchor.cik,
                    accession=anchor.accession,
                    # The skipped row is already durable; keep SEC refresh bounded
                    # to the configured discovery window even when the row is older.
                    since_date=since,
                    attempt_count=recovery_state.attempt_count,
                )
            else:
                job_id, inserted = enqueue_job(
                    connection,
                    ticker=anchor.ticker,
                    cik=anchor.cik,
                    accession=anchor.accession,
                    since_date=earliest_date,
                    idempotency_key=idempotency_key,
                )
            if inserted:
                summary.jobs_enqueued += 1
                _record_event_best_effort(
                    connection,
                    "watcher.job_enqueued",
                    entity_type="ingestion_job",
                    entity_id=str(job_id),
                    detail={
                        "ticker": anchor.ticker,
                        "accession": anchor.accession,
                        "filings": len(candidates),
                        "acceptance_datetime": (
                            anchor.acceptance_datetime.isoformat()
                            if anchor.acceptance_datetime is not None
                            else None
                        ),
                    },
                )
                if max_enqueues is not None and summary.jobs_enqueued >= max_enqueues:
                    return summary
    connection.commit()
    return summary


def _pending_tier2_accessions(connection, cik: int) -> set[str]:
    """Return ingested releases that have no durable extraction completion."""
    rows = connection.execute(
        """select distinct f.accession
           from filings f
           join documents d on d.accession = f.accession
           where f.cik = %s and f.form = '8-K' and f.status = 'ingested'
             and d.doc_type = 'ex99'
             and not exists (
               select 1 from pr_facts pr where pr.accession = f.accession
             )
             and not exists (
               select 1
               from ingestion_jobs completed_job
               where completed_job.kind = 'ticker'
                 and completed_job.cik = f.cik
                 and coalesce(
                       completed_job.result -> 'completed_tier2_accessions',
                       completed_job.result -> 'tier2_accessions',
                       '[]'::jsonb
                     ) ? f.accession
             )""",
        (cik,),
    ).fetchall()
    return {row[0] for row in rows}


class _DeferredCommitConnection:
    """Keep Tier 2 writes pending until the matching job checkpoint commits."""

    def __init__(self, connection) -> None:
        self._connection = connection

    def execute(self, *args, **kwargs):
        return self._connection.execute(*args, **kwargs)

    def commit(self) -> None:
        # ``extract_press_release_facts`` normally owns its transaction. The
        # watcher defers that commit so facts and remaining-work checkpoint are
        # committed atomically by ``checkpoint_job``.
        return None

    def __getattr__(self, name: str):
        return getattr(self._connection, name)


def _ensure_owned(lease_guard: LeaseHeartbeat | None) -> None:
    if lease_guard is not None:
        lease_guard.ensure_owned()


def execute_ticker_job(
    connection,
    job: Job,
    *,
    api_key: str = "",
    ingest: Callable[..., dict[str, Any]] = ingest_ticker,
    extract: Callable[..., dict[str, Any]] = extract_press_release_facts,
    reconcile: Callable[..., dict[str, int]] = reconcile_press_release_facts,
    lease_guard: LeaseHeartbeat | None = None,
    budget: IngestionBudget | None = None,
    generation_budget: Tier2GenerationBudget | None = None,
) -> dict[str, Any]:
    """Run ingestion, new-release Tier 2 extraction, then reconciliation."""
    if job.kind != "ticker" or not job.ticker or job.cik is None:
        raise ValueError("watcher workers only execute complete ticker jobs")
    budget = require_budget(budget, model=settings.embed_model, provider=settings.embed_provider)
    _ensure_owned(lease_guard)

    resumable = set((job.result or {}).get("pending_tier2_accessions", []))
    completed = set((job.result or {}).get("completed_tier2_accessions", []))
    pending = _pending_tier2_accessions(connection, job.cik)
    tier2_accessions = sorted((pending | resumable) - completed)
    if tier2_accessions:
        generation_budget = require_tier2_budget(generation_budget)
    if tier2_accessions and not api_key:
        if not checkpoint_job(
            connection,
            job,
            {
                "pending_tier2_accessions": tier2_accessions,
                "completed_tier2_accessions": sorted(completed),
            },
        ):
            raise LeaseOwnershipLost(
                "job lease was lost before saving pending Tier 2 work"
            )
        _ensure_owned(lease_guard)
        raise Tier2KeyUnavailable(
            "Tier 2 checkpoint is waiting for the operator model key"
        )

    result = ingest(
        job.ticker,
        since=(job.since_date or date.today()).isoformat(),
        limit=job.filing_limit,
        api_key=api_key or None,
        budget=budget,
    )
    _ensure_owned(lease_guard)

    pending = _pending_tier2_accessions(connection, job.cik)
    tier2_accessions = sorted((pending | resumable) - completed)
    if tier2_accessions:
        generation_budget = require_tier2_budget(generation_budget)
    tier2_results: list[dict[str, Any]] = []
    if tier2_accessions and not api_key:
        if not checkpoint_job(
            connection,
            job,
            {
                "pending_tier2_accessions": tier2_accessions,
                "completed_tier2_accessions": sorted(completed),
            },
        ):
            raise LeaseOwnershipLost(
                "job lease was lost before saving pending Tier 2 work"
            )
        _ensure_owned(lease_guard)
        raise Tier2KeyUnavailable(
            "Tier 2 checkpoint is waiting for the operator model key"
        )
    if int(result.get("failed", 0)) > 0:
        raise TickerIngestionIncomplete("ticker ingestion retained filing failures")
    if api_key and tier2_accessions:
        if not checkpoint_job(
            connection,
            job,
            {
                "pending_tier2_accessions": tier2_accessions,
                "completed_tier2_accessions": sorted(completed),
            },
        ):
            raise LeaseOwnershipLost(
                "job lease was lost before Tier 2 checkpoint"
            )
        deferred_connection = _DeferredCommitConnection(connection)
        for index, accession in enumerate(tier2_accessions):
            _ensure_owned(lease_guard)
            tier2_results.append(
                extract(deferred_connection, accession, api_key=api_key, generation_budget=generation_budget)
            )
            _ensure_owned(lease_guard)
            completed.add(accession)
            remaining = tier2_accessions[index + 1:]
            if not checkpoint_job(
                connection,
                job,
                {
                    "pending_tier2_accessions": remaining,
                    "completed_tier2_accessions": sorted(completed),
                },
            ):
                raise LeaseOwnershipLost(
                    "job lease was lost while saving Tier 2 progress"
                )
    _ensure_owned(lease_guard)
    reconciliation = reconcile(connection, cik=job.cik)
    _ensure_owned(lease_guard)
    return {
        "ticker": job.ticker,
        "filings_registered": int(result.get("filings_registered", 0)),
        "filings_ingested": int(result.get("filings_ingested", 0)),
        "chunks": int(result.get("chunks", 0)),
        "fact_rows": int(result.get("fact_rows", 0)),
        "tier2_accessions": tier2_accessions if api_key else [],
        "completed_tier2_accessions": sorted(completed),
        "tier2_stored": sum(int(item.get("stored", 0)) for item in tier2_results),
        "reconciliation": reconciliation,
    }


def _is_retryable(error: BaseException) -> bool:
    return IngestionError.from_exception(error).transient


def _execute_with_lease_guard(
    executor: Callable[..., dict[str, Any]],
    connection,
    job: Job,
    *,
    api_key: str,
    lease_guard: LeaseHeartbeat,
    budget: IngestionBudget,
    generation_budget: Tier2GenerationBudget | None,
) -> dict[str, Any]:
    """Pass the guard to executors that explicitly support the boundary."""
    try:
        parameters = inspect.signature(executor).parameters.values()
    except (TypeError, ValueError):
        parameters = ()
    accepts_guard = any(
        parameter.name == "lease_guard"
        or parameter.kind is inspect.Parameter.VAR_KEYWORD
        for parameter in parameters
    )
    kwargs: dict[str, Any] = {"api_key": api_key}
    if accepts_guard:
        kwargs["lease_guard"] = lease_guard
    if any(parameter.name == "budget" or parameter.kind is inspect.Parameter.VAR_KEYWORD
           for parameter in parameters):
        kwargs["budget"] = budget
    if any(parameter.name == "generation_budget" or parameter.kind is inspect.Parameter.VAR_KEYWORD
           for parameter in parameters):
        kwargs["generation_budget"] = generation_budget
    return executor(connection, job, **kwargs)


def process_jobs(
    connection,
    *,
    max_jobs: int,
    api_key: str = "",
    lease_seconds: int = DEFAULT_LEASE_SECONDS,
    executor: Callable[..., dict[str, Any]] = execute_ticker_job,
    heartbeat_connect: Callable = db.connect,
    heartbeat_factory: Callable[..., LeaseHeartbeat] = LeaseHeartbeat,
    heartbeat_interval_seconds: float | None = None,
    budget: IngestionBudget | None = None,
    generation_budget: Tier2GenerationBudget | None = None,
) -> ExecutionSummary:
    """Drain up to ``max_jobs`` runnable jobs from the durable queue."""
    if not 1 <= max_jobs <= MAX_JOBS_PER_RUN:
        raise ValueError(f"max_jobs must be between 1 and {MAX_JOBS_PER_RUN}")
    budget = require_budget(budget or configured_budget(settings), model=settings.embed_model, provider=settings.embed_provider)
    generation_budget = (require_tier2_budget(generation_budget) if generation_budget is not None
                         else optional_configured_budget(settings))
    summary = ExecutionSummary(
        expired_jobs_marked_dead=recover_expired_leases(
            connection, lease_seconds=lease_seconds
        )
    )
    for _ in range(max_jobs):
        job = claim_job(connection, lease_seconds=lease_seconds)
        if job is None:
            break
        summary.jobs_claimed += 1
        heartbeat = heartbeat_factory(
            job,
            connect=heartbeat_connect,
            lease_seconds=lease_seconds,
            interval_seconds=heartbeat_interval_seconds,
        )
        try:
            with heartbeat:
                result = _execute_with_lease_guard(
                    executor,
                    connection,
                    job,
                    api_key=api_key,
                    lease_guard=heartbeat,
                    budget=budget,
                    generation_budget=generation_budget,
                )
                heartbeat.ensure_owned()
                if not complete_job(connection, job, result):
                    raise LeaseOwnershipLost(
                        "job lease was lost before completion"
                    )
        except LeaseOwnershipLost as error:
            connection.rollback()
            summary.jobs_failed += 1
            summary.jobs_ownership_lost += 1
            log.error(
                "watcher job ownership lost job_id=%s error_code=%s",
                job.id,
                sanitize_error_code(error),
            )
            _record_event_best_effort(
                connection,
                "watcher.job_ownership_lost",
                severity="warning",
                entity_type="ingestion_job",
                entity_id=str(job.id),
                detail={"ticker": job.ticker, "error_code": "LeaseOwnershipLost"},
            )
        except Tier2KeyUnavailable as error:
            connection.rollback()
            if heartbeat.ownership_lost:
                summary.jobs_failed += 1
                summary.jobs_ownership_lost += 1
                log.error(
                    "watcher job ownership lost job_id=%s error_code=%s",
                    job.id,
                    sanitize_error_code(error),
                )
                _record_event_best_effort(
                    connection,
                    "watcher.job_ownership_lost",
                    severity="warning",
                    entity_type="ingestion_job",
                    entity_id=str(job.id),
                    detail={"ticker": job.ticker, "error_code": "LeaseOwnershipLost"},
                )
                continue
            try:
                disposition = defer_job(connection, job, error)
            except LeaseOwnershipLost:
                summary.jobs_failed += 1
                summary.jobs_ownership_lost += 1
                continue
            summary.jobs_deferred += 1
            summary.jobs_retrying += 1
            _record_event_best_effort(
                connection,
                "watcher.job_deferred",
                severity="warning",
                entity_type="ingestion_job",
                entity_id=str(job.id),
                detail={
                    "ticker": job.ticker,
                    "error_code": disposition.error_code,
                    "disposition": disposition.status,
                },
            )
        except Exception as error:
            connection.rollback()
            quota_exhausted = is_provider_quota_exhausted(error)
            if quota_exhausted:
                error = ProviderQuotaExhausted()
            if heartbeat.ownership_lost:
                summary.jobs_failed += 1
                summary.jobs_ownership_lost += 1
                log.error(
                    "watcher job ownership lost job_id=%s error_code=%s",
                    job.id,
                    sanitize_error_code(error),
                )
                _record_event_best_effort(
                    connection,
                    "watcher.job_ownership_lost",
                    severity="warning",
                    entity_type="ingestion_job",
                    entity_id=str(job.id),
                    detail={
                        "ticker": job.ticker,
                        "error_code": "LeaseOwnershipLost",
                    },
                )
                if quota_exhausted:
                    summary.stopped_reason = "insufficient_quota"
                    break
                if isinstance(error, IngestionBudgetError):
                    summary.stopped_reason = "generation_budget" if isinstance(error, Tier2BudgetError) else "embedding_budget"
                    break
                continue
            error_code = sanitize_error_code(error)
            log.error(
                "watcher job failed job_id=%s error_code=%s", job.id, error_code
            )
            disposition = fail_job(
                connection, job, error, retryable=_is_retryable(error)
            )
            summary.jobs_failed += 1
            summary.jobs_retrying += int(disposition.status == "retry_wait")
            _record_event_best_effort(
                connection,
                "watcher.job_failed",
                severity="warning" if disposition.status == "retry_wait" else "error",
                entity_type="ingestion_job",
                entity_id=str(job.id),
                detail={
                    "ticker": job.ticker,
                    "error_code": disposition.error_code,
                    "disposition": disposition.status,
                },
            )
            if quota_exhausted:
                # Do not claim another job on a blocked provider account.
                # The current owned job is durably failed; other jobs retain
                # their existing lease and attempt state for operator review.
                summary.stopped_reason = "insufficient_quota"
                break
            if isinstance(error, IngestionBudgetError):
                summary.stopped_reason = "generation_budget" if isinstance(error, Tier2BudgetError) else "embedding_budget"
                break
        else:
            # Telemetry is deliberately outside the job-failure handler: the
            # durable job is already complete and must never be reverted merely
            # because the separate event insert failed.
            summary.jobs_succeeded += 1
            summary.tier2_accessions += len(result.get("tier2_accessions", []))
            _record_event_best_effort(
                connection,
                "watcher.job_succeeded",
                entity_type="ingestion_job",
                entity_id=str(job.id),
                detail={
                    "ticker": job.ticker,
                    "filings_ingested": int(result.get("filings_ingested", 0)),
                    "tier2_accessions": len(result.get("tier2_accessions", [])),
                },
            )
    summary.embedding_budget = budget.summary()
    summary.generation_budget = generation_budget.summary() if generation_budget else None
    return summary


def _start_run(connection, *, since: date, force: bool, max_jobs: int) -> int:
    row = connection.execute(
        """insert into watcher_runs (metadata)
           values (%s) returning id""",
        (Jsonb({"since": since.isoformat(), "force": force, "max_jobs": max_jobs}),),
    ).fetchone()
    connection.commit()
    return int(row[0])


def _finish_run(
    connection,
    run_id: int,
    discovery: DiscoverySummary,
    execution: ExecutionSummary,
    *,
    status: str,
    error_code: str | None = None,
) -> None:
    connection.execute(
        """update watcher_runs
           set finished_at = now(), status = %s,
               companies_checked = %s, filings_discovered = %s,
               jobs_enqueued = %s, jobs_succeeded = %s, jobs_failed = %s,
               error_detail = %s,
               metadata = metadata || %s
           where id = %s""",
        (
            status,
            discovery.companies_checked,
            discovery.filings_discovered,
            discovery.jobs_enqueued,
            execution.jobs_succeeded,
            execution.jobs_failed,
            ("watcher pass failed; inspect operator logs" if error_code else None),
            Jsonb(
                {
                    "jobs_claimed": execution.jobs_claimed,
                    "jobs_retrying": execution.jobs_retrying,
                    "jobs_deferred": execution.jobs_deferred,
                    "jobs_ownership_lost": execution.jobs_ownership_lost,
                    "tier2_accessions": execution.tier2_accessions,
                    "error_code": error_code,
                }
            ),
            run_id,
        ),
    )
    # The run summary is the authoritative outcome. Commit it before optional
    # telemetry so an event-table failure cannot reverse the completed pass.
    connection.commit()
    _record_event_best_effort(
        connection,
        "watcher.run_finished",
        severity="info" if status == "succeeded" else "error",
        entity_type="watcher_run",
        entity_id=str(run_id),
        detail={
            "status": status,
            "jobs_enqueued": discovery.jobs_enqueued,
            "jobs_succeeded": execution.jobs_succeeded,
            "jobs_failed": execution.jobs_failed,
            "error_code": error_code,
        },
    )


def run_once(
    *,
    since: date,
    max_jobs: int,
    force: bool = False,
    connect: Callable = db.connect,
    client_factory: Callable[[], EdgarClient] = EdgarClient,
    api_key: str | None = None,
    budget: IngestionBudget | None = None,
    generation_budget: Tier2GenerationBudget | None = None,
) -> WatcherSummary:
    """Run one bounded discovery and execution pass."""
    if not settings.watcher_enabled and not force:
        raise RuntimeError("watcher is disabled; set WATCHER_ENABLED=1")
    budget = require_budget(budget or configured_budget(settings), model=settings.embed_model, provider=settings.embed_provider)
    generation_budget = (require_tier2_budget(generation_budget) if generation_budget is not None
                         else optional_configured_budget(settings))
    connection = connect()
    discovery = DiscoverySummary()
    execution = ExecutionSummary()
    run_id: int | None = None
    try:
        run_id = _start_run(connection, since=since, force=force, max_jobs=max_jobs)
        discovery = discover_filings(
            connection,
            client_factory(),
            since=since,
            force=force,
            run_id=run_id,
            max_enqueues=max_jobs,
        )
        execution = process_jobs(
            connection,
            max_jobs=max_jobs,
            api_key=settings.openai_api_key if api_key is None else api_key,
            heartbeat_connect=connect,
            budget=budget,
            generation_budget=generation_budget,
        )
        if execution.stopped_reason == "insufficient_quota":
            # Preserve completed/failed job counts before reporting the pass
            # as stopped. Throwing inside process_jobs would lose its summary.
            raise ProviderQuotaExhausted()
        if execution.stopped_reason == "embedding_budget":
            raise IngestionBudgetError("The watcher stopped on an ingestion or separate extraction budget prerequisite.")
        if execution.stopped_reason == "generation_budget":
            raise Tier2BudgetError("The watcher stopped on its separate Tier 2 generation allowance.")
        _finish_run(
            connection, run_id, discovery, execution, status="succeeded"
        )
        return WatcherSummary(run_id, discovery, execution, "succeeded")
    except Exception as error:
        log.error(
            "watcher run failed run_id=%s error_code=%s",
            run_id or "not-started",
            sanitize_error_code(error),
        )
        connection.rollback()
        if run_id is not None:
            _finish_run(
                connection,
                run_id,
                discovery,
                execution,
                status="failed",
                error_code=sanitize_error_code(error),
            )
        raise
    finally:
        connection.close()


def _since_argument(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("--since must be YYYY-MM-DD") from error


def _bounded_jobs(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("--max-jobs must be an integer") from error
    if not 1 <= parsed <= MAX_JOBS_PER_RUN:
        raise argparse.ArgumentTypeError(
            f"--max-jobs must be between 1 and {MAX_JOBS_PER_RUN}"
        )
    return parsed


def _poll_seconds(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("--poll-seconds must be an integer") from error
    if parsed < MIN_POLL_SECONDS:
        raise argparse.ArgumentTypeError(
            f"--poll-seconds must be at least {MIN_POLL_SECONDS}"
        )
    return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Operator SEC filing watcher")
    add_budget_arguments(parser)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--once", action="store_true", help="run one bounded pass")
    mode.add_argument("--poll", action="store_true", help="poll until terminated")
    parser.add_argument(
        "--force",
        action="store_true",
        help="operator test: bypass the kill switch and enqueue known filings",
    )
    parser.add_argument("--max-jobs", type=_bounded_jobs, default=25)
    parser.add_argument(
        "--since",
        type=_since_argument,
        default=date.today() - timedelta(days=DEFAULT_LOOKBACK_DAYS),
    )
    parser.add_argument(
        "--poll-seconds", type=_poll_seconds, default=DEFAULT_POLL_SECONDS
    )
    return parser


def _install_stop_handlers(stop: threading.Event) -> None:
    def request_stop(_signum, _frame) -> None:
        stop.set()

    signal.signal(signal.SIGINT, request_stop)
    signal.signal(signal.SIGTERM, request_stop)


def main(argv: Iterable[str] | None = None) -> None:
    args = build_parser().parse_args(list(argv) if argv is not None else None)
    if not settings.watcher_enabled and not args.force:
        raise SystemExit(
            "Watcher disabled. Set WATCHER_ENABLED=1 or use --force for an "
            "explicit operator test."
        )
    if args.poll and args.force:
        raise SystemExit(
            "--force is limited to --once so a test cannot create jobs forever."
        )
    try:
        budget = argument_budget(args, settings)
        generation_budget = optional_configured_budget(settings)
    except IngestionBudgetError as error:
        raise SystemExit(str(error)) from None
    if args.once:
        summary = run_once(
            since=args.since, max_jobs=args.max_jobs, force=args.force, budget=budget,
            generation_budget=generation_budget,
        )
        print(summary.as_dict())
        return

    stop = threading.Event()
    _install_stop_handlers(stop)
    while not stop.is_set():
        started = datetime.now(timezone.utc)
        try:
            summary = run_once(
                since=args.since, max_jobs=args.max_jobs, force=args.force, budget=budget,
                generation_budget=generation_budget,
            )
            print(summary.as_dict())
        except Exception as error:
            # Emit class-only diagnostics; provider exception text may contain
            # request URLs, payload fragments, or credential material.
            log.error(
                "watcher polling pass failed error_code=%s",
                sanitize_error_code(error),
            )
            if is_provider_quota_exhausted(error):
                # A polling loop must stop too, or its next pass would spend
                # the retry budgets of the remaining companies.
                raise SystemExit(str(ProviderQuotaExhausted())) from None
            if isinstance(error, IngestionBudgetError):
                raise SystemExit(str(error)) from None
        elapsed = (datetime.now(timezone.utc) - started).total_seconds()
        remaining = max(0.0, args.poll_seconds - elapsed)
        stop.wait(remaining)


if __name__ == "__main__":
    main()

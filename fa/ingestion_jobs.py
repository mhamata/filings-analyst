"""Small reliability primitives for ingestion workers.

These types govern one filing attempt inside the durable ticker-level queue in
``fa.job_queue``. The advisory lock is session-scoped, so it remains held
across the commits performed by ``ingest_filing``.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import Enum
from typing import Any

import requests

from fa.config import settings
from fa.runtime_flags import public_ingestion_enabled


class ReadinessState(str, Enum):
    REGISTERED = "registered"
    PROCESSING = "processing"
    READY = "ready"
    PARTIAL = "partial"
    FAILED = "failed"


class AttemptState(str, Enum):
    INGESTED = "ingested"
    SKIPPED = "skipped"
    FAILED = "failed"
    BUSY = "busy"


class ProviderQuotaExhausted(RuntimeError):
    """An operator must restore quota before any more provider work runs."""

    code = "insufficient_quota"

    def __init__(self) -> None:
        super().__init__(
            "Provider quota is exhausted. Ingestion stopped; restore quota "
            "and review the selected retry scope before restarting."
        )


def is_provider_quota_exhausted(error: BaseException) -> bool:
    """Distinguish an account quota block from temporary request throttling."""
    if isinstance(error, ProviderQuotaExhausted):
        return True
    details = [getattr(error, "code", None), getattr(error, "type", None)]
    body = getattr(error, "body", None)
    if isinstance(body, dict):
        details.extend((body.get("code"), body.get("type")))
        nested = body.get("error")
        if isinstance(nested, dict):
            details.extend((nested.get("code"), nested.get("type")))
    if any(str(value).lower() == "insufficient_quota" for value in details):
        return True
    # Older SDK errors retained only text. Match the explicit account-quota
    # message, not generic "quota" or "rate limit", which can be temporary.
    message = str(error).lower()
    return "insufficient_quota" in message or "exceeded your current quota" in message


def is_provider_access_denied(error: BaseException) -> bool:
    # A SEC 403 is a source failure, not evidence about the visitor's key.
    # Only the embedding provider's own typed account-access errors stop all
    # remaining filings under this reviewed allowance.
    from openai import AuthenticationError, PermissionDeniedError
    return isinstance(error, (AuthenticationError, PermissionDeniedError))


@dataclass(frozen=True)
class IngestionError:
    error_type: str
    message: str
    transient: bool

    @classmethod
    def from_exception(cls, error: Exception) -> "IngestionError":
        if is_provider_access_denied(error):
            return cls("ProviderAccessDenied", "OpenAI rejected this key or its embedding permission. Check the key in settings before another reviewed run.", False)
        if is_provider_quota_exhausted(error):
            # A provider-wide account block cannot be repaired by spending
            # every filing's three retry attempts on the same rejected call.
            return cls("ProviderQuotaExhausted", str(ProviderQuotaExhausted()), False)
        transient_types = (
            requests.ConnectionError,
            requests.Timeout,
            TimeoutError,
            ConnectionError,
        )
        status_code = getattr(error, "status_code", None)
        class_name = type(error).__name__.lower()
        retryable_name = any(
            marker in class_name
            for marker in ("ratelimit", "timeout", "connection", "temporar")
        )
        return cls(
            error_type=type(error).__name__,
            message=str(error)[:500],
            transient=(
                isinstance(error, transient_types)
                or bool(getattr(error, "transient", False))
                or retryable_name
                or status_code in {408, 409, 429, 500, 502, 503, 504}
            ),
        )


@dataclass(frozen=True)
class FilingAttempt:
    accession: str
    state: AttemptState
    chunks: int = 0
    error: IngestionError | None = None

    def as_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["state"] = self.state.value
        return result


@dataclass(frozen=True)
class CompanyReadiness:
    cik: int
    state: ReadinessState
    filings_ingested: int
    filings_processing: int
    filings_failed: int
    chunks: int
    facts: int

    @property
    def ready(self) -> bool:
        return self.state is ReadinessState.READY

    def as_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["state"] = self.state.value
        result["ready"] = self.ready
        return result


def try_claim_filing(
    conn,
    accession: str,
    *,
    stale_after_seconds: int = 900,
    max_attempts: int = settings.ingest_max_attempts,
    allow_automatic_retry: bool = True,
    manual_scope: tuple[int, str] | None = None,
) -> bool:
    """Acquire a connection-scoped advisory lock for a retryable filing.

    The status transition is a compare-and-set. A crashed worker's connection
    releases the advisory lock, and another worker may reclaim its stale
    ``processing`` row after the bounded lease period.
    """
    acquired = conn.execute(
        "select pg_try_advisory_lock(hashtextextended(%s, 0))", (accession,)
    ).fetchone()[0]
    if not acquired:
        return False

    try:
        # A separately approved recovery pilot must stay stopped after a
        # crash. Set this in the claim transaction, before releasing any row
        # lock, so ordinary stale-worker recovery cannot spend its allowance.
        retry_policy = "retryable = false," if not allow_automatic_retry or manual_scope else ""
        if manual_scope is not None:
            # An explicit company click gets one attempt, not a reset of the
            # historical counter or a new automatic retry allowance. The same
            # session lock and compare-and-set protect this manual transition.
            # Existing indexed evidence must never reach ingest_filing's rewrite.
            row = conn.execute(
                """update filings f set status = 'processing', retryable = false,
                       attempt_count = attempt_count + 1, last_attempt_at = now(),
                       next_retry_at = null, error_code = null, error_detail = null,
                       max_attempts = greatest(max_attempts, attempt_count + 1)
                   where accession = %s and cik = %s and filing_date >= %s
                     and (form in ('10-K', '10-K/A', '10-Q', '10-Q/A')
                          or (form = '8-K' and items like '%%2.02%%'))
                     and not exists (select 1 from chunks ch where ch.accession = f.accession)
                     and ((status in ('pending','failed','skipped')
                           and (next_retry_at is null or next_retry_at <= now()))
                          or (status = 'processing'
                              and last_attempt_at < now() - (%s * interval '1 second')))
                   returning accession""",
                (accession, *manual_scope, stale_after_seconds),
            ).fetchone()
        else:
            row = _automatic_claim(conn, accession, max_attempts, stale_after_seconds, retry_policy)
    except Exception:
        conn.rollback()
        release_filing_claim(conn, accession)
        raise
    if row is not None:
        conn.commit()
        return True

    release_filing_claim(conn, accession)
    conn.rollback()
    return False


def _automatic_claim(conn, accession, max_attempts, stale_after_seconds, retry_policy):
    # Keep the existing unattended retry policy separate from manual authority.
    return conn.execute(
            f"""update filings
               set status = 'processing',
                   {retry_policy}
                   attempt_count = attempt_count + 1,
                   last_attempt_at = now(),
                   next_retry_at = null,
                   error_code = null,
                   error_detail = null,
                   max_attempts = %s
               where accession = %s
                 and retryable
                 and attempt_count < %s
                 and (
                   status = 'pending'
                   or ((status = 'failed'
                        or (status = 'skipped' and form = '8-K'))
                       and (next_retry_at is null or next_retry_at <= now()))
                   or (status = 'processing'
                       and last_attempt_at < now() - (%s * interval '1 second'))
                 )
               returning accession""",
            (max_attempts, accession, max_attempts, stale_after_seconds),
        ).fetchone()


def release_filing_claim(conn, accession: str) -> None:
    """Release an advisory claim. Safe to call after commit or rollback."""
    conn.execute(
        "select pg_advisory_unlock(hashtextextended(%s, 0))", (accession,)
    )


def mark_filing_failed(
    conn,
    accession: str,
    error: IngestionError | None = None,
    *,
    max_attempts: int = settings.ingest_max_attempts,
    allow_automatic_retry: bool = True,
) -> None:
    """Record a bounded retry delay and a persistence-safe error summary."""
    error_code = error.error_type if error else "IngestionError"
    error_detail = error.message if error else "filing ingestion failed"
    retryable = (error.transient if error else False) and allow_automatic_retry
    maximum = "%s" if allow_automatic_retry else "greatest(max_attempts, %s)"
    conn.execute(
        f"""update filings
           set status = 'failed',
               error_code = %s,
               error_detail = %s,
               retryable = %s,
               max_attempts = {maximum},
               next_retry_at = case
                 when %s and attempt_count < %s then
                   now() + make_interval(
                     secs => least(
                       3600,
                       %s * power(2, greatest(attempt_count - 1, 0))
                     )::int
                   )
                 else null
               end
           where accession = %s""",
        (
            error_code,
            error_detail,
            retryable,
            max_attempts,
            retryable,
            max_attempts,
            settings.ingest_retry_base_seconds,
            accession,
        ),
    )
    conn.commit()


def mark_filing_skipped(
    conn,
    accession: str,
    *,
    error_code: str,
    error_detail: str,
    max_attempts: int = settings.ingest_max_attempts,
    allow_automatic_retry: bool = True,
) -> None:
    """Record an explicit skip that remains eligible for bounded recovery."""
    maximum = "%s" if allow_automatic_retry else "greatest(max_attempts, %s)"
    conn.execute(
        f"""update filings
           set status = 'skipped',
               error_code = %s,
               error_detail = %s,
               retryable = %s,
               max_attempts = {maximum},
               next_retry_at = case
                 when %s and attempt_count < %s then
                   now() + make_interval(
                     secs => least(
                       3600,
                       %s * power(2, greatest(attempt_count - 1, 0))
                     )::int
                   )
                 else null
               end
           where accession = %s""",
        (
            error_code,
            error_detail,
            allow_automatic_retry,
            max_attempts,
            allow_automatic_retry,
            max_attempts,
            settings.ingest_retry_base_seconds,
            accession,
        ),
    )
    conn.commit()


def company_readiness(conn, cik: int) -> CompanyReadiness:
    """Determine readiness from usable filings, chunks, and structured facts."""
    row = conn.execute(
        """select
             count(*) filter (where status = 'ingested'),
             count(*) filter (where status = 'processing'),
             count(*) filter (where status = 'failed'),
             (select count(*) from chunks where cik = %s),
             (select count(*) from facts where cik = %s)
           from filings where cik = %s""",
        (cik, cik, cik),
    ).fetchone()
    ingested, processing, failed, chunks, fact_count = (int(value) for value in row)

    if ingested > 0 and chunks > 0 and fact_count > 0:
        state = ReadinessState.READY
    elif processing > 0:
        state = ReadinessState.PROCESSING
    elif ingested > 0 or chunks > 0 or fact_count > 0:
        state = ReadinessState.PARTIAL
    elif failed > 0:
        state = ReadinessState.FAILED
    else:
        state = ReadinessState.REGISTERED

    return CompanyReadiness(
        cik=cik,
        state=state,
        filings_ingested=ingested,
        filings_processing=processing,
        filings_failed=failed,
        chunks=chunks,
        facts=fact_count,
    )

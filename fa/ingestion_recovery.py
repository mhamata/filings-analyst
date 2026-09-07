"""One audited, explicitly priced filing attempt; never a backlog reset.

Preparation is read-only. Execution keeps the original retry state in a
durable ledger, disables automatic recovery atomically, and records the full
embedding reservation before dispatch. A timeout or crash is never replayed.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Callable

from psycopg.types.json import Jsonb
from psycopg.errors import UndefinedTable

from fa.chunking import SectionAwareSplitter, count_tokens
from fa.edgar_client import EdgarClient
from fa.embeddings import get_embeddings
from fa.ingest import ingest_filing
from fa.ingestion_budget import IngestionBudget
from fa.ingestion_jobs import (
    IngestionError, is_provider_quota_exhausted, mark_filing_failed,
    release_filing_claim, try_claim_filing,
)


class RecoveryBlocked(ValueError):
    """A preview, source, allowance, or durable state no longer matches."""


def content_id(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


@dataclass(frozen=True)
class RecoveryPlan:
    details: dict
    html: str = field(repr=False)
    texts: tuple[str, ...] = field(repr=False)

    @property
    def plan_id(self) -> str:
        return content_id(self.details)

    def preview(self) -> dict:
        return {"plan_id": self.plan_id, "execute": False, **self.details}


class CachedRecoverySource:
    """Serve only the exact bytes verified under the selected filing lock."""

    def __init__(self, plan: RecoveryPlan):
        self.plan = plan

    def document(self, cik: int, accession: str, filename: str) -> str:
        snapshot = self.plan.details["snapshot"]
        if (cik, accession, filename) != (snapshot["cik"], snapshot["accession"], snapshot["primary_doc"]):
            raise RecoveryBlocked("The ingestion source differs from the approved filing.")
        return self.plan.html

    document_url = staticmethod(EdgarClient.document_url)


class DurableRecoveryBudget(IngestionBudget):
    def __init__(self, connection, recovery_id: str, plan: RecoveryPlan):
        allowance = plan.details["embedding_budget"]
        super().__init__(allowance["max_input_tokens"], allowance["max_usd"],
                         allowance["input_usd_per_million"], allowance["model"], allowance["provider"])
        self.connection = connection
        self.recovery_id = recovery_id
        self.plan = plan

    def reserve(self, texts) -> None:
        texts = list(texts)
        expected = self.plan.details
        if (self.dispatches or len(texts) != expected["chunks"]
                or content_id(texts) != expected["embedding_payload_sha256"]
                or sum(count_tokens(text) for text in texts) != expected["embedding_input_tokens"]):
            raise RecoveryBlocked("The embedding payload differs from the approved one-call plan.")
        super().reserve(texts)
        row = self.connection.execute(
            """update ingestion_recovery_runs
               set status = 'reserved', reservation = %s, reserved_at = now()
               where recovery_id = %s and status = 'claimed' returning recovery_id""",
            (Jsonb(self.summary()), self.recovery_id),
        ).fetchone()
        if row is None:
            raise RecoveryBlocked("The recovery reservation was already used or is unavailable.")
        # A commit failure prevents dispatch. Even if its outcome is uncertain,
        # the unique ledger entry prevents a later process from spending again.
        self.connection.commit()


def _existing_run(connection, recovery_id: str, entry_id: str):
    try:
        return connection.execute(
            """select recovery_id, status from ingestion_recovery_runs
               where recovery_id = %s or entry_id = %s""", (recovery_id, entry_id),
        ).fetchone()
    except UndefinedTable as error:
        raise RecoveryBlocked("Recovery execution requires separate promotion/application of sql/optional/016_ingestion_recovery_runs.sql; no migration is applied by this command.") from error


def _claim_recovery(connection, plan: RecoveryPlan, recovery_id: str, reason: str) -> int:
    details, snapshot = plan.details, plan.details["snapshot"]
    if _existing_run(connection, recovery_id, details["entry_id"]):
        raise RecoveryBlocked("This approval or audited filing snapshot already has a durable recovery record; it cannot be replayed.")
    limit = max(snapshot["max_attempts"], snapshot["attempt_count"] + 1)
    connection.execute(
        """insert into ingestion_recovery_runs
           (recovery_id, audit_id, manifest_id, entry_id, plan_id, accession,
            approval_reason, original_filing, plan, status)
           select %s, %s, %s, %s, %s, accession, %s, to_jsonb(f), %s, 'claimed'
           from filings f where accession = %s""",
        (recovery_id, details["audit_id"], details["manifest_id"], details["entry_id"],
         plan.plan_id, reason, Jsonb(details), snapshot["accession"]),
    )
    changed = connection.execute(
        """update filings set retryable = true, next_retry_at = null, max_attempts = %s
           where accession = %s and status = 'failed' and attempt_count = %s
           returning accession""", (limit, snapshot["accession"], snapshot["attempt_count"]),
    ).fetchone()
    if changed is None or not try_claim_filing(connection, snapshot["accession"],
                                               max_attempts=limit, allow_automatic_retry=False):
        raise RecoveryBlocked("The selected filing could not be claimed; no recovery allowance was committed.")
    return limit


def _finish(connection, recovery_id: str, status: str, *, chunks: int = 0, error_code: str | None = None) -> None:
    connection.execute(
        """update ingestion_recovery_runs set status = %s, chunks_written = %s,
           error_code = %s, finished_at = now() where recovery_id = %s""",
        (status, chunks, error_code, recovery_id),
    )
    connection.commit()


def _storage_failure_is_confirmed(connection, accession: str) -> bool:
    """Never call a lost commit acknowledgement a failed corpus transaction.

    A connection error can arrive after PostgreSQL commits the document and
    chunks. Only a readable, still-processing row with no stored material
    establishes that it is safe to record failure. Other states need review.
    """
    try:
        connection.rollback()
        row = connection.execute(
            """select status,
               exists(select 1 from documents d where d.accession=f.accession),
               exists(select 1 from chunks ch where ch.accession=f.accession)
               from filings f where accession = %s""", (accession,),
        ).fetchone()
        return row is not None and row[0] == "processing" and not row[1] and not row[2]
    except Exception:
        return False


def execute_recovery(connection, initial_plan: RecoveryPlan, *, expected_plan_id: str,
                     recovery_id: str, reason: str, prepare: Callable) -> dict:
    """Execute one separately approved preview, revalidated under its lock.

    The caller owns a dedicated connection, never an application pool lease.
    It must close that connection after this function, including on failure.
    """
    if expected_plan_id != initial_plan.plan_id:
        raise RecoveryBlocked("The requested plan ID does not match the current preview.")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}", recovery_id or "") or not 10 <= len(reason.strip()) <= 1000:
        raise RecoveryBlocked("Execution requires a unique approval ID and a review reason of 10–1000 characters.")
    accession = initial_plan.details["snapshot"]["accession"]
    locked = connection.execute("select pg_try_advisory_lock(hashtextextended(%s, 0))", (accession,)).fetchone()[0]
    if not locked:
        raise RecoveryBlocked("Another worker holds the selected filing claim.")
    claimed = False
    try:
        # The callback rechecks the row with FOR UPDATE plus the current cache,
        # settings and exact payload before any ledger write or provider exists.
        plan = prepare(connection, lock_row=True)
        if plan.plan_id != expected_plan_id:
            raise RecoveryBlocked("The filing, source, configuration or allowance changed after preview.")
        limit = _claim_recovery(connection, plan, recovery_id, reason.strip())
        claimed = True
        budget = DurableRecoveryBudget(connection, recovery_id, plan)
        result = {"recovery_id": recovery_id, "plan_id": plan.plan_id, "accession": accession}
        try:
            embedder = get_embeddings(max_retries=0)
            chunks = ingest_filing(connection, CachedRecoverySource(plan), embedder,
                                   SectionAwareSplitter(), accession, budget=budget)
        except Exception as error:
            quota = is_provider_quota_exhausted(error)
            code = "insufficient_quota" if quota else type(error).__name__
            if not _storage_failure_is_confirmed(connection, accession):
                # Keep the claimed/reserved ledger intact. Neither an already
                # indexed filing nor an unreadable commit outcome is a basis
                # for another dispatch or for overwriting corpus status.
                return {**result, "status": "uncertain", "stopped_reason": "corpus_commit_requires_review",
                        "attempt_error_code": code, "embedding_budget": budget.summary()}
            # Keep raw provider errors out of public output. The old database
            # error remains preserved in original_filing, before the claim.
            failure = IngestionError(code, "The approved recovery attempt stopped; review its durable record before approving another attempt.", False)
            mark_filing_failed(connection, accession, failure, max_attempts=limit)
            _finish(connection, recovery_id, "failed", error_code=code)
            return {**result, "status": "failed", "stopped_reason": code, "embedding_budget": budget.summary()}
        # A ledger-write failure after the existing corpus transaction commits
        # must never relabel successfully indexed text as a failed filing.
        _finish(connection, recovery_id, "succeeded", chunks=chunks)
        return {**result, "status": "succeeded", "chunks": chunks, "embedding_budget": budget.summary()}
    except Exception:
        connection.rollback()
        raise
    finally:
        # try_claim_filing takes a second, re-entrant session lock. Release each
        # acquisition; the dedicated connection close is the final fallback.
        for _ in range(2 if claimed else 1):
            try:
                release_filing_claim(connection, accession)
            except Exception:
                # A dropped connection may also reject explicit unlock. Its
                # mandatory close releases session locks without hiding the
                # uncertain storage result returned above.
                break

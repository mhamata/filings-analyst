"""The reviewed public ingestion allowance and transfer exclusion boundary.

This is an embedding-only, single-click policy. It does not authorize a
background retry, Tier 2 generation, or use of an operator's provider key.
"""
from __future__ import annotations

import hashlib
import json
from datetime import date

from fa.ingestion_budget import configured_budget
from fa.runtime_flags import environment_flag

CORPUS_TRANSFER_LOCK = 761_934_820_159
MAINTENANCE_MESSAGE = "Ingestion is temporarily unavailable while the existing filing corpus is being transferred."
POLICY_MESSAGE = "The ingestion allowance has changed. Review the current allowance before starting."
SUPPORTED_FORMS = ("10-K", "10-K/A", "10-Q", "10-Q/A", "8-K")


class IngestionPolicyChanged(ValueError):
    pass


class IngestionMaintenance(RuntimeError):
    pass


def five_years_ago(today: date | None = None) -> str:
    today = today or date.today()
    try:
        return today.replace(year=today.year - 5).isoformat()
    except ValueError:  # February 29 has no counterpart five years earlier.
        return today.replace(year=today.year - 5, day=28).isoformat()


def ingestion_policy(configuration, *, since_date: str | None = None) -> dict:
    budget = configured_budget(configuration)
    boundary = since_date or five_years_ago()
    if date.fromisoformat(boundary).isoformat() != boundary:
        raise IngestionPolicyChanged(POLICY_MESSAGE)
    policy = dict(lookback_years=5, since_date=boundary,
                  supported_forms=list(SUPPORTED_FORMS), earnings_8k_only=True,
                  requires_user_key=True, embedding_model=budget.model,
                  max_input_tokens=budget.max_input_tokens, max_usd=str(budget.max_usd),
                  input_usd_per_million=str(budget.input_usd_per_million),
                  filing_limit=configuration.public_ingest_filing_limit or None,
                  scope="embedding_input_only", sdk_retries=0)
    policy["policy_id"] = hashlib.sha256(json.dumps(
        policy, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return policy


def require_reviewed_policy(configuration, reviewed: dict) -> dict:
    # The API already admitted this exact date/hash at click time. Retain its
    # boundary through midnight, while rejecting a changed model or allowance.
    if not isinstance(reviewed, dict) or not isinstance(reviewed.get("since_date"), str):
        raise IngestionPolicyChanged(POLICY_MESSAGE)
    expected = ingestion_policy(configuration, since_date=reviewed["since_date"])
    if reviewed != expected:
        raise IngestionPolicyChanged(POLICY_MESSAGE)
    return expected


def require_no_transfer() -> None:
    if environment_flag("CORPUS_TRANSFER_ACTIVE"):
        raise IngestionMaintenance(MAINTENANCE_MESSAGE)


def acquire_public_ingestion_lock(connection) -> None:
    """Shared session lock survives filing commits; connection close releases it.

    Existing transfers take the same exclusive lock. The stable environment
    flag also blocks entry between their per-company transactions.
    """
    require_no_transfer()
    acquired = connection.execute("select pg_try_advisory_lock_shared(%s)",
                                  (CORPUS_TRANSFER_LOCK,)).fetchone()[0]
    if not acquired:
        raise IngestionMaintenance(MAINTENANCE_MESSAGE)
    require_no_transfer()

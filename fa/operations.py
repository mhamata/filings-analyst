"""Operator health, corpus versioning, and non-secret event telemetry."""
from __future__ import annotations

import argparse
import json
import math
import re
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone
from typing import Any, Callable

from psycopg.types.json import Jsonb

from fa import db


FRESHNESS_TARGET_MINUTES = {
    "8-K": 60,
    "10-Q/10-K": 24 * 60,
}
DEFAULT_FRESHNESS_LOOKBACK_DAYS = 30
DEFAULT_FRESHNESS_LIMIT = 200
MAX_FRESHNESS_LOOKBACK_DAYS = 365
MAX_FRESHNESS_LIMIT = 1000

INGESTION_FAILURE_WARNING = "filing ingestion failures need attention"
PENDING_FILINGS_WARNING = "pending filings are not yet indexed"
SKIPPED_FILINGS_WARNING = "skipped filings may leave evidence gaps"


@dataclass(frozen=True)
class HealthSnapshot:
    status: str
    database: str
    migrations: str
    corpus_version: int | None = None
    companies: int = 0
    ingested_filings: int = 0
    failed_filings: int = 0
    pending_filings: int = 0
    skipped_filings: int = 0
    chunks: int = 0
    tier1_facts: int = 0
    tier2_facts: int = 0
    queued_jobs: int = 0
    newest_filing_date: str | None = None
    checked_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    reasons: tuple[str, ...] = ()

    @property
    def ready(self) -> bool:
        return self.status in {"ready", "ready_with_warnings"}

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ServingReadinessSnapshot:
    """Cheap request-path readiness; exact corpus counts stay operator-only."""

    status: str
    database: str
    migrations: str
    has_companies: bool = False
    has_ingested_filings: bool = False
    has_chunks: bool = False
    has_tier1_facts: bool = False
    has_ingestion_failures: bool = False
    has_pending_filings: bool = False
    has_skipped_filings: bool = False
    checked_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    reasons: tuple[str, ...] = ()

    @property
    def ready(self) -> bool:
        return self.status in {"ready", "ready_with_warnings"}

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class FreshnessFormSummary:
    form_group: str
    target_minutes: int
    considered: int
    measured: int
    within_sla: int
    breached: int
    unmeasured: int
    compliance_percent: float | None
    p50_minutes: float | None
    p95_minutes: float | None
    max_minutes: float | None


@dataclass(frozen=True)
class FreshnessSnapshot:
    status: str
    database: str
    lookback_days: int
    limit: int
    filings_considered: int = 0
    measured: int = 0
    within_sla: int = 0
    breached: int = 0
    unmeasured: int = 0
    forms: tuple[FreshnessFormSummary, ...] = ()
    checked_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    reasons: tuple[str, ...] = ()

    @property
    def healthy(self) -> bool:
        return self.status == "healthy"

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _freshness_form_group(form: str) -> str | None:
    normalized = form.removesuffix("/A")
    if normalized == "8-K":
        return "8-K"
    if normalized in {"10-Q", "10-K"}:
        return "10-Q/10-K"
    return None


def filing_freshness(
    form: str, accepted_at: Any, ingested_at: Any
) -> tuple[str, str]:
    """Classify and format one acceptance-to-ingestion interval."""
    if (
        not isinstance(accepted_at, datetime)
        or not isinstance(ingested_at, datetime)
        or accepted_at.tzinfo is None
        or ingested_at.tzinfo is None
    ):
        return "unmeasured", "SEC acceptance-to-index time unmeasured"
    latency_minutes = (ingested_at - accepted_at).total_seconds() / 60
    if latency_minutes < 0:
        return "unmeasured", "SEC acceptance-to-index time unmeasured"
    group = _freshness_form_group(str(form))
    target_minutes = FRESHNESS_TARGET_MINUTES.get(group or "", 24 * 60)
    state = "within_target" if latency_minutes <= target_minutes else "breached"
    if latency_minutes < 60:
        duration = f"{round(latency_minutes):.0f}m"
    elif latency_minutes < 24 * 60:
        duration = f"{latency_minutes / 60:.1f}h"
    else:
        duration = f"{latency_minutes / (24 * 60):.1f}d"
    target = "1h" if target_minutes == 60 else "24h"
    outcome = "met" if state == "within_target" else "missed"
    return state, f"Indexed {duration} after SEC acceptance · {outcome} {target} target"


def _percentile(values: list[float], percentile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, math.ceil(percentile * len(ordered)) - 1)
    return round(ordered[index], 2)


def freshness_snapshot(
    connect: Callable = db.connect,
    *,
    lookback_days: int = DEFAULT_FRESHNESS_LOOKBACK_DAYS,
    limit: int = DEFAULT_FRESHNESS_LIMIT,
) -> FreshnessSnapshot:
    """Measure bounded SEC acceptance-to-ingestion latency for operator use."""
    if not 1 <= lookback_days <= MAX_FRESHNESS_LOOKBACK_DAYS:
        raise ValueError(
            f"lookback_days must be between 1 and {MAX_FRESHNESS_LOOKBACK_DAYS}"
        )
    if not 1 <= limit <= MAX_FRESHNESS_LIMIT:
        raise ValueError(f"limit must be between 1 and {MAX_FRESHNESS_LIMIT}")
    try:
        connection = connect()
    except Exception as error:
        return FreshnessSnapshot(
            status="unavailable",
            database="unavailable",
            lookback_days=lookback_days,
            limit=limit,
            reasons=(f"database connection failed: {type(error).__name__}",),
        )

    try:
        rows = connection.execute(
            """select form, acceptance_datetime, ingested_at
               from filings
               where status = 'ingested'
                 and form in ('8-K', '8-K/A', '10-Q', '10-Q/A', '10-K', '10-K/A')
                 and ingested_at >= now() - (%s * interval '1 day')
               order by ingested_at desc
               limit %s""",
            (lookback_days, limit),
        ).fetchall()
    except Exception as error:
        return FreshnessSnapshot(
            status="unavailable",
            database="available",
            lookback_days=lookback_days,
            limit=limit,
            reasons=(f"freshness query failed: {type(error).__name__}",),
        )
    finally:
        connection.close()

    aggregates = {
        group: {"considered": 0, "unmeasured": 0, "latencies": []}
        for group in FRESHNESS_TARGET_MINUTES
    }
    for form, accepted_at, ingested_at in rows:
        group = _freshness_form_group(str(form))
        if group is None:
            continue
        aggregate = aggregates[group]
        aggregate["considered"] += 1
        if (
            not isinstance(accepted_at, datetime)
            or not isinstance(ingested_at, datetime)
            or accepted_at.tzinfo is None
            or ingested_at.tzinfo is None
        ):
            aggregate["unmeasured"] += 1
            continue
        latency_minutes = (ingested_at - accepted_at).total_seconds() / 60
        if latency_minutes < 0:
            # A negative duration cannot be an acceptance-to-ingestion measure.
            # Keep it visible as unmeasured instead of coercing it to zero.
            aggregate["unmeasured"] += 1
            continue
        aggregate["latencies"].append(latency_minutes)

    summaries: list[FreshnessFormSummary] = []
    for group, target in FRESHNESS_TARGET_MINUTES.items():
        aggregate = aggregates[group]
        latencies = aggregate["latencies"]
        within_sla = sum(latency <= target for latency in latencies)
        breached = len(latencies) - within_sla
        summaries.append(
            FreshnessFormSummary(
                form_group=group,
                target_minutes=target,
                considered=aggregate["considered"],
                measured=len(latencies),
                within_sla=within_sla,
                breached=breached,
                unmeasured=aggregate["unmeasured"],
                compliance_percent=(
                    round(within_sla / len(latencies) * 100, 2)
                    if latencies
                    else None
                ),
                p50_minutes=_percentile(latencies, 0.50),
                p95_minutes=_percentile(latencies, 0.95),
                max_minutes=(round(max(latencies), 2) if latencies else None),
            )
        )

    considered = sum(summary.considered for summary in summaries)
    measured = sum(summary.measured for summary in summaries)
    within_sla = sum(summary.within_sla for summary in summaries)
    breached = sum(summary.breached for summary in summaries)
    unmeasured = sum(summary.unmeasured for summary in summaries)
    reasons: list[str] = []
    if considered == 0:
        status = "empty"
        reasons.append("no eligible ingested filings are in the bounded window")
    elif breached:
        status = "breached"
        reasons.append(f"{breached} measured filing freshness SLA breaches")
        if unmeasured:
            reasons.append(f"{unmeasured} filings have no trustworthy measurement")
    elif unmeasured:
        status = "partial" if measured else "unmeasured"
        reasons.append(f"{unmeasured} filings have no trustworthy measurement")
    else:
        status = "healthy"

    return FreshnessSnapshot(
        status=status,
        database="available",
        lookback_days=lookback_days,
        limit=limit,
        filings_considered=considered,
        measured=measured,
        within_sla=within_sla,
        breached=breached,
        unmeasured=unmeasured,
        forms=tuple(summaries),
        reasons=tuple(reasons),
    )


def current_corpus_version(connection) -> int | None:
    row = connection.execute("select max(id) from corpus_versions").fetchone()
    return row[0] if row and row[0] is not None else None


def advance_corpus_version(
    connection, reason: str, metadata: dict[str, Any] | None = None
) -> int:
    """Record one logical corpus mutation and return its monotonic identity."""
    row = connection.execute(
        """insert into corpus_versions (reason, metadata)
           values (%s, %s) returning id""",
        (reason, Jsonb(metadata or {})),
    ).fetchone()
    return int(row[0])


def record_event(
    connection,
    event_type: str,
    *,
    severity: str = "info",
    entity_type: str | None = None,
    entity_id: str | None = None,
    detail: dict[str, Any] | None = None,
) -> None:
    """Persist an operational event. Credentials and raw prompts are forbidden."""
    _reject_sensitive_event_detail(detail or {})
    connection.execute(
        """insert into operation_events
               (event_type, severity, entity_type, entity_id, detail)
           values (%s, %s, %s, %s, %s)""",
        (event_type, severity, entity_type, entity_id, Jsonb(detail or {})),
    )


_FORBIDDEN_EVENT_DETAIL_KEYS = frozenset({
    "api_key",
    "apikey",
    "authorization",
    "credential",
    "credentials",
    "messages",
    "password",
    "prompt",
    "query",
    "question",
    "raw_input",
    "secret",
    "token",
    "user_input",
})
_SENSITIVE_EVENT_KEY_MARKERS = (
    "apikey",
    "authorization",
    "credential",
    "messages",
    "password",
    "prompt",
    "query",
    "question",
    "rawinput",
    "secret",
    "token",
    "userinput",
)
_SAFE_SENSITIVE_KEY_SUFFIXES = (
    "_count",
    "_enabled",
    "_hash",
    "_id",
    "_present",
    "_version",
)


def _reject_sensitive_event_detail(value: Any, *, path: str = "detail") -> None:
    """Reject fields that could persist credentials or a user's raw prompt.

    Operational event payloads are deliberately small and structured. Failing
    closed on sensitive field names is safer than attempting to redact unknown
    nested shapes after a caller has crossed the telemetry boundary.
    """
    if isinstance(value, dict):
        for raw_key, nested in value.items():
            key = str(raw_key).strip().casefold().replace("-", "_")
            compact_key = re.sub(r"[^a-z0-9]", "", key)
            carries_sensitive_data = (
                key in _FORBIDDEN_EVENT_DETAIL_KEYS
                or (
                    not key.endswith(_SAFE_SENSITIVE_KEY_SUFFIXES)
                    and any(
                        compact_key.startswith(marker)
                        or compact_key.endswith(marker)
                        for marker in _SENSITIVE_EVENT_KEY_MARKERS
                    )
                )
            )
            if carries_sensitive_data:
                raise ValueError(
                    f"operational event detail field {path}.{raw_key} is forbidden"
                )
            _reject_sensitive_event_detail(nested, path=f"{path}.{raw_key}")
    elif isinstance(value, (list, tuple)):
        for index, nested in enumerate(value):
            _reject_sensitive_event_detail(nested, path=f"{path}[{index}]")


def serving_readiness_snapshot(
    connect: Callable = db.connect,
    expected_migrations: list[str] | None = None,
) -> ServingReadinessSnapshot:
    """Probe serving prerequisites with indexed existence checks, never counts."""
    expected = expected_migrations or sorted(
        path.name for path in db.SQL_DIR.glob("*.sql")
    )
    try:
        connection = connect()
    except Exception as error:
        return ServingReadinessSnapshot(
            status="unavailable",
            database="unavailable",
            migrations="unknown",
            reasons=(f"database connection failed: {type(error).__name__}",),
        )

    try:
        applied = {
            row[0]
            for row in connection.execute(
                "select name from schema_migrations order by name"
            ).fetchall()
        }
        missing = [name for name in expected if name not in applied]
        row = connection.execute(
            """select exists(select 1 from companies limit 1),
                      exists(select 1 from filings where status = 'ingested' limit 1),
                      exists(select 1 from chunks limit 1),
                      exists(select 1 from facts limit 1),
                      exists(select 1 from filings where status = 'failed' limit 1),
                      exists(select 1 from filings where status = 'pending' limit 1),
                      exists(select 1 from filings where status = 'skipped' limit 1)"""
        ).fetchone()
        if row is None:
            raise RuntimeError("serving readiness returned no row")
        companies, filings, chunks, tier1, failures, pending, skipped = map(bool, row)
        reasons: list[str] = []
        if missing:
            reasons.append("missing migrations: " + ", ".join(missing))
        if not companies:
            reasons.append("no ingested companies are available")
        if not filings:
            reasons.append("no ingested filings are available")
        if not chunks:
            reasons.append("no ingested filing chunks are available")
        if not tier1:
            reasons.append("no Tier 1 facts are available")
        if failures:
            reasons.append(INGESTION_FAILURE_WARNING)
        if pending:
            reasons.append(PENDING_FILINGS_WARNING)
        if skipped:
            reasons.append(SKIPPED_FILINGS_WARNING)
        usable = companies and filings and chunks and tier1 and not missing
        has_warnings = failures or pending or skipped
        status = (
            "ready_with_warnings" if usable and has_warnings
            else "ready" if usable
            else "degraded"
        )
        return ServingReadinessSnapshot(
            status=status,
            database="available",
            migrations="pending" if missing else "current",
            has_companies=companies,
            has_ingested_filings=filings,
            has_chunks=chunks,
            has_tier1_facts=tier1,
            has_ingestion_failures=failures,
            has_pending_filings=pending,
            has_skipped_filings=skipped,
            reasons=tuple(reasons),
        )
    except Exception as error:
        return ServingReadinessSnapshot(
            status="unavailable",
            database="available",
            migrations="unknown",
            reasons=(f"readiness query failed: {type(error).__name__}",),
        )
    finally:
        connection.close()


def health_snapshot(
    connect: Callable = db.connect,
    expected_migrations: list[str] | None = None,
) -> HealthSnapshot:
    """Return readiness without leaking a connection string or credential."""
    expected = expected_migrations or sorted(path.name for path in db.SQL_DIR.glob("*.sql"))
    try:
        connection = connect()
    except Exception as error:
        return HealthSnapshot(
            status="unavailable",
            database="unavailable",
            migrations="unknown",
            reasons=(f"database connection failed: {type(error).__name__}",),
        )

    try:
        applied = {
            row[0]
            for row in connection.execute(
                "select name from schema_migrations order by name"
            ).fetchall()
        }
        missing = [name for name in expected if name not in applied]
        row = connection.execute(
            """select companies, ingested_filings, failed_filings, chunks,
                      tier1_facts, tier2_facts, queued_jobs,
                      newest_filing_date, corpus_version,
                      (select count(*) from filings where status = 'pending'),
                      (select count(*) from filings where status = 'skipped')
               from corpus_health"""
        ).fetchone()
        if row is None:
            raise RuntimeError("corpus_health returned no row")

        blocking_reasons: list[str] = []
        warnings: list[str] = []
        if missing:
            blocking_reasons.append("missing migrations: " + ", ".join(missing))
        if row[1] == 0 or row[3] == 0:
            blocking_reasons.append("no ingested filing chunks are available")
        if row[4] == 0:
            blocking_reasons.append("no Tier 1 facts are available")
        if row[2] > 0:
            blocking_reasons.append(
                f"{row[2]} {INGESTION_FAILURE_WARNING}"
            )
        if row[9] > 0:
            warnings.append(f"{row[9]} {PENDING_FILINGS_WARNING}")
        if row[10] > 0:
            warnings.append(f"{row[10]} {SKIPPED_FILINGS_WARNING}")
        status = (
            "degraded" if blocking_reasons
            else "ready_with_warnings" if warnings
            else "ready"
        )
        newest = row[7]
        return HealthSnapshot(
            status=status,
            database="available",
            migrations="current" if not missing else "pending",
            companies=row[0],
            ingested_filings=row[1],
            failed_filings=row[2],
            pending_filings=row[9],
            skipped_filings=row[10],
            chunks=row[3],
            tier1_facts=row[4],
            tier2_facts=row[5],
            queued_jobs=row[6],
            newest_filing_date=(newest.isoformat() if isinstance(newest, date) else newest),
            corpus_version=row[8],
            reasons=tuple((*blocking_reasons, *warnings)),
        )
    except Exception as error:
        return HealthSnapshot(
            status="degraded",
            database="available",
            migrations="unknown",
            reasons=(f"health query failed: {type(error).__name__}",),
        )
    finally:
        connection.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Filings Analyst operator health")
    parser.add_argument("command", choices=["health", "freshness"])
    parser.add_argument("--json", action="store_true", dest="as_json")
    parser.add_argument(
        "--lookback-days", type=int, default=DEFAULT_FRESHNESS_LOOKBACK_DAYS
    )
    parser.add_argument("--limit", type=int, default=DEFAULT_FRESHNESS_LIMIT)
    args = parser.parse_args()
    snapshot = (
        health_snapshot()
        if args.command == "health"
        else freshness_snapshot(lookback_days=args.lookback_days, limit=args.limit)
    )
    if args.as_json:
        print(json.dumps(snapshot.as_dict(), indent=2, default=str))
    else:
        print(f"{snapshot.status}: {', '.join(snapshot.reasons) or 'within target'}")
    succeeded = snapshot.ready if isinstance(snapshot, HealthSnapshot) else snapshot.healthy
    raise SystemExit(0 if succeeded else 1)


if __name__ == "__main__":
    main()

"""Operator health, corpus versioning, and non-secret event telemetry."""
from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone
from typing import Any, Callable

from psycopg.types.json import Jsonb

from fa import db


@dataclass(frozen=True)
class HealthSnapshot:
    status: str
    database: str
    migrations: str
    corpus_version: int | None = None
    companies: int = 0
    ingested_filings: int = 0
    failed_filings: int = 0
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
        return self.status == "ready"

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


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
    connection.execute(
        """insert into operation_events
               (event_type, severity, entity_type, entity_id, detail)
           values (%s, %s, %s, %s, %s)""",
        (event_type, severity, entity_type, entity_id, Jsonb(detail or {})),
    )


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
                      newest_filing_date, corpus_version
               from corpus_health"""
        ).fetchone()
        if row is None:
            raise RuntimeError("corpus_health returned no row")

        reasons: list[str] = []
        if missing:
            reasons.append("missing migrations: " + ", ".join(missing))
        if row[1] == 0 or row[3] == 0:
            reasons.append("no ingested filing chunks are available")
        if row[4] == 0:
            reasons.append("no Tier 1 facts are available")
        if row[2] > 0:
            reasons.append(f"{row[2]} filing ingestion failures need attention")
        status = "ready" if not reasons else "degraded"
        newest = row[7]
        return HealthSnapshot(
            status=status,
            database="available",
            migrations="current" if not missing else "pending",
            companies=row[0],
            ingested_filings=row[1],
            failed_filings=row[2],
            chunks=row[3],
            tier1_facts=row[4],
            tier2_facts=row[5],
            queued_jobs=row[6],
            newest_filing_date=(newest.isoformat() if isinstance(newest, date) else newest),
            corpus_version=row[8],
            reasons=tuple(reasons),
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
    parser.add_argument("command", choices=["health"])
    parser.add_argument("--json", action="store_true", dest="as_json")
    args = parser.parse_args()
    snapshot = health_snapshot()
    if args.as_json:
        print(json.dumps(snapshot.as_dict(), indent=2, default=str))
    else:
        print(f"{snapshot.status}: {', '.join(snapshot.reasons) or 'ready'}")
    raise SystemExit(0 if snapshot.ready else 1)


if __name__ == "__main__":
    main()

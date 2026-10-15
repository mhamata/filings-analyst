"""Apply the work migrations (sql/work/: 017 research records, 018 alerts) to the work database.

They run through ``fa.user_work.schema.apply_work_schema`` and its immutable
ledger (``schema_migrations``, name and checksum). They sit outside the
top-level ``sql/*.sql`` corpus ledger, so the corpus health check never
requires them.
"""
from __future__ import annotations


def apply_alert_schema(connection) -> list[str]:
    """Apply every pending work migration; returns the names applied."""
    from fa.user_work.schema import apply_work_schema

    return list(apply_work_schema(connection))

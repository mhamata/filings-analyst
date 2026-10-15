"""Apply the alert migration (sql/018) to the work database.

``fa.user_work.schema.apply_work_schema`` applies sql/017 to a separate
work database; this applies sql/018 after it, through the same immutable
ledger (``schema_migrations``, name and checksum), so a database that later
receives the full ledger (``scripts/migrate.py``) skips it.
"""
from __future__ import annotations

import hashlib

from fa.db import _MIGRATION_LEDGER_SQL, SQL_DIR, MigrationDriftError

ALERT_MIGRATIONS = ("018_alerts.sql",)


def apply_alert_schema(connection) -> list[str]:
    """Apply sql/017 (through phase 7's applier) and then sql/018; returns what was applied."""
    from fa.user_work.schema import apply_work_schema

    applied = list(apply_work_schema(connection))
    try:
        connection.execute(_MIGRATION_LEDGER_SQL)
        connection.commit()
        for name in ALERT_MIGRATIONS:
            body = (SQL_DIR / name).read_text(encoding="utf-8")
            checksum = hashlib.sha256(body.encode("utf-8")).hexdigest()
            row = connection.execute("select checksum from schema_migrations where name = %s", (name,)).fetchone()
            if row:
                if row[0] != checksum:
                    raise MigrationDriftError(f"Migration {name} changed after it was applied. "
                                              "Create a new numbered migration instead of editing history.")
                continue
            connection.execute(body)
            connection.execute("insert into schema_migrations (name, checksum) values (%s, %s)", (name, checksum))
            connection.commit()
            applied.append(name)
    except Exception:
        connection.rollback()
        raise
    return applied

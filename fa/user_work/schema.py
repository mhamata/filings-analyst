"""Apply the work-store migrations to the work database (``WORK_DATABASE_URL``).

The work migrations live in ``sql/work/`` (017 research records, 018 alerts),
outside the top-level ``sql/*.sql`` corpus ledger, so the corpus health check
(``fa.operations``) never requires them and a corpus without gate G8 stays
healthy. The work database may be a separate Postgres that holds no corpus, so
only the work migrations run there. They use the same immutable ledger
(``schema_migrations``, name and checksum) as ``fa.db.apply_schema``, so a
database that later receives the full ledger skips them.
"""
from __future__ import annotations

import hashlib

import psycopg

from fa.db import _MIGRATION_LEDGER_SQL, SQL_DIR, MigrationDriftError

WORK_SQL_DIR = SQL_DIR / "work"


def work_migrations() -> list[str]:
    """Every work migration, in name order (sql/work/*.sql)."""
    return sorted(path.name for path in WORK_SQL_DIR.glob("*.sql"))


def apply_work_schema(connection: psycopg.Connection) -> list[str]:
    applied: list[str] = []
    try:
        connection.execute(_MIGRATION_LEDGER_SQL)
        connection.commit()
        for name in work_migrations():
            body = (WORK_SQL_DIR / name).read_text(encoding="utf-8")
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

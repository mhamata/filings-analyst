"""Database connection plus schema bootstrap. Plain psycopg, no ORM.

The pipeline speaks SQL on purpose: hybrid retrieval, canonical-fact picking,
and idempotent ingestion are all clearer as queries you can read than through
an abstraction. pgvector's adapter is registered on every connection so
embedding columns accept and return numpy-friendly vectors.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import psycopg
from pgvector.psycopg import register_vector

from fa.config import settings

SQL_DIR = Path(__file__).resolve().parent.parent / "sql"


class MigrationDriftError(RuntimeError):
    """A checked-in migration changed after it had already been applied."""


_MIGRATION_LEDGER_SQL = """
create table if not exists schema_migrations (
  name       text primary key,
  checksum   text not null,
  applied_at timestamptz not null default now()
)
"""


def connect() -> psycopg.Connection:
    if not settings.database_url:
        raise RuntimeError(
            "DATABASE_URL is not set. Copy .env.example to .env, or start the "
            "local container: docker start filings-analyst-db")
    connection = psycopg.connect(settings.database_url, autocommit=False)
    try:
        register_vector(connection)
    except psycopg.ProgrammingError:
        # First connection to a fresh database: the extension the adapter needs
        # is created by our own schema, so bootstrap it here once.
        connection.rollback()
        connection.execute("create extension if not exists vector")
        connection.commit()
        register_vector(connection)
    return connection


def apply_schema(connection: psycopg.Connection | None = None) -> list[str]:
    """Apply each immutable SQL migration once and verify its checksum.

    Databases created before the ledger existed are safe: the idempotent 001 and
    002 scripts run once more, then become recorded migrations.
    """
    own_connection = connection is None
    conn = connection or connect()
    applied: list[str] = []
    try:
        conn.execute(_MIGRATION_LEDGER_SQL)
        conn.commit()
        for script in sorted(SQL_DIR.glob("*.sql")):
            body = script.read_text(encoding="utf-8")
            checksum = hashlib.sha256(body.encode("utf-8")).hexdigest()
            row = conn.execute(
                "select checksum from schema_migrations where name = %s",
                (script.name,),
            ).fetchone()
            if row:
                if row[0] != checksum:
                    raise MigrationDriftError(
                        f"Migration {script.name} changed after it was applied. "
                        "Create a new numbered migration instead of editing history."
                    )
                continue

            conn.execute(body)
            conn.execute(
                "insert into schema_migrations (name, checksum) values (%s, %s)",
                (script.name, checksum),
            )
            conn.commit()
            applied.append(script.name)
    except Exception:
        conn.rollback()
        raise
    finally:
        if own_connection:
            conn.close()
    return applied


def applied_migrations(connection: psycopg.Connection | None = None) -> list[dict]:
    """Return the migration ledger for health checks and operator tooling."""
    own_connection = connection is None
    conn = connection or connect()
    try:
        rows = conn.execute(
            "select name, checksum, applied_at from schema_migrations order by name"
        ).fetchall()
        return [
            {"name": name, "checksum": checksum, "applied_at": applied_at}
            for name, checksum, applied_at in rows
        ]
    finally:
        if own_connection:
            conn.close()

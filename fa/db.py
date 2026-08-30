"""Database connection plus schema bootstrap. Plain psycopg, no ORM.

The pipeline speaks SQL on purpose: hybrid retrieval, canonical-fact picking,
and idempotent ingestion are all clearer as queries you can read than through
an abstraction. pgvector's adapter is registered on every connection so
embedding columns accept and return numpy-friendly vectors.
"""
from __future__ import annotations

from pathlib import Path

import psycopg
from pgvector.psycopg import register_vector

from fa.config import settings

SQL_DIR = Path(__file__).resolve().parent.parent / "sql"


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
    """Apply every sql/*.sql file in order. Idempotent by construction."""
    own_connection = connection is None
    conn = connection or connect()
    applied = []
    try:
        for script in sorted(SQL_DIR.glob("*.sql")):
            conn.execute(script.read_text())
            applied.append(script.name)
        conn.commit()
    finally:
        if own_connection:
            conn.close()
    return applied

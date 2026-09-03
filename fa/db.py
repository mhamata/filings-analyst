"""Database connection plus schema bootstrap. Plain psycopg, no ORM.

The pipeline speaks SQL on purpose: hybrid retrieval, canonical-fact picking,
and idempotent ingestion are all clearer as queries you can read than through
an abstraction. pgvector's adapter is registered on every connection so
embedding columns accept and return numpy-friendly vectors.
"""
from __future__ import annotations

import atexit
import hashlib
import os
import sys
import threading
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


def _prepare(connection: psycopg.Connection) -> None:
    """Register pgvector on a fresh connection, bootstrapping the extension
    the first time a new database is touched."""
    try:
        register_vector(connection)
    except psycopg.ProgrammingError:
        # First connection to a fresh database: the extension the adapter needs
        # is created by our own schema, so bootstrap it here once.
        connection.rollback()
        connection.execute("create extension if not exists vector")
        connection.commit()
        register_vector(connection)


def _direct_connect() -> psycopg.Connection:
    connection = psycopg.connect(settings.database_url, autocommit=False)
    _prepare(connection)
    return connection


# ---------------------------------------------------------------- pooling --
# Opening a connection to the hosted database costs about a quarter of a
# second (TLS plus pooler authentication) while a query costs a few
# milliseconds. The UI opened a dozen connections per page render, so every
# click paid seconds of handshakes before drawing anything. Connections are
# now pooled per process; call sites keep the connect()/close() shape they
# always had because close() returns the connection to the pool.

_pool = None
_pool_lock = threading.Lock()

# The pool lives on the interpreter, not on this module: Streamlit reloads
# an edited module, and a reloaded module would start a fresh pool while the
# old one kept its connections open. A dev server that had been edited a
# dozen times held every connection the local database allowed.
_POOL_REGISTRY = "_filings_analyst_db_pools"


def _registry() -> dict:
    pools = getattr(sys, _POOL_REGISTRY, None)
    if pools is None:
        pools = {}
        setattr(sys, _POOL_REGISTRY, pools)
    return pools


def _get_pool():
    global _pool
    if _pool is None:
        with _pool_lock:
            if _pool is None:
                _pool = _registry().get(settings.database_url)
            if _pool is None:
                from psycopg_pool import ConnectionPool
                pool = ConnectionPool(
                    settings.database_url,
                    min_size=int(os.environ.get("DB_POOL_MIN", "1")),
                    max_size=int(os.environ.get("DB_POOL_MAX", "8")),
                    max_idle=float(os.environ.get("DB_POOL_MAX_IDLE_SECONDS", "600")),
                    kwargs={"autocommit": False},
                    configure=_prepare,
                    check=ConnectionPool.check_connection,
                    open=True,
                )
                atexit.register(pool.close)
                _registry()[settings.database_url] = pool
                _pool = pool
    return _pool


class PooledConnection:
    """A pooled connection that behaves like psycopg.Connection and returns
    itself to the pool on close() or when its `with` block ends."""

    def __init__(self, pool, connection: psycopg.Connection) -> None:
        self._pool = pool
        self._connection = connection
        self._returned = False

    def __getattr__(self, name: str):
        return getattr(self._connection, name)

    def close(self) -> None:
        if self._returned:
            return
        self._returned = True
        try:
            # A read leaves the connection in a transaction; end it here so the
            # pool does not have to (and does not warn about it).
            try:
                if self._connection.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
                    self._connection.rollback()
            except Exception:
                pass
            self._pool.putconn(self._connection)
        except Exception:
            try:
                self._connection.close()
            except Exception:
                pass

    def __enter__(self) -> "PooledConnection":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        try:
            if exc_type is None:
                self._connection.commit()
            else:
                self._connection.rollback()
        finally:
            self.close()


def connect() -> psycopg.Connection:
    if not settings.database_url:
        raise RuntimeError(
            "DATABASE_URL is not set. Copy .env.example to .env, or start the "
            "local container: docker start filings-analyst-db")
    if os.environ.get("DB_POOL", "1") == "0":
        return _direct_connect()
    pool = _get_pool()
    return PooledConnection(pool, pool.getconn())  # type: ignore[return-value]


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

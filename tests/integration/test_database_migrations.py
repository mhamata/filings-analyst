"""Database contract tests run only against an explicitly disposable database."""
from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import urlparse

import psycopg
import pytest

from fa import db


TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "")
pytestmark = pytest.mark.integration


def _disposable_database_url() -> str:
    if not TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL is not set")
    database_name = urlparse(TEST_DATABASE_URL).path.removeprefix("/")
    if database_name != "filings_analyst_test":
        pytest.fail(
            "Integration migrations require a database named filings_analyst_test; "
            "this prevents accidental writes to a development or production database"
        )
    return TEST_DATABASE_URL


def test_real_migration_ledger_is_complete_and_idempotent() -> None:
    with psycopg.connect(_disposable_database_url()) as connection:
        first_repeat = db.apply_schema(connection)
        second_repeat = db.apply_schema(connection)
        rows = connection.execute(
            "select name, checksum from schema_migrations order by name"
        ).fetchall()

    expected_names = sorted(path.name for path in db.SQL_DIR.glob("*.sql"))
    assert first_repeat in ([], expected_names)
    assert second_repeat == []
    assert [name for name, _checksum in rows] == expected_names
    assert all(len(checksum) == 64 for _name, checksum in rows)


def test_core_tables_extensions_and_constraints_exist() -> None:
    with psycopg.connect(_disposable_database_url()) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "select tablename from pg_tables where schemaname = 'public'"
            ).fetchall()
        }
        extensions = {
            row[0] for row in connection.execute("select extname from pg_extension").fetchall()
        }
        constraints = {
            (table_name, constraint_type)
            for table_name, constraint_type in connection.execute(
                """select conrelid::regclass::text, contype
                   from pg_constraint
                   where connamespace = 'public'::regnamespace"""
            ).fetchall()
        }

    required_tables = {
        "companies",
        "filings",
        "documents",
        "chunks",
        "facts",
        "pr_facts",
        "queries",
        "ratings",
        "schema_migrations",
        "corpus_versions",
        "ingestion_jobs",
    }
    assert required_tables <= tables
    assert "vector" in extensions
    assert ("companies", "p") in constraints
    assert ("filings", "f") in constraints
    assert ("documents", "u") in constraints


def test_vector_column_preserves_the_1536_dimension_contract() -> None:
    with psycopg.connect(_disposable_database_url()) as connection:
        formatted_type = connection.execute(
            """select format_type(atttypid, atttypmod)
               from pg_attribute
               where attrelid = 'chunks'::regclass and attname = 'embedding'"""
        ).fetchone()[0]

    assert formatted_type == "vector(1536)"

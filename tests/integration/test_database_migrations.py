"""Database contract tests run only against an explicitly disposable database."""
from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import urlparse

import psycopg
import pytest

from fa import db
from fa.user_work import schema as work_schema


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
    # The work migrations (sql/work/) share this ledger when `scripts/migrate.py
    # --work` runs on the same database (CI does); apply_schema never applies them.
    work_names = set(work_schema.work_migrations())
    applied_now = set(first_repeat)
    assert first_repeat == [name for name in expected_names if name in applied_now]
    assert second_repeat == []
    assert applied_now.isdisjoint(work_names)
    assert [name for name, _checksum in rows if name not in work_names] == expected_names
    assert {name for name, _checksum in rows} - set(expected_names) <= work_names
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
        "company_tickers",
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


def test_ingestion_integrity_constraints_reject_invalid_rows() -> None:
    with psycopg.connect(_disposable_database_url()) as connection:
        connection.execute(
            "insert into companies (cik, ticker, name) values (42, 'ACME', 'Acme Corp')"
        )
        query_id = connection.execute(
            "insert into queries (question) values ('test') returning id"
        ).fetchone()[0]

        with pytest.raises(psycopg.errors.CheckViolation):
            connection.execute(
                "insert into ratings (query_id, value) values (%s, 0)",
                (query_id,),
            )
        connection.rollback()

        connection.execute(
            "insert into companies (cik, ticker, name) values (42, 'ACME', 'Acme Corp')"
        )
        connection.execute(
            """insert into filings
                   (accession, cik, form, filing_date, primary_doc)
               values ('valid-accession', 42, '10-Q', '2026-01-01', 'valid.htm')"""
        )
        document_id = connection.execute(
            """insert into documents
                   (accession, filename, doc_type, url, char_len)
               values ('valid-accession', 'valid.htm', 'primary',
                       'https://www.sec.gov/valid.htm', 10)
               returning id"""
        ).fetchone()[0]
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            connection.execute(
                """insert into chunks
                       (document_id, accession, cik, form, filing_date, ordinal,
                        parent_start, parent_end, header, content, token_count,
                        embedding)
                   values (%s, 'missing', 42, '10-Q', '2026-01-01', 0,
                           0, 0, 'header', 'content', 1,
                           array_fill(0::real, array[1536])::vector)""",
                (document_id,),
            )
        connection.rollback()

        with pytest.raises(psycopg.errors.CheckViolation):
            connection.execute(
                """insert into session_usage
                       (session_id, window_start, question_count, token_count, cost_usd)
                   values ('test', now(), -1, 0, 0)"""
            )
        connection.rollback()


def test_vector_column_preserves_the_1536_dimension_contract() -> None:
    with psycopg.connect(_disposable_database_url()) as connection:
        formatted_type = connection.execute(
            """select format_type(atttypid, atttypmod)
               from pg_attribute
               where attrelid = 'chunks'::regclass and attname = 'embedding'"""
        ).fetchone()[0]

    assert formatted_type == "vector(1536)"


def test_checkpoint_timestamp_validation_rejects_impossible_calendar_dates() -> None:
    with psycopg.connect(_disposable_database_url()) as connection:
        valid, impossible = connection.execute(
            """select
                 pg_input_is_valid(
                   '2026-08-30T00:00:00Z', 'timestamp with time zone'
                 ),
                 pg_input_is_valid(
                   '2099-02-31T00:00:00Z', 'timestamp with time zone'
                 )"""
        ).fetchone()

    assert (valid, impossible) == (True, False)


def test_session_identifiers_are_normalized_across_queries_and_checkpoints() -> None:
    raw_identifier = "legacy-browser-session"
    with psycopg.connect(_disposable_database_url()) as connection:
        query_identifier = connection.execute(
            """insert into queries (session_id, question)
               values (%s, 'compatibility probe') returning session_id""",
            (raw_identifier,),
        ).fetchone()[0]

        checkpoint_table_exists = connection.execute(
            "select to_regclass('public.checkpoints')"
        ).fetchone()[0]
        if checkpoint_table_exists is None:
            connection.execute(
                """create table checkpoints (
                     thread_id text not null,
                     checkpoint_ns text not null default '',
                     checkpoint_id text not null,
                     parent_checkpoint_id text,
                     type text,
                     checkpoint jsonb not null,
                     metadata jsonb not null default '{}',
                     primary key (thread_id, checkpoint_ns, checkpoint_id)
                   )"""
            )
        else:
            connection.execute(
                "alter table checkpoints disable trigger "
                "checkpoints_normalize_thread_identifier"
            )
        connection.execute(
            """insert into checkpoints
                   (thread_id, checkpoint_ns, checkpoint_id, type,
                    checkpoint, metadata)
               values (%s, '', 'legacy-checkpoint', 'json',
                       '{"v": 1, "ts": "2026-08-30T00:00:00+00:00", "id": "legacy"}',
                       '{}')""",
            (raw_identifier,),
        )
        migration = (db.SQL_DIR / "012_runtime_integrity_and_indexes.sql").read_text(
            encoding="utf-8"
        )
        connection.execute(migration)
        checkpoint_identifier = connection.execute(
            """select thread_id from checkpoints
               where checkpoint_id = 'legacy-checkpoint'"""
        ).fetchone()[0]
        connection.rollback()

    assert query_identifier == checkpoint_identifier
    assert query_identifier.startswith("session:v1:")
    assert len(query_identifier) == len("session:v1:") + 64

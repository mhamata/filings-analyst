"""Freshness storage contract against an explicitly disposable Postgres database."""
from __future__ import annotations

import os
from datetime import datetime, timezone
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
        pytest.fail("freshness integration tests require filings_analyst_test")
    return TEST_DATABASE_URL


def test_acceptance_datetime_round_trips_exactly_after_migration() -> None:
    accepted_at = datetime(2026, 8, 20, 20, 15, 2, 123000, tzinfo=timezone.utc)
    with psycopg.connect(_disposable_database_url()) as connection:
        db.apply_schema(connection)
        connection.execute(
            """insert into companies (cik, ticker, name)
               values (991010, 'FRESH', 'Freshness Test Corp')
               on conflict (cik) do nothing"""
        )
        stored = connection.execute(
            """insert into filings
                   (accession, cik, form, filing_date, acceptance_datetime)
               values ('freshness-test-accession', 991010, '8-K', '2026-08-20', %s)
               on conflict (accession) do update
                 set acceptance_datetime = excluded.acceptance_datetime
               returning acceptance_datetime""",
            (accepted_at,),
        ).fetchone()[0]
        connection.rollback()

    assert stored == accepted_at

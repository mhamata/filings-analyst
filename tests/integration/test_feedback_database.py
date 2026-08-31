"""Feedback constraints against the explicitly disposable database."""
from __future__ import annotations

import os
from urllib.parse import urlparse

import psycopg
import pytest


TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "")
pytestmark = pytest.mark.integration


def _disposable_database_url() -> str:
    if not TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL is not set")
    database_name = urlparse(TEST_DATABASE_URL).path.removeprefix("/")
    if database_name != "filings_analyst_test":
        pytest.fail(
            "Feedback integration tests require a database named "
            "filings_analyst_test"
        )
    return TEST_DATABASE_URL


def _query_id(connection) -> int:
    return int(connection.execute(
        "insert into queries (question) values ('feedback test') returning id"
    ).fetchone()[0])


def test_feedback_reason_and_comment_constraints_accept_only_bounded_detail():
    with psycopg.connect(_disposable_database_url()) as connection:
        query_id = _query_id(connection)
        connection.execute(
            """insert into ratings (query_id, value, reason_code, comment)
               values (%s, -1, 'incorrect', 'The answer used the wrong period.')""",
            (query_id,),
        )

        with pytest.raises(psycopg.errors.CheckViolation):
            connection.execute(
                """insert into ratings (query_id, value, reason_code)
                   values (%s, -1, 'not-a-real-reason')""",
                (query_id,),
            )
        connection.rollback()

    with psycopg.connect(_disposable_database_url()) as connection:
        query_id = _query_id(connection)
        with pytest.raises(psycopg.errors.CheckViolation):
            connection.execute(
                """insert into ratings (query_id, value, comment)
                   values (%s, 1, 'positive ratings must not carry detail')""",
                (query_id,),
            )
        connection.rollback()

    with psycopg.connect(_disposable_database_url()) as connection:
        query_id = _query_id(connection)
        with pytest.raises(psycopg.errors.CheckViolation):
            connection.execute(
                """insert into ratings (query_id, value, comment)
                   values (%s, -1, %s)""",
                (query_id, "x" * 1_001),
            )
        connection.rollback()

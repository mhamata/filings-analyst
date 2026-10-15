"""The work-store contract and the immutability trigger on the disposable Postgres (W1)."""
from __future__ import annotations

import os
import secrets
import sys
from pathlib import Path
from urllib.parse import urlparse

import psycopg
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_user_work_store import StoreContract, record  # noqa: E402

from fa.user_work.models import Limits  # noqa: E402
from fa.user_work.postgres import PostgresWorkStore  # noqa: E402
from fa.user_work.schema import apply_work_schema  # noqa: E402

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "")
pytestmark = pytest.mark.integration


def _disposable_database_url() -> str:
    if not TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL is not set")
    if urlparse(TEST_DATABASE_URL).path.removeprefix("/") != "filings_analyst_test":
        pytest.fail("Work-store integration tests require a database named filings_analyst_test")
    return TEST_DATABASE_URL


@pytest.fixture(scope="module", autouse=True)
def _work_schema():
    with psycopg.connect(_disposable_database_url()) as connection:
        apply_work_schema(connection)


class TestPostgresWorkStore(StoreContract):
    def make_store(self, limits: Limits | None = None):
        return PostgresWorkStore(_disposable_database_url(), limits, pooled=False)

    def test_is_durable(self):
        assert self.make_store().durable is True


@pytest.fixture
def saved():
    store = PostgresWorkStore(_disposable_database_url(), pooled=False)
    owner = store.create_owner(secrets.token_bytes(32))
    store.put_record(owner.owner_id, record("note-1", '{"text":"kept"}'))
    yield owner
    store.delete_owner(owner.owner_id)


def _execute(statement: str, *params) -> None:
    with psycopg.connect(_disposable_database_url()) as connection:
        connection.execute(statement, params)


def test_the_trigger_rejects_an_update(saved):
    with pytest.raises(psycopg.errors.RestrictViolation):
        _execute("update work_records set body = '{}' where owner_id = %s", saved.owner_id)


def test_the_trigger_rejects_a_delete_outside_owner_deletion(saved):
    with pytest.raises(psycopg.errors.RestrictViolation):
        _execute("delete from work_records where owner_id = %s", saved.owner_id)


def test_the_trigger_rejects_deleting_an_owner_without_the_purge_flag(saved):
    with pytest.raises(psycopg.errors.RestrictViolation):
        _execute("delete from work_owners where owner_id = %s", saved.owner_id)


def test_the_trigger_rejects_a_truncate():
    with pytest.raises(psycopg.errors.RestrictViolation):
        _execute("truncate work_records")


def test_the_purge_flag_does_not_outlive_its_transaction(saved):
    with psycopg.connect(_disposable_database_url()) as connection:
        connection.execute("select set_config('fa.work_purge', 'on', true)")
        connection.commit()
        with pytest.raises(psycopg.errors.RestrictViolation):
            connection.execute("delete from work_records where owner_id = %s", (saved.owner_id,))


def test_the_stored_digest_must_describe_the_stored_body(saved):
    with pytest.raises(psycopg.errors.CheckViolation):
        _execute("insert into work_records (owner_id, record_id, kind, schema_version, body, body_sha256, body_chars) "
                 "values (%s, 'forged', 'note_version', 1, '{}', %s, 2)", saved.owner_id, b"\x00" * 32)


def test_a_failed_purge_leaves_every_record_in_place(saved):
    store = PostgresWorkStore(_disposable_database_url(), pooled=False)
    store.put_record(saved.owner_id, record("note-2"))
    with psycopg.connect(_disposable_database_url()) as connection:
        connection.execute("select set_config('fa.work_purge', 'on', true)")
        connection.execute("delete from work_records where owner_id = %s", (saved.owner_id,))
        connection.rollback()
    assert store.usage(saved.owner_id).record_count == 2

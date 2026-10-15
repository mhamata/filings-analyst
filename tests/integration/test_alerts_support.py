"""Shared setup for the alert integration tests (no tests of its own).

Every test gets a fresh Postgres schema in the disposable database
``filings_analyst_test``: sql/017 (the phase 7 owners), sql/018 and the later
work migrations are run inside it (from sql/work/), and the schema is dropped afterwards. The shared ``public`` ledger
is never touched, so these tests do not interfere with the phase 7 suite.
If sql/017 cannot run (it is another builder's file), a minimal
``work_owners`` table with 017's columns stands in, and the test output says so.
"""
from __future__ import annotations

import os
import secrets
import uuid
from pathlib import Path
from urllib.parse import quote, urlparse

import psycopg
import pytest

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "")
SQL_DIR = Path(__file__).resolve().parents[2] / "sql" / "work"

_MINIMAL_OWNERS = """
create table if not exists work_owners (
  owner_id     uuid primary key,
  key_hash     bytea not null unique check (octet_length(key_hash) = 32),
  generation   integer not null default 1 check (generation >= 1),
  created_at   timestamptz not null default now(),
  last_seen_at timestamptz not null default now()
)
"""


def disposable_url() -> str:
    if not TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL is not set")
    if urlparse(TEST_DATABASE_URL).path.removeprefix("/") != "filings_analyst_test":
        pytest.fail("alert integration tests require filings_analyst_test")
    return TEST_DATABASE_URL


def schema_url(base: str, schema: str) -> str:
    separator = "&" if "?" in base else "?"
    return f"{base}{separator}options={quote(f'-csearch_path={schema}')}"


def create_alert_schema(base: str) -> tuple[str, str, bool]:
    """(schema, url, used 017). The caller drops the schema."""
    schema = f"s8_alerts_{secrets.token_hex(6)}"
    url = schema_url(base, schema)
    used_017 = True
    with psycopg.connect(base, autocommit=True) as admin:
        admin.execute(f"create schema {schema}")
    with psycopg.connect(url) as connection:
        try:
            connection.execute((SQL_DIR / "017_user_work.sql").read_text(encoding="utf-8"))
            connection.commit()
        except (OSError, psycopg.Error):
            connection.rollback()
            connection.execute(_MINIMAL_OWNERS)
            connection.commit()
            used_017 = False
        # 018 and every later work migration (019 makes the rule audit append-only).
        for path in sorted(SQL_DIR.glob("*.sql")):
            if path.name > "017_user_work.sql":
                connection.execute(path.read_text(encoding="utf-8"))
                connection.commit()
    return schema, url, used_017


def drop_schema(base: str, schema: str) -> None:
    with psycopg.connect(base, autocommit=True) as admin:
        admin.execute(f"drop schema if exists {schema} cascade")


@pytest.fixture
def alert_db():
    base = disposable_url()
    schema, url, used_017 = create_alert_schema(base)
    if not used_017:
        print("sql/017 did not run; a minimal work_owners table stands in")
    try:
        yield url
    finally:
        drop_schema(base, schema)


def new_owner(connection) -> str:
    owner = str(uuid.uuid4())
    connection.execute("insert into work_owners (owner_id, key_hash) values (%s, %s)",
                       (owner, secrets.token_bytes(32)))
    return owner


def new_rule(connection, owner: str, kind: str, params: dict, *, ticker: str = "WABC", cik: int = 311094,
             effective_from=None) -> str:
    from psycopg.types.json import Jsonb

    rule_id = str(uuid.uuid4())
    connection.execute(
        """insert into alert_rules (rule_id, owner_id, ticker, cik, kind, params, effective_from)
           values (%s, %s, %s, %s, %s, %s, coalesce(%s, now()))""",
        (rule_id, owner, ticker, cik, kind, Jsonb(params), effective_from))
    return rule_id

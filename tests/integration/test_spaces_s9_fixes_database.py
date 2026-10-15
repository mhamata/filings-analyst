"""Regression tests on Postgres for the phase 9 security review fixes (S9-SECURITY-REVIEW F2-F5, F8).

Each test gets a throwaway schema with sql/work/017-021 applied (the ``db`` fixture of
test_spaces_database), and drops it afterwards.
"""
from __future__ import annotations

import threading
import time
import uuid
from types import SimpleNamespace

import psycopg
import pytest
from psycopg.types.json import Jsonb

from fa.alerts import evaluator
from fa.alerts.store import TooMany
from fa.user_work.models import Limits
from fa.user_work.spaces import DELETE_SPACE_CONFIRMATION, SpaceLimits, Spaces, remove_owner
from fa.user_work.spaces_postgres import PostgresSpaceTx
from test_spaces_database import code_of, db, new_owner, save, share  # noqa: F401  (db is a fixture)

pytestmark = pytest.mark.integration


# ---------------------------------------------------------------- F3 --

def test_deleting_spaces_does_not_reset_the_daily_creation_limit(db):
    spaces = db.work.spaces
    spaces.limits = SpaceLimits(spaces_per_owner_per_day=3)
    admin = new_owner(db)
    for number in range(3):
        space_id = spaces.create(admin, f"Desk {number}", "Ada")["space_id"]
        spaces.delete(admin, space_id)
    assert code_of(lambda: spaces.create(admin, "Desk 4", "Ada")) == "space_limit"


def test_the_creation_log_goes_with_the_research_account(db):
    admin = new_owner(db)
    db.work.spaces.create(admin, "Desk", "Ada")
    db.work.delete_owner(admin)
    with psycopg.connect(db.url) as connection:
        assert connection.execute("select count(*) from space_creations where owner_id = %s",
                                  (admin,)).fetchone()[0] == 0

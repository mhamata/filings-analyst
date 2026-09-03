"""The connection pool survives a module reload."""
import importlib
import sys

import pytest

from fa import db


def test_a_reloaded_db_module_reuses_the_process_pool(monkeypatch):
    if not db.settings.database_url:
        pytest.skip("no database configured")
    first = db._get_pool()
    registry = getattr(sys, db._POOL_REGISTRY)
    assert registry[db.settings.database_url] is first
    reloaded = importlib.reload(db)
    try:
        assert reloaded._pool is None                      # the module forgot
        assert reloaded._get_pool() is first               # the interpreter did not
    finally:
        importlib.reload(db)

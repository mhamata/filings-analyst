from __future__ import annotations

from dataclasses import dataclass

import pytest

from fa import db


@dataclass
class _Result:
    row: tuple | None = None

    def fetchone(self):
        return self.row


class _MigrationConnection:
    def __init__(self):
        self.ledger: dict[str, str] = {}
        self.executed_bodies: list[str] = []
        self.commits = 0
        self.rollbacks = 0

    def execute(self, statement, params=None):
        normalized = " ".join(str(statement).split()).lower()
        if normalized.startswith("select checksum from schema_migrations"):
            checksum = self.ledger.get(params[0])
            return _Result((checksum,) if checksum else None)
        if normalized.startswith("insert into schema_migrations"):
            self.ledger[params[0]] = params[1]
            return _Result()
        if not normalized.startswith("create table if not exists schema_migrations"):
            self.executed_bodies.append(str(statement))
        return _Result()

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


def test_apply_schema_records_each_migration_and_skips_it_on_the_next_run(
    tmp_path, monkeypatch
):
    (tmp_path / "001_first.sql").write_text("select 1;", encoding="utf-8")
    (tmp_path / "002_second.sql").write_text("select 2;", encoding="utf-8")
    monkeypatch.setattr(db, "SQL_DIR", tmp_path)
    connection = _MigrationConnection()

    first = db.apply_schema(connection)
    second = db.apply_schema(connection)

    assert first == ["001_first.sql", "002_second.sql"]
    assert second == []
    assert connection.executed_bodies == ["select 1;", "select 2;"]


def test_apply_schema_rejects_a_changed_migration(tmp_path, monkeypatch):
    migration = tmp_path / "001_first.sql"
    migration.write_text("select 1;", encoding="utf-8")
    monkeypatch.setattr(db, "SQL_DIR", tmp_path)
    connection = _MigrationConnection()
    db.apply_schema(connection)
    migration.write_text("select 999;", encoding="utf-8")

    with pytest.raises(db.MigrationDriftError, match="changed after it was applied"):
        db.apply_schema(connection)

    assert connection.rollbacks == 1


def test_claimable_index_migration_includes_skipped_earnings_retries():
    migration = (db.SQL_DIR / "013_retryable_skipped_earnings.sql").read_text(
        encoding="utf-8"
    )
    normalized = " ".join(migration.lower().split())

    assert "drop index if exists filings_claimable" in normalized
    assert "or (status = 'skipped' and form = '8-k')" in normalized


def test_live_recovery_job_index_prevents_duplicate_company_work():
    migration = (db.SQL_DIR / "014_unique_live_filing_recovery.sql").read_text(
        encoding="utf-8"
    )
    normalized = " ".join(migration.lower().split())

    assert "add column if not exists recovery_reactivations" in normalized
    assert "check (recovery_reactivations between 0 and 1)" in normalized
    assert "create unique index" in normalized
    assert "on ingestion_jobs (cik)" in normalized
    assert "status in ('queued', 'retry_wait', 'running')" in normalized
    assert "idempotency_key like 'watcher:ticker-recovery:%'" in normalized

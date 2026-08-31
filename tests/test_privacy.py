from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from fa import privacy


@dataclass
class _Result:
    rows: list[tuple] = field(default_factory=list)

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return self.rows


class _RetentionConnection:
    def __init__(
        self,
        *,
        query_count: int = 0,
        checkpoint_tables: tuple[object | None, object | None, object | None] = (
            None,
            None,
            None,
        ),
        preview: tuple[int, int, int, int] = (0, 0, 0, 0),
        returned_batches: list[int] | None = None,
    ):
        self.query_count = query_count
        self.checkpoint_tables = checkpoint_tables
        self.preview = preview
        self.returned_batches = list(returned_batches or [])
        self.executions: list[tuple[str, tuple | None]] = []
        self.commits = 0
        self.rollbacks = 0
        self.closed = False

    def execute(self, statement, params=None):
        sql = " ".join(str(statement).split()).lower()
        normalized_params = tuple(params) if params is not None else None
        self.executions.append((sql, normalized_params))
        if sql.startswith("select count(*) from queries"):
            return _Result([(self.query_count,)])
        if "to_regclass('public.checkpoints')" in sql:
            return _Result([self.checkpoint_tables])
        if "select (select count(*) from expired_threads)" in sql:
            return _Result([self.preview])
        if sql.startswith("with candidates as") or "delete from checkpoint" in sql:
            count = self.returned_batches.pop(0)
            return _Result([(index,) for index in range(count)])
        raise AssertionError(f"unexpected SQL: {sql}")

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        self.closed = True


class _FailingRetentionConnection(_RetentionConnection):
    def execute(self, statement, params=None):
        sql = " ".join(str(statement).split()).lower()
        if "to_regclass('public.checkpoints')" in sql:
            raise RuntimeError("checkpoint cleanup failed")
        return super().execute(statement, params)


def test_stable_session_identifier_is_deterministic_and_hides_browser_id():
    browser_id = "browser-conversation-123"

    first = privacy.stable_session_identifier(browser_id)
    second = privacy.stable_session_identifier(browser_id)

    assert first == second
    assert browser_id not in first
    assert first.startswith("session:v1:")
    assert len(first.removeprefix("session:v1:")) == 64


def test_distinct_session_identifiers_do_not_collide():
    assert privacy.stable_session_identifier("first") != (
        privacy.stable_session_identifier("second")
    )


def test_policy_reads_conservative_environment_defaults(monkeypatch):
    for name in (
        "QUERY_CONTENT_RETENTION_DAYS",
        "CHECKPOINT_RETENTION_DAYS",
        "RETENTION_BATCH_SIZE",
    ):
        monkeypatch.delenv(name, raising=False)

    policy = privacy.RetentionPolicy.from_environment()

    assert policy == privacy.RetentionPolicy(
        query_content_days=30,
        checkpoint_days=30,
        batch_size=250,
    )


def test_policy_rejects_unbounded_or_invalid_values(monkeypatch):
    with pytest.raises(ValueError, match="batch_size must be between"):
        privacy.RetentionPolicy(batch_size=5_001)

    monkeypatch.setenv("QUERY_CONTENT_RETENTION_DAYS", "never")
    with pytest.raises(ValueError, match="must be a positive integer"):
        privacy.RetentionPolicy.from_environment()


def test_dry_run_reports_content_without_mutating_rows():
    connection = _RetentionConnection(
        query_count=17,
        checkpoint_tables=("checkpoints", "checkpoint_blobs", "checkpoint_writes"),
        preview=(2, 12, 24, 8),
    )

    result = privacy.run_retention(
        privacy.RetentionPolicy(batch_size=10),
        dry_run=True,
        connect=lambda: connection,
    )

    assert result == privacy.RetentionResult(
        dry_run=True,
        query_rows=17,
        checkpoint_threads=2,
        checkpoint_rows=12,
        checkpoint_blob_rows=24,
        checkpoint_write_rows=8,
    )
    assert connection.commits == 0
    assert connection.rollbacks == 1
    assert all("update queries" not in sql for sql, _params in connection.executions)
    assert all("delete from" not in sql for sql, _params in connection.executions)
    assert connection.closed is True


def test_apply_redacts_and_deletes_only_one_bounded_batch_per_table():
    connection = _RetentionConnection(
        checkpoint_tables=("checkpoints", "checkpoint_blobs", "checkpoint_writes"),
        # Query redaction, writes, blobs, then checkpoint rows.
        returned_batches=[5, 4, 3, 2],
    )
    policy = privacy.RetentionPolicy(
        query_content_days=14,
        checkpoint_days=7,
        batch_size=5,
    )

    result = privacy.run_retention(
        policy,
        dry_run=False,
        connect=lambda: connection,
    )

    assert result == privacy.RetentionResult(
        dry_run=False,
        query_rows=5,
        checkpoint_threads=4,
        checkpoint_rows=2,
        checkpoint_blob_rows=3,
        checkpoint_write_rows=4,
    )
    assert connection.commits == 1
    assert connection.rollbacks == 0
    mutating = [
        (sql, params)
        for sql, params in connection.executions
        if sql.startswith("with candidates as") or "delete from checkpoint" in sql
    ]
    assert mutating[0][1] == (
        14,
        5,
        "[content removed by retention policy]",
    )
    assert "update ratings set comment = null" in mutating[0][0]
    assert all(params is not None and 5 in params for _sql, params in mutating)
    assert "not exists (select 1 from checkpoint_blobs" in mutating[-1][0]
    assert "not exists (select 1 from checkpoint_writes" in mutating[-1][0]


def test_apply_safely_skips_checkpoint_cleanup_before_langgraph_setup():
    connection = _RetentionConnection(returned_batches=[2])

    result = privacy.run_retention(dry_run=False, connect=lambda: connection)

    assert result.query_rows == 2
    assert result.checkpoint_rows == 0
    assert connection.commits == 1


def test_apply_rolls_back_every_mutation_when_checkpoint_cleanup_fails():
    connection = _FailingRetentionConnection(returned_batches=[2])

    with pytest.raises(RuntimeError, match="checkpoint cleanup failed"):
        privacy.run_retention(dry_run=False, connect=lambda: connection)

    assert connection.commits == 0
    assert connection.rollbacks == 1
    assert connection.closed is True


def test_retention_migration_adds_redaction_state_and_due_index():
    migration = (privacy.db.SQL_DIR / "007_privacy_retention.sql").read_text(
        encoding="utf-8"
    )

    assert "content_redacted_at timestamptz" in migration
    assert "sha256(" in migration
    assert "alter column session_id set not null" in migration
    assert "queries_session_identifier_format" in migration
    assert "queries_redacted_content_cleared" in migration
    assert "where content_redacted_at is null" in migration


def test_checkpoint_retention_never_casts_untrusted_json_timestamps():
    sql = privacy._checkpoint_preview_sql(blobs_exist=True, writes_exist=True)

    assert "(checkpoint ->> 'ts')::timestamptz" not in sql
    assert "pg_input_is_valid" in sql
    assert "timestamp with time zone" in sql
    assert "else '0001-01-01T00:00:00'" in sql
    assert "at time zone 'UTC'" in sql

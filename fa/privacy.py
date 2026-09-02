"""Privacy identifiers and bounded retention cleanup.

Query telemetry keeps useful operational metadata, but raw questions, answers,
and citations are removed after a configurable interval. LangGraph checkpoint
rows are deleted for conversations whose newest checkpoint is past its own
interval. The command-line entry point previews changes unless ``--apply`` is
explicitly provided.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from dataclasses import asdict, dataclass
from typing import Callable

from fa import db


_SESSION_IDENTIFIER_DOMAIN = b"filings-analyst/session/v1\0"
_REDACTED_QUESTION = "[content removed by retention policy]"
_MAX_BATCH_SIZE = 5_000


def stable_session_identifier(session_id: str) -> str:
    """Return a stable, nonreversible identifier without retaining the input.

    Browser conversation IDs are random UUIDs. Domain-separated SHA-256 keeps
    joins for one conversation possible without storing that browser ID.
    """
    raw_identifier = session_id or "default"
    digest = hashlib.sha256(
        _SESSION_IDENTIFIER_DOMAIN
        + raw_identifier.encode("utf-8", errors="surrogatepass")
    ).hexdigest()
    return f"session:v1:{digest}"


def _positive_environment_integer(name: str, default: int) -> int:
    raw_value = os.environ.get(name)
    if raw_value is None or not raw_value.strip():
        return default
    try:
        value = int(raw_value)
    except ValueError as error:
        raise ValueError(f"{name} must be a positive integer") from error
    if value < 1:
        raise ValueError(f"{name} must be a positive integer")
    return value


@dataclass(frozen=True)
class RetentionPolicy:
    """Retention intervals and the maximum rows touched per table and run."""

    query_content_days: int = 30
    checkpoint_days: int = 30
    batch_size: int = 250

    def __post_init__(self) -> None:
        if self.query_content_days < 1:
            raise ValueError("query_content_days must be at least 1")
        if self.checkpoint_days < 1:
            raise ValueError("checkpoint_days must be at least 1")
        if not 1 <= self.batch_size <= _MAX_BATCH_SIZE:
            raise ValueError(
                f"batch_size must be between 1 and {_MAX_BATCH_SIZE}"
            )

    @classmethod
    def from_environment(cls) -> "RetentionPolicy":
        return cls(
            query_content_days=_positive_environment_integer(
                "QUERY_CONTENT_RETENTION_DAYS", 30
            ),
            checkpoint_days=_positive_environment_integer(
                "CHECKPOINT_RETENTION_DAYS", 30
            ),
            batch_size=_positive_environment_integer("RETENTION_BATCH_SIZE", 250),
        )


@dataclass(frozen=True)
class RetentionResult:
    dry_run: bool
    query_rows: int = 0
    checkpoint_threads: int = 0
    checkpoint_rows: int = 0
    checkpoint_blob_rows: int = 0
    checkpoint_write_rows: int = 0

    def as_dict(self) -> dict[str, bool | int]:
        return asdict(self)


_QUERY_PREVIEW_SQL = """
select count(*)
from queries
where content_redacted_at is null
  and created_at < now() - make_interval(days => %s)
"""

_QUERY_REDACTION_SQL = """
with candidates as (
  select id
  from queries
  where content_redacted_at is null
    and created_at < now() - make_interval(days => %s)
  order by created_at, id
  limit %s
  for update skip locked
), cleared_feedback as (
  update ratings
  set comment = null
  where query_id in (select id from candidates)
    and comment is not null
  returning query_id
), cleared_events as (
  update rule_events
  set sentence = null, token = null, reason = null, evidence = null
  where query_id in (select id from candidates)
    and (sentence is not null or evidence is not null)
  returning query_id
)
update queries as query_log
set question = %s,
    answer = null,
    citations = '[]'::jsonb,
    content_redacted_at = now()
from candidates
where query_log.id = candidates.id
returning query_log.id
"""

_CHECKPOINT_TABLES_SQL = """
select to_regclass('public.checkpoints'),
       to_regclass('public.checkpoint_blobs'),
       to_regclass('public.checkpoint_writes')
"""

_EXPIRED_THREADS_CTE = """
expired_threads as (
  select thread_id
  from checkpoints
  group by thread_id
  having max(
           case
             when jsonb_typeof(checkpoint -> 'ts') = 'string'
              and checkpoint ->> 'ts' ~
                    '^\\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\\d|3[01])T'
                    '([01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d'
                    '(\\.\\d+)?(Z|\\+00:00)$'
              and pg_input_is_valid(
                    checkpoint ->> 'ts', 'timestamp with time zone'
                  )
               then left(checkpoint ->> 'ts', 19)
             else '0001-01-01T00:00:00'
           end
         ) < to_char(
           (now() at time zone 'UTC') - make_interval(days => %s),
           'YYYY-MM-DD"T"HH24:MI:SS'
         )
)
"""


def _checkpoint_preview_sql(
    *, blobs_exist: bool, writes_exist: bool
) -> str:
    blob_count = (
        "(select count(*) from checkpoint_blobs as blobs "
        "join expired_threads using (thread_id))"
        if blobs_exist
        else "0::bigint"
    )
    write_count = (
        "(select count(*) from checkpoint_writes as writes "
        "join expired_threads using (thread_id))"
        if writes_exist
        else "0::bigint"
    )
    return f"""
with {_EXPIRED_THREADS_CTE}
select (select count(*) from expired_threads),
       (select count(*) from checkpoints as checkpoints_table
          join expired_threads using (thread_id)),
       {blob_count},
       {write_count}
"""


def _checkpoint_delete_sql(table_name: str) -> str:
    allowed_tables = {"checkpoint_blobs", "checkpoint_writes"}
    if table_name not in allowed_tables:
        raise ValueError(f"unsupported checkpoint table: {table_name}")
    return f"""
with {_EXPIRED_THREADS_CTE},
bounded_threads as (
  select thread_id from expired_threads order by thread_id limit %s
),
victims as (
  select stored.ctid
  from {table_name} as stored
  join bounded_threads using (thread_id)
  order by stored.thread_id, stored.ctid
  limit %s
  for update of stored skip locked
)
delete from {table_name} as stored
using victims
where stored.ctid = victims.ctid
returning stored.thread_id
"""


def _checkpoint_rows_delete_sql(
    *, blobs_exist: bool, writes_exist: bool
) -> str:
    cleared_conditions: list[str] = []
    if blobs_exist:
        cleared_conditions.append(
            "not exists (select 1 from checkpoint_blobs as blobs "
            "where blobs.thread_id = expired_threads.thread_id)"
        )
    if writes_exist:
        cleared_conditions.append(
            "not exists (select 1 from checkpoint_writes as writes "
            "where writes.thread_id = expired_threads.thread_id)"
        )
    where_clause = " and ".join(cleared_conditions) or "true"
    return f"""
with {_EXPIRED_THREADS_CTE},
cleared_threads as (
  select thread_id
  from expired_threads
  where {where_clause}
  order by thread_id
  limit %s
),
victims as (
  select stored.ctid
  from checkpoints as stored
  join cleared_threads using (thread_id)
  order by stored.thread_id, stored.checkpoint_id
  limit %s
  for update of stored skip locked
)
delete from checkpoints as stored
using victims
where stored.ctid = victims.ctid
returning stored.thread_id
"""


def _returned_row_count(cursor) -> int:
    return len(cursor.fetchall())


def _returned_thread_ids(cursor) -> list[str]:
    return [str(row[0]) for row in cursor.fetchall()]


def run_retention(
    policy: RetentionPolicy | None = None,
    *,
    dry_run: bool = True,
    connect: Callable = db.connect,
) -> RetentionResult:
    """Preview or execute one bounded privacy-retention batch.

    Checkpoint tables are installed lazily by LangGraph, so a deployment that
    has not answered a live question yet safely reports zero checkpoint rows.
    """
    effective_policy = policy or RetentionPolicy.from_environment()
    connection = connect()
    try:
        if dry_run:
            query_rows = int(
                connection.execute(
                    _QUERY_PREVIEW_SQL,
                    (effective_policy.query_content_days,),
                ).fetchone()[0]
            )
        else:
            query_rows = _returned_row_count(
                connection.execute(
                    _QUERY_REDACTION_SQL,
                    (
                        effective_policy.query_content_days,
                        effective_policy.batch_size,
                        _REDACTED_QUESTION,
                    ),
                )
            )

        table_row = connection.execute(_CHECKPOINT_TABLES_SQL).fetchone()
        checkpoints_exist, blobs_exist, writes_exist = (
            bool(table_row[0]),
            bool(table_row[1]),
            bool(table_row[2]),
        )
        if not checkpoints_exist:
            if dry_run:
                connection.rollback()
            else:
                connection.commit()
            return RetentionResult(dry_run=dry_run, query_rows=query_rows)

        if dry_run:
            preview = connection.execute(
                _checkpoint_preview_sql(
                    blobs_exist=blobs_exist, writes_exist=writes_exist
                ),
                (effective_policy.checkpoint_days,),
            ).fetchone()
            connection.rollback()
            return RetentionResult(
                dry_run=True,
                query_rows=query_rows,
                checkpoint_threads=int(preview[0]),
                checkpoint_rows=int(preview[1]),
                checkpoint_blob_rows=int(preview[2]),
                checkpoint_write_rows=int(preview[3]),
            )

        deleted_write_threads: list[str] = []
        if writes_exist:
            deleted_write_threads = _returned_thread_ids(
                connection.execute(
                    _checkpoint_delete_sql("checkpoint_writes"),
                    (
                        effective_policy.checkpoint_days,
                        effective_policy.batch_size,
                        effective_policy.batch_size,
                    ),
                )
            )
        deleted_blob_threads: list[str] = []
        if blobs_exist:
            deleted_blob_threads = _returned_thread_ids(
                connection.execute(
                    _checkpoint_delete_sql("checkpoint_blobs"),
                    (
                        effective_policy.checkpoint_days,
                        effective_policy.batch_size,
                        effective_policy.batch_size,
                    ),
                )
            )
        deleted_checkpoint_threads = _returned_thread_ids(
            connection.execute(
                _checkpoint_rows_delete_sql(
                    blobs_exist=blobs_exist, writes_exist=writes_exist
                ),
                (
                    effective_policy.checkpoint_days,
                    effective_policy.batch_size,
                    effective_policy.batch_size,
                ),
            )
        )
        connection.commit()
        touched_threads = set(
            deleted_write_threads
            + deleted_blob_threads
            + deleted_checkpoint_threads
        )
        return RetentionResult(
            dry_run=False,
            query_rows=query_rows,
            checkpoint_threads=len(touched_threads),
            checkpoint_rows=len(deleted_checkpoint_threads),
            checkpoint_blob_rows=len(deleted_blob_threads),
            checkpoint_write_rows=len(deleted_write_threads),
        )
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def main() -> None:
    environment_policy = RetentionPolicy.from_environment()
    parser = argparse.ArgumentParser(
        description="Preview or apply Filings Analyst privacy retention"
    )
    parser.add_argument("command", choices=["cleanup"])
    parser.add_argument(
        "--apply",
        action="store_true",
        help="apply one bounded batch; without this flag only preview changes",
    )
    parser.add_argument(
        "--query-days", type=int, default=environment_policy.query_content_days
    )
    parser.add_argument(
        "--checkpoint-days", type=int, default=environment_policy.checkpoint_days
    )
    parser.add_argument("--batch-size", type=int, default=environment_policy.batch_size)
    args = parser.parse_args()
    result = run_retention(
        RetentionPolicy(
            query_content_days=args.query_days,
            checkpoint_days=args.checkpoint_days,
            batch_size=args.batch_size,
        ),
        dry_run=not args.apply,
    )
    print(json.dumps(result.as_dict(), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()

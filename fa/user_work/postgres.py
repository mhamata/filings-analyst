"""The durable work store on Postgres (``WORK_DATABASE_URL``, else ``DATABASE_URL``).

Every write runs in one transaction that first locks the owner's row, so the
quota check and the insert cannot interleave with another write for the same
owner. The table's trigger (sql/work/017_user_work.sql) rejects UPDATE, and DELETE
outside :meth:`PostgresWorkStore.delete_owner`, which is the only purge path.
"""
from __future__ import annotations

import atexit
import threading
import time
import uuid
from contextlib import contextmanager
from typing import Iterator

import psycopg

from fa.user_work.models import (Limits, Owner, OwnerNotFound, PutResult, RecordConflict, RecordInput,
                                 RecordMeta, RecordNotFound, RecordPage, RecordQuery, StoredRecord, Usage,
                                 validate_record)
from fa.user_work.spaces import Spaces, remove_owner
from fa.user_work.spaces_postgres import PostgresSpaceTx
from fa.user_work.store import _utc, check_quota, same_metadata

_META_COLUMNS = """
  r.record_id, r.kind, r.subject, r.lineage_id, r.parent_ids, r.schema_version,
  r.client_created_at, r.created_at, r.body_sha256, r.body_chars,
  not exists (select 1 from work_records c where c.owner_id = r.owner_id
              and c.kind <> 'tombstone' and c.parent_ids @> array[r.record_id]) as is_head,
  exists (select 1 from work_records t where t.owner_id = r.owner_id
          and t.kind = 'tombstone' and t.parent_ids @> array[r.record_id]) as withdrawn
"""


def _meta(row: tuple) -> RecordMeta:
    (record_id, kind, subject, lineage_id, parent_ids, schema_version, client_created_at,
     created_at, sha256, chars, is_head, withdrawn) = row[:12]
    return RecordMeta(record_id=record_id, kind=kind, subject=subject, lineage_id=lineage_id,
                      parent_ids=tuple(parent_ids or ()), schema_version=schema_version,
                      client_created_at=client_created_at, created_at=created_at, sha256=bytes(sha256),
                      chars=chars, is_head=is_head, withdrawn=withdrawn)


def _owner(row: tuple | None) -> Owner | None:
    if row is None:
        return None
    return Owner(owner_id=row[0], generation=row[1], created_at=row[2])


DELETE_ATTEMPTS = 3


class PostgresWorkStore:
    durable = True

    def __init__(self, conninfo: str, limits: Limits | None = None, *, pooled: bool = True) -> None:
        if not conninfo:
            raise RuntimeError("WORK_DATABASE_URL (or DATABASE_URL) is required for the work store.")
        self.limits = limits or Limits()
        self._conninfo = conninfo
        self._pooled = pooled
        self._pool = None
        self._pool_lock = threading.Lock()
        self.spaces = Spaces(self._space_transaction, owner_limits=self.limits)

    @contextmanager
    def _space_transaction(self) -> Iterator[PostgresSpaceTx]:
        """One space operation = one transaction (PHASE-9-SPEC D9.4)."""
        with self._connection() as connection:
            yield PostgresSpaceTx(connection)

    @contextmanager
    def _connection(self) -> Iterator[psycopg.Connection]:
        """One transaction: committed when the block ends, rolled back on error."""
        if not self._pooled:
            with psycopg.connect(self._conninfo) as connection:
                yield connection
            return
        with self._get_pool().connection() as connection:
            yield connection

    def _get_pool(self):
        with self._pool_lock:
            if self._pool is None:
                from psycopg_pool import ConnectionPool
                self._pool = ConnectionPool(self._conninfo, min_size=1, max_size=4, open=True,
                                            check=ConnectionPool.check_connection)
                atexit.register(self._pool.close)
            return self._pool

    # ------------------------------------------------------------ owners --
    def create_owner(self, key_hash: bytes) -> Owner:
        with self._connection() as connection:
            row = connection.execute(
                "insert into work_owners (owner_id, key_hash) values (%s, %s) "
                "returning owner_id, generation, created_at", (uuid.uuid4(), key_hash)).fetchone()
        return _owner(row)  # type: ignore[return-value]

    def owner(self, owner_id: uuid.UUID) -> Owner | None:
        with self._connection() as connection:
            return _owner(connection.execute(
                "select owner_id, generation, created_at from work_owners where owner_id = %s",
                (owner_id,)).fetchone())

    def owner_by_key_hash(self, key_hash: bytes) -> Owner | None:
        """The owner holding this key hash; linking a device counts as being seen."""
        with self._connection() as connection:
            return _owner(connection.execute(
                "update work_owners set last_seen_at = now() where key_hash = %s "
                "returning owner_id, generation, created_at", (key_hash,)).fetchone())

    def rotate_key(self, owner_id: uuid.UUID, key_hash: bytes, *, sign_out_other_devices: bool) -> Owner:
        with self._connection() as connection:
            row = connection.execute(
                "update work_owners set key_hash = %s, last_seen_at = now(), "
                "generation = generation + case when %s then 1 else 0 end "
                "where owner_id = %s returning owner_id, generation, created_at",
                (key_hash, sign_out_other_devices, owner_id)).fetchone()
        if row is None:
            raise OwnerNotFound("No research account.")
        return _owner(row)  # type: ignore[return-value]

    def delete_owner(self, owner_id: uuid.UUID) -> int:
        """The only purge path: the flag is local to this one transaction.

        It is set before anything is removed, even for an owner with no
        records, because sql/work/019 lets the cascade into alert_rules and
        alert_rule_changes (and the work_owners delete itself) run only under it.
        Space memberships end first (PHASE-9-SPEC D9.6).

        S9 F5: the alert evaluator's fan-out insert can lock the space and owner rows in the
        opposite order, so Postgres may pick this transaction as a deadlock victim. It is then
        rolled back whole and run again; nothing is half-deleted."""
        for attempt in range(1, DELETE_ATTEMPTS + 1):
            try:
                return self._delete_owner_once(owner_id)
            except (psycopg.errors.DeadlockDetected, psycopg.errors.SerializationFailure):
                if attempt == DELETE_ATTEMPTS:
                    raise
                time.sleep(0.05 * attempt)
        raise AssertionError("unreachable")

    def _delete_owner_once(self, owner_id: uuid.UUID) -> int:
        with self._connection() as connection:
            connection.execute("select set_config('fa.work_purge', 'on', true)")
            # D9.6: end this owner's memberships (purging spaces it was the only
            # active member of) before its records and its row go.
            remove_owner(PostgresSpaceTx(connection), owner_id)
            removed = connection.execute("delete from work_records where owner_id = %s", (owner_id,)).rowcount
            gone = connection.execute("delete from work_owners where owner_id = %s", (owner_id,)).rowcount
            if not gone:
                raise OwnerNotFound("No research account.")
        return removed

    def usage(self, owner_id: uuid.UUID) -> Usage:
        with self._connection() as connection:
            return self._usage(connection, owner_id)

    @staticmethod
    def _usage(connection: psycopg.Connection, owner_id: uuid.UUID) -> Usage:
        count, chars = connection.execute(
            "select count(*), coalesce(sum(body_chars), 0) from work_records where owner_id = %s",
            (owner_id,)).fetchone()  # type: ignore[misc]
        return Usage(record_count=int(count), stored_chars=int(chars))

    # ----------------------------------------------------------- records --
    def put_record(self, owner_id: uuid.UUID, record: RecordInput) -> PutResult:
        validate_record(record, self.limits)
        with self._connection() as connection:
            if connection.execute("select 1 from work_owners where owner_id = %s for update",
                                  (owner_id,)).fetchone() is None:
                raise OwnerNotFound("No research account.")
            existing = connection.execute(
                "select body_sha256, body_chars from work_records where owner_id = %s and record_id = %s",
                (owner_id, record.record_id)).fetchone()
            if existing is not None:
                meta = self._get_meta(connection, owner_id, record.record_id)
                if (bytes(existing[0]) != record.sha256 or existing[1] != record.chars
                        or not same_metadata(meta, record)):
                    raise RecordConflict("A different record is already saved under this id.")
                return PutResult(meta=meta, status="existing")
            check_quota(self._usage(connection, owner_id), record, self.limits)
            connection.execute(
                "insert into work_records (owner_id, record_id, kind, subject, lineage_id, parent_ids, "
                "schema_version, client_created_at, body, body_sha256, body_chars) "
                "values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (owner_id, record.record_id, record.kind, record.subject, record.lineage_id,
                 list(record.parent_ids), record.schema_version, _utc(record.client_created_at),
                 record.body, record.sha256, record.chars))
            return PutResult(meta=self._get_meta(connection, owner_id, record.record_id), status="created")

    @staticmethod
    def _get_meta(connection: psycopg.Connection, owner_id: uuid.UUID, record_id: str) -> RecordMeta:
        row = connection.execute(f"select {_META_COLUMNS} from work_records r "
                                 "where r.owner_id = %s and r.record_id = %s", (owner_id, record_id)).fetchone()
        if row is None:
            raise RecordNotFound("Record not found.")
        return _meta(row)

    def get_record(self, owner_id: uuid.UUID, record_id: str) -> StoredRecord:
        with self._connection() as connection:
            row = connection.execute(f"select {_META_COLUMNS}, r.body from work_records r "
                                     "where r.owner_id = %s and r.record_id = %s", (owner_id, record_id)).fetchone()
        if row is None:
            raise RecordNotFound("Record not found.")
        return StoredRecord(meta=_meta(row), body=row[12])

    def list_records(self, owner_id: uuid.UUID, query: RecordQuery) -> RecordPage:
        clauses, params = ["r.owner_id = %s"], [owner_id]
        for column, value in (("kind", query.kind), ("subject", query.subject), ("lineage_id", query.lineage_id)):
            if value is not None:
                clauses.append(f"r.{column} = %s")
                params.append(value)
        if query.after is not None:
            clauses.append("(r.created_at, r.record_id) < (%s, %s)")
            params.extend(query.after)
        sql = (f"select * from (select {_META_COLUMNS} from work_records r where {' and '.join(clauses)}) listed "
               f"{'' if query.include_withdrawn else 'where not withdrawn '}"
               "order by created_at desc, record_id desc limit %s")
        with self._connection() as connection:
            rows = connection.execute(sql, (*params, query.limit + 1)).fetchall()
        records = [_meta(row) for row in rows[:query.limit]]
        more = len(rows) > query.limit
        return RecordPage(records=records,
                          next_after=(records[-1].created_at, records[-1].record_id) if more and records else None)

    def records_in_lineages(self, owner_id: uuid.UUID, kind: str, lineage_ids: list[str]) -> list[StoredRecord]:
        with self._connection() as connection:
            rows = connection.execute(f"select {_META_COLUMNS}, r.body from work_records r "
                                      "where r.owner_id = %s and r.kind = %s and r.lineage_id = any(%s)",
                                      (owner_id, kind, list(lineage_ids))).fetchall()
        return [StoredRecord(meta=_meta(row), body=row[12]) for row in rows]

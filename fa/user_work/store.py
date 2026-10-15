"""The work store contract and its in-memory implementation.

Both stores keep the same promises (one contract test suite runs against
each): records are immutable, a retry with the same bytes and metadata is
idempotent, different bytes or metadata under an existing id are a conflict, another owner's record
does not exist, and deleting an owner removes everything it holds at once.
The memory store serves ``APP_MODE=demo``; it is not durable.
"""
from __future__ import annotations

import threading
import uuid
from dataclasses import replace
from datetime import datetime, timezone
from typing import Protocol

from fa.user_work.models import (Limits, Owner, OwnerNotFound, PutResult, QuotaExceeded, RecordConflict,
                                 RecordInput, RecordMeta, RecordNotFound, RecordPage, RecordQuery,
                                 StoredRecord, Usage, WorkError, validate_record)
from fa.user_work.spaces import Spaces, remove_owner
from fa.user_work.spaces_memory import MemorySpaceState, memory_transaction


class WorkStore(Protocol):
    durable: bool
    limits: Limits
    spaces: Spaces  # team spaces (PHASE-9-SPEC D9.9)

    def create_owner(self, key_hash: bytes) -> Owner: ...
    def owner(self, owner_id: uuid.UUID) -> Owner | None: ...
    def owner_by_key_hash(self, key_hash: bytes) -> Owner | None: ...
    def rotate_key(self, owner_id: uuid.UUID, key_hash: bytes, *, sign_out_other_devices: bool) -> Owner: ...
    def delete_owner(self, owner_id: uuid.UUID) -> int: ...
    def usage(self, owner_id: uuid.UUID) -> Usage: ...
    def put_record(self, owner_id: uuid.UUID, record: RecordInput) -> PutResult: ...
    def get_record(self, owner_id: uuid.UUID, record_id: str) -> StoredRecord: ...
    def list_records(self, owner_id: uuid.UUID, query: RecordQuery) -> RecordPage: ...
    def records_in_lineages(self, owner_id: uuid.UUID, kind: str, lineage_ids: list[str]) -> list[StoredRecord]: ...


def now() -> datetime:
    return datetime.now(timezone.utc)


def check_quota(usage: Usage, record: RecordInput, limits: Limits) -> None:
    if usage.record_count + 1 > limits.owner_max_records:
        raise QuotaExceeded(f"A research account holds at most {limits.owner_max_records:,} records.")
    if usage.stored_chars + record.chars > limits.owner_max_chars:
        raise QuotaExceeded(f"A research account holds at most {limits.owner_max_chars:,} characters.")


def _utc(value: datetime | None) -> datetime | None:
    """A comparable instant: a time without a zone is read as UTC (Postgres stores it so too)."""
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def same_metadata(meta: RecordMeta, record: RecordInput) -> bool:
    """An idempotent retry names the same record: every metadata field, not only the bytes, must match."""
    return (meta.kind == record.kind and meta.subject == record.subject and meta.lineage_id == record.lineage_id
            and tuple(meta.parent_ids) == tuple(record.parent_ids) and meta.schema_version == record.schema_version
            and _utc(meta.client_created_at) == _utc(record.client_created_at))


def tombstone_targets(records: list[RecordMeta]) -> set[str]:
    return {parent for meta in records if meta.kind == "tombstone" for parent in meta.parent_ids}


def parents_named(records: list[RecordMeta]) -> set[str]:
    """Ids some non-tombstone record names as a parent (tombstones withdraw, they do not supersede)."""
    return {parent for meta in records if meta.kind != "tombstone" for parent in meta.parent_ids}


def matches(meta: RecordMeta, query: RecordQuery) -> bool:
    return ((query.kind is None or meta.kind == query.kind)
            and (query.subject is None or meta.subject == query.subject)
            and (query.lineage_id is None or meta.lineage_id == query.lineage_id)
            and (query.include_withdrawn or not meta.withdrawn))


class MemoryWorkStore:
    """Process memory; lost on restart. For demo mode and tests."""

    durable = False

    def __init__(self, limits: Limits | None = None) -> None:
        self.limits = limits or Limits()
        self._owners: dict[uuid.UUID, tuple[Owner, bytes]] = {}
        self._records: dict[uuid.UUID, dict[str, StoredRecord]] = {}
        self._lock = threading.RLock()
        self._space_state = MemorySpaceState()
        self.spaces = Spaces(memory_transaction(self._lock, self._space_state, self._source_record, self._usage_pair),
                             owner_limits=self.limits)

    def _usage_pair(self, owner_id: uuid.UUID) -> tuple[int, int]:
        usage = self.usage(owner_id)
        return usage.record_count, usage.stored_chars

    def _source_record(self, owner_id: uuid.UUID, record_id: str) -> StoredRecord | None:
        try:
            return self.get_record(owner_id, record_id)
        except WorkError:
            return None

    # ------------------------------------------------------------ owners --
    def create_owner(self, key_hash: bytes) -> Owner:
        with self._lock:
            owner = Owner(owner_id=uuid.uuid4(), generation=1, created_at=now())
            self._owners[owner.owner_id] = (owner, key_hash)
            self._records[owner.owner_id] = {}
            return owner

    def owner(self, owner_id: uuid.UUID) -> Owner | None:
        with self._lock:
            entry = self._owners.get(owner_id)
            return entry[0] if entry else None

    def owner_by_key_hash(self, key_hash: bytes) -> Owner | None:
        with self._lock:
            for owner, stored_hash in self._owners.values():
                if stored_hash == key_hash:
                    return owner
            return None

    def rotate_key(self, owner_id: uuid.UUID, key_hash: bytes, *, sign_out_other_devices: bool) -> Owner:
        with self._lock:
            entry = self._owners.get(owner_id)
            if entry is None:
                raise OwnerNotFound("No research account.")
            owner = entry[0]
            if sign_out_other_devices:
                owner = replace(owner, generation=owner.generation + 1)
            self._owners[owner_id] = (owner, key_hash)
            return owner

    def delete_owner(self, owner_id: uuid.UUID) -> int:
        with self._lock:
            if owner_id not in self._owners:
                raise OwnerNotFound("No research account.")
            # D9.6: memberships end (or sole-member spaces are purged) in the same step.
            with self.spaces.transaction() as tx:
                remove_owner(tx, owner_id)
            removed = len(self._records.pop(owner_id, {}))
            del self._owners[owner_id]
            return removed

    def usage(self, owner_id: uuid.UUID) -> Usage:
        with self._lock:
            records = self._owned(owner_id)
            return Usage(record_count=len(records), stored_chars=sum(item.meta.chars for item in records.values()))

    # ----------------------------------------------------------- records --
    def _owned(self, owner_id: uuid.UUID) -> dict[str, StoredRecord]:
        if owner_id not in self._owners:
            raise OwnerNotFound("No research account.")
        return self._records[owner_id]

    def put_record(self, owner_id: uuid.UUID, record: RecordInput) -> PutResult:
        validate_record(record, self.limits)
        with self._lock:
            records = self._owned(owner_id)
            existing = records.get(record.record_id)
            if existing is not None:
                if (existing.meta.sha256 != record.sha256 or existing.body != record.body
                        or not same_metadata(existing.meta, record)):
                    raise RecordConflict("A different record is already saved under this id.")
                return PutResult(meta=self._decorate(owner_id, existing.meta), status="existing")
            check_quota(self.usage(owner_id), record, self.limits)
            meta = RecordMeta(record_id=record.record_id, kind=record.kind, subject=record.subject,
                              lineage_id=record.lineage_id, parent_ids=tuple(record.parent_ids),
                              schema_version=record.schema_version, client_created_at=record.client_created_at,
                              created_at=now(), sha256=record.sha256, chars=record.chars)
            records[record.record_id] = StoredRecord(meta=meta, body=record.body)
            return PutResult(meta=self._decorate(owner_id, meta), status="created")

    def _decorate(self, owner_id: uuid.UUID, meta: RecordMeta) -> RecordMeta:
        all_meta = [item.meta for item in self._records[owner_id].values()]
        return replace(meta, is_head=meta.record_id not in parents_named(all_meta),
                       withdrawn=meta.record_id in tombstone_targets(all_meta))

    def get_record(self, owner_id: uuid.UUID, record_id: str) -> StoredRecord:
        with self._lock:
            stored = self._owned(owner_id).get(record_id)
            if stored is None:
                raise RecordNotFound("Record not found.")
            return StoredRecord(meta=self._decorate(owner_id, stored.meta), body=stored.body)

    def list_records(self, owner_id: uuid.UUID, query: RecordQuery) -> RecordPage:
        with self._lock:
            decorated = [self._decorate(owner_id, item.meta) for item in self._owned(owner_id).values()]
        ordered = sorted(decorated, key=lambda meta: (meta.created_at, meta.record_id), reverse=True)
        if query.after is not None:
            ordered = [meta for meta in ordered if (meta.created_at, meta.record_id) < query.after]
        selected = [meta for meta in ordered if matches(meta, query)]
        page = selected[:query.limit]
        more = len(selected) > query.limit
        return RecordPage(records=page, next_after=(page[-1].created_at, page[-1].record_id) if more and page else None)

    def records_in_lineages(self, owner_id: uuid.UUID, kind: str, lineage_ids: list[str]) -> list[StoredRecord]:
        wanted = set(lineage_ids)
        with self._lock:
            return [StoredRecord(meta=self._decorate(owner_id, item.meta), body=item.body)
                    for item in self._owned(owner_id).values()
                    if item.meta.kind == kind and item.meta.lineage_id in wanted]

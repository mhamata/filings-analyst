"""Shapes, bounds and errors shared by both work stores.

A record is immutable: its body is the exact JSON text the browser stored,
kept as text so the bytes (and their SHA-256) read back unchanged.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

KINDS = frozenset({
    "investigation_version", "note_version", "thesis_version", "thesis_grade",
    "workspace_layout", "answer_snapshot", "pin_snapshot", "tombstone",
})
# The browser's own id pattern (investigationModels.ts, answerSnapshot.ts):
# ids are prefixed UUIDs such as "update-<uuid>", so they are not bare UUIDs.
RECORD_ID = re.compile(r"^[A-Za-z0-9:_-]{1,160}$")
SUBJECT = re.compile(r"^[A-Z0-9][A-Z0-9.-]{0,11}$")
MAX_PARENT_IDS = 1000
MAX_JSON_DEPTH = 64


class WorkError(Exception):
    """A request the store refuses; ``status`` and ``code`` map to the HTTP error."""
    status = 400
    code = "invalid_record"


class InvalidRecord(WorkError):
    status = 422
    code = "invalid_record"


class RecordNotFound(WorkError):
    """Missing, or owned by someone else: existence is never revealed."""
    status = 404
    code = "not_found"


class OwnerNotFound(WorkError):
    status = 401
    code = "no_owner"


class RecordConflict(WorkError):
    """The same id already holds different bytes; nothing is overwritten."""
    status = 409
    code = "record_conflict"


class RecordTooLarge(WorkError):
    status = 413
    code = "record_too_large"


class QuotaExceeded(WorkError):
    status = 413
    code = "quota_exceeded"


@dataclass(frozen=True)
class Limits:
    record_max_chars: int = 4_000_000
    owner_max_records: int = 20_000
    owner_max_chars: int = 200_000_000


@dataclass(frozen=True)
class Owner:
    owner_id: UUID
    generation: int
    created_at: datetime


@dataclass(frozen=True)
class RecordInput:
    record_id: str
    kind: str
    subject: str | None
    lineage_id: str | None
    parent_ids: tuple[str, ...]
    schema_version: int
    client_created_at: datetime | None
    body: str

    @property
    def sha256(self) -> bytes:
        return hashlib.sha256(self.body.encode("utf-8")).digest()

    @property
    def chars(self) -> int:
        return len(self.body)


@dataclass(frozen=True)
class RecordMeta:
    record_id: str
    kind: str
    subject: str | None
    lineage_id: str | None
    parent_ids: tuple[str, ...]
    schema_version: int
    client_created_at: datetime | None
    created_at: datetime
    sha256: bytes
    chars: int
    is_head: bool = True
    withdrawn: bool = False


@dataclass(frozen=True)
class StoredRecord:
    meta: RecordMeta
    body: str


@dataclass(frozen=True)
class PutResult:
    meta: RecordMeta
    status: str  # "created" | "existing"


@dataclass(frozen=True)
class RecordQuery:
    kind: str | None = None
    subject: str | None = None
    lineage_id: str | None = None
    include_withdrawn: bool = False
    limit: int = 50
    # Newest first: (created_at, record_id) of the last row already returned.
    after: tuple[datetime, str] | None = None


@dataclass(frozen=True)
class RecordPage:
    records: list[RecordMeta] = field(default_factory=list)
    next_after: tuple[datetime, str] | None = None


@dataclass(frozen=True)
class Usage:
    record_count: int
    stored_chars: int


def _reject_constant(token: str):
    raise ValueError(f"non-finite number {token}")


def _unique_pairs(pairs: list[tuple[str, object]]) -> dict:
    keys = [key for key, _ in pairs]
    if len(set(keys)) != len(keys):
        # The browser's restore parser rejects repeated fields; so does the store.
        raise ValueError("repeated object field")
    return dict(pairs)


def _depth(value: object, level: int = 0) -> int:
    if level > MAX_JSON_DEPTH:
        raise ValueError("nested too deeply")
    if isinstance(value, dict):
        return max([level, *(_depth(item, level + 1) for item in value.values())])
    if isinstance(value, list):
        return max([level, *(_depth(item, level + 1) for item in value)])
    return level


def parse_body(body: str) -> object:
    """The stored JSON, parsed strictly: no NaN or Infinity, no repeated keys."""
    try:
        value = json.loads(body, parse_constant=_reject_constant, object_pairs_hook=_unique_pairs)
        _depth(value)
    except (ValueError, RecursionError) as error:
        raise InvalidRecord("The record body must be one complete JSON value.") from error
    return value


def validate_record(record: RecordInput, limits: Limits) -> object:
    """Check one record's identity, bounds and JSON before any write."""
    if record.kind not in KINDS:
        raise InvalidRecord("Unknown record kind.")
    if not RECORD_ID.match(record.record_id):
        raise InvalidRecord("The record id does not match the saved-record id format.")
    if record.lineage_id is not None and not RECORD_ID.match(record.lineage_id):
        raise InvalidRecord("The lineage id does not match the saved-record id format.")
    if record.subject is not None and not SUBJECT.match(record.subject):
        raise InvalidRecord("The subject must be a ticker symbol.")
    if (len(record.parent_ids) > MAX_PARENT_IDS or len(set(record.parent_ids)) != len(record.parent_ids)
            or any(not RECORD_ID.match(parent) for parent in record.parent_ids)
            or record.record_id in record.parent_ids):
        raise InvalidRecord("Parent ids must be distinct saved-record ids other than the record itself.")
    if not 1 <= record.schema_version <= 1000:
        raise InvalidRecord("Unsupported schema version.")
    if not record.body:
        raise InvalidRecord("The record body is empty.")
    if record.chars > limits.record_max_chars:
        raise RecordTooLarge(f"A record is limited to {limits.record_max_chars:,} characters.")
    value = parse_body(record.body)
    if record.kind == "investigation_version":
        _check_investigation_identity(record, value)
    return value


def _check_investigation_identity(record: RecordInput, value: object) -> None:
    if not isinstance(value, dict):
        raise InvalidRecord("An investigation version must be a JSON object.")
    if value.get("id") != record.record_id:
        raise InvalidRecord("The investigation version's id must equal record_id.")
    if value.get("investigationId") != record.lineage_id:
        raise InvalidRecord("The investigation version's investigationId must equal lineage_id.")
    if value.get("ticker") != record.subject:
        raise InvalidRecord("The investigation version's ticker must equal subject.")
    if list(value.get("parentVersionIds") or []) != list(record.parent_ids):
        raise InvalidRecord("The investigation version's parentVersionIds must equal parent_ids.")
    if value.get("schemaVersion") != record.schema_version:
        raise InvalidRecord("The investigation version's schemaVersion must equal schema_version.")

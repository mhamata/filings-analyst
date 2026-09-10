"""Bounded, append-only storage for exact public economic source inputs.

This archive performs no fetch or extraction. A writer reserves the SQLite write
lock before checking capacity, validates deduplicated content before reusing it,
and commits each complete capture together. Missing reads never create storage.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import re
import sqlite3
from urllib.parse import quote

from pydantic import ValidationError

from api.economic_source_schemas import (
    EconomicSourceCapture, EconomicSourceFamily, EconomicSourceView,
    MAX_BODY_BYTES, MAX_MANIFEST_BYTES, MAX_VIEW_BYTES, canonical_json_bytes,
)

_APPLICATION_ID = 0x46414553  # FAES: this is separate from the financial database.
_SCHEMA_VERSION = 1
_DIGEST = re.compile(r"[0-9a-f]{64}\Z")
_SCHEMA = {
    "bodies": """CREATE TABLE bodies (
        sha256 TEXT PRIMARY KEY, byte_length INTEGER NOT NULL,
        content BLOB NOT NULL CHECK(typeof(content) = 'blob'),
        CHECK(byte_length = length(content))
    ) WITHOUT ROWID""",
    "views": """CREATE TABLE views (
        sha256 TEXT PRIMARY KEY, byte_length INTEGER NOT NULL,
        content BLOB NOT NULL CHECK(typeof(content) = 'blob'),
        CHECK(byte_length = length(content))
    ) WITHOUT ROWID""",
    "captures": """CREATE TABLE captures (
        capture_id TEXT PRIMARY KEY, body_sha256 TEXT NOT NULL, view_sha256 TEXT NOT NULL,
        byte_length INTEGER NOT NULL, manifest BLOB NOT NULL CHECK(typeof(manifest) = 'blob'),
        FOREIGN KEY(body_sha256) REFERENCES bodies(sha256),
        FOREIGN KEY(view_sha256) REFERENCES views(sha256),
        CHECK(byte_length = length(manifest))
    ) WITHOUT ROWID""",
}


class EconomicSourceArchiveError(Exception):
    """An original could not be retained or reopened; readings remain separate."""


class EconomicSourceArchiveFull(EconomicSourceArchiveError):
    """The capture or retained-payload capacity is exhausted."""


class EconomicSourceArchiveUnavailable(EconomicSourceArchiveError):
    """Storage cannot currently be opened, locked or written."""


class EconomicSourceArchiveIntegrityError(EconomicSourceArchiveError):
    """Stored data or database structure no longer matches its immutable identity."""


class EconomicSourceArchiveNotFound(EconomicSourceArchiveError):
    """This archive has no capture with the requested immutable identifier."""


@dataclass(frozen=True)
class ArchivedEconomicSource:
    capture: EconomicSourceCapture
    source_bytes: bytes
    view: EconomicSourceView


def _storage_error(error: sqlite3.Error | OSError) -> EconomicSourceArchiveError:
    code = getattr(error, "sqlite_errorcode", None)
    base_code = code & 255 if isinstance(code, int) else None
    if base_code == sqlite3.SQLITE_FULL:
        return EconomicSourceArchiveFull("Original-source storage is full.")
    if base_code in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB, sqlite3.SQLITE_SCHEMA,
                     sqlite3.SQLITE_CONSTRAINT, sqlite3.SQLITE_TOOBIG, sqlite3.SQLITE_MISMATCH):
        return EconomicSourceArchiveIntegrityError("Original-source storage failed its integrity check.")
    return EconomicSourceArchiveUnavailable("Original-source storage is currently unavailable.")


class EconomicSourceArchive:
    def __init__(self, path: str | Path, max_payload_bytes: int = 250_000_000,
                 max_captures: int = 5000):
        if (type(max_payload_bytes) is not int or max_payload_bytes < 0
                or type(max_captures) is not int or max_captures < 0):
            raise ValueError("Archive capacities must be nonnegative integer limits.")
        self.path = Path(path).absolute()
        self.max_payload_bytes = max_payload_bytes
        self.max_captures = max_captures

    def _connect(self, *, writing: bool, recovering: bool = False) -> sqlite3.Connection:
        if writing:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        elif not self.path.is_file():
            raise EconomicSourceArchiveNotFound("The requested original has not been retained here.")
        # Healthy reads need no write access. An interrupted writer can leave a
        # hot journal, which SQLite must roll back before any original can open.
        # That one recovery attempt opens an existing file only; it cannot create
        # an archive, initialize its schema or insert a logical capture.
        mode = "rwc" if writing else "rw" if recovering else "ro"
        connection = sqlite3.connect(f"file:{quote(str(self.path), safe='/')}?mode={mode}",
                                     uri=True, timeout=5, isolation_level=None)
        try:
            # Reject oversized stored rows before sqlite3 materializes their blobs.
            connection.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_VIEW_BYTES + MAX_MANIFEST_BYTES)
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("PRAGMA trusted_schema = OFF")
            if writing:
                connection.execute("PRAGMA synchronous = FULL")
            connection.execute("BEGIN IMMEDIATE" if writing else "BEGIN")
            self._check_schema(connection, allow_create=writing)
            return connection
        except BaseException:
            connection.close()
            raise

    @staticmethod
    def _check_schema(connection: sqlite3.Connection, *, allow_create: bool) -> None:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        application = connection.execute("PRAGMA application_id").fetchone()[0]
        entries = connection.execute(
            "SELECT type, name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"
        ).fetchall()
        if not entries and version == 0 and application == 0:
            if not allow_create:
                # An interrupted first transaction may leave an empty SQLite file,
                # but it has no acknowledged captures and needs no repair write.
                raise EconomicSourceArchiveNotFound("The requested original has not been retained here.")
            for statement in _SCHEMA.values():
                connection.execute(statement)
            connection.execute(f"PRAGMA application_id = {_APPLICATION_ID}")
            connection.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")
            return
        expected = {("table", name, " ".join(statement.split())) for name, statement in _SCHEMA.items()}
        actual = {(kind, name, " ".join((statement or "").split())) for kind, name, statement in entries}
        if version != _SCHEMA_VERSION or application != _APPLICATION_ID or actual != expected:
            raise EconomicSourceArchiveIntegrityError("The original-source archive schema is incompatible.")

    @staticmethod
    def _blob(connection: sqlite3.Connection, table: str, identifier: str) -> bytes:
        # Table names are internal constants, never caller input.
        if table == "captures":
            column, key, limit = "manifest", "capture_id", MAX_MANIFEST_BYTES
        elif table in ("bodies", "views"):
            column, key = "content", "sha256"
            limit = MAX_BODY_BYTES if table == "bodies" else MAX_VIEW_BYTES
        else:
            raise ValueError("Unknown archive object type.")
        row = connection.execute(
            f"SELECT length({column}), byte_length, typeof({column}) FROM {table} WHERE {key} = ?",
            (identifier,),
        ).fetchone()
        if row is None:
            raise EconomicSourceArchiveIntegrityError("A retained capture is missing a required object.")
        if (type(row[0]) is not int or not 1 <= row[0] <= limit or row[0] != row[1]
                or type(row[1]) is not int or row[2] != "blob"):
            raise EconomicSourceArchiveIntegrityError("A retained object exceeds its declared size or type.")
        content = connection.execute(f"SELECT {column} FROM {table} WHERE {key} = ?", (identifier,)).fetchone()[0]
        if type(content) is not bytes or len(content) != row[0]:
            raise EconomicSourceArchiveIntegrityError("A retained object changed during its read.")
        if table != "captures" and sha256(content).hexdigest() != identifier:
            raise EconomicSourceArchiveIntegrityError("A retained object no longer matches its digest.")
        return content

    @classmethod
    def _read_capture(cls, connection: sqlite3.Connection, capture_id: str) -> ArchivedEconomicSource:
        row = connection.execute(
            "SELECT body_sha256, view_sha256 FROM captures WHERE capture_id = ?", (capture_id,)
        ).fetchone()
        if row is None:
            raise EconomicSourceArchiveNotFound("The requested original has not been retained here.")
        manifest = cls._blob(connection, "captures", capture_id)
        try:
            capture = EconomicSourceCapture.model_validate_json(manifest)
        except (ValidationError, ValueError) as error:
            raise EconomicSourceArchiveIntegrityError("The retained capture manifest is invalid.") from error
        if (capture.capture_id != capture_id or row != (capture.body_sha256, capture.view_sha256)
                or canonical_json_bytes(capture) != manifest):
            raise EconomicSourceArchiveIntegrityError("The retained capture manifest changed its identity.")
        source_bytes = cls._blob(connection, "bodies", capture.body_sha256)
        view_bytes = cls._blob(connection, "views", capture.view_sha256)
        try:
            view = EconomicSourceView.model_validate_json(view_bytes)
        except (ValidationError, ValueError) as error:
            raise EconomicSourceArchiveIntegrityError("The retained extracted view is invalid.") from error
        if (canonical_json_bytes(view) != view_bytes or len(source_bytes) != capture.byte_length
                or (capture.media_type == "pdf" and not source_bytes.startswith(b"%PDF-"))
                or (capture.media_type == "pdf") != (view.kind == "pdf_pages")):
            raise EconomicSourceArchiveIntegrityError("The original and its view no longer match the capture.")
        return ArchivedEconomicSource(capture, source_bytes, view)

    def read(self, capture_id: str) -> ArchivedEconomicSource:
        if not isinstance(capture_id, str) or not _DIGEST.fullmatch(capture_id):
            raise EconomicSourceArchiveNotFound("The requested original identifier is unknown.")
        connection = None
        try:
            try:
                connection = self._connect(writing=False)
            except sqlite3.OperationalError as error:
                if getattr(error, "sqlite_errorcode", None) != sqlite3.SQLITE_READONLY_ROLLBACK:
                    raise
                connection = self._connect(writing=False, recovering=True)
            return self._read_capture(connection, capture_id)
        except (sqlite3.Error, OSError) as error:
            raise _storage_error(error) from error
        finally:
            if connection is not None:
                connection.close()

    def capture(self, *, family: EconomicSourceFamily, release_id: str, role: str,
                bindings: tuple[str, ...] | list[str], source_url: str,
                source_bytes: bytes, view: EconomicSourceView, media_type: str,
                retrieved_at: datetime, parser_id: str, source_content_type: str | None = None,
                source_updated_at: str | None = None, parsed_source_sha256: str | None = None) -> EconomicSourceCapture:
        if type(source_bytes) is not bytes or not 1 <= len(source_bytes) <= MAX_BODY_BYTES:
            raise ValueError("Original source bytes must fit the existing two-megabyte bound.")
        if media_type == "pdf" and not source_bytes.startswith(b"%PDF-"):
            raise ValueError("A captured PDF must retain an original PDF header.")
        if not isinstance(retrieved_at, datetime) or retrieved_at.utcoffset() is None:
            raise ValueError("A capture requires an aware retrieval clock.")
        # Revalidate the complete view even if a caller used unchecked model_copy.
        if not isinstance(view, EconomicSourceView):
            raise ValueError("A capture requires a validated extracted view.")
        view = EconomicSourceView.model_validate(view.model_dump())
        if (media_type == "pdf") != (view.kind == "pdf_pages"):
            raise ValueError("The source media type must match its extracted view kind.")
        view_bytes = canonical_json_bytes(view)
        fields = {
            "schema_version": 1, "family": family, "release_id": release_id, "role": role,
            "bindings": bindings, "source_url": source_url, "body_sha256": sha256(source_bytes).hexdigest(),
            "byte_length": len(source_bytes), "source_content_type": source_content_type,
            "media_type": media_type, "retrieved_at": retrieved_at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
            "source_updated_at": source_updated_at, "parser_id": parser_id,
            "parsed_source_sha256": parsed_source_sha256, "view_sha256": sha256(view_bytes).hexdigest(),
        }
        fields["capture_id"] = sha256(canonical_json_bytes(fields)).hexdigest()
        capture = EconomicSourceCapture.model_validate_json(canonical_json_bytes(fields))
        manifest = canonical_json_bytes(capture)
        connection = None
        try:
            connection = self._connect(writing=True)
            exists = connection.execute("SELECT 1 FROM captures WHERE capture_id = ?", (capture.capture_id,)).fetchone()
            if exists:
                stored = self._read_capture(connection, capture.capture_id)
                if stored.capture != capture or stored.source_bytes != source_bytes or stored.view != view:
                    raise EconomicSourceArchiveIntegrityError("An existing capture conflicts with the supplied original.")
                connection.commit()
                return stored.capture
            self._insert_capture(connection, capture, source_bytes, view_bytes, manifest)
            connection.commit()
            return capture
        except (sqlite3.Error, OSError) as error:
            raise _storage_error(error) from error
        finally:
            if connection is not None:
                # Closing an uncommitted transaction rolls back every partial object.
                connection.close()

    def _insert_capture(self, connection: sqlite3.Connection, capture: EconomicSourceCapture,
                        source_bytes: bytes, view_bytes: bytes, manifest: bytes) -> None:
        additions = []
        for table, identifier, content in (("bodies", capture.body_sha256, source_bytes),
                                           ("views", capture.view_sha256, view_bytes)):
            existing = connection.execute(f"SELECT 1 FROM {table} WHERE sha256 = ?", (identifier,)).fetchone()
            if existing:
                if self._blob(connection, table, identifier) != content:
                    raise EconomicSourceArchiveIntegrityError("A deduplicated object conflicts with its original.")
            else:
                additions.append((table, identifier, content))
        count = connection.execute("SELECT count(*) FROM captures").fetchone()[0]
        total = sum(connection.execute(f"SELECT coalesce(sum(length({column})), 0) FROM {table}").fetchone()[0]
                    for table, column in (("bodies", "content"), ("views", "content"), ("captures", "manifest")))
        required = len(manifest) + sum(len(content) for _, _, content in additions)
        if count >= self.max_captures or total + required > self.max_payload_bytes:
            raise EconomicSourceArchiveFull("Retaining this original would exceed the archive's capacity.")
        for table, identifier, content in additions:
            connection.execute(f"INSERT INTO {table} (sha256, byte_length, content) VALUES (?, ?, ?)",
                               (identifier, len(content), content))
        connection.execute(
            "INSERT INTO captures (capture_id, body_sha256, view_sha256, byte_length, manifest) VALUES (?, ?, ?, ?, ?)",
            (capture.capture_id, capture.body_sha256, capture.view_sha256, len(manifest), manifest),
        )

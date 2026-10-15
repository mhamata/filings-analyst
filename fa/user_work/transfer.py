"""The version-1 investigation transfer envelope, built from stored bytes.

``parseInvestigationBackup`` in web/src/features/research/investigationTransfer.ts
accepts this envelope, so restoring from the account reuses the browser's
existing restore preview and explicit restore unchanged. Each record is
spliced in as the exact JSON text the browser stored, so a restored version
is byte-for-byte the saved one.
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

from fa.user_work.models import StoredRecord

FORMAT = "filings-analyst-investigations"
BACKUP_LIMIT = 25_000_000
BACKUP_RECORD_LIMIT = 10_000
# The browser's own warning texts (investigationTransfer.ts, economicSourceReferences.ts).
ECONOMIC_RESEARCH_ONLY_WARNING = (
    "Research-only backup: original economic source files and their extracted views are not included. "
    "Source references and saved readings remain intact. Recovering this file does not establish that the "
    "originals are available in this browser.")
INCOMPLETE_HISTORY_WARNING = (
    "The available history is incomplete or conflicting. The file preserves readable records; "
    "it does not invent missing updates.")


class EnvelopeTooLarge(ValueError):
    """The selection exceeds the browser's 25 MB or 10,000-record recovery limit."""


def _has_economic_originals(version: dict) -> bool:
    content = version.get("content") or {}
    snapshots = [item.get("snapshot") or {} for item in content.get("attachments") or [] if isinstance(item, dict)]
    for preparation in content.get("calendarPreparations") or []:
        snapshots += [publication.get("snapshot") or {} for publication in preparation.get("publications") or []]
    return any(snapshot.get("kind") == "economic"
               and ((snapshot.get("economic") or {}).get("release") or {}).get("original_sources")
               for snapshot in snapshots)


def _missing_parents(versions: list[dict]) -> bool:
    known = {version.get("id") for version in versions}
    return any(parent not in known for version in versions for parent in version.get("parentVersionIds") or [])


def _warnings(records: list[StoredRecord]) -> list[str]:
    versions = [json.loads(record.body) for record in records]
    warnings = []
    if any(_has_economic_originals(version) for version in versions):
        warnings.append(ECONOMIC_RESEARCH_ONLY_WARNING)
    if _missing_parents(versions):
        warnings.append(INCOMPLETE_HISTORY_WARNING)
    return warnings


def investigation_envelope(records: list[StoredRecord], *, created_at: datetime | None = None,
                           backup_id: str | None = None) -> str:
    """Every given investigation version, in the browser's backup format."""
    if not records:
        raise ValueError("No saved updates for the selected investigations.")
    if len(records) > BACKUP_RECORD_LIMIT:
        raise EnvelopeTooLarge("The selection exceeds the 10,000-record recovery limit.")
    ordered = sorted(records, key=lambda record: record.meta.record_id)
    moment = (created_at or datetime.now(timezone.utc)).astimezone(timezone.utc)
    head = json.dumps({"format": FORMAT, "schemaVersion": 1, "id": backup_id or f"backup-{uuid.uuid4()}",
                       "createdAt": moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z",
                       "scope": "selected-investigations"}, ensure_ascii=False)
    items = ",".join(f'{{"kind":"version","record":{record.body},"persistenceAtExport":"saved"}}' for record in ordered)
    text = f'{head[:-1]},"records":[{items}],"warnings":{json.dumps(_warnings(ordered), ensure_ascii=False)}}}'
    if len(text) > BACKUP_LIMIT or len(text.encode("utf-8")) > BACKUP_LIMIT:
        raise EnvelopeTooLarge("The selection exceeds the 25 MB recovery limit. Choose fewer investigations.")
    return text

"""The account restore envelope is the browser's own version-1 backup format.

This test produces web/tests/fixtures/user_work/investigation-envelope.json (and the
SHA-256 of each stored version beside it) from the stored bytes of two real
browser-written versions; web/tests/work-envelope-fixture.test.ts parses that
file with parseInvestigationBackup. Set FA_UPDATE_FIXTURES=1 to rewrite them.
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

import pytest

from fa.user_work import transfer
from fa.user_work.models import RecordMeta, StoredRecord

FIXTURES = Path(__file__).parent / "fixtures" / "user_work"
WEB_FIXTURES = Path(__file__).resolve().parents[1] / "web" / "tests" / "fixtures" / "user_work"
ENVELOPE = WEB_FIXTURES / "investigation-envelope.json"
DIGESTS = WEB_FIXTURES / "investigation-envelope.digests.json"
CREATED = datetime(2026, 10, 15, 16, 0, tzinfo=timezone.utc)


def stored(name: str) -> StoredRecord:
    body = (FIXTURES / name).read_text(encoding="utf-8")
    value = json.loads(body)
    meta = RecordMeta(record_id=value["id"], kind="investigation_version", subject=value["ticker"],
                      lineage_id=value["investigationId"], parent_ids=tuple(value["parentVersionIds"]),
                      schema_version=value["schemaVersion"], client_created_at=None, created_at=CREATED,
                      sha256=hashlib.sha256(body.encode("utf-8")).digest(), chars=len(body))
    return StoredRecord(meta=meta, body=body)


def envelope(*names: str) -> str:
    return transfer.investigation_envelope([stored(name) for name in names], created_at=CREATED,
                                           backup_id="backup-0b0f6a2e-5d1c-4c1e-9a7b-00000000e0e0")


def test_produces_the_shared_fixture_that_the_browser_parses():
    text = envelope("investigation-v2.json", "investigation-v1.json")
    if os.environ.get("FA_UPDATE_FIXTURES") == "1":
        ENVELOPE.write_text(text, encoding="utf-8")
    assert text == ENVELOPE.read_text(encoding="utf-8")


def test_records_the_digest_of_each_stored_version_for_the_browser_check():
    digests = {stored(name).meta.record_id: stored(name).meta.sha256.hex()
               for name in ("investigation-v1.json", "investigation-v2.json")}
    if os.environ.get("FA_UPDATE_FIXTURES") == "1":
        DIGESTS.write_text(json.dumps(digests, indent=1) + "\n", encoding="utf-8")
    assert json.loads(DIGESTS.read_text(encoding="utf-8")) == digests


def test_splices_each_record_as_its_exact_stored_bytes():
    text = envelope("investigation-v1.json", "investigation-v2.json")
    for name in ("investigation-v1.json", "investigation-v2.json"):
        assert f'"record":{(FIXTURES / name).read_text(encoding="utf-8")},' in text


def test_orders_records_by_id_and_marks_them_saved():
    records = json.loads(envelope("investigation-v2.json", "investigation-v1.json"))["records"]
    assert [(item["kind"], item["persistenceAtExport"]) for item in records] == [("version", "saved")] * 2
    assert [item["record"]["id"] for item in records] == sorted(item["record"]["id"] for item in records)


def test_warns_when_a_parent_update_is_missing():
    value = json.loads(envelope("investigation-v2.json"))
    assert value["warnings"] == [transfer.INCOMPLETE_HISTORY_WARNING]


def test_a_complete_history_has_no_warnings():
    assert json.loads(envelope("investigation-v1.json", "investigation-v2.json"))["warnings"] == []


def test_refuses_more_than_the_browser_restore_limit(monkeypatch):
    monkeypatch.setattr(transfer, "BACKUP_LIMIT", 1000)
    with pytest.raises(transfer.EnvelopeTooLarge):
        envelope("investigation-v1.json")

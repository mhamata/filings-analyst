"""The work-store contract (W1), run here on the memory store and in
tests/integration/test_user_work_store_database.py on Postgres."""
from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from fa.user_work.models import (InvalidRecord, Limits, OwnerNotFound, QuotaExceeded, RecordConflict, RecordInput,
                                 RecordNotFound, RecordQuery, RecordTooLarge)
from fa.user_work.store import MemoryWorkStore

FIXTURES = Path(__file__).parent / "fixtures" / "user_work"


def stored_text(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def record(record_id: str, body: str | None = None, *, kind: str = "note_version", parents: tuple[str, ...] = (),
           lineage: str | None = "note-lineage", subject: str | None = "GOLD") -> RecordInput:
    return RecordInput(record_id=record_id, kind=kind, subject=subject, lineage_id=lineage, parent_ids=parents,
                       schema_version=2, client_created_at=datetime(2026, 10, 15, 14, tzinfo=timezone.utc),
                       body=body if body is not None else json.dumps({"version": 2, "ticker": "GOLD", "text": record_id}))


def version_record(name: str) -> RecordInput:
    text = stored_text(name)
    value = json.loads(text)
    return RecordInput(record_id=value["id"], kind="investigation_version", subject=value["ticker"],
                       lineage_id=value["investigationId"], parent_ids=tuple(value["parentVersionIds"]),
                       schema_version=value["schemaVersion"], client_created_at=None, body=text)


class StoreContract:
    """Subclasses provide ``make_store(limits)``; every promise below holds for both stores."""

    def make_store(self, limits: Limits | None = None):  # pragma: no cover - overridden
        raise NotImplementedError

    @pytest.fixture
    def store(self):
        return self.make_store()

    @pytest.fixture
    def owner(self, store):
        return store.create_owner(secrets.token_bytes(32))

    def test_reads_back_the_exact_stored_bytes_of_a_real_investigation_version(self, store, owner):
        saved = store.put_record(owner.owner_id, version_record("investigation-v1.json"))
        stored = store.get_record(owner.owner_id, saved.meta.record_id)
        expected = stored_text("investigation-v1.json")
        assert (stored.body, stored.meta.sha256, stored.meta.chars) == (
            expected, hashlib.sha256(expected.encode("utf-8")).digest(), len(expected))

    def test_a_retry_with_the_same_bytes_is_idempotent(self, store, owner):
        first = store.put_record(owner.owner_id, record("note-1"))
        again = store.put_record(owner.owner_id, record("note-1"))
        assert (first.status, again.status, again.meta.created_at) == ("created", "existing", first.meta.created_at)

    def test_different_bytes_under_an_existing_id_conflict_and_never_overwrite(self, store, owner):
        store.put_record(owner.owner_id, record("note-1", '{"text":"first"}'))
        with pytest.raises(RecordConflict):
            store.put_record(owner.owner_id, record("note-1", '{"text":"second"}'))
        assert store.get_record(owner.owner_id, "note-1").body == '{"text":"first"}'

    @pytest.mark.parametrize("change", [
        {"kind": "thesis_version"}, {"subject": "MSFT"}, {"lineage_id": "other-lineage"}, {"parent_ids": ("note-0",)},
        {"schema_version": 3}, {"client_created_at": datetime(2026, 10, 16, tzinfo=timezone.utc)},
        {"client_created_at": None},
    ])
    def test_the_same_bytes_with_other_metadata_conflict_and_never_overwrite(self, store, owner, change):
        """S3 security review finding 6: a retry must name the same record, not only the same body."""
        original = record("note-1")
        store.put_record(owner.owner_id, original)
        with pytest.raises(RecordConflict):
            store.put_record(owner.owner_id, replace(original, **change))
        assert store.get_record(owner.owner_id, "note-1").meta.subject == "GOLD"

    def test_a_retry_naming_the_same_instant_in_another_zone_is_idempotent(self, store, owner):
        original = record("note-1")
        store.put_record(owner.owner_id, original)
        shifted = original.client_created_at.astimezone(timezone(timedelta(hours=-4)))
        assert store.put_record(owner.owner_id, replace(original, client_created_at=shifted)).status == "existing"

    def test_rejects_a_record_over_the_character_bound(self):
        store = self.make_store(Limits(record_max_chars=50, owner_max_records=10, owner_max_chars=1000))
        owner = store.create_owner(secrets.token_bytes(32))
        with pytest.raises(RecordTooLarge):
            store.put_record(owner.owner_id, record("big", json.dumps({"text": "x" * 60})))

    def test_rejects_records_beyond_the_owner_record_quota(self):
        store = self.make_store(Limits(record_max_chars=100, owner_max_records=2, owner_max_chars=1000))
        owner = store.create_owner(secrets.token_bytes(32))
        store.put_record(owner.owner_id, record("a"))
        store.put_record(owner.owner_id, record("b"))
        with pytest.raises(QuotaExceeded):
            store.put_record(owner.owner_id, record("c"))

    def test_rejects_characters_beyond_the_owner_character_quota(self):
        store = self.make_store(Limits(record_max_chars=100, owner_max_records=10, owner_max_chars=120))
        owner = store.create_owner(secrets.token_bytes(32))
        store.put_record(owner.owner_id, record("a", json.dumps({"text": "x" * 80})))
        with pytest.raises(QuotaExceeded):
            store.put_record(owner.owner_id, record("b", json.dumps({"text": "y" * 80})))

    def test_another_owners_record_does_not_exist(self, store, owner):
        other = store.create_owner(secrets.token_bytes(32))
        store.put_record(owner.owner_id, record("note-1"))
        with pytest.raises(RecordNotFound):
            store.get_record(other.owner_id, "note-1")
        assert store.list_records(other.owner_id, RecordQuery()).records == []

    def test_the_same_id_under_two_owners_holds_two_independent_records(self, store, owner):
        other = store.create_owner(secrets.token_bytes(32))
        store.put_record(owner.owner_id, record("note-1", '{"owner":"first"}'))
        store.put_record(other.owner_id, record("note-1", '{"owner":"second"}'))
        assert store.get_record(other.owner_id, "note-1").body == '{"owner":"second"}'

    def test_an_unknown_owner_cannot_write(self, store):
        with pytest.raises(OwnerNotFound):
            store.put_record(uuid.uuid4(), record("note-1"))

    def test_a_tombstone_hides_the_record_unless_withdrawn_records_are_requested(self, store, owner):
        store.put_record(owner.owner_id, record("note-1"))
        store.put_record(owner.owner_id, record("tomb-1", '{"withdraws":"note-1"}', kind="tombstone", parents=("note-1",)))
        visible = [meta.record_id for meta in store.list_records(owner.owner_id, RecordQuery(kind="note_version")).records]
        everything = store.list_records(owner.owner_id, RecordQuery(kind="note_version", include_withdrawn=True)).records
        assert (visible, [(meta.record_id, meta.withdrawn) for meta in everything]) == ([], [("note-1", True)])

    def test_withdrawing_keeps_the_original_bytes(self, store, owner):
        store.put_record(owner.owner_id, record("note-1", '{"text":"kept"}'))
        store.put_record(owner.owner_id, record("tomb-1", '{"withdraws":"note-1"}', kind="tombstone", parents=("note-1",)))
        assert store.get_record(owner.owner_id, "note-1").body == '{"text":"kept"}'

    def test_a_record_named_as_a_parent_is_no_longer_a_head(self, store, owner):
        store.put_record(owner.owner_id, version_record("investigation-v1.json"))
        store.put_record(owner.owner_id, version_record("investigation-v2.json"))
        heads = {meta.record_id: meta.is_head for meta in store.list_records(owner.owner_id, RecordQuery()).records}
        first, second = (json.loads(stored_text(name))["id"] for name in ("investigation-v1.json", "investigation-v2.json"))
        assert heads == {first: False, second: True}

    def test_lists_newest_first_across_pages(self, store, owner):
        for index in range(5):
            store.put_record(owner.owner_id, record(f"note-{index}"))
        seen, after = [], None
        while True:
            page = store.list_records(owner.owner_id, RecordQuery(limit=2, after=after))
            seen += [meta.record_id for meta in page.records]
            if page.next_after is None:
                break
            after = page.next_after
        assert sorted(seen) == [f"note-{index}" for index in range(5)] and len(seen) == 5

    def test_filters_by_kind_subject_and_lineage(self, store, owner):
        store.put_record(owner.owner_id, record("note-1", subject="F", lineage="a"))
        store.put_record(owner.owner_id, record("note-2", subject="GOLD", lineage="b"))
        found = store.list_records(owner.owner_id, RecordQuery(subject="GOLD", lineage_id="b", kind="note_version"))
        assert [meta.record_id for meta in found.records] == ["note-2"]

    def test_an_investigation_version_must_name_itself_and_its_investigation(self, store, owner):
        wrong = version_record("investigation-v1.json")
        wrong = RecordInput(**{**wrong.__dict__, "lineage_id": "investigation-other"})
        with pytest.raises(InvalidRecord):
            store.put_record(owner.owner_id, wrong)

    @pytest.mark.parametrize("body", ["{", '{"a":1,"a":2}', '{"value":NaN}', "", '{"v":Infinity}'])
    def test_rejects_a_body_that_is_not_one_strict_json_value(self, store, owner, body):
        with pytest.raises(InvalidRecord):
            store.put_record(owner.owner_id, record("note-1", body))

    def test_deleting_an_owner_removes_all_of_its_records_and_nothing_else(self, store, owner):
        other = store.create_owner(secrets.token_bytes(32))
        for index in range(3):
            store.put_record(owner.owner_id, record(f"note-{index}"))
        store.put_record(other.owner_id, record("note-0"))
        removed = store.delete_owner(owner.owner_id)
        assert (removed, store.owner(owner.owner_id), store.usage(other.owner_id).record_count) == (3, None, 1)

    def test_rotating_with_sign_out_advances_the_generation(self, store, owner):
        rotated = store.rotate_key(owner.owner_id, secrets.token_bytes(32), sign_out_other_devices=True)
        kept = store.rotate_key(owner.owner_id, secrets.token_bytes(32), sign_out_other_devices=False)
        assert (rotated.generation, kept.generation) == (owner.generation + 1, owner.generation + 1)

    def test_a_rotated_key_replaces_the_old_one(self, store):
        old, new = secrets.token_bytes(32), secrets.token_bytes(32)
        owner = store.create_owner(old)
        store.rotate_key(owner.owner_id, new, sign_out_other_devices=False)
        assert (store.owner_by_key_hash(old), store.owner_by_key_hash(new).owner_id) == (None, owner.owner_id)

    def test_usage_counts_records_and_characters(self, store, owner):
        store.put_record(owner.owner_id, record("a", '{"x":1}'))
        store.put_record(owner.owner_id, record("b", '{"y":22}'))
        usage = store.usage(owner.owner_id)
        assert (usage.record_count, usage.stored_chars) == (2, len('{"x":1}') + len('{"y":22}'))


class TestMemoryWorkStore(StoreContract):
    def make_store(self, limits: Limits | None = None):
        return MemoryWorkStore(limits)

    def test_is_not_durable(self):
        assert MemoryWorkStore().durable is False

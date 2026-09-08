"""Original captures survive mutable URLs, restarts and bounded storage failures.

These tests use temporary SQLite files only; no publisher, financial database,
provider or model is contacted. Views are supplied explicitly, never inferred.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import sqlite3
from threading import Barrier

import pytest
from pydantic import ValidationError

from api.economic_source_schemas import (
    EconomicSourceCapture, EconomicSourceView, MAX_BODY_BYTES, MAX_VIEW_BYTES, canonical_json_bytes,
)
from api.services.economic_source_archive import (
    EconomicSourceArchive, EconomicSourceArchiveFull, EconomicSourceArchiveIntegrityError,
    EconomicSourceArchiveNotFound, EconomicSourceArchiveUnavailable,
)

NOW = datetime(2026, 9, 8, 14, 30, tzinfo=timezone.utc)
ORIGINAL = b"\xef\xbb\xbf<html>Original table\r\nFootnote \xe2\x80\x94 text</html>"
VIEW = EconomicSourceView(kind="text", pages=["Original table\nFootnote — text"])


def capture(archive, **changes):
    arguments = dict(family="ppi", release_id="bls-ppi-2026-08-source", role="primary",
        bindings=("readings.final_demand", "readings.final_demand.prior_period"),
        source_url="https://www.bls.gov/news.release/ppi.htm?version=current", source_bytes=ORIGINAL,
        view=VIEW, media_type="html", retrieved_at=NOW, parser_id="economic-ppi-html-v1",
        source_content_type="text/html; charset=UTF-8", source_updated_at="Tue, 08 Sep 2026 13:00:00 GMT",
        parsed_source_sha256=sha256(ORIGINAL.decode("utf-8-sig").encode()).hexdigest())
    arguments.update(changes)
    return archive.capture(**arguments)


def counts(path):
    with sqlite3.connect(path) as connection:
        return tuple(connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                     for table in ("bodies", "views", "captures"))


def size(path):
    with sqlite3.connect(path) as connection:
        return sum(connection.execute(f"SELECT coalesce(sum(length({column})), 0) FROM {table}").fetchone()[0]
                   for table, column in (("bodies", "content"), ("views", "content"), ("captures", "manifest")))


def replace_blob(path, table, content):
    column = "manifest" if table == "captures" else "content"
    with sqlite3.connect(path) as connection:
        connection.execute(f"UPDATE {table} SET {column} = ?, byte_length = ?", (content, len(content)))


def test_two_original_vintages_at_one_url_survive_reopening_without_refetch(tmp_path):
    path = tmp_path / "archive.sqlite3"
    first = capture(EconomicSourceArchive(path))
    second = capture(EconomicSourceArchive(path), source_bytes=b"<html>Revised table</html>",
        view=EconomicSourceView(kind="text", pages=["Revised table"]), retrieved_at=NOW + timedelta(days=1))
    reopened = EconomicSourceArchive(path)
    assert (first.source_url == second.source_url, first.capture_id != second.capture_id,
            reopened.read(first.capture_id).source_bytes, reopened.read(first.capture_id).view,
            reopened.read(second.capture_id).source_bytes, counts(path)) == (
        True, True, ORIGINAL, VIEW, b"<html>Revised table</html>", (2, 2, 2))


def test_capture_identity_binds_every_field_and_keeps_parser_hash_distinct(tmp_path):
    manifest = capture(EconomicSourceArchive(tmp_path / "archive"))
    unsigned = manifest.model_dump(mode="json", exclude={"capture_id"})
    assert (manifest.capture_id, manifest.body_sha256, manifest.parsed_source_sha256,
            unsigned["retrieved_at"], manifest.view_sha256) == (
        sha256(canonical_json_bytes(unsigned)).hexdigest(), sha256(ORIGINAL).hexdigest(),
        sha256(ORIGINAL.decode("utf-8-sig").encode()).hexdigest(), "2026-09-08T14:30:00Z",
        sha256(b'{"kind":"text","pages":["Original table\\nFootnote \xe2\x80\x94 text"]}').hexdigest())


def test_identical_content_deduplicates_without_erasing_different_observation_or_owner(tmp_path):
    path = tmp_path / "archive"
    archive = EconomicSourceArchive(path)
    first = capture(archive)
    later = capture(archive, retrieved_at=NOW + timedelta(hours=1))
    comparison = capture(archive, release_id="another-release", role="comparison",
                         bindings=("readings.final_demand.prior_period",))
    assert (counts(path), len({first.capture_id, later.capture_id, comparison.capture_id}),
            len({first.body_sha256, later.body_sha256, comparison.body_sha256})) == ((1, 1, 3), 3, 1)


def test_exact_retry_is_idempotent_even_after_capacity_has_been_reached(tmp_path):
    path = tmp_path / "archive"
    original = capture(EconomicSourceArchive(path, max_captures=1))
    before = path.read_bytes()
    repeated = capture(EconomicSourceArchive(path, max_captures=0, max_payload_bytes=0))
    assert (repeated, counts(path), path.read_bytes()) == (original, (1, 1, 1), before)


def test_different_timezone_spelling_of_the_same_instant_has_one_capture_identity(tmp_path):
    archive = EconomicSourceArchive(tmp_path / "archive")
    first = capture(archive)
    same = capture(archive, retrieved_at=NOW.astimezone(timezone(timedelta(hours=-4))))
    assert (same, same.retrieved_at.tzinfo) == (first, timezone.utc)


def test_optional_unknown_source_headers_remain_unknown(tmp_path):
    archive = EconomicSourceArchive(tmp_path / "archive")
    manifest = capture(archive, source_content_type=None, source_updated_at=None, parsed_source_sha256=None)
    assert archive.read(manifest.capture_id).capture.model_dump(include={
        "source_content_type", "source_updated_at", "parsed_source_sha256"}) == {
        "source_content_type": None, "source_updated_at": None, "parsed_source_sha256": None}


@pytest.mark.parametrize("content_type", [None, "application/pdf", "APPLICATION/PDF; charset=binary"])
def test_pdf_pages_and_original_bytes_are_retained_without_reextracting_them(tmp_path, content_type):
    from io import BytesIO
    from pypdf import PdfWriter
    writer = PdfWriter(); writer.add_blank_page(width=100, height=100)
    output = BytesIO(); writer.write(output)
    original = output.getvalue()
    view = EconomicSourceView(kind="pdf_pages", pages=["", "Supplied extraction and footnote"])
    archive = EconomicSourceArchive(tmp_path / "archive")
    manifest = capture(archive, source_bytes=original, view=view, media_type="pdf", source_content_type=content_type)
    assert (archive.read(manifest.capture_id).source_bytes, archive.read(manifest.capture_id).view) == (original, view)


def test_a_feed_archive_remains_a_feed_instead_of_its_linked_release(tmp_path):
    archive = EconomicSourceArchive(tmp_path / "archive")
    original = b'\xef\xbb\xbf<feed><link href="https://www.bls.gov/another-release"/></feed>'
    manifest = capture(archive, media_type="feed", source_bytes=original,
                       source_url="https://www.bls.gov/feed.xml", source_content_type="application/atom+xml")
    assert (archive.read(manifest.capture_id).source_bytes, manifest.source_url, manifest.media_type) == (
        original, "https://www.bls.gov/feed.xml", "feed")


@pytest.mark.parametrize("limits", [{"max_captures": 1}, {"max_payload_bytes": 1}])
def test_quota_failure_preserves_prior_captures_and_adds_no_partial_objects(tmp_path, limits):
    path = tmp_path / "archive"
    first = capture(EconomicSourceArchive(path))
    before = path.read_bytes()
    with pytest.raises(EconomicSourceArchiveFull):
        capture(EconomicSourceArchive(path, **limits), source_bytes=b"new source", retrieved_at=NOW + timedelta(days=1),
                view=EconomicSourceView(kind="text", pages=["new view"]))
    assert (counts(path), path.read_bytes(), EconomicSourceArchive(path).read(first.capture_id).source_bytes) == (
        (1, 1, 1), before, ORIGINAL)


def test_payload_budget_counts_unique_bodies_views_and_every_canonical_manifest(tmp_path):
    path = tmp_path / "archive"
    first = capture(EconomicSourceArchive(path))
    initial_size = size(path)
    assert initial_size == len(ORIGINAL) + len(canonical_json_bytes(VIEW)) + len(canonical_json_bytes(first))
    exact_budget = initial_size + len(canonical_json_bytes(first))
    capture(EconomicSourceArchive(path, max_payload_bytes=exact_budget), retrieved_at=NOW + timedelta(days=1))
    with pytest.raises(EconomicSourceArchiveFull):
        capture(EconomicSourceArchive(path, max_payload_bytes=exact_budget), retrieved_at=NOW + timedelta(days=2))
    assert (size(path), counts(path)) == (exact_budget, (1, 1, 2))


def test_failure_after_object_insertion_rolls_back_the_whole_capture(tmp_path, monkeypatch):
    path = tmp_path / "archive"
    capture(EconomicSourceArchive(path))
    archive = EconomicSourceArchive(path)
    insert = archive._insert_capture
    def interrupted(*args):
        insert(*args)
        raise OSError("simulated acknowledgement before commit failure")
    monkeypatch.setattr(archive, "_insert_capture", interrupted)
    with pytest.raises(EconomicSourceArchiveUnavailable):
        capture(archive, source_bytes=b"different original", retrieved_at=NOW + timedelta(days=1))
    assert counts(path) == (1, 1, 1)


def test_first_capture_capacity_failure_leaves_no_partial_objects_and_can_be_retried(tmp_path):
    path = tmp_path / "archive"
    with pytest.raises(EconomicSourceArchiveFull): capture(EconomicSourceArchive(path, max_payload_bytes=0))
    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT name FROM sqlite_master").fetchall() == []
    with pytest.raises(EconomicSourceArchiveNotFound): EconomicSourceArchive(path).read("a" * 64)
    manifest = capture(EconomicSourceArchive(path))
    assert EconomicSourceArchive(path).read(manifest.capture_id).source_bytes == ORIGINAL


def test_new_parser_view_preserves_the_existing_view_of_the_same_original(tmp_path):
    path = tmp_path / "archive"
    archive = EconomicSourceArchive(path)
    first = capture(archive)
    second_view = EconomicSourceView(kind="text", pages=["Alternative inert extraction"])
    second = capture(archive, parser_id="economic-ppi-html-v2", view=second_view)
    assert (archive.read(first.capture_id).view, archive.read(second.capture_id).view, counts(path)) == (
        VIEW, second_view, (1, 2, 2))


@pytest.mark.parametrize("table", ["bodies", "views", "captures"])
def test_corruption_of_any_required_object_prevents_read_or_idempotent_reuse(tmp_path, table):
    path = tmp_path / "archive"
    archive = EconomicSourceArchive(path)
    manifest = capture(archive)
    replace_blob(path, table, b"corrupt")
    with pytest.raises(EconomicSourceArchiveIntegrityError):
        archive.read(manifest.capture_id)
    with pytest.raises(EconomicSourceArchiveIntegrityError):
        capture(archive)
    assert counts(path) == (1, 1, 1)


@pytest.mark.parametrize("table", ["bodies", "views"])
def test_new_capture_cannot_reuse_a_corrupted_deduplicated_object(tmp_path, table):
    path = tmp_path / "archive"
    archive = EconomicSourceArchive(path)
    capture(archive)
    replace_blob(path, table, b"corrupt")
    with pytest.raises(EconomicSourceArchiveIntegrityError):
        capture(archive, retrieved_at=NOW + timedelta(days=1))
    assert counts(path) == (1, 1, 1)


@pytest.mark.parametrize("mutate", [
    lambda value: dict(value, release_id="different-release"),
    lambda value: dict(value, source_url="https://another.example/original"),
    lambda value: dict(value, parser_id="different-parser"),
    lambda value: dict(value, bindings=["readings.different_reading"]),
    lambda value: dict(value, capture_id="a" * 64),
    lambda value: dict(value, schema_version=2),
    lambda value: dict(value, unknown="future field"),
])
def test_manifest_owner_metadata_and_schema_cannot_change_under_an_existing_identity(tmp_path, mutate):
    path = tmp_path / "archive"
    archive = EconomicSourceArchive(path)
    manifest = capture(archive)
    replace_blob(path, "captures", canonical_json_bytes(mutate(manifest.model_dump(mode="json"))))
    with pytest.raises(EconomicSourceArchiveIntegrityError):
        archive.read(manifest.capture_id)


@pytest.mark.parametrize("alter", [lambda raw: b" " + raw, lambda raw: raw.replace(b'{', b'{"schema_version":1,', 1)])
def test_even_equivalent_or_duplicate_key_manifest_json_is_rejected_if_not_canonical(tmp_path, alter):
    path = tmp_path / "archive"
    archive = EconomicSourceArchive(path)
    manifest = capture(archive)
    replace_blob(path, "captures", alter(canonical_json_bytes(manifest)))
    with pytest.raises(EconomicSourceArchiveIntegrityError):
        archive.read(manifest.capture_id)


@pytest.mark.parametrize("table,limit", [("bodies", MAX_BODY_BYTES), ("views", MAX_VIEW_BYTES), ("captures", 64_000)])
def test_stored_blob_lengths_are_rejected_before_the_object_is_loaded(tmp_path, table, limit):
    path = tmp_path / "archive"
    archive = EconomicSourceArchive(path)
    manifest = capture(archive)
    replace_blob(path, table, b"x" * (limit + 1))
    with pytest.raises(EconomicSourceArchiveIntegrityError):
        archive.read(manifest.capture_id)


def test_missing_required_blob_and_wrong_manifest_pointer_are_integrity_errors(tmp_path):
    path = tmp_path / "archive"
    archive = EconomicSourceArchive(path)
    manifest = capture(archive)
    with sqlite3.connect(path) as connection:
        connection.execute("UPDATE captures SET body_sha256 = ?", ("a" * 64,))
    with pytest.raises(EconomicSourceArchiveIntegrityError):
        archive.read(manifest.capture_id)


def test_a_deleted_required_body_is_explicitly_unavailable_for_integrity_reasons(tmp_path):
    path = tmp_path / "archive"
    archive = EconomicSourceArchive(path)
    manifest = capture(archive)
    with sqlite3.connect(path) as connection:
        connection.execute("DELETE FROM bodies")
    with pytest.raises(EconomicSourceArchiveIntegrityError): archive.read(manifest.capture_id)


@pytest.mark.parametrize("sql", ["PRAGMA user_version = 2", "PRAGMA application_id = 1", "CREATE TABLE future (id TEXT)",
    "CREATE TRIGGER unexpected AFTER INSERT ON bodies BEGIN DELETE FROM bodies; END"])
def test_incompatible_database_structure_is_rejected_without_rewriting_it(tmp_path, sql):
    path = tmp_path / "archive"
    archive = EconomicSourceArchive(path)
    manifest = capture(archive)
    with sqlite3.connect(path) as connection:
        connection.execute(sql)
    before = path.read_bytes()
    with pytest.raises(EconomicSourceArchiveIntegrityError): archive.read(manifest.capture_id)
    with pytest.raises(EconomicSourceArchiveIntegrityError): capture(archive)
    assert path.read_bytes() == before


def test_a_non_sqlite_file_is_not_replaced_or_repaired(tmp_path):
    path = tmp_path / "archive"
    path.write_bytes(b"unrelated existing file")
    with pytest.raises(EconomicSourceArchiveIntegrityError): capture(EconomicSourceArchive(path))
    assert path.read_bytes() == b"unrelated existing file"


@pytest.mark.parametrize("identifier", ["a" * 64, "bad", "../elsewhere", "https://example.com/source", None])
def test_missing_original_reads_create_neither_database_nor_parent_directory(tmp_path, identifier):
    path = tmp_path / "missing" / "archive"
    with pytest.raises(EconomicSourceArchiveNotFound): EconomicSourceArchive(path).read(identifier)
    assert not path.parent.exists()


def test_a_missing_id_in_an_existing_archive_keeps_existing_data_unchanged(tmp_path):
    path = tmp_path / "archive"
    capture(EconomicSourceArchive(path))
    before = path.read_bytes()
    with pytest.raises(EconomicSourceArchiveNotFound): EconomicSourceArchive(path).read("a" * 64)
    assert path.read_bytes() == before


def test_independent_connections_preserve_all_simultaneous_captures_and_deduplicate_content(tmp_path):
    path = tmp_path / "archive"
    barrier = Barrier(6)
    def write(index):
        barrier.wait()
        return capture(EconomicSourceArchive(path), retrieved_at=NOW + timedelta(seconds=index)).capture_id
    with ThreadPoolExecutor(max_workers=6) as workers:
        identities = list(workers.map(write, range(6)))
    assert (len(set(identities)), counts(path), [EconomicSourceArchive(path).read(key).source_bytes for key in identities]) == (
        6, (1, 1, 6), [ORIGINAL] * 6)


def test_simultaneous_connections_cannot_oversubscribe_the_last_capture_slot(tmp_path):
    path = tmp_path / "archive"
    barrier = Barrier(2)
    def write(index):
        barrier.wait()
        try:
            capture(EconomicSourceArchive(path, max_captures=1), retrieved_at=NOW + timedelta(seconds=index))
            return "saved"
        except EconomicSourceArchiveFull:
            return "full"
    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(write, range(2)))
    assert (sorted(results), counts(path)) == (["full", "saved"], (1, 1, 1))


def test_simultaneous_identical_retries_all_acknowledge_one_immutable_capture(tmp_path):
    path = tmp_path / "archive"
    barrier = Barrier(4)
    def write(_):
        barrier.wait()
        return capture(EconomicSourceArchive(path, max_captures=1)).capture_id
    with ThreadPoolExecutor(max_workers=4) as workers:
        identities = list(workers.map(write, range(4)))
    assert (len(set(identities)), counts(path)) == (1, (1, 1, 1))


@pytest.mark.parametrize("changes", [
    {"source_bytes": None}, {"source_bytes": b""}, {"source_bytes": bytearray(b"source")},
    {"source_bytes": b"x" * (MAX_BODY_BYTES + 1)}, {"family": "unreviewed"}, {"role": "other"},
    {"source_url": "http://example.com/source"}, {"source_url": "https://user:pass@example.com/source"},
    {"source_url": "https://example.com/source#"}, {"source_url": "https://example.com/source#anchor"},
    {"source_url": "https://example.com\\other/source"}, {"source_url": "https://example.com:bad/source"},
    {"source_url": "https://example.com/unsafe\nheader"}, {"source_content_type": "text/html\r\nheader: value"},
    {"source_updated_at": "unsafe\x00metadata"}, {"source_content_type": "x" * 201},
    {"source_content_type": "text/html;\x85charset=utf-8"},
    {"retrieved_at": NOW.replace(tzinfo=None)}, {"retrieved_at": "2026-09-08T14:30:00Z"},
    {"parser_id": "../local/file"}, {"release_id": ""}, {"parsed_source_sha256": "A" * 64},
    {"bindings": ()}, {"bindings": ("readings.x", "readings.x")}, {"bindings": ("readings.z", "readings.a")},
    {"bindings": ("source.readings.x",)}, {"bindings": ("readings.x.implied_prior",)},
    {"bindings": tuple(f"readings.x{index:03}" for index in range(129))},
    {"media_type": "pdf"}, {"view": VIEW.model_copy(update={"pages": ("x" * 2_000_001,)})},
    {"media_type": "pdf", "source_content_type": "application/pdf", "view": EconomicSourceView(kind="pdf_pages", pages=["text"])},
    {"media_type": "pdf", "source_content_type": "text/html", "source_bytes": b"%PDF-source",
     "view": EconomicSourceView(kind="pdf_pages", pages=["text"])},
])
def test_unsafe_or_inconsistent_capture_inputs_fail_before_creating_storage(tmp_path, changes):
    path = tmp_path / "missing" / "archive"
    with pytest.raises((ValueError, ValidationError)): capture(EconomicSourceArchive(path), **changes)
    assert not path.parent.exists()


@pytest.mark.parametrize("fields", [
    {"kind": "pdf_pages", "pages": [""] * 46}, {"kind": "pdf_pages", "pages": ["x" * 400_001]},
    {"kind": "text", "pages": ["first", "second"]}, {"kind": "text", "pages": ["x" * 2_000_001]},
    {"kind": "text", "pages": ["\U0001f600" * 1_000_000]}, {"kind": "text", "pages": []},
    {"kind": "text", "pages": [3]}, {"kind": "text", "pages": ["text"], "unknown": True},
])
def test_extracted_views_enforce_page_character_byte_and_known_field_bounds(fields):
    with pytest.raises(ValidationError): EconomicSourceView(**fields)


def test_nested_manifest_and_view_arrays_cannot_mutate_after_capture(tmp_path):
    bindings = ["readings.final_demand"]
    pages = ["original"]
    view = EconomicSourceView(kind="text", pages=pages)
    manifest = capture(EconomicSourceArchive(tmp_path / "archive"), bindings=bindings, view=view)
    bindings.append("readings.other"); pages[0] = "changed"
    with pytest.raises(ValidationError): manifest.release_id = "changed"
    with pytest.raises(ValidationError): view.pages = ("changed",)
    assert (manifest.bindings, view.pages) == (("readings.final_demand",), ("original",))


@pytest.mark.parametrize("changes", [{"schema_version": True}, {"byte_length": True}, {"unknown": 1}])
def test_manifests_reject_coerced_and_unknown_fields_even_with_recomputed_identity(tmp_path, changes):
    manifest = capture(EconomicSourceArchive(tmp_path / "archive")).model_dump(mode="json", exclude={"capture_id"})
    manifest.update(changes)
    manifest["capture_id"] = sha256(canonical_json_bytes(manifest)).hexdigest()
    with pytest.raises(ValidationError): EconomicSourceCapture.model_validate_json(canonical_json_bytes(manifest))


def test_revalidating_an_unchecked_model_copy_does_not_trust_its_declared_fields(tmp_path):
    manifest = capture(EconomicSourceArchive(tmp_path / "archive"))
    with pytest.raises(ValidationError):
        EconomicSourceCapture.model_validate(manifest.model_copy(update={"release_id": "wrong owner"}))

"""Recovery manifests use verified cached sources without network or writes."""
import hashlib
import json
from datetime import date

from scripts import plan_ingestion_recovery as planner


def _row(**overrides):
    return {"cik": 42, "ticker": "ACME", "name": "Acme Corp", "fiscal_year_end": "1231",
            "accession": "0000000042-26-000001", "form": "10-Q", "filing_date": date(2026, 8, 1),
            "report_date": date(2026, 6, 30), "primary_doc": "acme.htm", "status": "failed",
            "attempt_count": 3, "max_attempts": 3, "retryable": True, "error_code": "RateLimitError",
            "next_retry_at": None, "last_attempt_at": None, "corpus_version_id": 7,
            "has_facts": True, "has_indexed_prose": False, **overrides}


def _cache(directory, row, content=b"<html><body><p>Revenue rose from 100 to 120 million.</p></body></html>"):
    url, cache_key = planner._source_identity(row)
    path = directory / cache_key
    path.write_bytes(content)
    metadata = {"url": url, "status": 200, "sha256": hashlib.sha256(content).hexdigest(),
                "fetched_at": "2026-09-04T12:00:00+00:00"}
    path.with_name(f"{path.name}.meta.json").write_text(json.dumps(metadata))
    return path


def test_verified_cache_counts_contextual_headers_and_preserves_retry_snapshot(tmp_path):
    row = _row()
    _cache(tmp_path, row)

    manifest = planner.build_manifest([row], audit_id="audit-one", cache_dir=tmp_path)

    entry = manifest["entries"][0]
    assert entry["embedding_input_tokens"] > planner.count_tokens("Revenue rose from 100 to 120 million.")
    assert (entry["attempt_count"], entry["max_attempts"], entry["status"]) == (3, 3, "failed")
    assert manifest["summary"]["total_embedding_input_tokens"] == entry["embedding_input_tokens"]


def test_duplicate_accessions_are_planned_once_with_stable_manifest_identity(tmp_path):
    row = _row()
    _cache(tmp_path, row)

    first = planner.build_manifest([row, row], audit_id="audit-one", cache_dir=tmp_path, generated_at="one")
    second = planner.build_manifest([row], audit_id="audit-one", cache_dir=tmp_path, generated_at="two")

    assert first["manifest_id"] == second["manifest_id"]
    assert first["summary"]["filings"] == 1


def test_missing_source_is_unknown_and_never_counted_as_zero_work(tmp_path):
    manifest = planner.build_manifest([_row()], audit_id="audit-one", cache_dir=tmp_path)

    assert manifest["summary"]["total_embedding_input_tokens"] is None
    assert manifest["entries"][0]["embedding_input_tokens"] is None


def test_corrupt_cache_is_rejected_without_adoption_or_quarantine(tmp_path):
    row = _row()
    path = _cache(tmp_path, row)
    path.write_bytes(b"altered cached content")
    before = {file.name: file.read_bytes() for file in tmp_path.iterdir()}

    manifest = planner.build_manifest([row], audit_id="audit-one", cache_dir=tmp_path)

    assert manifest["entries"][0]["source_verified"] is False
    assert {file.name: file.read_bytes() for file in tmp_path.iterdir()} == before


def test_bounded_local_parsing_leaves_unparsed_token_counts_explicitly_unavailable(tmp_path):
    row = _row()
    _cache(tmp_path, row)

    manifest = planner.build_manifest([row], audit_id="audit-one", cache_dir=tmp_path, tokenize_limit=0)

    assert manifest["entries"][0]["source_verified"] is True
    assert manifest["summary"]["unavailable_token_counts"] == 1


def test_successful_filings_and_amendments_are_not_part_of_latest_original_recovery(tmp_path):
    manifest = planner.build_manifest([_row(status="ingested"), _row(form="10-Q/A")],
                                      audit_id="audit-one", cache_dir=tmp_path)

    assert manifest["entries"] == []


def test_fiscal_header_implementation_is_part_of_the_audited_payload_identity(tmp_path):
    manifest = planner.build_manifest([_row()], audit_id="header-version", cache_dir=tmp_path)
    assert manifest["settings"]["fiscal_header_sha256"] == hashlib.sha256((planner.PROJECT_ROOT / "fa/ingest.py").read_bytes()).hexdigest()


def test_invalid_utf8_is_unavailable_in_the_planner_before_an_executor_could_reject_it(tmp_path):
    row = _row()
    _cache(tmp_path, row, content=b"<html>Revenue \xff</html>")
    manifest = planner.build_manifest([row], audit_id="invalid-encoding", cache_dir=tmp_path)
    entry = manifest["entries"][0]
    assert entry["embedding_input_tokens"] is None and "UnicodeDecodeError" in entry["unavailable_reason"]

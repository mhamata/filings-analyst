"""Every tier S ingest golden recomputes exactly with the current Python code.

tests/golden/ingest/*.json (format fa-ingest-golden-v1, scripts/capture_ingest_golden.py)
hold what the Python ingest stages produce on committed SEC bytes: companyfacts
flattening, submissions to filing records, the press-release exhibit pick, HTML
to text, Item and press-release splitting, the inline-XBRL fiscal label,
chunking (with synthetic edge cases) and the 10-K risk-heading comparison.
They are the reference the Rust ingest port is held to. Everything replays
offline: no database, no EDGAR cache, no network.
"""
from __future__ import annotations

import gzip
import importlib.util
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
GOLDEN_DIR = ROOT / "tests" / "golden" / "ingest"
SCRIPT = ROOT / "scripts" / "capture_ingest_golden.py"


def _load_capture():
    spec = importlib.util.spec_from_file_location("capture_ingest_golden", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    # Dataclasses resolve their annotations through sys.modules while loading.
    sys.modules.setdefault(spec.name, module)
    spec.loader.exec_module(module)
    return sys.modules[spec.name]


capture = _load_capture()
FILE_KEYS = ["schema", "group", "generated_by", "python", "source_commit", "libraries", "inputs", "cases"]


def _regenerate(group: str) -> str:
    return (f"If this change is intended, regenerate deliberately and review the diff: "
            f"python scripts/capture_ingest_golden.py --groups {group}"
            + (" --corpus" if group.startswith("heading_diff") else "")
            + ". Otherwise a Python change altered what the ingest produces.")


@pytest.fixture(scope="module")
def recomputed() -> dict[str, str]:
    """Every tier S group recomputed from the committed inputs, rendered like the committed files."""
    commit = capture.source_commit()
    groups = capture.tier_s_groups(list(capture.GROUPS), check=True)
    return {group.name: capture.render(group, commit) for group in groups}


# Case files that live beside the capture groups but are written by another
# script and replayed only by the Rust tests, with their own format marker.
# They are named here one by one so an unlisted file still fails the check.
NON_CAPTURE_CASE_FILES = {
    # scripts/fa_cache_parity.py cases -> rust/fa-ingest/tests/cache_read.rs
    "cache_read": "fa-cache-read-cases-v1",
}


def test_every_group_has_a_committed_golden_file():
    group_files = [path.stem for path in GOLDEN_DIR.glob("*.json")
                   if path != capture.MANIFEST_M and path.stem not in NON_CAPTURE_CASE_FILES]
    assert sorted(group_files) == sorted(capture.GROUPS)


@pytest.mark.parametrize("name", sorted(NON_CAPTURE_CASE_FILES))
def test_non_capture_case_files_are_not_capture_groups(name):
    data = json.loads((GOLDEN_DIR / f"{name}.json").read_text(encoding="utf-8"))
    assert name not in capture.GROUPS
    assert data.get("format") == NON_CAPTURE_CASE_FILES[name] and "schema" not in data


def test_tier_m_manifest_names_each_source_by_its_url_digest():
    """Tier M replays only with the local cache; its committed manifest must still be self-consistent."""
    manifest = json.loads(capture.MANIFEST_M.read_text())
    assert manifest["schema"] == "fa-ingest-golden-v1" and manifest["tier"] == "M"
    assert all(capture.url_sha256(item["url"]) == item["url_sha256"] for item in manifest["sources"])
    assert len({item["id"] for item in manifest["cases"]}) == len(manifest["cases"])
    assert {item["group"] for item in manifest["cases"]} == set(capture.TIER_M_GROUPS)


@pytest.mark.parametrize("group", capture.GROUPS)
def test_group_recomputes_exactly_from_committed_inputs(group, recomputed):
    committed = (GOLDEN_DIR / f"{group}.json").read_text()
    if capture.comparable(committed) != capture.comparable(recomputed[group]):
        pytest.fail(f"{group}: {capture.describe_difference(committed, recomputed[group])}. {_regenerate(group)}")


@pytest.mark.parametrize("group", capture.GROUPS)
def test_golden_file_layout_is_the_documented_format(group):
    data = json.loads((GOLDEN_DIR / f"{group}.json").read_text())
    assert list(data) == FILE_KEYS
    assert data["schema"] == "fa-ingest-golden-v1"
    assert all(list(item) == ["id", "fn", "args", "result", "error"] for item in data["cases"])
    assert len({item["id"] for item in data["cases"]}) == len(data["cases"])


def test_committed_inputs_match_their_recorded_digests():
    sources = json.loads((GOLDEN_DIR / "inputs" / "sources.json").read_text())
    for entry in sources["blobs"]:
        content = gzip.decompress((ROOT / entry["blob"]).read_bytes())
        assert capture.sha256_bytes(content) == entry["content_sha256"], entry["url"]
        assert capture.url_sha256(entry["url"]) == entry["url_sha256"]


def test_split_offsets_reconstruct_every_section_from_the_committed_text():
    """The Rust split and chunk ports rebuild their inputs from these offsets."""
    for item in json.loads((GOLDEN_DIR / "split_sections.json").read_text())["cases"]:
        text = gzip.decompress((ROOT / item["args"]["text_file"]).read_bytes()).decode("utf-8")
        raw = text.encode("utf-8")
        for section in item["result"]["sections"]:
            body = text[section["start"]:section["end"]]
            assert raw[section["byte_start"]:section["byte_end"]].decode("utf-8") == body
            assert capture.sha256_text(body) == section["sha256"], (item["id"], section["label"])


def test_offline_client_cannot_touch_a_cache_directory(tmp_path):
    client = capture.OfflineEdgarClient({"https://example.test/a.json": b"not json"}.__getitem__)
    with pytest.raises(capture.GoldenError):
        client.get_json("https://example.test/a.json")
    assert not any(tmp_path.iterdir())
    assert not client.cache.exists()

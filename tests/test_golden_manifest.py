"""Evaluation datasets cannot change silently: every byte is pinned in a manifest."""
from __future__ import annotations

import hashlib
from pathlib import Path

from eval.golden_manifest import (
    MANIFEST_RELATIVE_PATH,
    UPDATE_COMMAND,
    drift_message,
    find_drift,
    load_manifest,
    tracked_files,
    write_manifest,
)
from scripts import update_golden_manifest

REQUIRED_DATASETS = {
    "eval/analysis_fixtures.jsonl",
    "eval/benchmark_tasks_v1.jsonl",
    "eval/calibration_set.jsonl",
    "eval/golden_analysis.jsonl",
    "eval/golden_conversations.jsonl",
    "eval/golden_narrative.jsonl",
    "eval/golden_numeric.jsonl",
    "eval/golden_unanswerable.jsonl",
}


def _fake_repo(tmp_path: Path) -> Path:
    (tmp_path / "eval").mkdir()
    (tmp_path / "eval" / "golden_numeric.jsonl").write_text(
        '{"id": "num-1"}\n\n{"id": "num-2"}\n', encoding="utf-8")
    (tmp_path / "eval" / "calibration_set.jsonl").write_text(
        '{"id": "cal-1"}\n', encoding="utf-8")
    write_manifest(tmp_path)
    return tmp_path


def test_checked_in_datasets_match_the_golden_manifest():
    drift = find_drift()
    assert drift == [], drift_message(drift)


def test_manifest_pins_every_required_evaluation_dataset():
    assert REQUIRED_DATASETS <= set(load_manifest()["files"])


def test_manifest_lists_exactly_the_tracked_datasets_on_disk():
    assert sorted(load_manifest()["files"]) == tracked_files()


def _sha_prefix(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12]


def test_row_counts_ignore_blank_lines(tmp_path):
    root = _fake_repo(tmp_path)
    assert load_manifest(root)["files"]["eval/golden_numeric.jsonl"]["rows"] == 2


def test_an_edited_row_is_reported_by_file_name(tmp_path):
    root = _fake_repo(tmp_path)
    (root / "eval" / "golden_numeric.jsonl").write_text(
        '{"id": "num-1"}\n\n{"id": "num-2", "edited": true}\n', encoding="utf-8")

    assert [line.split(":")[0] for line in find_drift(root)] == ["eval/golden_numeric.jsonl"]


def test_a_new_dataset_matching_a_tracked_pattern_is_reported(tmp_path):
    root = _fake_repo(tmp_path)
    (root / "eval" / "golden_extra.jsonl").write_text('{"id": "x"}\n', encoding="utf-8")

    assert find_drift(root) == [
        "eval/golden_extra.jsonl: new dataset, not in the manifest (rows 1, sha256 "
        f"{_sha_prefix(root / 'eval' / 'golden_extra.jsonl')})"]


def test_a_deleted_dataset_is_reported(tmp_path):
    root = _fake_repo(tmp_path)
    (root / "eval" / "calibration_set.jsonl").unlink()

    assert find_drift(root) == [
        "eval/calibration_set.jsonl: listed in the manifest but missing from disk"]


def test_a_missing_manifest_is_reported_as_drift(tmp_path):
    (tmp_path / "eval").mkdir()
    assert find_drift(tmp_path) == [f"{MANIFEST_RELATIVE_PATH}: manifest is missing"]


def test_drift_message_tells_the_developer_to_update_the_manifest_deliberately():
    assert f"run `{UPDATE_COMMAND}` deliberately" in drift_message(["x: changed"])


def test_check_mode_exits_non_zero_and_names_the_drifted_file(tmp_path, capsys):
    root = _fake_repo(tmp_path)
    (root / "eval" / "golden_numeric.jsonl").write_text('{"id": "num-9"}\n', encoding="utf-8")

    exit_code = update_golden_manifest.main(["--check", "--root", str(root)])

    assert (exit_code, "eval/golden_numeric.jsonl" in capsys.readouterr().err) == (1, True)


def test_check_mode_exits_zero_when_nothing_changed(tmp_path):
    root = _fake_repo(tmp_path)
    assert update_golden_manifest.main(["--check", "--root", str(root)]) == 0


def test_check_mode_never_rewrites_the_manifest(tmp_path):
    root = _fake_repo(tmp_path)
    before = (root / MANIFEST_RELATIVE_PATH).read_bytes()
    (root / "eval" / "golden_numeric.jsonl").write_text('{"id": "num-9"}\n', encoding="utf-8")

    update_golden_manifest.main(["--check", "--root", str(root)])

    assert (root / MANIFEST_RELATIVE_PATH).read_bytes() == before


def test_write_mode_records_the_new_content(tmp_path):
    root = _fake_repo(tmp_path)
    (root / "eval" / "golden_numeric.jsonl").write_text('{"id": "num-9"}\n', encoding="utf-8")

    update_golden_manifest.main(["--root", str(root)])

    assert find_drift(root) == []


def test_manifest_output_is_deterministic(tmp_path):
    root = _fake_repo(tmp_path)
    first = (root / MANIFEST_RELATIVE_PATH).read_text(encoding="utf-8")
    write_manifest(root)
    assert (root / MANIFEST_RELATIVE_PATH).read_text(encoding="utf-8") == first

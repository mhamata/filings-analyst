"""Golden datasets fail closed before a benchmark can spend model calls."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from eval.datasets import DatasetValidationError, load_golden_sets, load_jsonl


def _write(path: Path, rows: list[dict]) -> None:
    path.write_text(
        "".join(json.dumps(row) + "\n" for row in rows),
        encoding="utf-8",
    )


def test_full_release_sets_load_all_checked_in_cases():
    golden = load_golden_sets()

    assert len(golden.numeric) == 68
    assert len(golden.narrative) == 12
    assert len(golden.unanswerable) == 10
    assert len({row["id"] for row in golden.numeric}) == 68
    normalized_questions = {
        " ".join(row["question"].casefold().split())
        for row in golden.numeric
    }
    assert len(normalized_questions) == 68


def test_quick_mode_is_a_deterministic_small_subset():
    first = load_golden_sets(quick=True, seed=37)
    second = load_golden_sets(quick=True, seed=37)

    assert [row["id"] for row in first.numeric] == [
        row["id"] for row in second.numeric]
    assert [len(first.numeric), len(first.narrative), len(first.unanswerable)] == [
        6, 6, 6]


def test_duplicate_ids_are_rejected_at_load_time(tmp_path):
    row = {
        "id": "num-1", "kind": "numeric", "tickers": ["AAPL"],
        "metric": "revenue", "question": "Revenue?", "expected_value": 1,
        "unit": "USD", "period_end": "2026-01-01",
        "expected_accession": "0000000000-26-000001",
    }
    path = tmp_path / "numeric.jsonl"
    _write(path, [row, row])

    with pytest.raises(DatasetValidationError, match="duplicate id 'num-1'"):
        load_jsonl(path, kind="numeric")


def test_missing_ids_are_rejected_at_load_time(tmp_path):
    path = tmp_path / "narrative.jsonl"
    _write(path, [{
        "kind": "narrative", "tickers": ["AAPL"],
        "question": "What changed?", "anchor": "changed",
    }])

    with pytest.raises(DatasetValidationError, match="missing required fields: id"):
        load_jsonl(path, kind="narrative")


def test_duplicate_questions_are_rejected_even_when_ids_differ(tmp_path):
    base = {
        "kind": "numeric", "tickers": ["AAPL"], "metric": "revenue",
        "question": "What was revenue?", "expected_value": 1, "unit": "USD",
        "period_end": "2026-01-01",
        "expected_accession": "0000320193-26-000001",
    }
    path = tmp_path / "numeric.jsonl"
    _write(path, [{**base, "id": "num-1"}, {**base, "id": "num-2"}])

    with pytest.raises(DatasetValidationError, match="duplicate question"):
        load_jsonl(path, kind="numeric")

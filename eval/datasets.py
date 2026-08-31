"""Validated, reproducible loading for benchmark golden datasets.

The benchmark must validate the complete checked-in datasets before selecting
a quick subset.  Otherwise a duplicate or malformed record outside the quick
sample could remain invisible indefinitely.
"""
from __future__ import annotations

import hashlib
import json
import random
import re
from dataclasses import dataclass
from pathlib import Path

GOLDEN_DIR = Path(__file__).resolve().parent
SEED = 11


class DatasetValidationError(ValueError):
    """Raised when a golden dataset cannot be evaluated unambiguously."""


@dataclass(frozen=True)
class GoldenSets:
    numeric: list[dict]
    narrative: list[dict]
    unanswerable: list[dict]
    hashes: dict[str, str]


_FILES = {
    "numeric": "golden_numeric.jsonl",
    "narrative": "golden_narrative.jsonl",
    "unanswerable": "golden_unanswerable.jsonl",
}
_REQUIRED = {
    "numeric": {
        "id", "kind", "tickers", "metric", "question", "expected_value",
        "unit", "period_end", "expected_accession",
    },
    "narrative": {"id", "kind", "tickers", "question", "anchor"},
    "unanswerable": {"id", "kind", "tickers", "question", "expected"},
}
_QUICK_COUNTS = {"numeric": 6, "narrative": 6, "unanswerable": 6}
_WHITESPACE = re.compile(r"\s+")


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_jsonl(path: Path, *, kind: str) -> list[dict]:
    """Load and validate one JSONL file, including unique non-empty IDs."""
    if kind not in _REQUIRED:
        raise DatasetValidationError(f"unknown dataset kind: {kind}")
    rows: list[dict] = []
    seen: dict[str, int] = {}
    seen_questions: dict[str, int] = {}
    with path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as error:
                raise DatasetValidationError(
                    f"{path.name}:{line_number}: invalid JSON: {error.msg}"
                ) from error
            if not isinstance(row, dict):
                raise DatasetValidationError(
                    f"{path.name}:{line_number}: record must be an object")
            missing = sorted(field for field in _REQUIRED[kind]
                             if field not in row or row[field] in (None, ""))
            if missing:
                raise DatasetValidationError(
                    f"{path.name}:{line_number}: missing required fields: "
                    f"{', '.join(missing)}")
            record_id = row["id"]
            if not isinstance(record_id, str) or not record_id.strip():
                raise DatasetValidationError(
                    f"{path.name}:{line_number}: id must be a non-empty string")
            if record_id in seen:
                raise DatasetValidationError(
                    f"{path.name}:{line_number}: duplicate id {record_id!r}; "
                    f"first seen on line {seen[record_id]}")
            if row["kind"] != kind:
                raise DatasetValidationError(
                    f"{path.name}:{line_number}: expected kind {kind!r}, "
                    f"found {row['kind']!r}")
            normalized_question = _WHITESPACE.sub(
                " ", row["question"].strip().casefold())
            if normalized_question in seen_questions:
                raise DatasetValidationError(
                    f"{path.name}:{line_number}: duplicate question; first seen "
                    f"on line {seen_questions[normalized_question]}")
            seen[record_id] = line_number
            seen_questions[normalized_question] = line_number
            rows.append(row)
    if not rows:
        raise DatasetValidationError(f"{path.name}: dataset is empty")
    return rows


def load_golden_sets(
    directory: Path = GOLDEN_DIR,
    *,
    quick: bool = False,
    seed: int = SEED,
) -> GoldenSets:
    """Validate all three full sets, then optionally select a stable subset."""
    loaded: dict[str, list[dict]] = {}
    hashes: dict[str, str] = {}
    all_ids: dict[str, str] = {}
    for kind, filename in _FILES.items():
        path = directory / filename
        rows = load_jsonl(path, kind=kind)
        for row in rows:
            previous = all_ids.get(row["id"])
            if previous:
                raise DatasetValidationError(
                    f"id {row['id']!r} appears in both {previous} and {filename}")
            all_ids[row["id"]] = filename
        loaded[kind] = rows
        hashes[filename] = file_sha256(path)

    if quick:
        generator = random.Random(seed)
        for kind, rows in loaded.items():
            count = min(_QUICK_COUNTS[kind], len(rows))
            loaded[kind] = generator.sample(rows, count)

    return GoldenSets(
        numeric=loaded["numeric"],
        narrative=loaded["narrative"],
        unanswerable=loaded["unanswerable"],
        hashes=hashes,
    )

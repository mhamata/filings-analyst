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
from dataclasses import dataclass, field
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
    # Statement analysis reports; graded deterministically (eval/analysis_grader.py).
    analysis: list[dict] = field(default_factory=list)
    # Multi-turn conversations; graded deterministically (eval/conversation_grader.py).
    conversations: list[dict] = field(default_factory=list)


_FILES = {
    "numeric": "golden_numeric.jsonl",
    "narrative": "golden_narrative.jsonl",
    "unanswerable": "golden_unanswerable.jsonl",
    "analysis": "golden_analysis.jsonl",
    "conversations": "golden_conversations.jsonl",
}
_TURN_TYPES = {"narrative", "analysis", "explain_change", "numeric", "recent"}
_STATEMENTS = {"income", "balance", "cash_flow"}
_REQUIRED = {
    "numeric": {
        "id", "kind", "tickers", "metric", "question", "expected_value",
        "unit", "period_end", "expected_accession",
    },
    "narrative": {
        "id", "kind", "tickers", "forms", "question", "anchor",
        "anchor_ticker", "anchor_section", "anchor_accession",
        "reference_answer", "tags", "difficulty",
    },
    "unanswerable": {
        "id", "kind", "tickers", "question", "expected", "expected_reason",
    },
    "analysis": {
        "id", "kind", "tickers", "question", "statements", "sections", "tags",
        "difficulty",
    },
    "conversations": {"id", "kind", "tickers", "turns", "tags", "difficulty"},
}
_QUICK_COUNTS = {"numeric": 6, "narrative": 6, "unanswerable": 6, "analysis": 6, "conversations": 3}
_WHITESPACE = re.compile(r"\s+")
_ACCESSION = re.compile(r"^\d{10}-\d{2}-\d{6}$")
_DIFFICULTIES = {"easy", "medium", "hard"}
_EXPECTED_BEHAVIORS = {"abstain", "refuse", "refuse_or_answer_grounded"}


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
            _validate_record_shape(path.name, line_number, row, kind)
            if kind == "conversations":
                # A conversation carries its questions per turn; the duplicate
                # check reads the opening question.
                row["question"] = str((row.get("turns") or [{}])[0].get("question") or "")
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


def _validate_record_shape(
    filename: str,
    line_number: int,
    row: dict,
    kind: str,
) -> None:
    prefix = f"{filename}:{line_number}"
    tickers = row["tickers"]
    if not isinstance(tickers, list) or not all(
            isinstance(ticker, str) and ticker.strip() for ticker in tickers):
        raise DatasetValidationError(
            f"{prefix}: tickers must be a list of non-empty strings")

    if kind == "narrative":
        if len(tickers) != 1:
            raise DatasetValidationError(
                f"{prefix}: narrative cases must be scoped to exactly one ticker")
        if row["anchor_ticker"].upper() != tickers[0].upper():
            raise DatasetValidationError(
                f"{prefix}: anchor_ticker must match the narrative ticker")
        forms = row["forms"]
        if not isinstance(forms, list) or not forms or not all(
                isinstance(form, str) and form.strip() for form in forms):
            raise DatasetValidationError(
                f"{prefix}: forms must be a non-empty list of strings")
        tags = row["tags"]
        if not isinstance(tags, list) or not tags or not all(
                isinstance(tag, str) and tag.strip() for tag in tags):
            raise DatasetValidationError(
                f"{prefix}: tags must be a non-empty list of strings")
        if row["difficulty"] not in _DIFFICULTIES:
            raise DatasetValidationError(
                f"{prefix}: difficulty must be easy, medium, or hard")
        accession = row["anchor_accession"]
        if not _ACCESSION.fullmatch(str(accession)):
            raise DatasetValidationError(
                f"{prefix}: anchor_accession must be an SEC accession number")

    if "pinned" in row and not isinstance(row["pinned"], bool):
        raise DatasetValidationError(f"{prefix}: pinned must be true or false")

    if kind == "conversations":
        turns = row.get("turns")
        if not isinstance(turns, list) or len(turns) < 2:
            raise DatasetValidationError(f"{prefix}: turns must list at least two turns")
        for position, turn in enumerate(turns, 1):
            if not isinstance(turn, dict) or not str(turn.get("question") or "").strip():
                raise DatasetValidationError(f"{prefix}: turn {position} needs a question")
            if turn.get("expected_type") not in _TURN_TYPES:
                raise DatasetValidationError(
                    f"{prefix}: turn {position} expected_type must be one of {sorted(_TURN_TYPES)}")
        if len(tickers) != 1:
            raise DatasetValidationError(f"{prefix}: a conversation names exactly one ticker")
        if row["difficulty"] not in _DIFFICULTIES:
            raise DatasetValidationError(f"{prefix}: difficulty must be easy, medium, or hard")

    if kind == "analysis":
        if len(tickers) != 1:
            raise DatasetValidationError(
                f"{prefix}: analysis cases must be scoped to exactly one ticker")
        statements = row["statements"]
        if (not isinstance(statements, list) or not statements
                or not set(statements) <= _STATEMENTS):
            raise DatasetValidationError(
                f"{prefix}: statements must be a non-empty subset of income, balance, cash_flow")
        sections = row["sections"]
        if (not isinstance(sections, list) or not sections or not all(
                isinstance(section, str) and section.endswith(":") for section in sections)):
            raise DatasetValidationError(
                f"{prefix}: sections must be a non-empty list of headings ending with a colon")
        if not isinstance(row.get("advice_bait", False), bool):
            raise DatasetValidationError(f"{prefix}: advice_bait must be true or false")
        if row["difficulty"] not in _DIFFICULTIES:
            raise DatasetValidationError(
                f"{prefix}: difficulty must be easy, medium, or hard")

    if kind == "unanswerable":
        if row["expected"] not in _EXPECTED_BEHAVIORS:
            raise DatasetValidationError(
                f"{prefix}: unsupported expected behavior {row['expected']!r}")
        if "tags" in row and (
                not isinstance(row["tags"], list) or
                not all(isinstance(tag, str) and tag.strip()
                        for tag in row["tags"])):
            raise DatasetValidationError(
                f"{prefix}: tags must be a list of non-empty strings")
        if ("difficulty" in row and
                row["difficulty"] not in _DIFFICULTIES):
            raise DatasetValidationError(
                f"{prefix}: difficulty must be easy, medium, or hard")


def load_golden_sets(
    directory: Path = GOLDEN_DIR,
    *,
    quick: bool = False,
    seed: int = SEED,
) -> GoldenSets:
    """Validate every full set, then optionally select a stable subset."""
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
        analysis=loaded["analysis"],
        conversations=loaded["conversations"],
    )

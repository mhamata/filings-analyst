"""Versioned representative benchmark tasks (goal item 13), extracted and validated.

The 100 prospective tasks were recorded on 2026-09-08 inside the 613 KB
baseline inventory (``prospective_matrix.tasks``).  This module turns them into
``eval/benchmark_tasks_v1.jsonl``: one row per task, in source order, with
every recorded value carried over verbatim and a small set of normalised
fields on top.  The extraction is deterministic so a test can re-run it and
prove the checked-in file has not drifted from its source.

Field mapping (inventory task field -> row field):

    id                        -> id
    status                    -> recorded_status
    primary_issuer            -> primary_issuer   (and first entry of issuers)
    other_issuer              -> other_issuer     (and second entry of issuers)
    audience                  -> audience
    workflow                  -> workflow
    prompt                    -> task_text
    deliverable               -> deliverable
    period_requirement        -> period_slots.requirement
    answerability             -> answerability_note (verbatim)
                                 and answerability ("unadjudicated" only when
                                 the recorded text says so)
    source_pack_id            -> source_pack_id   (null unless a pack links)
    independent_grades        -> independent_grades
    manual_baseline_seconds   -> manual_baseline_seconds
    product_completion_seconds-> product_completion_seconds

Issuer-level period slots come from ``prospective_matrix.issuer_candidates``
and are copied unchanged (all slots were unfilled at the snapshot).

Two source packs exist, and each covers only a bounded slice of its parent
task (Gold.com ``PROPOSED-GOLD-02`` and HPE ``PROPOSED-HPE-02``).  Each link is
checked against the pack's own record of which task it serves.  The pack id
comes from the pack file, and the rubric is the companion client-task
document, whose file stem serves as ``rubric_id`` because no rubric id is
recorded anywhere.  These rows are marked ``bounded_slice_frozen``. A
whole-task freeze is a different readiness level.

Regenerate deliberately with ``python -m eval.benchmark_tasks`` and verify with
``python -m eval.benchmark_tasks --check``.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from eval.datasets import DatasetValidationError, file_sha256

EVAL_DIR = Path(__file__).resolve().parent
REPO_ROOT = EVAL_DIR.parent
BENCHMARK_VERSION = "v1"
TASKS_PATH = EVAL_DIR / "benchmark_tasks_v1.jsonl"
SCHEMA_PATH = EVAL_DIR / "benchmark_tasks_v1.schema.json"
INVENTORY_RELATIVE_PATH = "docs/research-benchmark/BASELINE-INVENTORY-2026-09-08.json"
INVENTORY_PATH = REPO_ROOT / INVENTORY_RELATIVE_PATH

# The exact field set recorded for every task on 2026-09-08.  A new recorded
# field must be mapped on purpose, never dropped silently.
RECORDED_TASK_FIELDS = frozenset({
    "id", "status", "primary_issuer", "other_issuer", "audience", "workflow",
    "prompt", "deliverable", "period_requirement", "answerability",
    "source_pack_id", "independent_grades", "manual_baseline_seconds",
    "product_completion_seconds",
})
_ISSUER_SLOT_FIELDS = (
    "observed_quarter_source_slots", "annual_source_slots", "period_gate",
)
_UNADJUDICATED_PREFIX = "Unadjudicated"


@dataclass(frozen=True)
class BoundedSliceLink:
    """A frozen source pack and rubric that cover part of one parent task."""

    pack_path: str
    rubric_path: str
    # JSON pointer, inside the pack, to the pack's own record of its parent task.
    link_pointer: str
    # JSON pointer, inside the pack, to the pack's own statement of its scope.
    scope_pointer: str


BOUNDED_SLICE_LINKS: dict[str, BoundedSliceLink] = {
    "PROPOSED-GOLD-02": BoundedSliceLink(
        pack_path="docs/research-benchmark/GOLD-SOURCE-PACK-2026-09-08.json",
        rubric_path="docs/research-benchmark/GOLD-CLIENT-TASK-2026-09-08.md",
        link_pointer="/full_task_scope/id",
        scope_pointer="/full_task_scope/subset",
    ),
    "PROPOSED-HPE-02": BoundedSliceLink(
        pack_path="docs/research-benchmark/HPE-SOURCE-PACK-2026-09-08.json",
        rubric_path="docs/research-benchmark/HPE-CLIENT-TASK-2026-09-08.md",
        link_pointer="/benchmark_boundary/linked_candidate",
        scope_pointer="/benchmark_boundary/full_population_unchanged",
    ),
}


# --------------------------------------------------------------------------
# Extraction
# --------------------------------------------------------------------------

def extract_tasks(
    inventory_path: Path = INVENTORY_PATH,
    *,
    repo_root: Path = REPO_ROOT,
) -> list[dict]:
    """Build the v1 benchmark rows from the recorded inventory, in source order."""
    inventory = json.loads(inventory_path.read_text(encoding="utf-8"))
    matrix = inventory["prospective_matrix"]
    issuer_slots = _issuer_slots_by_ticker(matrix["issuer_candidates"])
    provenance_base = {
        "inventory_path": _relative_posix(inventory_path, repo_root),
        "inventory_sha256": file_sha256(inventory_path),
        "inventory_date": inventory["inventory_date"],
        "matrix_status": matrix["status"],
    }

    rows: list[dict] = []
    for index, task in enumerate(matrix["tasks"]):
        pointer = f"/prospective_matrix/tasks/{index}"
        unexpected = sorted(set(task) ^ RECORDED_TASK_FIELDS)
        if unexpected:
            raise DatasetValidationError(
                f"{pointer}: recorded fields differ from the mapped set: "
                f"{', '.join(unexpected)}; map them explicitly before extracting")
        rows.append(_task_row(
            task,
            position=index + 1,
            issuer_slots=issuer_slots,
            provenance={**provenance_base, "json_pointer": pointer},
            repo_root=repo_root,
        ))

    unknown_links = set(BOUNDED_SLICE_LINKS) - {row["id"] for row in rows}
    if unknown_links:
        raise DatasetValidationError(
            f"source pack links name unknown tasks: {', '.join(sorted(unknown_links))}")
    return rows


def _task_row(
    task: dict,
    *,
    position: int,
    issuer_slots: dict[str, dict],
    provenance: dict,
    repo_root: Path,
) -> dict:
    task_id = task["id"]
    issuers = [task["primary_issuer"]]
    if task["other_issuer"] is not None:
        issuers.append(task["other_issuer"])
    missing_slots = [ticker for ticker in issuers if ticker not in issuer_slots]
    if missing_slots:
        raise DatasetValidationError(
            f"{task_id}: no recorded period slots for {', '.join(missing_slots)}")

    link = BOUNDED_SLICE_LINKS.get(task_id)
    pack_id, rubric_id, bounded_slice = (
        _bounded_slice(task_id, link, repo_root) if link else (None, None, None))
    recorded_pack_id = task["source_pack_id"]
    if recorded_pack_id is not None and recorded_pack_id != pack_id:
        raise DatasetValidationError(
            f"{task_id}: the inventory now records source pack "
            f"{recorded_pack_id!r}; reconcile it with BOUNDED_SLICE_LINKS")

    return {
        "id": task_id,
        "benchmark_version": BENCHMARK_VERSION,
        "position": position,
        "audience": task["audience"],
        "issuers": issuers,
        "primary_issuer": task["primary_issuer"],
        "other_issuer": task["other_issuer"],
        "workflow": task["workflow"],
        "task_text": task["prompt"],
        "deliverable": task["deliverable"],
        "period_slots": {
            "requirement": task["period_requirement"],
            "issuer_slots": [issuer_slots[ticker] for ticker in issuers],
        },
        "answerability": _answerability(task_id, task["answerability"]),
        "answerability_note": task["answerability"],
        "source_pack_id": pack_id,
        "source_pack_coverage": "bounded_slice" if bounded_slice else None,
        "bounded_slice": bounded_slice,
        "rubric_id": rubric_id,
        "readiness": "bounded_slice_frozen" if bounded_slice else "draft",
        "independent_grades": task["independent_grades"],
        "manual_baseline_seconds": task["manual_baseline_seconds"],
        "product_completion_seconds": task["product_completion_seconds"],
        "recorded_status": task["status"],
        "provenance": provenance,
    }


def _answerability(task_id: str, recorded: str) -> str:
    """Map recorded answerability text without guessing an adjudication."""
    if isinstance(recorded, str) and recorded.startswith(_UNADJUDICATED_PREFIX):
        return "unadjudicated"
    raise DatasetValidationError(
        f"{task_id}: recorded answerability {recorded!r} is not an "
        "unadjudicated note; record the adjudicated value explicitly")


def _issuer_slots_by_ticker(candidates: list[dict]) -> dict[str, dict]:
    slots: dict[str, dict] = {}
    for candidate in candidates:
        ticker = candidate["ticker"]
        if ticker in slots:
            raise DatasetValidationError(f"issuer {ticker} is recorded twice")
        slots[ticker] = {"issuer": ticker} | {
            field: candidate[field] for field in _ISSUER_SLOT_FIELDS}
    return slots


def _bounded_slice(
    task_id: str,
    link: BoundedSliceLink,
    repo_root: Path,
) -> tuple[str, str, dict]:
    """Return (pack id, rubric id, slice record), verified against the pack itself."""
    pack_file = repo_root / link.pack_path
    rubric_file = repo_root / link.rubric_path
    pack = json.loads(pack_file.read_text(encoding="utf-8"))
    linked_task = resolve_json_pointer(pack, link.link_pointer)
    if linked_task != task_id:
        raise DatasetValidationError(
            f"{task_id}: {link.pack_path}{link.link_pointer} records "
            f"{linked_task!r}, not this task")
    # No rubric id is recorded anywhere; the rubric document's file stem is
    # the stable identifier.
    return pack["id"], rubric_file.stem, {
        "source_pack_path": link.pack_path,
        "source_pack_sha256": file_sha256(pack_file),
        "source_pack_recorded_status": pack["status"],
        "rubric_path": link.rubric_path,
        "rubric_sha256": file_sha256(rubric_file),
        "recorded_link_pointer": link.link_pointer,
        "recorded_scope": resolve_json_pointer(pack, link.scope_pointer),
        "recorded_scope_pointer": link.scope_pointer,
    }


def resolve_json_pointer(document: object, pointer: str) -> object:
    """Resolve an RFC 6901 JSON pointer such as ``/full_task_scope/id``."""
    current = document
    for raw_token in pointer.split("/")[1:]:
        token = raw_token.replace("~1", "/").replace("~0", "~")
        current = current[int(token)] if isinstance(current, list) else current[token]
    return current


def _relative_posix(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def serialize_tasks(rows: list[dict]) -> str:
    """One JSON object per line, field order preserved, UTF-8 text kept readable."""
    return "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)


# --------------------------------------------------------------------------
# Loading and validation
# --------------------------------------------------------------------------

def load_schema(path: Path = SCHEMA_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def load_benchmark_tasks(
    path: Path = TASKS_PATH,
    *,
    schema_path: Path = SCHEMA_PATH,
) -> list[dict]:
    """Load every task, failing closed on malformed, unordered or duplicate rows."""
    schema = load_schema(schema_path)
    rows: list[dict] = []
    seen: dict[str, int] = {}
    with path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            prefix = f"{path.name}:{line_number}"
            try:
                row = json.loads(line)
            except json.JSONDecodeError as error:
                raise DatasetValidationError(
                    f"{prefix}: invalid JSON: {error.msg}") from error
            errors = schema_errors(row, schema)
            if errors:
                raise DatasetValidationError(
                    f"{prefix}: does not match {schema_path.name}: " + "; ".join(errors))
            task_id = row["id"]
            if task_id in seen:
                raise DatasetValidationError(
                    f"{prefix}: duplicate id {task_id!r}; first seen on line {seen[task_id]}")
            if row["position"] != len(rows) + 1:
                raise DatasetValidationError(
                    f"{prefix}: position {row['position']} breaks source order; "
                    f"expected {len(rows) + 1}")
            seen[task_id] = line_number
            rows.append(row)
    if not rows:
        raise DatasetValidationError(f"{path.name}: benchmark task file is empty")
    return rows


# A deliberately small JSON Schema (draft 2020-12) subset.  CI installs only
# requirements.lock, which does not ship ``jsonschema``.  Any keyword outside
# this subset is rejected so the schema cannot quietly say more than is checked.
_ANNOTATION_KEYWORDS = frozenset({
    "$schema", "$id", "$comment", "$defs", "title", "description", "examples",
})
_ASSERTION_KEYWORDS = frozenset({
    "type", "enum", "const", "required", "properties", "additionalProperties",
    "items", "minItems", "maxItems", "uniqueItems", "pattern", "minLength",
    "minimum", "allOf", "if", "then", "not", "$ref",
})
_JSON_TYPES = {
    "null": lambda value: value is None,
    "boolean": lambda value: isinstance(value, bool),
    "integer": lambda value: isinstance(value, int) and not isinstance(value, bool),
    "number": lambda value: isinstance(value, (int, float)) and not isinstance(value, bool),
    "string": lambda value: isinstance(value, str),
    "array": lambda value: isinstance(value, list),
    "object": lambda value: isinstance(value, dict),
}


def schema_errors(instance: object, schema: dict, *, root: dict | None = None,
                  path: str = "$") -> list[str]:
    """Return every violation of ``schema`` by ``instance`` (empty when valid)."""
    root = schema if root is None else root
    unsupported = set(schema) - _ANNOTATION_KEYWORDS - _ASSERTION_KEYWORDS
    if unsupported:
        raise DatasetValidationError(
            f"schema at {path} uses unsupported keywords: {', '.join(sorted(unsupported))}")

    errors: list[str] = []
    if "$ref" in schema:
        errors += schema_errors(instance, _resolve_ref(schema["$ref"], root),
                                root=root, path=path)
    if "type" in schema:
        allowed = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(_JSON_TYPES[name](instance) for name in allowed):
            errors.append(f"{path}: expected type {'/'.join(allowed)}")
            return errors
    if "const" in schema and not _json_equal(instance, schema["const"]):
        errors.append(f"{path}: must equal {schema['const']!r}")
    if "enum" in schema and not any(_json_equal(instance, option) for option in schema["enum"]):
        errors.append(f"{path}: {instance!r} is not one of {schema['enum']!r}")

    if isinstance(instance, str):
        if "minLength" in schema and len(instance) < schema["minLength"]:
            errors.append(f"{path}: shorter than {schema['minLength']} characters")
        if "pattern" in schema and not re.search(schema["pattern"], instance):
            errors.append(f"{path}: {instance!r} does not match {schema['pattern']}")
    if _JSON_TYPES["number"](instance) and "minimum" in schema and instance < schema["minimum"]:
        errors.append(f"{path}: below minimum {schema['minimum']}")
    if isinstance(instance, list):
        errors += _array_errors(instance, schema, root, path)
    if isinstance(instance, dict):
        errors += _object_errors(instance, schema, root, path)

    for position, subschema in enumerate(schema.get("allOf", [])):
        errors += schema_errors(instance, subschema, root=root, path=f"{path}<allOf {position}>")
    if "if" in schema and not schema_errors(instance, schema["if"], root=root, path=path):
        errors += schema_errors(instance, schema.get("then", {}), root=root, path=path)
    if "not" in schema and not schema_errors(instance, schema["not"], root=root, path=path):
        errors.append(f"{path}: matches a forbidden schema")
    return errors


def _array_errors(instance: list, schema: dict, root: dict, path: str) -> list[str]:
    errors: list[str] = []
    if "minItems" in schema and len(instance) < schema["minItems"]:
        errors.append(f"{path}: fewer than {schema['minItems']} items")
    if "maxItems" in schema and len(instance) > schema["maxItems"]:
        errors.append(f"{path}: more than {schema['maxItems']} items")
    if schema.get("uniqueItems"):
        rendered = [json.dumps(item, sort_keys=True) for item in instance]
        if len(set(rendered)) != len(rendered):
            errors.append(f"{path}: items must be unique")
    if "items" in schema:
        for position, item in enumerate(instance):
            errors += schema_errors(item, schema["items"], root=root, path=f"{path}[{position}]")
    return errors


def _object_errors(instance: dict, schema: dict, root: dict, path: str) -> list[str]:
    errors = [f"{path}: missing required field {name!r}"
              for name in schema.get("required", []) if name not in instance]
    properties = schema.get("properties", {})
    for name, value in instance.items():
        if name in properties:
            errors += schema_errors(value, properties[name], root=root, path=f"{path}.{name}")
        elif schema.get("additionalProperties") is False:
            errors.append(f"{path}: unexpected field {name!r}")
    return errors


def _resolve_ref(reference: str, root: dict) -> dict:
    if not reference.startswith("#/"):
        raise DatasetValidationError(f"only local schema references are supported: {reference}")
    resolved = resolve_json_pointer(root, reference[1:])
    if not isinstance(resolved, dict):
        raise DatasetValidationError(f"schema reference {reference} is not a schema object")
    return resolved


def _json_equal(left: object, right: object) -> bool:
    """JSON equality: booleans never equal numbers, unlike Python's ``True == 1``."""
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left == right
    return left == right


# --------------------------------------------------------------------------
# Command line
# --------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true",
                        help="exit non-zero if the checked-in file differs from a fresh extraction")
    args = parser.parse_args(argv)
    expected = serialize_tasks(extract_tasks())
    if args.check:
        current = TASKS_PATH.read_text(encoding="utf-8") if TASKS_PATH.exists() else ""
        if current != expected:
            print(f"{TASKS_PATH.relative_to(REPO_ROOT)} differs from a fresh extraction of "
                  f"{INVENTORY_RELATIVE_PATH}. Review the change, then run "
                  "`python -m eval.benchmark_tasks` deliberately.", file=sys.stderr)
            return 1
        load_benchmark_tasks()
        print(f"{TASKS_PATH.relative_to(REPO_ROOT)} matches its source")
        return 0
    TASKS_PATH.write_text(expected, encoding="utf-8")
    rows = load_benchmark_tasks()
    print(f"Wrote {len(rows)} tasks to {TASKS_PATH.relative_to(REPO_ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

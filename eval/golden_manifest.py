"""Content pins for the evaluation datasets, so no row can change silently.

``tests/test_eval_datasets.py`` pins counts and tags, but a row can be edited
without changing either.  ``eval/golden_manifest.json`` records the sha256 and
row count of every tracked dataset.  A difference fails the test suite until
the developer reviews the change and rewrites the manifest on purpose with
``python scripts/update_golden_manifest.py``.

Rows are non-blank lines, matching how the dataset loaders skip blank lines.
Hashes are over the raw bytes, so whitespace and ordering changes count too.
"""
from __future__ import annotations

import json
from pathlib import Path

from eval.datasets import file_sha256

REPO_ROOT = Path(__file__).resolve().parent.parent
MANIFEST_RELATIVE_PATH = "eval/golden_manifest.json"
UPDATE_COMMAND = "python scripts/update_golden_manifest.py"
CHECK_COMMAND = f"{UPDATE_COMMAND} --check"
MANIFEST_SCHEMA_VERSION = 1

# Globs are relative to the repository root.  A new file matching one of them
# is reported as drift until it is added to the manifest deliberately.
TRACKED_PATTERNS = (
    "eval/golden_*.jsonl",
    "eval/analysis_fixtures.jsonl",
    "eval/calibration_set.jsonl",
    "eval/benchmark_tasks_v*.jsonl",
)


def tracked_files(root: Path = REPO_ROOT) -> list[str]:
    """Repository-relative POSIX paths of every tracked dataset, sorted."""
    found = {
        path.relative_to(root).as_posix()
        for pattern in TRACKED_PATTERNS
        for path in root.glob(pattern)
        if path.is_file()
    }
    return sorted(found)


def count_rows(path: Path) -> int:
    with path.open(encoding="utf-8") as handle:
        return sum(1 for line in handle if line.strip())


def describe_file(path: Path) -> dict:
    return {"sha256": file_sha256(path), "rows": count_rows(path)}


def build_manifest(root: Path = REPO_ROOT) -> dict:
    """The manifest the current files would produce; deterministic, no timestamps."""
    return {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "description": (
            "sha256 and non-blank row count of each evaluation dataset. "
            f"Regenerate deliberately with `{UPDATE_COMMAND}` after reviewing "
            "a dataset change; `--check` fails on drift."
        ),
        "tracked_patterns": list(TRACKED_PATTERNS),
        "files": {name: describe_file(root / name) for name in tracked_files(root)},
    }


def render_manifest(manifest: dict) -> str:
    return json.dumps(manifest, indent=2) + "\n"


def write_manifest(root: Path = REPO_ROOT) -> dict:
    manifest = build_manifest(root)
    (root / MANIFEST_RELATIVE_PATH).write_text(render_manifest(manifest), encoding="utf-8")
    return manifest


def load_manifest(root: Path = REPO_ROOT) -> dict | None:
    path = root / MANIFEST_RELATIVE_PATH
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def find_drift(root: Path = REPO_ROOT) -> list[str]:
    """One human-readable line per difference between the manifest and the files."""
    recorded = load_manifest(root)
    if recorded is None:
        return [f"{MANIFEST_RELATIVE_PATH}: manifest is missing"]

    current = build_manifest(root)
    recorded_files: dict = recorded.get("files", {})
    current_files: dict = current["files"]
    drift: list[str] = []
    for name in sorted(set(recorded_files) | set(current_files)):
        before = recorded_files.get(name)
        after = current_files.get(name)
        if before is None:
            drift.append(f"{name}: new dataset, not in the manifest "
                         f"(rows {after['rows']}, sha256 {after['sha256'][:12]})")
        elif after is None:
            drift.append(f"{name}: listed in the manifest but missing from disk")
        elif before != after:
            drift.append(_describe_change(name, before, after))
    if recorded.get("tracked_patterns") != current["tracked_patterns"]:
        drift.append(f"{MANIFEST_RELATIVE_PATH}: tracked_patterns differ from "
                     "eval/golden_manifest.py")
    return drift


def _describe_change(name: str, before: dict, after: dict) -> str:
    parts = []
    if before.get("rows") != after["rows"]:
        parts.append(f"rows {before.get('rows')} -> {after['rows']}")
    if before.get("sha256") != after["sha256"]:
        parts.append(f"sha256 {str(before.get('sha256'))[:12]} -> {after['sha256'][:12]}")
    return f"{name}: changed ({', '.join(parts)})"


def drift_message(drift: list[str]) -> str:
    return (
        "Evaluation datasets differ from eval/golden_manifest.json:\n"
        + "\n".join(f"  - {line}" for line in drift)
        + f"\nIf the change is intended, review it and run `{UPDATE_COMMAND}` "
        "deliberately, then commit the dataset and the manifest together."
    )

"""Validate the graded benchmark task set and its SHA-256 freeze manifest.

    python -m eval.benchmark.validate              # structure + manifest check
    python -m eval.benchmark.validate --counts     # also print counts as JSON
    python -m eval.benchmark.validate --write-manifest   # freeze (only when re-versioning)

Checks goal item 13's structure: at least 100 tasks, at least 20 issuers, at
least 20 tasks for each of the individual, institutional and advisor groups,
and at least one task in every required category. Expected answers must be
empty in a frozen set: verified answers live in a separate answer key that an
independent verifier writes (docs/evaluation/GRADING-PROTOCOL.md).
No database, network or model access.
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TASKS = HERE / "tasks-v1.jsonl"
MANIFEST = HERE / "MANIFEST-v1.json"
FROZEN = ["tasks-v1.jsonl", "corpus-grounding-v1.json", "build_tasks.py", "ground.py"]

REQUIRED_FIELDS = {"id", "set_version", "audience", "persona", "journey", "matrix_workflow", "issuers",
                   "categories", "question", "required_sources", "expected_answer_type", "answerability",
                   "expected_answer", "expected_answer_status", "rubric", "mandatory_correctness", "exclusions"}
REQUIRED_CATEGORIES = {
    "fiscal_non_calendar", "fiscal_52_53_week", "restatement_recast", "industry_bank", "industry_utility",
    "industry_reit", "industry_insurer", "definition_difference", "source_conflict", "unanswerable"}
AUDIENCES = ("individual", "institutional", "advisor")
PERSONAS = {"independent_investor", "hedge_fund", "asset_manager", "family_office", "corporate_research",
            "research_team", "financial_advisor"}
ANSWERABILITY_IN_DENOMINATOR = {"answerable"}


def load(path: Path = TASKS) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def counts(rows: list[dict]) -> dict:
    category = collections.Counter(c for r in rows for c in r["categories"])
    by_audience = {a: [r for r in rows if r["audience"] == a] for a in AUDIENCES}
    return {
        "tasks": len(rows),
        "issuers": len({i for r in rows for i in r["issuers"]}),
        "by_audience": {a: len(v) for a, v in by_audience.items()},
        "by_persona": dict(collections.Counter(r["persona"] for r in rows)),
        "by_category": dict(sorted(category.items())),
        "by_answerability": dict(collections.Counter(r["answerability"] for r in rows)),
        "answerable_denominator_by_audience": {
            a: sum(1 for r in v if r["answerability"] in ANSWERABILITY_IN_DENOMINATOR) for a, v in by_audience.items()},
        "mandatory_correctness": sum(1 for r in rows if r["mandatory_correctness"]),
        "by_issuer": dict(sorted(collections.Counter(i for r in rows for i in r["issuers"]).items())),
        "source_status": dict(collections.Counter(s["corpus_status"] for r in rows for s in r["required_sources"])),
    }


def problems(rows: list[dict]) -> list[str]:
    found = []
    ids = [r.get("id") for r in rows]
    if len(ids) != len(set(ids)):
        found.append("duplicate task ids")
    for r in rows:
        missing = REQUIRED_FIELDS - r.keys()
        if missing:
            found.append(f"{r.get('id')}: missing {sorted(missing)}")
            continue
        if r["audience"] not in AUDIENCES or r["persona"] not in PERSONAS:
            found.append(f"{r['id']}: bad audience or persona")
        if r["expected_answer"] is not None:
            found.append(f"{r['id']}: expected_answer must stay empty in the frozen task set")
        if not r["rubric"].get("correctness") or not r["rubric"].get("usefulness"):
            found.append(f"{r['id']}: rubric needs correctness and usefulness criteria")
        if r["answerability"] != "unanswerable" and not r["required_sources"]:
            found.append(f"{r['id']}: answerable task without required sources")
    c = counts(rows)
    if c["tasks"] < 100:
        found.append(f"only {c['tasks']} tasks (need >= 100)")
    if c["issuers"] < 20:
        found.append(f"only {c['issuers']} issuers (need >= 20)")
    for audience, n in c["by_audience"].items():
        if n < 20:
            found.append(f"only {n} {audience} tasks (need >= 20)")
    absent = REQUIRED_CATEGORIES - set(c["by_category"])
    if absent:
        found.append(f"categories with no task: {sorted(absent)}")
    return found


def digests() -> dict[str, str]:
    return {name: hashlib.sha256((HERE / name).read_bytes()).hexdigest() for name in FROZEN}


def manifest_problems() -> list[str]:
    if not MANIFEST.exists():
        return ["MANIFEST-v1.json missing"]
    recorded = json.loads(MANIFEST.read_text())["sha256"]
    return [f"{name}: sha256 differs from manifest" for name, digest in digests().items()
            if recorded.get(name) != digest]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--counts", action="store_true")
    parser.add_argument("--write-manifest", action="store_true")
    args = parser.parse_args(argv)
    rows = load()
    found = problems(rows)
    if args.write_manifest and not found:
        MANIFEST.write_text(json.dumps({
            "set_version": "graded-tasks-v1", "frozen_on": "2026-10-15",
            "rule": "Any change to a frozen file needs a new set version (tasks-v2) and a new manifest; graded results cite the manifest sha256.",
            "sha256": digests()}, indent=1) + "\n")
    found += manifest_problems()
    if args.counts:
        print(json.dumps(counts(rows), indent=1))
    for line in found:
        print("FAIL", line)
    print("ok" if not found else f"{len(found)} problem(s)")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())

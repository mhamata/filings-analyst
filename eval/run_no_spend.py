"""Run every evaluation check that needs no model call and no new spend.

    python -m eval.run_no_spend --out docs/evaluation/runs/2026-10-15

Each check runs as a child process with ``OPENAI_API_KEY=""`` and a scratch
``CACHE_DIR``; its output goes to ``<out>/<name>.log`` and a summary with the
command, exit code and duration goes to ``<out>/summary.json``. Checks that
read the corpus get ``DATABASE_URL`` from the environment or the main
checkout's ``.env`` (never printed; the corpus checks open read-only
transactions). Harness parts that would call a model are listed under
``blocked`` with the gate that blocks them; this runner never starts them.

The existing harnesses are run unchanged; this file only orchestrates them.
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = sys.executable

CHECKS = [
    ("graded-task-set", [PY, "-m", "eval.benchmark.validate", "--counts"], False),
    ("workflow-matrix", [PY, "-m", "eval.benchmark_tasks", "--check"], False),
    ("golden-ids", [PY, "scripts/check_golden_ids.py"], False),
    ("golden-manifest", [PY, "scripts/update_golden_manifest.py", "--check"], False),
    ("eval-and-calc-unit-tests", [PY, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                                  "tests/test_calc_golden.py", "tests/test_metrics.py", "tests/test_benchmark_tasks.py",
                                  "tests/test_golden_manifest.py", "tests/test_ingest_golden.py",
                                  "tests/test_eval_analysis.py", "tests/test_eval_anchors.py",
                                  "tests/test_eval_conversations.py", "tests/test_eval_datasets.py",
                                  "tests/test_eval_generator.py", "tests/test_eval_grading.py",
                                  "tests/test_eval_numeric_evidence.py", "tests/test_eval_provenance.py",
                                  "tests/test_eval_run_summary.py", "tests/test_eval_unanswerable.py",
                                  "tests/test_user_work_exports.py"], False),
    ("narrative-anchors-on-corpus", [PY, "-m", "eval.anchors", "--json"], True),
    ("number-sweep-on-corpus", [PY, "-m", "eval.number_sweep", "--chunks", "3000"], True),
    ("rust-fa-core-goldens", ["cargo", "test", "-p", "fa-core", "--manifest-path", "rust/Cargo.toml"], False),
    # ruff is not installed in the project venv and CI lints api/fa/scripts/tests only,
    # so the new code gets the Makefile's compile check instead.
    ("compile-benchmark-code", [PY, "-m", "compileall", "-q", "eval/benchmark", "eval/run_no_spend.py"], False),
]

# Estimates come from each harness's docstring and default sets; they are
# call counts, not prices. See docs/evaluation/COST-MODEL.md for cost inputs.
BLOCKED = [
    {"harness": "eval/run_experiments.py (full release benchmark)",
     "needs": "answer generation (pipeline and agent engines) plus the LLM judge for narrative cases",
     "estimated_calls": "153 golden cases (68 numeric, 30 narrative, 30 unanswerable, 25 analysis) x 2 engines = 306 answers, each several model calls (analyzer, generation, verifier), plus about 60 judge calls; --quick is a deterministic subset",
     "gate": "new paid spend (model calls) - needs the user's yes; not in any current G item"},
    {"harness": "eval/retrieval_eval.py",
     "needs": "query embeddings (text-embedding-3-small); the analyzer output is cached in eval/analysis_fixtures.jsonl",
     "estimated_calls": "one embedding request per analyzer query per golden row and variant; a few hundred short embeddings",
     "gate": "new paid spend (embeddings), very small but still spend"},
    {"harness": "eval/web_card_eval.py", "needs": "generation and web search tool calls",
     "estimated_calls": "30 narrative questions with web search", "gate": "new paid spend"},
    {"harness": "eval/rule_grader.py", "needs": "judge model over sampled verifier decisions",
     "estimated_calls": "one judge call per sampled rule event", "gate": "new paid spend"},
    {"harness": "eval/build_calibration_set.py and eval/judge.py", "needs": "generation and judge calls",
     "estimated_calls": "30 answers plus 30 judge calls", "gate": "new paid spend"},
    {"harness": "graded-tasks-v1 product run (108 tasks)",
     "needs": "one product answer or deliverable per task through the local API",
     "estimated_calls": "108 answer runs; deliverable tasks are multi-turn (estimate 2-4 questions each)",
     "gate": "new paid spend plus G4 for the 11 blocked tasks; see docs/evaluation/PHASE-10-PLAN.md E1"},
    {"harness": "eval/calibrate.py", "needs": "no model, but it rewrites a tracked results file",
     "estimated_calls": "0", "gate": "not run here to avoid editing files outside docs/evaluation; safe to run by the main loop"},
]


def database_url() -> str:
    if os.environ.get("DATABASE_URL"):
        return os.environ["DATABASE_URL"]
    env = Path(os.environ.get("FA_MAIN_ENV", "/Users/zazu/Desktop/Projects/Stock Filing app/.env"))
    for line in env.read_text().splitlines():
        if line.startswith("DATABASE_URL="):
            return line.split("=", 1)[1].strip().strip("'\"")
    return ""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--only", default="", help="comma-separated check names")
    parser.add_argument("--cargo-target", default=os.environ.get("FA_NO_SPEND_CARGO_TARGET", ""))
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    scratch = Path(tempfile.mkdtemp(prefix="fa-no-spend-"))
    base_env = dict(os.environ, OPENAI_API_KEY="", CACHE_DIR=str(scratch / "edgar-cache"))
    base_env["PATH"] = f"{Path.home() / '.cargo/bin'}:{base_env.get('PATH', '')}"
    base_env["CARGO_TARGET_DIR"] = args.cargo_target or str(scratch / "cargo-target")
    only = {name for name in args.only.split(",") if name}
    results = []
    for name, command, needs_db in CHECKS:
        if only and name not in only:
            continue
        env = dict(base_env)
        if needs_db:
            env["DATABASE_URL"] = database_url()
        started = time.monotonic()
        log = args.out / f"{name}.log"
        with log.open("w") as handle:
            handle.write(f"$ {shlex.join(command)}\n")
            handle.flush()
            code = subprocess.run(command, cwd=ROOT, env=env, stdout=handle, stderr=subprocess.STDOUT).returncode
        results.append({"name": name, "command": shlex.join(command), "exit_code": code,
                        "seconds": round(time.monotonic() - started, 1), "log": log.name,
                        "reads_corpus": needs_db})
        print(f"{name}: exit {code} ({results[-1]['seconds']} s)")
    git = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    summary = {"ran_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "git_head": git,
               "python": sys.version.split()[0], "openai_api_key": "empty in every child process",
               "results": results, "blocked": BLOCKED}
    (args.out / "summary.json").write_text(json.dumps(summary, indent=1) + "\n")
    return 0 if all(r["exit_code"] == 0 for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())

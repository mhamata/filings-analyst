# No-spend evaluation run, 2026-10-15

Command (from the worktree root, `OPENAI_API_KEY=""` in every child process, scratch `CACHE_DIR` and `CARGO_TARGET_DIR`):

```bash
OPENAI_API_KEY="" FA_NO_SPEND_CARGO_TARGET="$SCRATCH/cargo-target" \
  "/Users/zazu/Desktop/Projects/Stock Filing app/.venv/bin/python" -m eval.run_no_spend --out docs/evaluation/runs/2026-10-15
```

Corpus: the local read-only copy (`filings-analyst-db`, latest `corpus_versions` id 13026). `summary.json` holds the time, git head, every command, exit code and duration, plus the harness parts **not run** because they need model calls.

| Check | Result | What it shows |
|---|---|---|
| graded-task-set | ok | graded-tasks-v1: 108 tasks, 48 issuers, 34/42/32 by audience, every required category present, SHA-256 manifest matches |
| workflow-matrix | ok | `eval/benchmark_tasks_v1.jsonl` (the 100-task workflow matrix) matches its 2026-09-08 source |
| golden-ids | ok | 165 unique golden ids across 5 files |
| golden-manifest | ok | every golden dataset matches `eval/golden_manifest.json` |
| eval-and-calc-unit-tests | 298 passed, 1 skipped | Python calculation goldens, metrics, graders, provenance, datasets, export tests (the skipped test is the corpus-anchor test, run separately below) |
| narrative-anchors-on-corpus | 30 of 30 ok | every narrative golden anchor phrase resolves in the local corpus |
| number-sweep-on-corpus | ran | 3,000 chunks, 14,095 numbers classified; 2 of 3,150 capitalised phrases classified as counts (examples in the log) |
| rust-fa-core-goldens | all passed | `fa-core` unit and golden suites (analytics, earnings, fiscal, fiscal identity, labels, ops, periods, valuation) |
| compile-benchmark-code | ok | the new benchmark code compiles (ruff is not installed in the venv; CI lint does not cover `eval/`) |

These are regression and data-integrity checks. None of them is a benchmark pass, a usefulness grade or a client-efficiency measurement.

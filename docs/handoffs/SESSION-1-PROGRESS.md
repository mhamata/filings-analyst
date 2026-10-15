# Session 1 progress (phases 0, 1, 2)

Updated after every slice. Re-read this after any context summary. Brief: [SESSION-1-BRIEF.md](SESSION-1-BRIEF.md).

## Setup (2026-10-15T01:40Z)

- The session opened in the main checkout, not a fresh worktree. `git switch -c build/session-1` carried someone else's uncommitted doc changes along, so the main checkout was switched back to `codex/full-workspace` (changes intact) and this session works in the worktree `.claude/worktrees/build-session-1` on `build/session-1` (base 43b8238).
- Rust 1.99 is at `~/.cargo/bin` (not on PATH). Adding the wasm32 targets, wasmtime and maturin (dev tooling).
- Project agent definitions `.claude/agents/fa-scout.md` (sonnet/medium) and `fa-builder.md` (opus/high) were added for later sessions; they are not hot-loaded, so this session uses `general-purpose` agents with an explicit model.

## Phase 0 — Baseline and guardrails

**Phase 0: complete** (2026-10-15T02:29Z). The timed manual runs themselves are an external dependency (a human performer); the exit clause asks for the baselines to be written down, which the protocol does without any numbers.

| Exit evidence | Status | Evidence |
|---|---|---|
| Cutover confirmed in production | verified (read-only) | [PRODUCTION-CUTOVER-CHECK-2026-10-15.md](../baseline/PRODUCTION-CUTOVER-CHECK-2026-10-15.md), commit c7463f6 |
| Golden outputs captured from the Python calculations | verified | 3,465 cases / 52 groups in `tests/golden/calc/`, [GOLDEN-CAPTURE.md](../rust/GOLDEN-CAPTURE.md), `tests/test_calc_golden.py` (108 tests), commits 884ecea (EV refactor), b4fb262 (script), 47e7415 (goldens) |
| Benchmark tasks written down | verified | `eval/benchmark_tasks_v1.jsonl` (100 tasks, 20 issuers, 30/40/30 by audience, all draft), `tests/test_benchmark_tasks.py`, commit cdf483c |
| Client journeys written down | written (6 of 7 drafts await user confirmation, PENDING-APPROVALS Q3) | [CLIENT-JOURNEYS-v1.md](../baseline/CLIENT-JOURNEYS-v1.md), commit 081d4b1 |
| Manual baselines written down | protocol and template written; timings need a human | [MANUAL-BASELINE-PROTOCOL-v1.md](../baseline/MANUAL-BASELINE-PROTOCOL-v1.md), `eval/manual_baseline_template.csv` |
| Regression guardrail | verified | golden calc test + dataset hash manifest (`eval/golden_manifest.json`, `make golden-manifest`, commit cddf791); both run in CI's unit suite |

Python unit baseline (python mode): 5,499 passed, 1 skipped — [log](../baseline/logs/pytest-unit-baseline-2026-10-15.log). After phase 0 additions the suite is 5,700 passed, 1 skipped (S1.0's run).

Goal progress recorded at 2026-10-15T02:28:52Z (items 4, 11, 13). Note: `docs/goal-progress.json` on this branch is the committed 2026-09-08 version plus these entries; the main checkout holds someone else's uncommitted edits to the same file, so the two will need a merge. The renderer also rewrote the shared interactive view under `~/.codex/visualizations/2026/09/08/...`; running the renderer in the main checkout regenerates that checkout's version.

## Phase 1 — Rust calculation core

- Inventory: [fa-core-inventory.md](../rust/fa-core-inventory.md). Spec and decisions: [PHASE1-SPEC.md](../rust/PHASE1-SPEC.md).
- Key decisions: exact parity (quirks reproduced, listed in CANDIDATE-FIXES.md); earnings surprise not ported (no Python reference; PENDING-APPROVALS Q1); EV = EV/EBITDA arithmetic plus the change bridge (Q2); statement building stays in Python until phase 5.
- Local full-corpus copy for real inputs and benchmarks: Docker `filings-analyst-db` (127.0.0.1:5433, db `postgres`): 501 companies, 12,725,113 facts. Start with `docker start filings-analyst-db` (OrbStack).
- Toolchain: wasm32-wasip1 + wasm32-unknown-unknown targets, wasmtime 49, maturin 1.15 in the main venv. Workspace `rust/` with `fa-core` deps pinned.
- Done: S1.0 golden capture (see phase 0).
- Done: S1.1 tier-1 port, commit 949db30 — 3,398 golden cases in 8 groups bit-exact natively and under wasm32-wasip1 (78 tests), wasm32-unknown-unknown builds, clippy clean; 30 reproduced quirks in [CANDIDATE-FIXES.md](../rust/CANDIDATE-FIXES.md). Note for the binding: CPython `sum()` differs between 3.12.10 (production) and 3.14.6 when ints follow floats; `fa-core` has `SumSemantics` and the binding must pass the running interpreter's version. Decimal values beyond `rust_decimal` range return `Unsupported` → binding falls back to Python.
- **Disk gate (PENDING-APPROVALS G1):** host data volume full (~0.7 GB free). OrbStack stopped to protect Postgres volumes; Rust dev/test profiles are lean (no debug info, no incremental). The 501-company shadow benchmark needs ~3 GB and OrbStack running.
- Worker running: S1.2 analytics/review/bridge port (disk-budgeted).
- Next: S1.3 PyO3 binding (after S1.2 or when disk allows a parallel build), S1.3 PyO3 binding + FA_CORE switch, then shadow benchmark over 501 companies and TTM speed benchmark.

## Phase 2 — Rust gateway

- Inventory: [gateway-inventory.md](../rust/gateway-inventory.md). Spec and decisions: [PHASE2-SPEC.md](../rust/PHASE2-SPEC.md) (Option B process group; byte-compatible sessions; edge limits log-only by default; proxy + edge caches; deploy gated).
- Worker running: G1 proxy core, SSE passthrough, base-URL contract tests, latency harness.
- Next: G2 sessions, limits, caches; G3 deploy preparation (Dockerfile stage, fly.toml group, runbook) and the gate request.

## Next step

Review worker reports as they land; commit each verified slice; launch S1.2 when the goldens exist.

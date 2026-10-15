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
- Disk gate G1 resolved (user approved; Docker build cache and unused images pruned; 7.3 GB free). OrbStack runs only `filings-analyst-db`; the other projects' containers were stopped again. Rust dev/test profiles stay lean.
- Done: S1.2 analytics/review/bridge port, commit 1c25d7e — 45/45 analyze golden cases over 22 sources (28,587 facts) bit-exact natively and under wasm32-wasip1, 115 tests, clippy clean; entry point `fa_core::analyze_json_with(args, SumSemantics)`; `Unsupported` → Python fallback; 9 more quirks (A1–A9) in CANDIDATE-FIXES.
- Worker running: S1.3 PyO3 binding (`rust/fa-core-py`, module `fa_core_native`), `fa/core_backend.py`, dispatch decorators, three-mode suite runs (analyze included).
- Next: S1.4 shadow benchmark over the 501-company local corpus, TTM speed benchmark (Python vs Rust native vs binding), GOLDEN-PARITY-REPORT.md; S1.3 PyO3 binding + FA_CORE switch, then shadow benchmark over 501 companies and TTM speed benchmark.

## Phase 2 — Rust gateway

- Inventory: [gateway-inventory.md](../rust/gateway-inventory.md). Spec and decisions: [PHASE2-SPEC.md](../rust/PHASE2-SPEC.md) (Option B process group; byte-compatible sessions; edge limits log-only by default; proxy + edge caches; deploy gated).
- Done: G1 proxy core, commits f6e09f9 (gateway), 18dfca9 (contract base-URL mode), bda73f0 (latency) — 92 Rust tests incl. all 16 SSE invariants; 138 contract cases pass in process, direct and through the gateway; +0.08 ms per read at c=1 on loopback ([latency](../rust/GATEWAY-LATENCY-2026-10-15.md)).
- Done: G3 deploy preparation, commit cc0ca40 — `deploy/gateway/` (image, final + transition fly configs, checks, smoke, guarded rollback to v68) and [the runbook](../rust/GATEWAY-DEPLOY-RUNBOOK.md); root Dockerfile/fly.toml unchanged. Approval text is in runbook section 9; it goes into PENDING-APPROVALS once G2 is verified.
- Done: G2 sessions/limits/caches, commit 3f5c079 — 182 Rust tests; session vectors asserted by Python and Rust; Python accepts gateway-minted cookies; contract 138/138 through the gateway with sessions native, cache on, limits log. Python fix 893a32f (non-ASCII session signature → 500). Proposed first release ships `GATEWAY_CACHE=off` (20a0a47): stacking on Python's caches would let a quote reach 150 s instead of 120 s.
- Done: full-gateway latency re-measured, commit 239d8aa — +0.1 ms p50 / +0.13 ms p95 per read at c=1, zero errors.

**Phase 2: complete except gate G2** (production blue-green deploy, PENDING-APPROVALS G2). Goal progress recorded 2026-10-15T03:28:00Z (items 10, 11).

## Phase 1 completion (2026-10-15T03:57Z)

**Phase 1: complete on its exit evidence; the speed half of the client outcome is not met.** S1.3 binding (9d0c952): 17 functions dispatched, suites identical in all three modes (5,843 passed, 18 skipped), shadow 842,173 calls 0 mismatches. S1.4 (a9aaea9, d752e22, 65b1121): corpus shadow over 501 companies, 1,833,292 calls, 0 mismatches/failures/fallbacks; Python 3.12.10 smoke identical in three modes; [parity report](../rust/GOLDEN-PARITY-REPORT.md); [speed benchmark](../rust/CALC-BENCHMARK-2026-10-15.md): native TTM 3.1x faster, native analyze 1.18x slower, binding 2-3x slower. S1.5 CI jobs (b62d623); gateway test log-capture race fixed (492af9e); CI green on all six jobs at 492af9e. Six companies with no derived facts recorded under goal item 3.

## Session end

All three phases complete (phase 2 except gate G2). Handoff: [SESSION-2-HANDOFF.md](SESSION-2-HANDOFF.md). Goal progress 2026-10-15T03:57:44Z.

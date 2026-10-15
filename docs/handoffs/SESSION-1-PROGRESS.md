# Session 1 progress (phases 0, 1, 2)

Updated after every slice. Re-read this after any context summary. Brief: [SESSION-1-BRIEF.md](SESSION-1-BRIEF.md).

## Setup (2026-10-15T01:40Z)

- The session opened in the main checkout, not a fresh worktree. `git switch -c build/session-1` carried someone else's uncommitted doc changes along, so the main checkout was switched back to `codex/full-workspace` (changes intact) and this session works in the worktree `.claude/worktrees/build-session-1` on `build/session-1` (base 43b8238).
- Rust 1.99 is at `~/.cargo/bin` (not on PATH). Adding the wasm32 targets, wasmtime and maturin (dev tooling).
- Project agent definitions `.claude/agents/fa-scout.md` (sonnet/medium) and `fa-builder.md` (opus/high) were added for later sessions; they are not hot-loaded, so this session uses `general-purpose` agents with an explicit model.

## Phase 0 — Baseline and guardrails

| Exit evidence | Status | Evidence |
|---|---|---|
| Cutover confirmed in production | verified (read-only) | [PRODUCTION-CUTOVER-CHECK-2026-10-15.md](../baseline/PRODUCTION-CUTOVER-CHECK-2026-10-15.md) |
| Golden outputs captured from the Python calculations | in progress | — |
| Benchmark tasks, client journeys, manual baselines written down | in progress | — |
| Regression guardrail (verified behaviour cannot silently regress) | in progress | — |

Python unit baseline (python mode): 5,499 passed, 1 skipped — [log](../baseline/logs/pytest-unit-baseline-2026-10-15.log).

Workers running (2026-10-15 ~02:45Z): P0-A benchmark task file + golden manifest; P0-B client journeys + manual-baseline protocol.

## Phase 1 — Rust calculation core

- Inventory: [fa-core-inventory.md](../rust/fa-core-inventory.md). Spec and decisions: [PHASE1-SPEC.md](../rust/PHASE1-SPEC.md).
- Key decisions: exact parity (quirks reproduced, listed in CANDIDATE-FIXES.md); earnings surprise not ported (no Python reference; PENDING-APPROVALS Q1); EV = EV/EBITDA arithmetic plus the change bridge (Q2); statement building stays in Python until phase 5.
- Local full-corpus copy for real inputs and benchmarks: Docker `filings-analyst-db` (127.0.0.1:5433, db `postgres`): 501 companies, 12,725,113 facts. Start with `docker start filings-analyst-db` (OrbStack).
- Toolchain: wasm32-wasip1 + wasm32-unknown-unknown targets, wasmtime 49, maturin 1.15 in the main venv. Workspace `rust/` with `fa-core` deps pinned.
- Workers running: S1.0 golden capture (Python side, goldens in tests/golden/calc/); S1.1 Rust tier 1 port.
- Next: S1.2 analytics port (after goldens), S1.3 PyO3 binding + FA_CORE switch, then shadow benchmark over 501 companies and TTM speed benchmark.

## Phase 2 — Rust gateway

- Inventory: [gateway-inventory.md](../rust/gateway-inventory.md). Spec and decisions: [PHASE2-SPEC.md](../rust/PHASE2-SPEC.md) (Option B process group; byte-compatible sessions; edge limits log-only by default; proxy + edge caches; deploy gated).
- Worker running: G1 proxy core, SSE passthrough, base-URL contract tests, latency harness.
- Next: G2 sessions, limits, caches; G3 deploy preparation (Dockerfile stage, fly.toml group, runbook) and the gate request.

## Next step

Review worker reports as they land; commit each verified slice; launch S1.2 when the goldens exist.

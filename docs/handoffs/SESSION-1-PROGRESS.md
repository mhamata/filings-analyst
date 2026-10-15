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

## Phase 1 — Rust calculation core

Not started (inventory scout running).

## Phase 2 — Rust gateway

Not started (API inventory scout running).

## Next step

Read the three scout reports (docs/rust/fa-core-inventory.md, docs/baseline/phase0-eval-inventory.md, docs/rust/gateway-inventory.md) and the baseline pytest log, then write the golden-capture spec.

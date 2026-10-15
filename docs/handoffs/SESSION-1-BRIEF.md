# Session 1 shared brief (workers start here)

Written 2026-10-15 by the Session 1 main loop. Phases: 0 Baseline and guardrails, 1 Rust calculation core (`fa-core`), 2 Rust gateway. Plan source: [build phases](../BUILD-PHASES-and-RUST-PHASE1-HANDOFF.md). Protocol: [autonomous build sessions](../AUTONOMOUS-BUILD-SESSIONS.md).

## Where things are

- Worktree (work here only): `/Users/zazu/Desktop/Projects/Stock Filing app/.claude/worktrees/build-session-1`, branch `build/session-1`, based on `origin/codex/full-workspace` @ 43b8238.
- Python: `../../../.venv/bin/python` from the worktree root (the main checkout's venv; Python 3.14). Run tests from the worktree root so the worktree's `fa/` is imported.
- Unit tests: `../../../.venv/bin/python -m pytest tests --ignore=tests/integration -q -p no:cacheprovider > <log> 2>&1`. Integration tests need a local Postgres; skip them.
- Rust: `~/.cargo/bin` (cargo/rustc 1.99, rustup present) is not on PATH: prefix commands with `PATH="$HOME/.cargo/bin:$PATH"`.
- Node 22 at `/opt/homebrew/bin/node`. Web app in `web/`.

## Calculation modules in scope for `fa-core` (phase 1)

`fa/fiscal.py` (84 lines), `fa/fiscal_identity.py` (143), `fa/facts.py` (462), `fa/earnings.py` (89), `fa/analytics.py` (1416). The exit evidence also names surprise, margins, EV bridge and DSO; locate where each lives (may be in `fa/numbers.py`, `fa/peer_earnings.py`, `fa/deltas.py`, `fa/bridge.py`, `api/services/financial_values.py`).

## Established facts and decisions

- Production cutover to React + FastAPI is live: `https://filings-analyst.fly.dev/` serves the Vite app; `/api/health/live` and `/api/health/ready` return 200 (checked 2026-10-15T01:46Z). Fly release v68, image `community-pass-20260911-465fa7b` (an ancestor of this branch).
- The TTM trailing-window defect (`docs/research-benchmark/PEER-TTM-PERIOD-DEFECT-2026-09-08.md`) was repaired in commit 61a0e39 (`trailing_window` in `fa/analytics.py`). Golden outputs must capture the repaired behaviour.
- Read `docs/DECISIONS-v1.2.md` before touching calculations, persistence or access. Where it is ambiguous, take the conservative reading and record the question in `docs/handoffs/PENDING-APPROVALS.md`.
- No production changes, no paid API calls, no database writes. Read-only DB access only if a task explicitly allows it.
- Do not touch the main checkout at `/Users/zazu/Desktop/Projects/Stock Filing app` (it has someone else's uncommitted doc changes).

# Session 2 shared brief (workers start here)

Written 2026-10-15 by the Session 2 main loop. Phases: 3 Terminal UI in the real app, 4 Coverage and source completeness, 5 Rust parsing, filing diff and search. Plan source: [build phases](../BUILD-PHASES-and-RUST-PHASE1-HANDOFF.md). Protocol: [autonomous build sessions](../AUTONOMOUS-BUILD-SESSIONS.md). Previous handoff: [SESSION-2-HANDOFF.md](SESSION-2-HANDOFF.md).

## Where things are

- Worktree (work here only): `/Users/zazu/Desktop/Projects/Stock Filing app/.claude/worktrees/build-session-2`, branch `build/session-2`, based on `origin/codex/full-workspace` @ 1009539. Always `cd` into it with an absolute path; never work in the main checkout `/Users/zazu/Desktop/Projects/Stock Filing app` (it holds someone else's uncommitted doc changes).
- Python: `../../../.venv/bin/python` from the worktree root (Python 3.14.6; production is 3.12.10). Run tests from the worktree root so the worktree's `fa/` and `api/` are imported.
- Python unit tests: `../../../.venv/bin/python -m pytest tests --ignore=tests/integration -q -p no:cacheprovider > <log> 2>&1` (about 5,843 passed, 18 skipped, ~90 s).
- Web app: `web/` (React 19, Vite 6, TypeScript, zustand, react-query, recharts, vitest, Playwright). Node 22 at `/opt/homebrew/bin/node`. `cd web && npm test` (vitest), `npm run lint` (tsc), `npm run e2e` (Playwright; see `web/playwright.config.ts` and `web/e2e/helpers.ts` for how the API is served or mocked).
- Rust: prefix commands with `PATH="$HOME/.cargo/bin:$PATH"`. Workspace `rust/` (crates `fa-core`, `fa-core-py`, `fa-gateway`). Use a separate `CARGO_TARGET_DIR` per parallel worker. Disk is tight (about 7 GB free): run `df -h /System/Volumes/Data` before a large build and stop if under 3 GB.
- Local full-corpus Postgres: Docker container `filings-analyst-db` on 127.0.0.1:5433 (501 companies, 12.7M facts, 1.83M chunks). `DATABASE_URL` is in `/Users/zazu/Desktop/Projects/Stock Filing app/.env`: load it into the environment, never print it. **Read-only**: SELECT only, no writes, no migrations.
- The v3 terminal prototype (design target, fictional data) is outside the repo: `/Users/zazu/Desktop/Filings-Analyst-Design-Review-2026-10-14/terminal-v2-src/` (`p1-style.html` tokens and components, `p2-markup.html` shell, `p3-data.js` fixtures, `p4-windows.js` window renderers, `p5-app.js` window manager, command parser, AI engine, keyboard). Its design brief is `docs/HANDOFF-terminal-v3-modern-rust.md`. Do not modify the prototype folder.

## Rules for every worker

- No production changes, no `fly` commands, no paid API calls (no OpenAI, no SEC bulk downloads beyond what tests already do), no database writes.
- Read `docs/DECISIONS-v1.2.md` (relevant sections) before changing calculations, source interpretation, answer behaviour, persistence or access.
- AGENTS.md scope: earnings and economic calendars must be preserved in any UI change.
- Distinguish planned, implemented, verified and deployed in anything you write.

## Phase outputs (filled in by the main loop as they land)

- Phase 3 inventories: `docs/terminal/WEB-APP-INVENTORY.md`, `docs/terminal/PROTOTYPE-INVENTORY.md`.
- Phase 4 diagnosis: `docs/coverage/NO-FACT-COMPANIES-2026-10-15.md`.
- Phase 5 inventory: `docs/rust/INGEST-INVENTORY.md`.

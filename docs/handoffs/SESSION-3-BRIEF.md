# Session 3 shared brief (phases 6, 7, 8)

Written 2026-10-15 by the Session 3 main loop. Every Session 3 worker starts here. Read only the files and ranges this brief lists unless a finding requires more.

## Where things are

- **Worktree.** `/Users/zazu/Desktop/Projects/Stock Filing app/.claude/worktrees/heuristic-elion-94bd48`, branch `build/session-3` (from `origin/codex/full-workspace` @ 9c5ec9f). Never write into another worktree; a hook blocks it.
- **Python.** `../../../.venv/bin/python` (3.14.6) from the worktree root. Production is 3.12.10.
- **Stack.** FastAPI (`api/`, `api/routes` or `api/main.py`), pipeline and services in `fa/`, React + Vite + TypeScript web app in `web/src` (classic workspace at `/`, terminal at `/terminal`, `web/src/terminal`), Rust workspace in `rust/` (`fa-core`, `fa-core-py`, `fa-gateway`, `fa-ingest`, `fa-ingest-cli`, `fa-ingest-py`, `fa-cache`, `fa-search`). Tests: `tests/` (pytest), `web/tests` (vitest), `web/e2e` (Playwright).
- **Rust.** `PATH="$HOME/.cargo/bin:$PATH"`; use a separate `CARGO_TARGET_DIR` per builder (`rust/target-<name>`), never a relative target dir from inside `rust/`. CI runs clippy `-D warnings`.
- **Data.** Local corpus: Docker `filings-analyst-db` on 127.0.0.1:5433, **read-only**. `DATABASE_URL` is in the main checkout's `.env`; never print it. The EDGAR cache `.cache/edgar` (main checkout) is strictly read-only; never create a `.lock` file in it.
- **Disk.** Stop below 3 GB free (5 GB before a Docker build). Never prune Docker.
- **Web.** In a fresh worktree: `cd web && npm ci && npm run types`. Demo e2e: `cd web && PYTHON="/Users/zazu/Desktop/Projects/Stock Filing app/.venv/bin/python" npx playwright test` (it rewrites `docs/terminal/screenshots/terminal-dock.png`; restore it with `git checkout -- docs/terminal/screenshots/terminal-dock.png`).

## Decisions that bind this session

- `docs/DECISIONS-v1.2.md`: §1 evidence boundary, §7 UI safety, §8 honest release evidence, §10 React over FastAPI (cookie sessions `fa_session` signed with `SESSION_SECRET`, keys per request and never stored, `X-Requested-With` on POST). The 2026-09-07 entries "personal investigations and dated updates" and "portable investigation recovery" (lines 561–695) define browser-local investigations: immutable dated updates, UUID keys, readback-confirmed saves, strict bounds, and **explicitly no** account sync, server backup, team access, reviewer approval or background monitoring yet.
- Phase 7 adds server-side durability on top of those rules; it must not weaken them (immutable updates, exact readback, citation and date kept on every claim).
- Production deploys, Supabase production schema or data changes, new paid spend, contacting people, creating accounts or credentials (including code-signing identities), destructive changes and merging to `main` are **gates**. Prepare up to them; never do them.

## Phase rows (from `docs/BUILD-PHASES-and-RUST-PHASE1-HANDOFF.md`)

| # | Phase | Client outcome | Exit evidence |
|---|---|---|---|
| 6 | Tauri 2 desktop and web release | One UI on desktop (funds) and browser (individuals) | Signed, auto-updating desktop build with local cache and OS notifications. The web app ships the same UI. Install and update tested on macOS and Windows. |
| 7 | Research workflows and durable work | Investigate, challenge a thesis, and keep the work | Self-grading thesis checklists, saved workspaces, server-side notes and history, and exports (memo, table, cited answer) on real data. Every claim keeps its citation and date. |
| 8 | Monitoring and alerts | Learn about 8-Ks, guidance changes and revisions when they happen | Persistent watchlists and alert rules. Delivery measured (filing accepted → alert shown). Status page and SLOs. Cost per user tracked. |

## Worker contract

1. Do all work yourself with your own tools. Do not use the Agent tool or spawn background or detached processes.
2. Issue independent tool calls together in one message. Chain related shell commands in one Bash call.
3. Send long command output to a log file and read only what you need. Grep before Read; Read with offset/limit.
4. If you pass ~40 tool calls, stop exploring: write what you have and say what is left.
5. Write your full report to the path your prompt names. Return at most 15 lines plus the path.
6. Commit only with explicit paths (never `git add -A`), conventional-commit messages ending with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Scouts do not commit.

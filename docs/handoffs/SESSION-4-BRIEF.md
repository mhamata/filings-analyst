# Session 4 shared brief (phases 9, 10, 11)

Written 2026-10-15 by the Session 4 main loop. Every Session 4 worker starts here. Read only the files and ranges this brief and your prompt list unless a finding requires more.

## Where things are

- **Worktree.** `/Users/zazu/Desktop/Projects/Stock Filing app/.claude/worktrees/silly-rhodes-9384db`, branch `build/session-4` (from `origin/codex/full-workspace` @ bff7b85). Never write into another worktree; a hook blocks it. Reading another worktree is allowed.
- **Python.** `"/Users/zazu/Desktop/Projects/Stock Filing app/.venv/bin/python"` (3.14.6) from the worktree root. Production is 3.12.10.
- **Stack.** FastAPI (`api/`, routes in `api/routes`), services and pipeline in `fa/`, research account and work store in `fa/user_work/`, alerts in `fa/alerts/`, work migrations in `sql/work/`. React + Vite + TypeScript in `web/src` (classic workspace at `/`, terminal at `/terminal`, `web/src/terminal`). Rust workspace in `rust/` (including `fa-desktop-proxy`); the Tauri app in `desktop/src-tauri` (its own workspace). Tests: `tests/` (pytest; integration in `tests/integration`), `web/tests` (vitest), `web/e2e` (Playwright).
- **Rust.** `PATH="$HOME/.cargo/bin:$PATH"`. Use your own `CARGO_TARGET_DIR` (`rust/target-<name>`), never a relative target dir from inside `rust/`. CI runs clippy `-D warnings`.
- **Disk.** About 9.7 GB free at session start. Stop and report below 3 GB free. Never prune Docker. Do not build a second Tauri `target` without checking free space first.

## Data and processes you must not disturb

- **Corpus.** Docker `filings-analyst-db` on 127.0.0.1:5433, **read-only**. `DATABASE_URL` is in the main checkout's `.env`; never print it. The EDGAR cache `.cache/edgar` (main checkout) is read-only; set `CACHE_DIR` to a scratch directory for anything that fetches.
- **Disposable test database.** Container `fa-s3-workdb` on 127.0.0.1:5434: `TEST_DATABASE_URL=postgresql://filings:filings_local_only@127.0.0.1:5434/filings_analyst_test`. Integration tests create and drop their own schemas there.
- **Live measurement (until about 22:25Z on 2026-10-15).** Container `fa-s3-m4db` (5435), a local API on 127.0.0.1:8540, a `python -m fa.alerts run --poll` process and a headless Chromium. Never touch them, never use port 8540 or 5435.
- **Never stop, restart, recreate or remove any Docker container.**
- **Ports for Session 4 workers.** Phase 9 server builder: 8551–8559. Phase 9 web builder: 8561–8569 (Vite and e2e use their configured ports). Phase 11 profiler: 8571–8579. Phase 10: 8581–8589.

## Commands

```bash
# Python unit tests (fast)
"/Users/zazu/Desktop/Projects/Stock Filing app/.venv/bin/python" -m pytest tests --ignore=tests/integration -q -p no:cacheprovider > "$TMPDIR/unit.log" 2>&1; tail -5 "$TMPDIR/unit.log"
# Work + alerts subset including Postgres integration (488 passed at bff7b85, ~12 s)
export TEST_DATABASE_URL='postgresql://filings:filings_local_only@127.0.0.1:5434/filings_analyst_test'
"/Users/zazu/Desktop/Projects/Stock Filing app/.venv/bin/python" -m pytest tests/test_user_work_*.py tests/test_work_abuse_limits.py tests/test_alerts_*.py tests/integration/test_user_work_*_database.py tests/integration/test_alert*_database.py -q -p no:cacheprovider
# Lint as CI does
"/Users/zazu/Desktop/Projects/Stock Filing app/.venv/bin/python" -m ruff check api fa scripts tests
# Web (fresh worktree): cd web && npm ci && npm run types; vitest: npx vitest run; typecheck: npx tsc -b (or npm run build)
# Regenerate API types after a server change: python -m api.openapi > web/openapi.json && (cd web && npm run types)
# Demo e2e: cd web && PYTHON="/Users/zazu/Desktop/Projects/Stock Filing app/.venv/bin/python" npx playwright test
#   then restore: git checkout -- docs/terminal/screenshots/terminal-dock.png
# Desktop proxy: PATH="$HOME/.cargo/bin:$PATH" CARGO_TARGET_DIR=rust/target-<name> cargo test -p fa-desktop-proxy --manifest-path rust/Cargo.toml
```

Check `Makefile` and `.github/workflows/` for the exact CI commands before declaring a slice green.

## Decisions that bind this session

- `docs/DECISIONS-v1.2.md`: §1 evidence boundary, §7 UI safety, §8 honest release evidence, §10 React over FastAPI (cookie sessions, CSRF header `X-Requested-With: filings-analyst` on writes), and the entry "October 15, 2026 — desktop shell, research account and server alerts" (recovery-key owners, immutable work records, owner-scoped alerts, no-store).
- Phase 9: [PHASE-9-SPEC](../collaboration/PHASE-9-SPEC.md) and [the inventory](../collaboration/S9-INVENTORY.md).
- **Gates (never do these):** production deploys or Fly changes, Supabase production schema or data, new paid spend (including OpenAI or other model calls: keep `OPENAI_API_KEY=""` in every process you start), contacting people, creating real accounts or credentials, destructive changes to data you did not create, force-pushing, merging to `main`.
- Never claim superiority over a competitor without dated evidence (AGENTS.md). Planned, implemented, verified and deployed are different states; say which.

## Phase rows (from `docs/BUILD-PHASES-and-RUST-PHASE1-HANDOFF.md`)

| # | Phase | Client outcome | Exit evidence |
|---|---|---|---|
| 9 | Collaboration and permissions | Teams review and share research safely | Roles, sharing, review and approval trails. Organisational knowledge and integrations are added only where client evidence justifies them. |
| 10 | Evaluation, pricing and launch | Proof that it is correct, useful and cheaper in effort | Representative benchmark passed. Real-client usability sessions. Measured reduction in research effort and cost. Dated competitive evaluation (for example against AlphaSense) before any superiority claim. |
| 11 | Native UI (conditional) | Only if needed | Run only if profiling shows the webview is the bottleneck. Otherwise skip. |

## Worker contract

1. Do all work yourself with your own tools. Do not use the Agent tool or spawn detached processes that outlive you; stop every server you start before you finish.
2. Issue independent tool calls together in one message. Chain related shell commands in one Bash call.
3. Send long command output to a log file and read only what you need. Grep before Read; Read with offset/limit.
4. If you pass ~60 tool calls without finishing, write what you have, commit what is verified and report what is left.
5. Write your full report to the path your prompt names. Return at most 15 lines plus the path.
6. Commit only your own files with explicit paths (never `git add -A` or `git add .`), conventional-commit messages ending with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Do not push; the main loop pushes. Do not edit `docs/goal-progress.json`, `docs/GOAL-COMPLETION-CHECKLIST.md`, `docs/handoffs/*` or `web/src/api/types.ts` unless your prompt says so. Scouts do not commit.
7. Other workers commit in this same worktree at the same time. Touch only the files your prompt assigns; if you need a file outside them, say so in the report instead of editing it. Commit with the path-limited form `git add <your paths> && git commit -m "..." -- <your paths>`, so another worker's staged files never enter your commit. If `index.lock` exists, wait a few seconds and retry; never delete it.

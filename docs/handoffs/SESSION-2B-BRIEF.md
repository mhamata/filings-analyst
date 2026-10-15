# Session 2B shared brief (workers start here)

Written 2026-10-15 by the Session 2B main loop. It adds to [SESSION-2-BRIEF.md](SESSION-2-BRIEF.md), which still applies: read its "Where things are" and "Rules for every worker" sections. The handoff is [SESSION-2B-HANDOFF.md](SESSION-2B-HANDOFF.md); its §3 (open defects) and §6 (facts not to rediscover) are binding.

## Where things are (2026-10-15, start of 2B)

- Worktree: `/Users/zazu/Desktop/Projects/Stock Filing app/.claude/worktrees/build-session-2`, branch `build/session-2` at 8b3bd78. Always `cd` there with the absolute path. Never touch the main checkout or any other worktree.
- `origin/codex/full-workspace` is at fde0694. **Workers do not push.** The main loop pushes after the integrated check.
- Local corpus DB `filings-analyst-db` is running again on 127.0.0.1:5433. It is read-only: SELECT only. Load `DATABASE_URL` from `/Users/zazu/Desktop/Projects/Stock Filing app/.env` into the environment and never print it.
- EDGAR cache `/Users/zazu/Desktop/Projects/Stock Filing app/.cache/edgar` is strictly read-only. Never create a `.lock` file there.
- Disk: 16 GB free at start. Run `df -h /System/Volumes/Data` before a large build and stop below 3 GB.
- Python: `../../../.venv/bin/python` from the worktree root (3.14.6). The 3.12.10 environment is described in [S5.0-REPORT](../rust/S5.0-REPORT.md).
- Rust: prefix commands with `PATH="$HOME/.cargo/bin:$PATH"`. CI runs `cargo clippy --locked --workspace --exclude fa-core-py -- -D warnings` and `cargo test --locked -p <crate>` (also `--target wasm32-wasip1` for fa-core and fa-ingest), so every crate must be clippy-clean.

## Uncommitted work in progress (backed up in `.claude/worktrees/wip-session-2-2026-10-15/`)

| Owner | Files |
|---|---|
| S5.6–5.7 builder | `rust/fa-ingest/src/label.rs`, `label_tree.rs`, `rust/fa-ingest/tests/golden_html_label.rs`, `rust/fa-ingest/tests/data/`, `rust/fa-ingest-cli/src/bin/fa-html-cli.rs`, `scripts/fa_ingest_html_parity.py`, and the uncommitted lines in `rust/fa-ingest/src/lib.rs` and `rust/fa-ingest-cli/Cargo.toml` |
| S5.9 builder | `rust/fa-search/`, `scripts/capture_search_golden.py`, `tests/golden/search/`, and the member lines in `rust/Cargo.toml` |
| Main loop only | `rust/Cargo.lock`. Workers never commit it; both Rust builders change it, and the main loop commits it once both land |

## Target directories (one per builder; never share)

| Builder | `CARGO_TARGET_DIR` |
|---|---|
| S4.9 (fa-core native and wasm) | `rust/target` |
| S4.9 (PyO3 binding, `maturin develop --release -m rust/fa-core-py/Cargo.toml`) | `rust/target-py` |
| S5.6–5.7 (fa-ingest, fa-ingest-cli) | `rust/target-chunk` |
| S5.9 (fa-search) | `rust/target-diff` |

## Commands

- Calc goldens: `../../../.venv/bin/python scripts/capture_calc_golden.py --check` (37 groups, 3,480 cases at handoff).
- Ingest goldens: `../../../.venv/bin/python scripts/capture_ingest_golden.py --check` (tier S committed; tier M is local in `tests/golden/ingest/local/`).
- Python suite: `FA_CORE=<python|rust|shadow> ../../../.venv/bin/python -m pytest tests --ignore=tests/integration -q -p no:cacheprovider > <log> 2>&1`.
- Logs go to `/private/tmp/claude-502/session-2b/<slice>/` (create it). Read logs with `tail` and `grep`.

## Wave 2 (after the first push)

- Wave 1 is pushed: `origin/codex/full-workspace` = `origin/build/session-2` = c5dd7e5. Its integrated check passed:
  - calc goldens 37/3,480, 0 differ; ingest goldens 10/98, 0 differ;
  - pytest 6,209 passed in each FA_CORE mode;
  - cargo 447 passed, clippy clean;
  - web lint, vitest 2,650, build and Playwright 206/206.
- Wave-2 builders and their target directories:

  | Builder | Files | `CARGO_TARGET_DIR` |
  |---|---|---|
  | S4.6 coverage in the product | new `fa/coverage.py`, `scripts/coverage_matrix.py`, `api/`, `web/`, their tests | none |
  | S5.P typed structs and coarse boundary | `rust/fa-core/`, `rust/fa-core-py/`, `fa/core_backend.py`, the dispatch call sites it needs, `docs/rust/` benchmark | `rust/target`, `rust/target-py` |
  | S5.10 live ingest shadow path | `rust/fa-ingest-py/`, a new `fa/ingest_backend.py`, the ingest call sites in `fa/`, `.github/workflows/ci.yml` | `rust/target-ingest-py` |

- If two builders need the same file, the second makes a minimal, additive edit and says so in its report.
- The web e2e rewrites `docs/terminal/screenshots/terminal-dock.png`: restore it with `git checkout -- docs/terminal/screenshots/terminal-dock.png` unless the change is intended.

## Rules for 2B workers

- Commits: small conventional commits on `build/session-2`, explicit paths only (never `git add -A` or `git add .`), retry on `.git/index.lock`, and end each message with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Commit only your own lines in shared files.
- Golden changes: regenerate a group only on purpose, diff it structurally, and record it under "Changes after the first capture" in [GOLDEN-CAPTURE.md](../rust/GOLDEN-CAPTURE.md).
- A gate decision (go or no-go, accepting a difference class) is a recommendation in your report. The main loop records the decision.
- Do not edit `docs/handoffs/SESSION-2-PROGRESS.md` or `docs/goal-progress.json`; the main loop records progress from your report.

# Markets M1 progress

Session M1 of the Markets chain ([plan](../MARKETS-BUILD-PLAN.md)). Branch `build/markets-m1` in `.claude/worktrees/markets-m1` (disk-light setup: cloned `node_modules`, linked `.venv`, keys in a git-ignored `.env`). Re-read this file after any context summary.

## Slices

| # | Slice | Status | Evidence | Commit |
|---|---|---|---|---|
| 0 | Phase 0: build plan, design rules, licence register, gates G19–G24, goal item 3 milestones | verified (docs) | [MARKETS-BUILD-PLAN.md](../MARKETS-BUILD-PLAN.md), checklist regenerated 2026-10-16 | this commit |

## Decisions (also in the plan §2)

- ECST reads NY Fed, the Federal Reserve Board and BLS, not FRED. FRED's terms bar commercial use without consent and bar caching (G19).
- FXC reads the ECB Data Portal directly, not Frankfurter.
- The 30Y mortgage tile is excluded (Freddie Mac copyright).
- Products are milestones under goal item 3, because the renderer enforces 15 items.

## Next step

Slice 1: the shared reader, last-good cache and provenance schema (`api/services/public_source.py`, `api/services/public_cache.py`, `api/markets_schemas.py`), then GC.

## Incident to report

On 2026-10-16 a one-off ticker-list check sent the user's email address in a User-Agent header to sec.gov. It should not have. All later SEC access uses the app's configured `SEC_USER_AGENT`.

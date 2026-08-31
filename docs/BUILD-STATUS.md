# End-to-End Hardening Status

Updated: 2026-08-30
Branch: `codex/end-to-end-hardening`
Scope: complete the audited local product roadmap, except the 30 blind human grades and external paid production deployment.

## Delivery contract

| Area | Required outcome | Status |
|---|---|---|
| Data trust | Demo, live, and unavailable states are explicit; live screens never contain synthetic fallback data | In progress |
| Answer identity | Every factual answer binds company, accession, form, period, source URL, and cited evidence | Pending |
| Comparisons | Multi-company figures use comparable SEC frames or return a clear incompatibility result | Pending |
| Verification | Unsupported or mismatched claims fail closed before reaching the user | Pending |
| SEC access | All SEC traffic shares a compliant limiter and identifies the application | Pending |
| Ingestion | Jobs are idempotent, retryable, observable, and safe under concurrent workers | Pending |
| Tier 2 | Narrative facts carry source spans and reconcile against later Tier 1 facts | Pending |
| Watcher | A one-shot and scheduled operator workflow discovers, ingests, extracts, and reconciles filings | Pending |
| Operations | Health, readiness, corpus version, query timing, usage, quotas, and source errors are visible | Pending |
| Reproducibility | Exact dependencies, local Postgres, migrations, bootstrap instructions, and CI are checked in | Pending |
| Evaluation | Full automated sets run with provenance and strict identity checks; 30 blind grades remain untouched | Pending |
| QA | Unit, integration, graph, and UI behavior checks pass; risk review is recorded | Pending |

## Sequencing

```text
Trust contract ─┬─> answer identity ─> strict verification
                └─> SEC safety ──────> reliable ingestion ─> Tier 2 + watcher

Schema + provenance ─────────────────> operations + reproducibility + evaluation
```

The first slice removes misleading behavior. The second makes financial answers defensible. The third makes the corpus maintainable. The last slice proves the system can be reproduced and operated.

## Non-negotiable acceptance criteria

1. `APP_MODE=live` never imports or renders `ui.demo_data` after a backend failure.
2. Missing live prerequisites produce a setup or unavailable state before query execution or quota consumption.
3. Starting a new conversation creates a new checkpoint identity.
4. A selected ticker scopes ambiguous questions but does not override an explicit ticker in the question.
5. Numeric citations resolve to the same CIK, accession, period, form, and value used by the answer.
6. “Latest” resolves a filing identity before retrieval; comparison figures share compatible periods.
7. The verifier rejects unsupported, wrong-company, wrong-period, or wrong-accession claims.
8. SEC clients share one limiter whose sustained request rate stays within the configured ceiling.
9. Failed ingestion jobs retry with bounded backoff; duplicate and concurrent jobs do not duplicate corpus rows.
10. Tier 2 facts include source chunk, character span, extraction version, confidence, and reconciliation status.
11. The watcher is disabled by default, operator-controlled, and safe to run repeatedly.
12. Database migrations are recorded and applied once; corpus-changing work advances a corpus version.
13. CI runs automated tests against disposable pgvector Postgres and validates migrations.
14. Evaluation defaults to all checked-in automated cases, rejects duplicate IDs, and records code/model/config/corpus provenance.
15. Existing automated tests remain green; the 30 blind human grade rows are neither synthesized nor modified.

## Guardrails

- No `.env`, API key, database credential, or raw private prompt is committed.
- No production database schema is changed without an additive migration and rollback note.
- No public one-click ingestion or background watcher is enabled by default.
- No live bulk LLM evaluation is run without an explicit operator command.
- Experimental agent and CrewAI paths remain experiments, not the primary answer path.

## Progress log

| Time | Change | Evidence |
|---|---|---|
| 2026-08-30 | Baseline verified | Clean `main`; 58 tests, compile, and dependency checks passed during audit |
| 2026-08-30 | Delivery branch and acceptance contract created | `codex/end-to-end-hardening`; this ledger |

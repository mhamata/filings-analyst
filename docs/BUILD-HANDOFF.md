# Build Handoff

## Objective

Turn the existing SEC filings analyst into a trustworthy, reproducible, operator-ready local product. Complete every finding from the 2026-08-30 project audit except the 30 blind human grades. Do not perform a paid production deployment as part of this branch.

## Current state

- Base commit: `222d3c5`
- Delivery branch: `codex/end-to-end-hardening`
- Stack: Python, Streamlit, LangGraph/LangChain/OpenAI, PostgreSQL, pgvector
- Baseline: 58 automated tests passed during the audit
- Existing corpus observed during the audit: 8 companies, 24 filings, 2,657 chunks, 205,007 Tier 1 facts, 0 Tier 2 facts
- Existing calibration state: 5 of 30 blind human grades; these rows are out of scope and must remain unchanged

## Product invariants

1. The UI must never call synthetic data live data.
2. A financial claim is displayable only when its exact source identity is preserved.
3. Comparisons must be period-compatible, not merely the latest value found for each company.
4. Unsupported claims fail closed with a useful explanation.
5. Ingestion and monitoring are operator capabilities, disabled for public users by default.
6. Every corpus mutation is idempotent, observable, and versioned.
7. The fixed LangGraph pipeline remains the product path; agentic and CrewAI modules remain optional experiments.

## Work units

1. Trust contract and UI session behavior
2. Facts, comparisons, recency, citations, and verifier
3. Shared SEC limiter and resilient ingestion jobs
4. Tier 2 extraction, reconciliation, watcher, and operations
5. Dependency locking, Compose, migration ledger, CI, telemetry, and evaluation
6. Full automated and UI QA, risk review, and documentation

## Verification commands

```bash
pytest -q
python -m compileall -q app.py fa ui eval tests
python -m pip check
```

Integration and UI commands will be added once their checked-in harnesses exist.

## Rollback

Each unit is committed separately with a conventional commit. Code rollback is a normal commit revert. Database changes are additive migrations; each migration must include a documented down strategy, but production rollback is not executed by this branch.

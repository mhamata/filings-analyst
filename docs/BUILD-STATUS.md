# End-to-end hardening status

Updated: 2026-08-30

Branch: `codex/end-to-end-hardening`

Implementation status: complete for the audited local product scope

The authoritative product decisions are in
[DECISIONS-v1.2.md](DECISIONS-v1.2.md). This page records implementation
status, not live corpus health. Run `make health` and the freshness command for
the database currently in use.

## Delivery contract

| Area | Built outcome | Status |
|---|---|---|
| Data trust | Explicit demo/live/auto boundary; live failures never render demo figures | Built and covered offline |
| Answer identity | Facts and filing blocks carry exact company, accession, form, period/frame, URL, and evidence identity | Built and covered offline |
| Comparisons | Multi-company values require one compatible SEC frame or return incompatibility | Built and covered offline |
| Verification | Numeric and narrative claims fail closed on unsupported or mismatched evidence | Built and covered offline |
| SEC access | Shared limiter, validated identity/rate, bounded retries, `Retry-After`, atomic integrity cache | Built and covered offline |
| Ingestion | Alias-aware, idempotent, retryable, observable, concurrent-safe filing work | Built; DB constraints exercised in integration |
| Tier 2 | Exact quote spans, extraction provenance, resumable work, Tier 1 reconciliation | Built; DB persistence exercised in integration |
| Watcher | Durable one-shot/polling jobs with leases, heartbeat, retry/dead states, kill switch | Built and covered offline |
| Operations | Readiness, corpus version, query usage/timing/cost, quotas, source errors, freshness SLA | Built; freshness DB migration exercised in integration |
| Runtime | Pooling, concurrency/queue bounds, provider bounds, terminal standalone cache | Built and covered offline |
| Privacy/feedback | Hashed session IDs, content retention, bounded negative reason/comment | Built; feedback DB constraints exercised in integration |
| Reproducibility | Hashed lock, Compose, checksummed migrations, bootstrap, disposable-DB CI | Built; migrations 009–011 exercised together in integration |
| Accessible UI | Safe links/HTML, exact source cards, ARIA search, focus/touch/motion/mobile rules | Built and covered offline |
| Evaluation harness | 68/30/30 validated sets, exact source grading, repeats and run provenance | Built; paid release execution deliberately not run |

## Acceptance criteria met by design

1. `APP_MODE=live` returns setup/unavailable state instead of importing
   financial values from `ui.demo_data`.
2. Missing live prerequisites are checked before graph execution or quota use.
3. New conversations get new checkpoint identities; raw browser IDs are not
   persisted.
4. Selected ticker context scopes ambiguity but an explicit ticker in the
   question wins.
5. Numeric citations bind the exact fact identity and derivation inputs used.
6. “Latest” resolves a filing identity; comparison values share an SEC frame.
7. Every substantive narrative sentence identifies a filing block, and
   numeric literals occur in their cited evidence.
8. All SEC callers share one limiter. Unsafe rate, burst, or user-agent
   configuration fails at startup.
9. Filing and watcher retries are bounded. Claims, idempotency keys, leases,
   and constraints prevent duplicate or stale-worker commits.
10. Tier 2 evidence stores an exact source chunk/span/hash plus extraction and
    reconciliation identity.
11. Public ingestion and watcher polling remain disabled by default.
12. Corpus mutations advance a monotonic version; cache entries bind that
    version and become unreachable after a change.
13. Migrations are ordered, checksummed, additive, and applied against
    disposable pgvector Postgres in CI.
14. Automated evaluation validates full datasets before quick selection and
    records code, model, config, corpus, dataset, seed, and repeat identity.
15. Live “What’s New” and operator freshness reports preserve the exact SEC
    acceptance-to-index measurement or state that it is unmeasured.
16. Negative feedback uses a bounded reason vocabulary and optional
    1,000-character comment; retention clears free text with query content.

## Deliberately withheld release claims

- The 30 blind human grades remain unfinished. The branch did not synthesize,
  complete, or modify those grade/calibration files.
- No paid release benchmark was run. The checked-in legacy benchmark and class
  report percentages are historical, not evidence of v1.2 quality.
- No external cloud deployment was performed. The repository contains local
  and container artifacts plus an operator checklist, not a hosted release.
- No claim is made here about current filing counts, Tier 2 counts, freshness
  compliance, latency, spend, or production availability. Those values depend
  on the operator's corpus and are reported by the running system.

## Guardrails

- Never commit `.env`, API keys, database credentials, raw private prompts, or
  raw browser conversation IDs.
- Never change an applied SQL migration. Add a new numbered migration with a
  rollback note.
- Keep `WEB_ENRICH`, `ALLOW_PUBLIC_INGEST`, and `WATCHER_ENABLED` off until each
  has an owner, budget, and operating boundary.
- Keep agent and CrewAI paths experimental; the fixed graph is the product
  answer path.
- Treat `make check`, `make health`, freshness, and retention as separate
  gates: code correctness does not prove a live corpus is ready or fresh.

## Key final slices

| Commit | Outcome |
|---|---|
| `e243e0d` | Safe accessible filing UI |
| `80b8e20` | Exact citation identity preserved end to end |
| `b91797f` | Safe standalone terminal response cache |
| `eb37e40` | Tier 2 evidence offsets preserved |
| `b6fa750` | Acceptance-time freshness measurement |
| `56492f6` | Bounded actionable answer feedback |
| `c7a94a6` | Filing-index freshness shown in the live feed |
| `8f356cd` | Migrations 009–011 exercised together by the disposable DB harness |

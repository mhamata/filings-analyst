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
| Verification | Fixed and agent answers bind numeric company/metric/period/unit/value; narrative figures bind one local cited subject, its material modifiers, and exact duration | Built and adversarially covered offline |
| SEC access | Shared limiter, validated identity/rate, bounded retries, `Retry-After`, atomic integrity cache | Built and covered offline |
| Ingestion | Alias-aware, idempotent, retryable, observable, concurrent-safe filing work | Built; DB constraints exercised in integration |
| Tier 2 | Boundary-aware, clause-bound quote spans; extraction provenance; duration-safe, ambiguity-refusing reconciliation | Built; set-wise DB reconciliation exercised in integration |
| Watcher | Durable one-shot/polling jobs with leases, heartbeat, crash recovery, key deferral, retry/dead states, kill switch | Built and covered offline plus disposable-DB recovery |
| Operations | Readiness, corpus version, query usage/timing/cost, quotas, source errors, freshness SLA | Built; freshness DB migration exercised in integration |
| Runtime | Pooling, concurrency/queue bounds, pre-authorized hard spend envelope, terminal standalone cache | Built and covered offline |
| Privacy/feedback | Hashed session IDs, malformed-safe content retention, bounded negative reason/comment | Built; feedback DB constraints exercised in integration |
| Reproducibility | Hashed lock, Compose, checksummed migrations, bootstrap, disposable-DB CI | Built; migrations 009–012 exercised together in integration |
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
7. Every substantive narrative sentence identifies a filing block. A cited
   numeric literal must match one local evidence subject, its material
   modifiers, company, exact period/duration, sign, scale, and unit; unrelated
   or multiply attached matching digits are rejected.
8. All SEC callers share one limiter. Unsafe rate, burst, or user-agent
   configuration fails at startup.
9. Filing and watcher retries are bounded. Claims, idempotency keys, leases,
   and constraints prevent duplicate or stale-worker commits.
10. Tier 2 evidence stores an exact source chunk/span/hash plus extraction and
    reconciliation identity. Canonical metric units, a single local
    metric-period-value clause, a terminal absolute-value predicate, period
    duration, and reconciliation ambiguity all fail closed.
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
17. Every answer, including BYOK, has one pre-dispatch provider-call/input
    envelope. Operator-funded traffic also reserves its maximum bounded cost
    under a database lock; opaque SDK retries are disabled inside that envelope
    and incomplete usage retains the reservation.

## Final verification

- Full no-network suite: 410 passed, 11 skipped (ten opt-in database tests and
  one corpus-anchor test).
- Disposable pgvector database suite: 10 passed against the complete migration
  ledger.
- Final `filings-analyst:codex-review` image rebuilt successfully; local
  manifest list: `sha256:dfd30859fd6b8b3100f2aa9ee55920b276cdc553fd0e0ccac65a127548b12431`.
- Final evidence-adversarial, fix-verification, and spend-red-team passes using
  5.6-sol all returned clean after their reported reproductions were locked in.
- The skipped blind human grading and paid-model work was not simulated.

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
| `420660b` | Adversarial evidence, watcher, spend, embedding, privacy, and migration gaps closed |
| `fa9c07c` | Reported critical reproductions locked into offline and disposable-DB tests |

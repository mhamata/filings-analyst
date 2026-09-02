# End-to-end hardening status

Updated: 2026-09-02 (review batches A through F deployed, plus the web
background redesign, the named-entity follow-up fixes, and tiered open-web
background sources; see the 2026-09-02 rows in [SHIPPED.md](SHIPPED.md))

Branch: `codex/end-to-end-hardening`

Implementation status: complete for the audited local product scope through
`0dd7e21`

The authoritative product decisions are in
[DECISIONS-v1.2.md](DECISIONS-v1.2.md). This page records implementation
status, not live corpus health. Run `make health` and the freshness command for
the database currently in use.

## Delivery contract

| Area | Built outcome | Status |
|---|---|---|
| Data trust | Explicit demo/live/auto boundary; live failures never render demo figures | Built and covered offline |
| Answer identity | Facts and filing blocks carry exact company, accession, form, period/frame, URL, and evidence identity; unavailable results retain requested ticker scope | Built and covered offline |
| Comparisons | Multi-company values require one compatible SEC frame or return incompatibility | Built and covered offline |
| Verification | Fixed and agent answers bind numeric company/metric/period/unit/value; narrative values and plain counts bind one local cited subject/table row and named-person claims bind one attributable source sentence. Numbers are classified by positive definition (`fa/numbers.py`): dates, names, identifiers, and citation markers are never claims, so a product name like "24 Hour Market" cannot cost a correct sentence; the benchmark tracks false rejections | Built and adversarially covered offline; labeled number corpus plus a corpus sweep |
| SEC access | Shared limiter, validated identity/rate, bounded retries, `Retry-After`, atomic integrity cache | Built and covered offline |
| Ingestion | Alias-aware, idempotent, retryable, observable, concurrent-safe filing work; real `exhibit991*`, `googexhibit991*`, and quarterly press-release filenames are recognized | Built; migrations 013–014 exercised against disposable Postgres |
| Tier 2 | Boundary-aware, clause-bound quote spans; extraction provenance; duration-safe, ambiguity-refusing reconciliation | Built; set-wise DB reconciliation exercised in integration |
| Watcher | Durable one-shot/polling jobs with leases, heartbeat, crash recovery, key deferral, bounded retry/dead states, and Postgres-backed recovery after a skipped 8-K leaves the SEC lookback | Built and covered offline plus disposable-DB recovery through migration 014 |
| Operations | Readiness, `ready_with_warnings`, pending/skipped inventory, corpus version, query usage/timing/cost, quotas, source errors, freshness SLA | Built; live health replayed |
| Runtime | Pooling, concurrency/queue bounds, pre-authorized hard spend envelope, terminal standalone cache, and distinct evidence/transcript/verification failure contracts | Built and covered offline |
| Privacy/feedback | Hashed session IDs, malformed-safe content retention, bounded negative reason/comment | Built; feedback DB constraints exercised in integration |
| Reproducibility | Hashed lock, Compose, checksummed migrations through 014, bootstrap, disposable-DB CI | Built; ledger through 014 passed its final disposable-DB replay |
| Accessible UI | Safe links/HTML, exact source cards, ticker-scope and evidence/transcript/verification badges, ARIA search, focus/touch/motion/mobile rules | Built and covered offline |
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
6. “Last/latest/most recent quarter” deterministically resolves the latest
   quarterly fact; “latest” narrative requests resolve a filing identity, and
   comparison values share an SEC frame.
7. Every substantive narrative sentence identifies a filing block. A cited
   numeric literal or plain count must match one local evidence subject or table
   row, its material modifiers, company, exact period/duration, sign, scale, and
   unit. Named-person attribution requires the speaker, attribution verb, and
   topic in one local cited source sentence. Unrelated, transposed, scaled, or
   multiply attached matching digits are rejected.
8. All SEC callers share one limiter. Unsafe rate, burst, or user-agent
   configuration fails at startup.
9. Filing and watcher retries are bounded. Due retryable skipped earnings 8-Ks
   are discovered from durable database state even outside the SEC lookback.
   Per-filing-attempt keys, one capped terminal reactivation, leases, locks, and
   constraints prevent duplicate live recovery or stale-worker commits.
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
18. The SEC corpus includes filed earnings releases but not earnings-call
    transcripts or Q&A. Explicit call questions return
    `outside_corpus_transcript`; missing query-scoped filing evidence returns
    `evidence_unavailable` without claiming the complete filing lacks the topic.

## Final verification

- Offline suite: 603 passed, with one intentional opt-in corpus-anchor skip.
- Disposable pgvector suite: 10 passed against the complete migration ledger
  through 014.
- Focused retrieval/runtime suite: 267 passed.
- Final 5.6-sol adversarial review: clean, including mixed-format and
  multi-table delivery evidence, source identity, intent, period, and count
  binding.
- Final `filings-analyst:codex-review` image: rebuilt and import-smoke-tested;
  local manifest list
  `sha256:666aaa07598b38fdd8fecc9471466e6593cf3859237811f1707713649b746b1f`.
- The blind human grading and paid release benchmark remain deliberately
  unexecuted; their artifacts were not modified or simulated.

## Current live validation snapshot

The 2026-08-31 live snapshot contained 8 companies, 32 ingested filings,
0 failed filings, 0 skipped filings, 49 pending filings, 2,862 chunks, 205,007
Tier 1 facts, and 0 queued jobs. The pending inventory correctly produces
`ready_with_warnings`: the corpus can serve answers, but query-specific coverage
must still be checked.

- Latest TSLA revenue: $28.236 billion for Q2 2026 from 10-Q accession
  `0001628280-26-049270`, filed July 23, 2026.
- TSLA Q2 2026 deliveries in the current workspace: 467,762 Model 3/Y,
  12,364 Other models, and 480,126 total from 8-K accession
  `0001628280-26-049213`. The deterministic delivery result is committed in
  `0dd7e21` and passed the final full, live-browser, and adversarial checks.
- Explicit call/Q&A questions report that transcripts are outside the corpus.
  Named-person earnings questions require a local attributable SEC passage or
  return a query-scoped evidence-unavailable outcome.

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
| `2387646` | Production-shaped cited facts, suffix-aware sentences, and exact-plus-rounded values verified |
| `55f8452` | Pending/skipped corpus warnings and verification failures exposed through runtime and UI |
| `8c3a66a` | Real SEC earnings exhibits discovered and skipped 8-K misses made retryable in migration 013 |
| `737c2d9` | Evidence, transcript, and verification unavailability preserved and labeled end to end |
| `4477752` | Historical skipped filings recovered outside the polling lookback with migration 014 |
| `26c596c` | Narrative counts, named attribution, transcript scope, and query-scoped evidence gaps hardened |
| `1cdb1bc` | Simple latest-revenue questions forced onto deterministic TSLA-safe numeric routing |
| `0dd7e21` | Exact delivery tables bound to safe intent, one company/source, one aligned quarter span, and fail-closed multi-table evidence |

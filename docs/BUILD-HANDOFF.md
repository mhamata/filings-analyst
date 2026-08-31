# End-to-end hardening handoff

## Outcome

The audited local roadmap is implemented on
`codex/end-to-end-hardening`, based on `222d3c5`. The product now has an
explicit data trust boundary, exact evidence identity, fail-closed answer
verification, resilient SEC ingestion, Tier 2 extraction/reconciliation, a
durable watcher, bounded answer execution, privacy retention, reproducible
local/CI infrastructure, and a safe accessible UI.

Final local verification completed with 603 no-network tests passing and one
intentional opt-in corpus-anchor skip, plus all 10 disposable-database
integration tests passing against the complete migration ledger through 014. A
focused retrieval/runtime run completed with 267 tests passing. The final
5.6-sol adversarial review returned clean.

Post-handoff hardening is committed through `0dd7e21`: production-shaped fact
verification, visible corpus and verification failures, real SEC
earnings-release exhibit discovery, retryable skipped filings, distinct
evidence/transcript outcomes, historical skipped-filing recovery, narrative
count and attribution binding, deterministic latest-revenue routing, and an
exact source-bound vehicle-delivery table path. The final
`filings-analyst:codex-review` image rebuilt and passed an import smoke test;
its local manifest list is
`sha256:666aaa07598b38fdd8fecc9471466e6593cf3859237811f1707713649b746b1f`.

The current decision record is [DECISIONS-v1.2.md](DECISIONS-v1.2.md). The
implementation ledger is [SHIPPED.md](SHIPPED.md). Do not use the original
audit corpus counts as release inventory; `make health` is the source of truth
for the database an operator is actually running.

## Deliberately unfinished

Only these release activities were left outside the branch:

1. Complete the 30 blind human grades and run judge calibration. The five
   existing grade rows and the 30-row calibration file were left untouched.
2. Run a paid release benchmark against the desired live corpus/models. The
   checked-in old benchmark is historical and its percentages are not v1.2
   quality claims.
3. Provision and deploy external cloud infrastructure. This branch creates no
   cloud account, managed database, DNS record, tunnel, or paid model resource.

## Local acceptance

```bash
make bootstrap
make check
make health
.venv/bin/python -m fa.operations freshness --json
.venv/bin/python -m fa.privacy cleanup
```

`make check` validates all checked-in golden IDs, runs the offline unit suite
and the integration suite, compiles sources, and checks dependency consistency.
Integration writes are allowed only when `TEST_DATABASE_URL` names the
disposable database `filings_analyst_test`. CI supplies that database and
applies the complete migration ledger.

Migration 012 normalizes legacy session/checkpoint identities and adds runtime
indexes. Migration 013 makes retryable skipped earnings 8-Ks claimable;
migration 014 adds the bounded recovery-reactivation state and one-live-recovery
index. For an existing database, follow the stopped-traffic migration window in
[DEPLOY.md](DEPLOY.md), apply the complete ledger through 014 before starting
the new watcher, and never repair skipped rows with ad hoc production SQL.

The freshness command exits nonzero for a breach, partial/unmeasured window,
empty window, or unavailable database. That is deliberate so an operator can
use it as a release/monitoring gate. The privacy command is dry-run by default.

## Live acceptance

Before a live smoke test:

1. Set `APP_MODE=live`, a real `SEC_USER_AGENT` with a monitored email, a
   production-safe `DATABASE_URL`, and an OpenAI key or BYOK policy.
2. Apply `make migrate`. Accept `ready`; if `make health` reports
   `ready_with_warnings`, inspect every pending or skipped filing reason before
   treating a company/form/period request as covered. A failed filing keeps the
   operator health snapshot degraded.
3. Ingest a bounded company sample with
   `make ingest TICKER=AAPL SINCE=2024-01-01 LIMIT=4`.
4. Replay “what was the revenue last quarter” with TSLA selected. The verified
   live result is $28.236 billion for the quarter ended June 30, 2026, from
   Tesla's 10-Q accession `0001628280-26-049270`, filed July 23, 2026.
5. Replay the TSLA vehicle-delivery breakdown. The current workspace result is
   467,762 Model 3/Y deliveries, 12,364 Other models deliveries, and 480,126
   total deliveries for Q2 2026 from 8-K accession
   `0001628280-26-049213`. The deterministic result is committed in `0dd7e21`
   and covered by the final full and adversarial suites.
6. Ask an explicit earnings-call/Q&A question and confirm
   `CALL TRANSCRIPT NOT INCLUDED`. Ask a named-person “latest earnings” question
   and confirm it searches filed SEC material but returns
   `EVIDENCE NOT AVAILABLE` when no local cited passage supports the attribution.
7. Run `make watch-once`, then inspect health and freshness again. Confirm live
   “What’s New” rows show acceptance-to-index lag as met, missed, or unmeasured.
8. Submit helpful and not-helpful feedback. Confirm a negative reason/comment
   persists and a positive rating carries no negative detail.

No step above authorizes a paid full benchmark or cloud deployment.

The latest recorded live corpus snapshot contained 8 companies, 32 ingested
filings, 0 failed filings, 0 skipped filings, 49 pending filings, 2,862 chunks,
205,007 Tier 1 facts, and 0 queued jobs. Its `ready_with_warnings` state means
the serving prerequisites exist while the pending filing inventory remains
visible; it is a dated validation snapshot, not permanent release inventory.

## Operations after handoff

```bash
# One bounded watcher pass
make watch-once

# Continuous watcher, after deliberately enabling it
WATCHER_ENABLED=1 .venv/bin/python -m fa.watcher --poll --poll-seconds 300

# Freshness over a bounded recent window
.venv/bin/python -m fa.operations freshness --json --lookback-days 30 --limit 200

# Preview, then apply one privacy-retention batch
.venv/bin/python -m fa.privacy cleanup
.venv/bin/python -m fa.privacy cleanup --apply
```

Schedule retention externally and repeat applied batches until every changed
row count is zero. Keep public ingestion and the watcher disabled in the web
process.

## Rollback

Code units are small conventional commits and can be reverted with a new
revert commit. SQL changes are additive numbered migrations with rollback
notes in each file. Do not edit a migration that has been applied: the ledger
stores its SHA-256 and rejects drift. A rollback that removes data, cached
answers, feedback, or retention state requires an operator backup and an
explicit maintenance window; this branch did not execute a production
rollback.

# End-to-end hardening handoff

## Outcome

The audited local roadmap is implemented on
`codex/end-to-end-hardening`, based on `222d3c5`. The product now has an
explicit data trust boundary, exact evidence identity, fail-closed answer
verification, resilient SEC ingestion, Tier 2 extraction/reconciliation, a
durable watcher, bounded answer execution, privacy retention, reproducible
local/CI infrastructure, and a safe accessible UI.

The final local verification completed with 410 no-network tests passing and
11 opt-in skips, plus all 10 disposable-database integration tests passing.
Three independent final 5.6-sol passes (evidence adversarial, fix verification,
and spend red team) returned clean. The final source and regression commits are
`420660b` and `fa9c07c`. The final `filings-analyst:codex-review` image rebuilt
successfully with local manifest list
`sha256:dfd30859fd6b8b3100f2aa9ee55920b276cdc553fd0e0ccac65a127548b12431`.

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
indexes. For an existing v1.1 database, follow the stopped-traffic migration
window in [DEPLOY.md](DEPLOY.md); fresh installs apply it before first traffic.

The freshness command exits nonzero for a breach, partial/unmeasured window,
empty window, or unavailable database. That is deliberate so an operator can
use it as a release/monitoring gate. The privacy command is dry-run by default.

## Live acceptance

Before a live smoke test:

1. Set `APP_MODE=live`, a real `SEC_USER_AGENT` with a monitored email, a
   production-safe `DATABASE_URL`, and an OpenAI key or BYOK policy.
2. Apply `make migrate` and confirm `make health` reports `ready`.
3. Ingest a bounded company sample with
   `make ingest TICKER=AAPL SINCE=2024-01-01 LIMIT=4`.
4. Ask one numeric, one comparison, one narrative, and one unsupported
   question. Confirm complete filing identity in source cards and an explicit
   refusal when evidence is missing.
5. Run `make watch-once`, then inspect health and freshness again. Confirm live
   “What’s New” rows show acceptance-to-index lag as met, missed, or unmeasured.
6. Submit helpful and not-helpful feedback. Confirm a negative reason/comment
   persists and a positive rating carries no negative detail.

No step above authorizes a paid full benchmark or cloud deployment.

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

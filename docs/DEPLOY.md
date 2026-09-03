# Operating and deploying Filings Analyst

This repository provides local and container artifacts only. It does not create
cloud accounts, databases, tunnels, DNS records, or paid model resources. A
production operator must supply those deliberately and review the checklist
below.

## Local reference environment

The supported runtime is Python 3.12–3.14; Python 3.12 is the reference. The
database image is Postgres 16 with pgvector and binds only to localhost.

```bash
make bootstrap
make run
```

The local database uses non-secret development credentials and a named Docker
volume. They are safe only because port 5433 binds to `127.0.0.1`.

```bash
docker compose ps
make health
.venv/bin/python -m fa.operations freshness --json
docker compose logs db
```

To run the application in Docker after creating `.env`:

```bash
docker compose --profile app up --build
```

The container listens on `http://127.0.0.1:8517`. `Dockerfile` installs the
hashed lock and exposes Streamlit's health endpoint. `compose.yaml` waits for
Postgres health before starting the app.

## Re-embedding after parser or header changes

Chunk headers now carry the filer's fiscal period label and the subsection
heading, and tables keep their spanning headers. Filings ingested before that
change keep their old chunks until re-embedded:

```bash
.venv/bin/python -m fa.reembed --all            # preview: counts only
.venv/bin/python -m fa.reembed --all --apply    # re-ingest every indexed filing
```

The script claims each filing the way the watcher does, detaches Tier 2
press-release citations before the chunks are rewritten, and re-links each
fact by locating its exact quote in the new chunks. Quotes that no longer sit
inside one chunk are counted as unlinked in the summary. It re-fetches source
documents through the shared SEC limiter and re-embeds every chunk, so run it
with the operator key and off peak.

## Database migrations

Migration files under `sql/` are immutable and applied in filename order. The
application stores each filename and SHA-256 checksum in `schema_migrations`;
editing an applied migration is rejected.

```bash
make migrate
```

Create a new numbered migration for every schema change. Back up production
data before applying a migration and test it first against a restored copy.
CI applies the same ledger to a disposable pgvector database and proves that a
repeat run is a no-op.

Migrations 013 and 014 are part of the watcher recovery contract. Migration 013
makes retryable skipped earnings 8-K rows claimable. Migration 014 stores the
one-time recovery-job reactivation count and adds a partial unique index that
permits only one live `watcher:ticker-recovery:%` job per CIK. Stop watcher
workers and apply the complete ledger through 014 before starting code that
uses this recovery path.

Before applying migration 014 to an existing database, check for duplicate live
recovery jobs without changing them:

```sql
select cik, count(*)
from ingestion_jobs
where kind = 'ticker'
  and status in ('queued', 'retry_wait', 'running')
  and idempotency_key like 'watcher:ticker-recovery:%'
group by cik
having count(*) > 1;
```

The query must return no rows before the unique index is created. If it returns
anything, keep workers stopped and resolve those jobs deliberately; do not add
automatic deletion or ad hoc production SQL to the migration.

## Environment contract

Start from `.env.example`. Never commit `.env`.

| Variable | Safe default | Purpose |
|---|---:|---|
| `APP_MODE` | `demo` | `demo`, `live`, or prerequisite-aware `auto` |
| `DATABASE_URL` | local compose URL | Postgres + pgvector connection |
| `SEC_USER_AGENT` | placeholder | Required descriptive identity and monitored email |
| `SEC_RATE_PER_SECOND` | `8` | Process-wide sustained SEC request rate |
| `SEC_BURST_CAPACITY` | `8` | Maximum short SEC request burst |
| `OPENAI_API_KEY` | empty | Operator key; optional in demo or BYOK mode |
| `GEN_MODEL`, `FAST_MODEL` | checked-in defaults | Generation and analysis models |
| `EMBED_PROVIDER`, `EMBED_MODEL`, `EMBED_DIM` | OpenAI / 1536 | Corpus embedding identity |
| `WEB_ENRICH` | `0` | Explicit opt-in external web context |
| `USE_RERANK` | `0` | Optional local cross-encoder reranker |
| `REQUIRE_USER_KEY` | `0` | Require session-only BYOK for shared use |
| `SESSION_QUESTION_LIMIT` | `40` | Per-session question ceiling |
| `QUESTION_MAX_CHARS` | `2000` | Reject oversized questions before model work |
| `ANSWER_MAX_CONCURRENCY` | `8` | Maximum answer executions in this process |
| `ANSWER_QUEUE_TIMEOUT_SECONDS` | `0.25` | Wait before returning an overload response |
| `CHECKPOINT_POOL_SIZE` | `8` | Postgres connections reserved for graph checkpoints |
| `CHECKPOINT_POOL_TIMEOUT_SECONDS` | `10` | Maximum checkpoint-pool wait |
| `MODEL_REQUEST_TIMEOUT_SECONDS` | `60` | Timeout for each model request |
| `MODEL_MAX_RETRIES` | `2` | Retry count outside an answer envelope; budgeted answers force zero opaque SDK retries |
| `MODEL_MAX_OUTPUT_TOKENS` | `1200` | Hard output-token ceiling for each model call |
| `ANSWER_MAX_INPUT_TOKENS` | `150000` | Aggregate pre-dispatch input-token ceiling per answer |
| `ANSWER_MAX_MODEL_CALLS` | `16` | Aggregate remote provider-call ceiling per answer |
| `RESPONSE_CACHE_ENABLED` | `1` | Permit cache use only for explicitly standalone public requests |
| `RESPONSE_CACHE_TTL_SECONDS` | `3600` | Maximum standalone answer age in seconds |
| `RESPONSE_CACHE_MAX_ENTRIES` | `1000` | Process-wide database cache entry bound |
| `RESPONSE_CACHE_CLEANUP_BATCH_SIZE` | `100` | Maximum expired/LRU rows removed per cache operation |
| `OPERATOR_DAILY_SPEND_LIMIT_USD` | `0` | Optional operator-key daily spend ceiling; zero disables it |
| `GEN_INPUT_COST_PER_MILLION_TOKENS` | `0` | Operator-supplied generation input price |
| `GEN_OUTPUT_COST_PER_MILLION_TOKENS` | `0` | Operator-supplied generation output price |
| `FAST_INPUT_COST_PER_MILLION_TOKENS` | `0` | Operator-supplied analysis input price |
| `FAST_OUTPUT_COST_PER_MILLION_TOKENS` | `0` | Operator-supplied analysis output price |
| `EMBED_INPUT_COST_PER_MILLION_TOKENS` | `0` | Operator-supplied embedding input price |
| `ALLOW_PUBLIC_INGEST` | `0` | Public ingestion boundary; keep off |
| `WATCHER_ENABLED` | `0` | Operator filing watcher kill switch |
| `INGEST_MAX_ATTEMPTS` | `3` | Maximum bounded filing attempts |
| `INGEST_RETRY_BASE_SECONDS` | `60` | Exponential retry base delay |
| `QUERY_CONTENT_RETENTION_DAYS` | `30` | Age before question/answer/citation content is removed |
| `CHECKPOINT_RETENTION_DAYS` | `30` | Age of a conversation's newest checkpoint before deletion |
| `RETENTION_BATCH_SIZE` | `250` | Maximum rows per table touched by one cleanup run; 1–5,000 |

The checked-in pgvector schema is fixed at 1,536 dimensions. OpenAI embeddings
request that width directly. The optional local adapter zero-pads narrower
vectors to 1,536 dimensions, which preserves their pairwise dot products,
Euclidean distances, and cosine similarity. Changing provider or model still
requires re-embedding the entire corpus; never query an OpenAI-embedded corpus
with a local model, or the reverse.

Chunk and retrieval variables are documented inline in `.env.example`.
Changing `EMBED_DIM` is a schema and corpus migration, not a runtime toggle.
The five price variables must all be positive before a nonzero operator spend
limit is accepted. The application reserves the worst-case bounded answer cost
before provider traffic and settles to reported usage only when every billable
call reports usage. Every answer, including BYOK, still enforces the aggregate
input/call envelope when the spend limit is zero. Its embedding work inherits
the same request context, and SDK retries are disabled inside the envelope so
hidden attempts cannot exceed or escape accounting. Web enrichment is disabled
for operator-funded requests under this ceiling because web-search tool fees
are not represented by the token prices. The application never guesses current
provider pricing.

Retention variables are read directly by the cleanup command and therefore do
not need to appear in `.env.example` to take effect. Add them to the deployment
secret/config store when the defaults are not the desired policy.

## Operator workflows

Ingestion can create model and SEC traffic, so it is an explicit shell action,
not a public UI capability:

```bash
make ingest TICKER=AAPL SINCE=2024-01-01 LIMIT=4
```

The watcher remains disabled unless the operator enables it for the command:

```bash
make watch-once
```

For continuous polling, enable it only in a dedicated operator process:

```bash
WATCHER_ENABLED=1 .venv/bin/python -m fa.watcher \
  --poll --poll-seconds 300 --since 2026-08-01 --max-jobs 25
```

`--force` is an explicit operator test bypass and is restricted to `--once`.
Retry attempts and backoff are bounded by the environment settings. Review
`make health` after each batch. Never set `ALLOW_PUBLIC_INGEST=1` on an exposed
app without authentication, per-user quotas, and a durable queue.

The watcher also scans durable Postgres state for due retryable skipped
earnings 8-Ks. Those rows remain recoverable after they age out of the SEC
`--since` lookback. Each filing attempt has a deterministic recovery-job key,
one capped terminal reactivation, the existing filing attempt limit, and the
existing exponential backoff. A true repeated exhibit miss therefore remains
visible and bounded instead of spinning forever.

`make health` can report `ready_with_warnings` when core serving data exists but
pending or skipped filings remain. This is usable global readiness, not proof
that a requested company/form/period is indexed. A failed filing is a degraded
operator-health condition. Inspect the counts and reasons rather than gating
only on a truthy ready field.

## Freshness operations

Freshness uses the exact SEC acceptance timestamp captured during discovery and
the time ingestion completed. The targets are 60 minutes for 8-K and 24 hours
for 10-Q/10-K. Existing filings without a trustworthy acceptance timestamp are
reported as unmeasured rather than backfilled with a guess.

```bash
.venv/bin/python -m fa.operations freshness --json
.venv/bin/python -m fa.operations freshness \
  --json --lookback-days 30 --limit 200
```

`--lookback-days` accepts 1–365 and `--limit` accepts 1–1,000. The command exits
zero only for a fully healthy measured window. Breached, partial, unmeasured,
empty, and unavailable results exit nonzero, which makes the command suitable
for a deploy or monitoring gate. Live “What’s New” rows show the same
acceptance-to-index lag and whether the 1-hour or 24-hour target was met.

## Privacy retention operations

Preview is the default and never changes the database:

```bash
.venv/bin/python -m fa.privacy cleanup
```

Apply one bounded batch only after reviewing the JSON counts:

```bash
.venv/bin/python -m fa.privacy cleanup --apply
.venv/bin/python -m fa.privacy cleanup \
  --query-days 30 --checkpoint-days 30 --batch-size 250 --apply
```

Schedule this command outside the web process. Repeat applied runs until all
changed-row counts are zero. Free-text negative-feedback comments follow query
content retention; their bounded categorical reason can remain for aggregate
quality analysis. Full policy details are in [PRIVACY.md](PRIVACY.md).

## Speed and restarts

Measured on 2026-09-02 from the production machine: a new connection to the
hosted database costs about 230 ms (TLS plus pooler authentication) while a
query costs 4 to 7 ms, and a page render opened about twelve connections.
Fixes in place:

- **Connection pool.** `fa.db.connect()` hands out pooled connections
  (`psycopg_pool`); `close()` returns them. `DB_POOL=0` restores direct
  connections; `DB_POOL_MIN`, `DB_POOL_MAX` (default 8, keep below the
  Supabase pooler's per-client limit), and `DB_POOL_MAX_IDLE_SECONDS` tune it.
- **Cached console reads.** Overview facts, metric series, coverage, filings,
  and the recent-filings feed are cached for one to five minutes per process.
- **Lazy pipeline import.** LangChain, LangGraph, and the OpenAI client load
  on the first question, not at process start.
- **Snapshot on demand.** The company snapshot renders only while open; a
  collapsed Streamlit expander still executes its content on every rerun.
- **No file watching in production** (`fileWatcherType = "none"`).
- **Blue-green deploys** (`[deploy] strategy = "bluegreen"`): the new machine
  must pass its health check before the old one stops, so a release no longer
  takes the UI down. Open sessions still reconnect at cutover.
- **2 GB for the UI machine.** The process idles near 450 MB with the pipeline
  loaded and grows per session; 1 GB left little room before the OOM killer.

Remaining structural limits of the Streamlit process: one Python process per
machine, the whole script reruns on every interaction, and the first visitor
after a release pays the import cost. Horizontal scale means more machines
(`fly scale count 2 --process-group app`), not threads.

## Production checklist

### v1.2 privacy migration window

The first upgrade from the original application must be a stopped-traffic
migration. Stop every web instance and watcher, take a verified database
backup, run `make migrate`, then start only the new image. Migration 007 hashes
legacy query identifiers and builds its retention index; migration 012 hashes
legacy LangGraph thread identifiers and installs compatibility triggers. On a
large populated database, rehearse this window on a restored backup and budget
for both backfills and index builds. Do not follow a rolling migrate-before-
switch sequence for this one upgrade. Fresh installations can run the complete
ledger before accepting their first request.

1. Use a managed Postgres 16+ service with pgvector, encryption, backups, and a
   least-privilege application role. Do not reuse the compose credentials.
2. Inject secrets through the hosting platform; do not bake `.env` into an image.
3. Run `make migrate` as a single release step. For the first v1.2 upgrade,
   follow the stopped-traffic window above. Before migrations 013–014, stop all
   watcher workers, run the duplicate-live-recovery preflight above, apply the
   ledger, and then start only the new watcher code. Other later additive
   migrations can use the ordinary migrate-before-switch sequence after their
   release notes are reviewed.
4. Set `APP_MODE=live`; verify unavailable dependencies surface as unavailable
   rather than demo data.
5. Set a real `SEC_USER_AGENT`, keep the sustained rate below SEC guidance, and
   retain the shared process limiter.
6. For shared deployments, set `REQUIRE_USER_KEY=1` and leave the operator key
   unset unless there is a separately budgeted server workflow.
7. Keep `WEB_ENRICH=0`, `ALLOW_PUBLIC_INGEST=0`, and `WATCHER_ENABLED=0` until
   each capability has an explicit owner and operating budget.
8. Terminate TLS at a trusted reverse proxy, restrict database network access,
   and monitor health, freshness, pending/skipped filing inventory, queue depth,
   failures, latency, token use, cost, cache size, and retention runs.
9. Schedule bounded privacy cleanup and verify the selected policy with a
   preview before the first applied run.
10. Run the full offline CI suite. The 30 blind human grades are a separate
    release gate and remain deliberately unfinished.
11. Decide whether to run the paid release benchmark. No paid v1.2 benchmark
    was run on this branch, and the old checked-in percentages are historical.
12. Record the external deployment separately. This branch did not provision
    or deploy cloud infrastructure.

For the live answer smoke test, treat SEC filings and filed earnings releases
as the product corpus. Explicit earnings-call transcript or Q&A requests must
return `CALL TRANSCRIPT NOT INCLUDED`. A missing indexed accession or cited
passage must return `EVIDENCE NOT AVAILABLE`, retain the requested ticker scope,
and never claim that the complete filing lacks the disclosure.

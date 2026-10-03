# Operating and deploying Filings Analyst

## Grading release, 3 October 2026

The grading entry is https://filing-analyst-grading.vercel.app/. It redirects
to the existing https://filings-analyst.fly.dev/ app and retains URL parameters.
The professor can ask questions over indexed filings without entering an API
key. The OpenAI credential is a Fly secret, used only on the server.
`REQUIRE_USER_KEY=0`, `WEB_ENRICH=1` and `SESSION_COOKIE_SECURE=1` are the
grading configuration. Explicit visitor web preferences remain respected.

This release reuses the existing September 11 production image. It excludes
the local Project 5 Earnings Review coordinator. Company imports retain their
separate visitor-key requirement; existing company research does not need one.
Per-session and per-answer limits remain active. No daily dollar ceiling was
configured on this deployment; the existing ceiling mode disables funded web
background, so it is not represented as covering this grading release.

The live IBKR revenue question completed without a browser key. Its exact
filing citation opened, four separate web sources were displayed and the web
background switch was checked by default. The relevant backend suites passed
104 tests. These checks establish functional access for this example, not
general financial accuracy or completion of the Project 5 coordinator rubric.
The sanitized evidence is under
`/Users/zazu/Desktop/Capstone 5 projects/tmp/grading-audit/filing-analyst-live/`.

The stopped spare app machine receives the same image and grading settings
without being started. Watcher machines remain stopped. Their older secret
versions can make the application-level secret list show partial deployment;
that does not describe the active app's verified credential behavior.

This repository provides local and container artifacts only. It does not create
cloud accounts, databases, tunnels, DNS records, or paid model resources. A
production operator must supply those deliberately and review the checklist
below.

## Local reference environment

The supported runtime is Python 3.12–3.14; Python 3.12 is the reference. The
workspace builds on Node 22. The database image is Postgres 16 with pgvector
and binds only to localhost.

```bash
make bootstrap
cd web && npm ci && cd ..
make api      # FastAPI with reload on http://localhost:8530
make web      # Vite dev server on http://localhost:5173, proxying /api to 8530
```

`make demo-api` runs the same API in `APP_MODE=demo` (synthetic fixtures, no
keys, no database); it is what the Playwright suite (`make e2e`) drives, on
its own port 8531. `make check` runs the Python suites, the golden-ID check,
`compileall` over `api fa eval tests scripts`, and `pip check`; the web
suites run with `cd web && npm run lint && npm test`.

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

The container listens on `http://127.0.0.1:8517`, mapped to uvicorn on port
8080 inside the image. `Dockerfile` is multi-stage: a Node 22 stage runs
`npm ci && npm run build` in `web/`, and the Python 3.12 stage installs the
hashed `requirements.lock` (no Streamlit, no Altair), copies `api/`, `fa/`,
`sql/` and the built `web/dist`, and starts `uvicorn api.main:app` on 8080
with the container health check on `/api/health/live`. `.dockerignore`
keeps `web/node_modules` and a local `web/dist` out of the build context, so
the image always builds its own bundle. `compose.yaml` waits for Postgres
health before starting the app.

Local settings load `.env` without overriding existing process variables. If a
launcher supplies a different `OPENAI_API_KEY`, that inherited value takes
precedence. To deliberately use the local file for a development API process,
start it with `env -u OPENAI_API_KEY` before the normal command. The September 7
LULU retry verified this exact credential-precedence issue. Never print the key
or place it in command arguments, logs or committed audit artifacts.

The live jobless-claims reader uses the fixed official DOL PDF URL and the
hash-pinned `pypdf` dependency. Extraction and download run in an isolated child
with one concurrent read per API process, an 18-second wall deadline, an eight-second CPU
limit, a 2 MB download cap, at most 12 pages and 150,000 extracted characters,
and bounded decoded streams. The child cannot launch external decoder helpers.
A 512 MiB memory limit applies where the operating system supports it; macOS
may reject memory limits, while input/decoder/output caps and child deadlines
still apply. The production Linux image has been checked against the official
PDF. An unreachable, changed or unsupported source produces an explicit
unavailable reading rather than guessed values. This reader makes no model
calls and does not write to the filing corpus.

Employment Situation readings use the fixed official BLS current PDF at
`https://www.bls.gov/news.release/pdf/empsit.pdf`. Its reader shares the same
single-PDF admission slot and decoder/process protections as claims, with
source-specific limits of 45 pages and 400,000 extracted characters; DOL's
12-page/150,000-character limits are unchanged. Plain extraction preserves
the BLS PDF's number spacing. Payroll and unemployment headlines must reconcile
with the dated, seasonally adjusted summary tables and printed prior revisions.
The reference month does not establish identical measurement intervals for
the two surveys. The PDF URL is mutable; snapshots retain its digest, retrieval
time and actual release embargo time separately from HTTP metadata.

Only network/HTTP retrieval outages permit the narrower official BLS Atom feed
fallback. This fallback is marked degraded, retains its feed timestamp and
leaves unstated reference years, adjustment bases and priors absent. A fetched
but malformed, corrected, ambiguous or conflicting PDF is withheld, with no
feed substitution. Changed unsupported source wording/layout also withholds
readings until reviewed; do not weaken source checks just to fill a card.
There is no consensus feed or complete historical release archive in this view.

CPI uses the shared official PDF worker with the fixed
`https://www.bls.gov/news.release/pdf/cpi.pdf` source. The worker accepts only
the literal CPI, Employment, Retail, Housing, Durable Goods or PPI source keys; the BLS compatibility
interface still accepts only its original two sources. Worker results retain
their key and cross-source responses are rejected. CPI has the same 45-page/400,000-character
bounds. Four national CPI-U readings retain monthly seasonally adjusted and
annual unadjusted bases. Table 1 supplies all current rates and prior monthly
rates; the narrative supplies prior annual rates, with Table 5 corroborating
the all-items CPI-U annual comparison. Table A is graphical in the audited PDF
and is not silently treated as extracted text. Printed percentages are retained;
rounded index levels only corroborate compatible unadjusted changes. CPI also
uses the explicit reference month and real embargo clock, with the same
transport-only degraded feed fallback and fetched-source failure rules.

PPI uses only `https://www.bls.gov/news.release/pdf/ppi.pdf`, with the same
bounded isolated worker and shared admission slot. Fifteen-minute healthy and
one-minute unavailable caches retain one current snapshot. Four exact final-
demand rates bind to the printed embargo, reference month, source hash and
preliminary/revision notes. The foods, energy and trade-services exclusion is
FD49116, distinct from the foods-and-energy-only basket. Table 1's annual column
is explicitly unadjusted despite the table's broad seasonally adjusted title;
its monthly columns are adjusted. Table 3's adjusted index levels corroborate
compatible monthly rates only. Two monthly priors come from the same release;
no annual priors or original unrevised values are inferred. Unsupported source
qualifications withhold readings. No HTML, feed or archive fallback is used;
January archive acceptance is an offline year-boundary regression only.

Retail Sales uses the fixed Census source
`https://www.census.gov/retail/marts/www/marts_current.pdf`, the same bounded
worker and the shared single-PDF admission slot. The combined retail-and-food-
services total retains native million-dollar precision in full USD; printed
monthly and annual changes reconcile with the adjusted tables. These are
nominal monthly sales, not price-adjusted or annualized. The source's reference
month, publication clock, same-release priors, revision wording and printed
90% sampling margins remain distinct. Table 3 historical variability statistics
do not establish this month's dollar confidence interval or revision.
There is no HTML/feed substitution for a missing or invalid Census PDF.
Only the current PDF is fetched in production; saved December, January and
February sources are offline year-rollover fixtures, not a historical service.

Housing Starts and Durable Goods use the same worker and admission slot, with
the fixed Census sources `https://www.census.gov/construction/nrc/pdf/newresconst.pdf`
and `https://www.census.gov/manufacturing/m3/adv/pdf/durgd.pdf`. Each family has
its own healthy-snapshot cache. Fully validated series identities, units and
timezone-aware publication/retrieval clocks are required before a result enters
that cache; invalid output becomes unavailable within the adapter's error boundary.
Neither adapter substitutes a different page or feed.

Housing exposes the national total starts rate, its printed monthly and annual
percentage changes, revised prior rate and 90% sampling margins. Table 3a's
thousands become whole housing units per year; this annual pace is distinct
from Table 3b's actual monthly counts. Permits, completions and regional or
building-size subsets are excluded. Current July, delayed January and May 2026
sources pass offline extraction. The special December release covering two
initial months remains explicitly unsupported.

Durable Goods exposes total new orders and new orders excluding transportation,
each with a monthly USD total, printed monthly change and same-table revised
prior. Table 1's million-dollar precision is preserved. Values are net of
cancellations, seasonally adjusted, not inflation adjusted, and exclude
semiconductor manufacturing. Shipments, unfilled orders, inventories and
unadjusted year-to-date changes are different series. The all-manufacturing
revision note cannot supply a durable-only prior. Current July and delayed
January 2026 sources pass offline extraction; the January rounded zero retains
its published qualification. This survey does not establish a sampling interval.
Both parsers bind the complete supported source layout and explanatory notes;
unrecognized changes to units, adjustment or population withhold the snapshot.

Michigan sentiment uses only the fixed official Surveys of Consumers homepage,
with no redirect or alternate source. Its reader requires HTTP 200 HTML, strict
UTF-8, at most 128,000 bytes, 3/8-second connect/read timeouts and an 8-second
elapsed check between streamed chunks. Parsing caps the document at 2,000
elements and requires the supported heading/table identity, period columns,
three series and unqualified surrounding source. Levels and printed percentage
changes must reconcile within their one-decimal rounding intervals. Healthy
snapshots cache for fifteen minutes; unavailable results cache for one minute.
The exact source hash and aware retrieval timestamp identify this mutable page.
Current publication date/time remain unknown: neither HTTP Last-Modified nor
the next-release notice supplies them. Reference month, prior-month/year levels
and percentage changes retain distinct fields. Existing release families keep
their timestamp requirements. This adds no historical archive, inflation
expectations, generated figures, migration or runtime dependency. See
[the source audit](MICHIGAN-SENTIMENT-SOURCE-AUDIT-2026-09-07.md).

The September 7 local image `filings-analyst:earnings-pages-qa-20260907` passed
the exact Michigan homepage's three readings, 225 actual indexed Meta rows,
fourteen actual PDF cases, including current and January PPI, and three actual
FOMC HTML sources under Linux/Python
3.12.10 with network disabled, a read-only root and source mounts, and no
credentials or database. The PDF cases include thirteen parsed snapshots and
the correctly withheld exceptional combined-month Housing release.
All 46 checked runtime/lock hashes and five final
web asset hashes matched the workspace. This checks the packaged reader/parser
and build; it is not a production deployment or acceptance of every future
publisher layout.
The image identity is
`sha256:12c763dd5d521a3c1128cf11dda6d38f45d21aff2045d0f179deaf4a6be74694`.

Earnings company selection accepts one to twenty explicit tickers per API request.
The interface pages through the complete saved watchlist, or that watchlist plus
the existing eleven starter companies, without truncating saved membership.
`GET /api/calendar?include_earnings=false` retains economic schedules while
skipping estimates and both confirmation adapters. Selection anchors are session
state separated by scope/runtime; removing a ticker invalidates its saved anchors
in inactive groups too. Reported-source queries remain independent of schedule
outages and validate their own mode and exact ticker selection. This adds no
source adapter, runtime dependency, migration or provider configuration.
The final package's isolated route/service case verifies empty live/demo behavior,
retained economic dates, exact demo MU/F selection and rejection of 21 symbols.

Metrics accepts twenty peers per request, with the frontend loading the whole
watchlist sequentially and recomputing medians from eligible raw member values.
The selected company and its peers share lean normalized statement snapshots;
normal Financials retains disclosure and trailing-column presentation. Per API
process, the loader admits at most six pending jobs, runs three workers and
bounds source waiting to twelve seconds including readiness. It caches at most
64 validated snapshots for sixty seconds, partitioned by mode and configured
filing database identity. Timed-out reads remain registered for reuse; retries
do not create duplicate pending work. Caller graphs are private copies.
Verified CIKs deduplicate issuers across every batch. Missing sources, invalid
denominators and incompatible fiscal ends remain excluded, and unresolved reads
remain visibly partial with targeted retries. These requests perform no model
calls or database writes. Browser requests cancel only when their last reader
leaves. Explicitly marked demo source leaves may lack a SEC accession; live
source graphs retain full issuer and filing requirements.

The final package additionally replays twelve actual captured Financials books
through 24 quarterly/TTM gross-margin and 24 gross-profit checks, 24 independent
peer medians, twelve Grid margins, twelve Financials TTM margins and twelve
Overview series checks. It verifies 232 complete graphs and 1,692 filed-leaf
occurrences, original statement equality and one snapshot read per company.
It runs with no database or credentials and rejects accidental DB connections.
Importing the full Overview pipeline also requires its tokenizer data. This
offline acceptance binds the already cached, hash-verified cl100k_base file
read-only and sets TIKTOKEN_CACHE_DIR explicitly. That is a fixture dependency,
not proof of a cold model startup without network access. The first missing-cache
failure remains preserved with the stage-21 gross-margin package report.
The final five assets include `index-DUZAcJNA.js`; the previous PPI package
is superseded. Full UI validation passes 1,105 tests and 70 browser workflows,
including 45 peers, 45 calendar companies, Michigan publication precision,
exact PPI baskets and both phone widths.
No schema migration or new runtime dependency is needed for this metric stage.

Gross margin now shares an explicit missing-subtotal resolver across Metrics,
Grid and Financials TTM. A valid filed GrossProfit source takes precedence;
otherwise exact compatible revenue and cost sources may supply a separately
labelled subtraction. Four quarters resolve individually before a TTM sum and
division. Original statement cells are unchanged. Financing-activity markers
prevent reconstruction across incompatible cost scopes, including genuine zero
markers. Overview applies the same exclusion and returns a typed reason; marker
dates are matched before observation limits so newer finance records cannot hide
activity in an older selected revenue quarter. This conservative guard does not
establish universal cross-industry comparability. See the
[source audit](GROSS-MARGIN-SOURCE-AUDIT-2026-09-07.md) for exact source pairs,
Ford's scope exception, limitations and reproduction evidence.

Meta narrative operating metrics read only existing indexed passages from at
most 12 selected primary periodic filings. Each version requires a unique
primary document; matching MD&A passages are bounded to 24 plus immediate
neighbors, with at most 20,000 characters per passage. The supported measures
are monthly-average DAP and explicitly printed quarterly or annual year-over-
year advertising changes. They retain literal quotes, offsets, units, printed
periods and exact filing/document/passage identities. Ambiguous, qualified or
unsupported clauses stay readable without a normalized number. The packaged
replay verifies 33 observations, including two explicitly unavailable older
annual clauses. This adds no schema migration, new ingestion or model call.

Treasury schedule reads are limited to the fixed most-recent-refunding index
and its uniquely linked, same-host policy statement. Both must agree on the
next announcement date and identify the same current statement publication.
An unstated future time stays absent even when the previous release has a
clock. Conflicting, withdrawn or unsupported notices withhold that schedule
entry; the source supplies neither economic readings nor a recurring rule.

FOMC published readings use the fixed official meeting calendar at
`https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm` and at most
its two latest explicitly linked published policy Statement HTML pages.
Calendar row date, year, Statement ownership and paired PDF identity must agree;
an unrecognized latest row cannot silently promote an older statement. No
redirects, alternate hosts, implementation notes, projections or complete
archive are fetched. Reads are bounded to 750 KB for the calendar and 250 KB
per statement, with two shared admission slots and bounded read times.

Only an explicit adopted target range supplies both percent endpoints.
Publication and decision dates remain separate from an effective date, which
is absent unless that same statement prints it. Dissenting preferences and
other policy-tool rates are excluded. An ambiguous latest selection or statement
is unavailable; a missing or inconsistent preceding statement leaves the latest
dated decision readable with a degraded, withheld comparison. Both endpoint
changes must agree with the latest statement's printed action and any amount.
Healthy responses alone are cached. This is a bounded decision snapshot view,
not an observed market rate or a claim about the rate currently in force.

### How the workspace is served

One process, one origin. `api/main.py` mounts `web/dist/assets` under
`/assets` and answers every path outside `/api` with `web/dist/index.html`
(history-API fallback), so `?ticker=` links and client-side routes reload
correctly and the browser never makes a cross-site request: the `fa_session`
cookie, the `X-Requested-With: filings-analyst` header on every POST and the
streamed `POST /api/answers` all stay same-origin. When `web/dist` is absent
(a bare `make api` without `make build-web`), only the API is served; the
Vite dev server fills the gap locally, and `WEB_DIST` points the process at
a build elsewhere. The interactive API document is at `/api/docs`. The
Streamlit run path (`streamlit run app.py`, `/_stcore/health`, ports 8501
and 8519) is retired; `eval/grade_app.py` is the only Streamlit surface left
and runs from the dev requirements.

## Re-embedding after parser or header changes

Future chunk headers carry a fiscal label only when the exact source's inline
DEI proves it; subsection and spanning table headers are retained. Legacy
stored headers remain unchanged. The September 7 fiscal-identity correction
repairs their retrieved display context at read time without reembedding.
Recovery manifests now include the fiscal-header implementation hash, so any
future recovery must generate and review a fresh manifest/preview. See
[the fiscal identity audit](FISCAL-IDENTITY-2026-09-07.md).

Reembedding remains a separate paid corpus rewrite; the completed LULU retry
and fiscal-label correction did not run it. Its available operator commands are:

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
| `SESSION_QUESTION_LIMIT` | `40` | Per-session question ceiling, counted in process memory by the API |
| `SESSION_SECRET` | empty | Signs the `fa_session` cookie; unset means a random per-process secret and sessions that end with the process. Set it in production |
| `SESSION_COOKIE_SECURE` | `0` | Force the `Secure` cookie flag on plain HTTP; automatic on HTTPS and behind Fly's proxy |
| `API_THREAD_LIMIT` | `32` | Threads for blocking work behind request handlers (Postgres, EDGAR, quotes) |
| `API_WORKER_LIMIT` | `12` | Threads for detached answer and ingest workers, separate from the request pool |
| `API_DRAIN_TIMEOUT` | `90` | Seconds a stopping process waits for detached workers before exiting |
| `PUBLIC_INGEST_MAX_CONCURRENT` | `2` | Public ingestions running at once, one per symbol |
| `WEB_DIST` | `web/dist` | Directory of the built workspace the API serves |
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

To populate the shared corpus with the current S&P 500, run the resumable
operator batch. With no options it resolves the 500 current constituents and
uses a five-year lookback; re-running it is safe because filing registration,
document storage, chunks, and facts are idempotent:

```bash
make ingest-sp500
```

Validate the constituent-to-SEC mapping before spending embedding credits:

```bash
make ingest-sp500 DRY_RUN=1
```

The batch uses the existing SEC EDGAR client, including its declared
`SEC_USER_AGENT`, shared request limiter, immutable response cache, bounded
retry policy, and CIK-based filing identities. It ingests the same supported
forms as a ticker load: 10-K, 10-Q, amendments, and Item 2.02 earnings-release
8-K exhibits. The command prints per-company results and leaves failures or
unsupported exhibits visible for retry and operator review. Set `COMPANY_LIMIT`
or `LIMIT` only for a deliberate test or staged run; the default is all
constituents and all discovered filings since the five-year boundary.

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
  and the recent-filings feed are cached for one to five minutes per process
  (`cachetools.TTLCache` with a per-key lock, so concurrent misses fetch
  once); the workspace mirrors those TTLs as TanStack Query `staleTime`.
- **Lazy pipeline import.** LangChain, LangGraph, and the OpenAI client load
  on the first question, not at process start, so `/api/health/live` passes
  seconds after boot and a console-only visit never pays for them.
- **Blue-green deploys** (`[deploy] strategy = "bluegreen"`): the new machine
  must pass its health check before the old one stops, so a release does not
  take the workspace down. An answer in flight finishes on the old machine
  inside its drain window (below).
- **Memory.** The Streamlit process idled near 450 MB with the pipeline
  loaded and grew per open session, so the app machine went to 2 GB. The
  uvicorn process keeps no per-session shell state; its idle RSS is to be
  recorded at cutover in [PRODUCTION.md](PRODUCTION.md) before the machine
  size is lowered.

Retired with the Streamlit shell: the snapshot-on-demand rule (a collapsed
expander re-ran its content on every rerun) and the production file-watcher
setting. The workspace re-renders only the component whose data changed.

Process model after the cutover: one uvicorn worker per machine. The answer
semaphore (`ANSWER_MAX_CONCURRENCY`), the checkpoint pool, the TTL caches,
the per-session quota and the write limits are per process; blocking work
runs on `API_THREAD_LIMIT` threads, and detached answer and ingest workers
run on their own `API_WORKER_LIMIT` budget so a burst never starves the
health check. Horizontal scale means more machines
(`fly scale count 2 --process-group app`), not workers, and the in-process
counters reset on deploy.

## Deploying to Fly.io

`fly.toml` describes one image and two process groups, `app` and `watcher`.
The watcher process is unchanged by the workspace cutover. The record of the
live deployment (region, database, posture, measurements) is
[PRODUCTION.md](PRODUCTION.md).

### Secrets

Set with `fly secrets set`, never in the image, `fly.toml`, or the
repository. Each change restarts the machines.

```bash
fly secrets set DATABASE_URL='postgresql://...' SEC_USER_AGENT='Filings Analyst ops@example.com'
fly secrets set OPENAI_API_KEY=sk-...   # funds only the watcher under REQUIRE_USER_KEY=1
fly secrets set SESSION_SECRET="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
```

`SESSION_SECRET` (32 or more random bytes as hex) signs the `fa_session`
cookie so sessions survive a deploy. Without it each process signs with a
random secret of its own: every release and every machine would hand out
fresh sessions, and the free-retry tokens and rating ownership keyed on them
would be lost. Rotating it starts every visitor in a new session.

### The app process

```toml
[processes]
  app = "python -m uvicorn api.main:app --host 0.0.0.0 --port 8080 --timeout-graceful-shutdown 95"
  watcher = "python -m fa.watcher --poll --poll-seconds 900 --max-jobs 100"

[env]
  API_WORKER_LIMIT = "12"
  PUBLIC_INGEST_MAX_CONCURRENT = "2"
  API_DRAIN_TIMEOUT = "90"

[http_service]
  internal_port = 8080
  [[http_service.checks]]
    path = "/api/health/live"

kill_timeout = 120
```

- `GET /api/health/live` answers on the event loop, so a saturated thread
  pool cannot fail the platform check. `GET /api/health/ready` is the
  operator view: `pipeline.readiness()` plus the runtime status.
- Three timeouts nest. A stopping process first waits `API_DRAIN_TIMEOUT`
  (90 s) for its detached workers, because a question is reserved and billed
  the moment it starts and an ingestion holds filing claims; uvicorn's
  graceful shutdown (95 s) outlasts that drain; Fly's `kill_timeout` (120 s)
  outlasts uvicorn. A report can run 75 seconds, so the window covers the
  longest answer.
- Streaming through Fly's proxy: the answer and ingest streams send a
  `: keepalive` comment every 15 seconds and set `X-Accel-Buffering: no`
  and `Cache-Control: no-cache, no-transform`, so a long answer is neither
  buffered nor timed out.
- `[deploy] strategy = "bluegreen"` stays: the new machine must pass
  `/api/health/live` before traffic moves and the old one stops.
- Memory starts at 2 GB for the `app` group and is lowered only after the
  idle RSS is recorded at cutover.

### Release

```bash
make check && make e2e           # Python and Playwright suites green
fly deploy                       # builds the multi-stage image and rolls blue-green
fly logs --app filings-analyst   # keys are redacted at the log record factory
```

### Smoke after a release

Run against the live origin with a bring-your-own key entered in the
workspace settings, and record each result in [PRODUCTION.md](PRODUCTION.md):

1. `https://filings-analyst.fly.dev/api/health/live` returns ok and `/`
   serves the workspace (HTTP 200, `index.html`).
2. A three-turn HOOD conversation over HTTP: the answer card appears on the
   `answer` event before any `background` event, and the third turn refers
   back to the earlier answers rather than restating them.
3. An Apple statement report ("analyze Apple's income statement") shows the
   headline table and the per-statement charts, with the first `status`
   event under 300 ms.
4. A refusal shows its next actions (retry without charge, or switch console
   and ask again) and the question counter is refunded.
5. A rating on the answer just asked returns `{saved: true}`.
6. The logs captured during the run (`fly logs`) contain no `sk-`.
7. `fa.operations health` against the production database still reports the
   expected corpus counts.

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
12. Record the external deployment separately. [PRODUCTION.md](PRODUCTION.md)
    is that record for the Fly.io deployment, including the cutover
    measurements and smoke results.

For the live answer smoke test, treat SEC filings and filed earnings releases
as the product corpus. Explicit earnings-call transcript or Q&A requests must
return `CALL TRANSCRIPT NOT INCLUDED`. A missing indexed accession or cited
passage must return `EVIDENCE NOT AVAILABLE`, retain the requested ticker scope,
and never claim that the complete filing lacks the disclosure.

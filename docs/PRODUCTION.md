# Production deployment record

Originally deployed September 1, 2026 on Streamlit. The current React/FastAPI
workspace is published as Fly release 67; see the September 8 Toronto demo-release
record below for the exact image, verification and limitations. This file is the
external-deployment record required by DEPLOY.md.

## Topology

- **App + watcher**: Fly.io app `filings-analyst`, region `iad`,
  https://filings-analyst.fly.dev. One shared image built from the checked-in
  multi-stage Dockerfile (a Node 22 stage builds `web/dist`; the Python 3.12
  stage runs it), two process groups from `fly.toml`: `app` (`python -m
  uvicorn api.main:app` on port 8080, one uvicorn worker serving the JSON API
  under `/api` and the React workspace from `web/dist` on the same origin;
  one shared-cpu-1x machine at 2 GB until the idle RSS is recorded;
  HTTPS-only; health-checked at `/api/health/live`; graceful shutdown 95 s
  under a `kill_timeout` of 120 s) and `watcher` (`fa.watcher --poll
  --poll-seconds 900 --max-jobs 100`, one machine plus a stopped standby,
  unchanged by the cutover).
- **Database**: Supabase project `helgborgiwnoouzxisel` (`filings-analyst`,
  `us-east-1`, Postgres 17 + pgvector, $10/month). The app connects through
  the session pooler as the least-privilege role `filings_app`, which owns
  the schema; the full migration ledger 001-014 is applied and tracked.

## Posture

`APP_MODE=live`, `REQUIRE_USER_KEY=1` (every chat answer and ingest click
runs on the visitor's own OpenAI key), `ALLOW_PUBLIC_INGEST=1` (safe under
BYOK: the clicker funds the ingestion), `WATCHER_ENABLED=1`,
`WEB_ENRICH=1` (per-request toggle, BYOK-funded).

The API process adds `API_WORKER_LIMIT=12` (detached answer and ingest
workers on their own thread budget, apart from the request pool),
`PUBLIC_INGEST_MAX_CONCURRENT=2` (public ingestions at once, one per symbol)
and `API_DRAIN_TIMEOUT=90` (seconds a stopping process waits for those
workers; uvicorn's graceful shutdown is 95 s and Fly's kill timeout 120 s).
Session cookies are signed with the `SESSION_SECRET` secret. The per-session
question quota (`SESSION_QUESTION_LIMIT`), the free-retry tokens, rating
ownership and the write limits (30 a minute per session; 5 key checks a
minute per session) live in process memory: they are per machine and reset
on deploy, a soft abuse limit rather than a ledger. The pipeline's daily
reservation in `session_usage` remains the authoritative quota.

## Secrets

Set with `fly secrets set`, never in the image or repository:
`DATABASE_URL`, `SEC_USER_AGENT`, `OPENAI_API_KEY` (funds only the watcher;
`REQUIRE_USER_KEY` keeps it out of visitor requests), `SESSION_SECRET` (32
or more random bytes as hex; signs the `fa_session` cookie so sessions
survive a deploy; rotating it starts every visitor in a fresh session). The
`filings_app` database password also lives in the operator's macOS keychain
under `filings-analyst-db`. Visitor keys are never secrets of the
deployment: they arrive per request as `X-OpenAI-Key`, are used for that
request only, and are redacted from every log line and traceback.

## Verified at deploy time (2026-09-01, Streamlit shell)

- Live health: `https://filings-analyst.fly.dev/_stcore/health` returned ok
  (the Streamlit path; `/api/health/live` after the cutover); homepage served
  HTTP 200.
- `fa.operations health` against the production database:
  `ready_with_warnings`, 10 companies, 226 ingested filings, 0 pending,
  28,152 chunks, 270,223 tier-1 facts, 49 tier-2 facts (corpus cloned from
  the reference environment; no re-embedding).
- Production watcher run 1 succeeded (10 companies checked) on first boot.

## Operations

- Deploy a new version: `fly deploy` (or `flyctl deploy --remote-only`)
  from the repository root (main branch); the image builds `web/dist`
  itself, so no local `npm run build` is needed. The roll is blue-green: the
  new machine must pass `/api/health/live` before the old one stops, and the
  old one drains in-flight answers for up to `API_DRAIN_TIMEOUT` first.
- Health: `/api/health/live` for the platform check, `/api/health/ready` for
  the operator view; `/api/docs` is the interactive API document.
- Logs: `flyctl logs --app filings-analyst` (add `--machine <id>` for the
  watcher). Keys are redacted at the log record factory; a `sk-` in a log
  line is a bug to report.
- Rotate the database password: `alter role filings_app password ...` via
  psql, update the keychain entry, then
  `fly secrets set DATABASE_URL=...` (machines restart on secret change).
- Rotate the session secret: `fly secrets set SESSION_SECRET=...` with a
  fresh 32-byte hex value; every visitor starts a new session and the
  in-process counters reset with the restart.
- Scale: `flyctl scale count app=N --app filings-analyst`. Capacity is per
  machine (one uvicorn worker each); the caches and session counters do not
  share across machines.
- The freshness, privacy-retention, and migration workflows in DEPLOY.md
  apply unchanged; run them with `DATABASE_URL` pointed at the pooler.

## Cutover to the React workspace (Phase 4/5)

Phase 4 of `docs/HANDOFF-react-fastapi.md` (section 6) replaced the
Streamlit shell with the workspace in the image, `fly.toml`, the Makefile
and CI; the answer stream it serves is `docs/CONTRACT-answers-v1.md`. Phase
5 is the blue-green cutover itself. Before the `app` machine size is changed
or the retired launch configurations are removed, record the following here.

| Measurement | Value |
|---|---|
| Cutover date and release | September 9, 2026 UTC / September 8 Toronto; Fly release 67 |
| Image size (from the build output or `fly image show`) | 154 MB reported compressed, including verified public-source bundle |
| Idle RSS of the `app` process before the first question | to be recorded at cutover |
| Idle RSS of the `app` process with the pipeline loaded (after the first answer) | to be recorded at cutover |
| Machine memory for the `app` group after measuring (starts at 2 GB) | Existing 2 GB retained; no resize performed |
| Start-to-healthy time (machine start to the first passing `/api/health/live`) | to be recorded at cutover |
| Time to the first `status` event on a live question (target under 300 ms) | to be recorded at cutover |

Smoke results, each recorded as pass or fail with its date, run with a
bring-your-own key against https://filings-analyst.fly.dev:

- `/api/health/live` returns ok and `/` serves the workspace over HTTPS:
  to be recorded at cutover
- Three-turn HOOD conversation over HTTP, `answer` before `background` on
  every turn, the third turn referring back rather than restating: to be
  recorded at cutover
- Apple statement report with the headline table and the per-statement
  charts: to be recorded at cutover
- A refusal with its next actions and the question counter refunded: to be
  recorded at cutover
- A rating saved on the answer just asked: to be recorded at cutover
- No `sk-` in the logs captured during the run: to be recorded at cutover
- Health checks green for a day after the cutover: to be recorded at cutover
- Retired launch configurations (`filings-analyst-ui`,
  `filings-analyst-ui-8519`, `filings-analyst-demo`) removed: to be recorded
  at cutover

## Deliberate deviations from the checklist defaults

The checklist ships `ALLOW_PUBLIC_INGEST=0` / `WATCHER_ENABLED=0` until each
capability has an owner and budget. Both are enabled here: the operator owns
the watcher budget (bounded passes on the operator key), and public
ingestion is self-funded by the visitor's key under `REQUIRE_USER_KEY=1`.
The 30 blind human grades and the paid release benchmark remain open
release gates, unchanged by this deployment.

## September 8, 2026 Toronto — working-app demo release

The user authorized publishing the current working app for a demonstration on
another laptop. Fly release **67** completed successfully on **September 9,
2026 UTC** (September 8 in Toronto), replacing the old Streamlit app with the
React/FastAPI workspace at **https://filings-analyst.fly.dev/**. It runs
independently of the user's laptop. This is a bounded preview of the current
implementation; the larger build remains paused at the user's request.

### Exact release and access

- Runtime source: `9653ea25e617eeb183d689470bf2906f53e715a5`, including the
  tokenizer-startup packaging repair. Test-fixture alignment: `490bf43`.
- Final image:
  `registry.fly.io/filings-analyst@sha256:d335aebdcba4e62d33ac56e3ce637a31b7c42976ca6f342e25c08118d9257669`
  (reported compressed size 154 MB).
- App machine: `8dd714ce152628`, region `iad`, existing 2 GB configuration,
  one uvicorn process, port 8080, HTTPS and `/api/health/live` check.
- `--process-groups app` limited the blue-green replacement to the app.
  The running watcher and stopped standby retain their exact prior images,
  timestamps and states. No new process group, volume or provider budget was added.
- A newly generated `SESSION_SECRET` was staged securely and included in the
  app release; no prior signing secret existed. Its value was never recorded in
  repository files or command arguments. `REQUIRE_USER_KEY=1` remains in force.
  Visitors add their own OpenAI key in Settings; a keyless question returns
  `409 api_key_required` before generation. No paid answer smoke was run.

### Source and startup preparation

All sixteen standard SQL migration names and checksums, including both 015
files, matched the production ledger. Conversation checkpoint migrations 0–9
were already present. No database migration, corpus rewrite, reembedding or new
filing ingestion was performed. The production preflight counted twelve
companies, 290 filing records and 46,724 chunks.

The image includes the exact public SEC bodies for **276 indexed documents**,
plus the selected twelve companies' companyfacts, submissions/history and ticker
lookup snapshots: **353 body/receipt pairs, 706 files, 607,047,413 bytes** before
compression. All document hashes match the database's recorded originals. Only
that verified allowlist was packaged; the much larger local cache, private
research, credentials, query logs and database contents were excluded.
[The durable source manifest](deployment/DEMO-SOURCE-MANIFEST-2026-09-08.json)
binds each public source and the 37,427,831-byte compressed archive.

The public cl100k vocabulary is retained under `/opt/tiktoken-cache` so startup
can use its verified bytes. SHA256:
`223921b76ee99bde995b7ff738513eef100fb51d18c93597a113bcffe865b2a7`.
After cutover, **all 913 checked runtime, source, vocabulary and build files**
matched the prepared release. A combined hash/import probe exceeded its 70-second
limit; a separate streaming hash verification passed. That expired probe is not
counted as a successful network-blocked Linux import test. Actual machine
startup, health and serving checks passed.

### Validation and remaining demo limits

- `make check`: 5,404 unit and ten isolated Postgres integration tests passed;
  one optional configured-corpus check skipped. Golden IDs, compilation and
  dependency validation passed. Initial stale snapshot fixtures were repaired
  without changing runtime behavior; the failed run remains recorded.
- TypeScript, production build, 2,226 interface tests in 115 files and all 169
  browser scenarios passed, without retries or browser skips. These are local
  release checks, separately bound to the deployed Linux image and source hashes.
- Sixteen public HTTP checks passed: the workspace, liveness/readiness, explicit
  live runtime, company inventory, MSFT/HOOD/F/GOLD Financials, selected metrics,
  full filing reading, indexed search and earnings/economic calendar routes.
  All five built web assets returned HTTP 200 with exact expected hashes.
- The source service reports live, non-synthetic and ready. Known financial and
  calendar coverage gaps remain explicit; an HTTP 200 does not imply that every
  metric, source or event is available. No generated-answer, timing benchmark,
  representative-client or complete financial-correctness gate is claimed.

The bundled originals are a fixed release snapshot. Newly captured economic
originals remain writable machine-local data and can be lost on replacement;
this release does not establish a durable or replicated archive. Personal notes,
pins and investigations remain browser-local. To move existing research to the
demo laptop, use selected backup/download and restore; copying the website URL
does not synchronize browser storage. API keys remain session-memory only.

Release evidence is retained in `/tmp/filings-demo-release-20260908/`: the
`hosting/` deployment, image, public-source and live-check manifests; the
`python/` final release report; the `web/` exact-build and browser report; and
`compatibility/REVIEW.md`. The prior release image and pre-deployment Fly
configuration are recorded under `hosting/before-status.json` and
`hosting/before-config.json` for recovery. Do not deploy the old source image
with the new uvicorn command when rolling back; image, command, port and health
path must agree.

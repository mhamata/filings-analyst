# Production deployment record

Deployed 2026-09-01 on the Streamlit shell; cut over to the React workspace
on the date recorded in the cutover section below. This file is the
external-deployment record required by the production checklist in
DEPLOY.md.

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
| Cutover date and release | to be recorded at cutover |
| Image size (from the build output or `fly image show`) | to be recorded at cutover |
| Idle RSS of the `app` process before the first question | to be recorded at cutover |
| Idle RSS of the `app` process with the pipeline loaded (after the first answer) | to be recorded at cutover |
| Machine memory for the `app` group after measuring (starts at 2 GB) | to be recorded at cutover |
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

# Production deployment record

Deployed 2026-09-01. This file is the external-deployment record required by
the production checklist in DEPLOY.md.

## Topology

- **App + watcher**: Fly.io app `filings-analyst`, region `iad`,
  https://filings-analyst.fly.dev. One shared image built from the checked-in
  Dockerfile, two process groups from `fly.toml`: `app` (Streamlit, one
  shared-cpu-1x/1GB machine, HTTPS-only, health-checked at
  `/_stcore/health`) and `watcher` (`fa.watcher --poll --poll-seconds 900
  --max-jobs 100`, one machine plus a stopped standby).
- **Database**: Supabase project `helgborgiwnoouzxisel` (`filings-analyst`,
  `us-east-1`, Postgres 17 + pgvector, $10/month). The app connects through
  the session pooler as the least-privilege role `filings_app`, which owns
  the schema; the full migration ledger 001-014 is applied and tracked.

## Posture

`APP_MODE=live`, `REQUIRE_USER_KEY=1` (every chat answer and ingest click
runs on the visitor's own OpenAI key), `ALLOW_PUBLIC_INGEST=1` (safe under
BYOK: the clicker funds the ingestion), `WATCHER_ENABLED=1`,
`WEB_ENRICH=1` (per-request toggle, BYOK-funded).

## Secrets

Set with `fly secrets set`, never in the image or repository:
`DATABASE_URL`, `SEC_USER_AGENT`, `OPENAI_API_KEY` (funds only the watcher;
`REQUIRE_USER_KEY` keeps it out of visitor requests). The `filings_app`
database password also lives in the operator's macOS keychain under
`filings-analyst-db`.

## Verified at deploy time

- Live health: `https://filings-analyst.fly.dev/_stcore/health` returns ok;
  homepage serves HTTP 200.
- `fa.operations health` against the production database:
  `ready_with_warnings`, 10 companies, 226 ingested filings, 0 pending,
  28,152 chunks, 270,223 tier-1 facts, 49 tier-2 facts (corpus cloned from
  the reference environment; no re-embedding).
- Production watcher run 1 succeeded (10 companies checked) on first boot.

## Operations

- Deploy a new version: `flyctl deploy --remote-only` from the repository
  root (main branch).
- Logs: `flyctl logs --app filings-analyst` (add `--machine <id>` for the
  watcher).
- Rotate the database password: `alter role filings_app password ...` via
  psql, update the keychain entry, then
  `fly secrets set DATABASE_URL=...` (machines restart on secret change).
- Scale: `flyctl scale count app=N --app filings-analyst`.
- The freshness, privacy-retention, and migration workflows in DEPLOY.md
  apply unchanged; run them with `DATABASE_URL` pointed at the pooler.

## Deliberate deviations from the checklist defaults

The checklist ships `ALLOW_PUBLIC_INGEST=0` / `WATCHER_ENABLED=0` until each
capability has an owner and budget. Both are enabled here: the operator owns
the watcher budget (bounded passes on the operator key), and public
ingestion is self-funded by the visitor's key under `REQUIRE_USER_KEY=1`.
The 30 blind human grades and the paid release benchmark remain open
release gates, unchanged by this deployment.

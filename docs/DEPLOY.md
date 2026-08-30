# Deploying Filings Analyst

Two ways to put the MVP in front of people. Both run in shared mode
(`REQUIRE_USER_KEY=1`): visitors explore the dashboards free, and answers run
on their own OpenAI key, never the operator's.

## Option 1: share from this Mac (running now)

A separate hardened instance on port 8519 behind a Cloudflare quick tunnel.
No accounts, no cost, revocable by killing the processes. The Mac must stay
awake, and the URL changes each time the tunnel restarts.

```bash
REQUIRE_USER_KEY=1 SESSION_QUESTION_LIMIT=40 \
  .venv/bin/python -m streamlit run app.py --server.port 8519 --server.headless true
```

```bash
cloudflared tunnel --url http://localhost:8519
```

The tunnel prints the public https URL. The local database container must be
up (`docker start filings-analyst-db`).

## Option 2: durable hosting (Streamlit Community Cloud + hosted Postgres)

1. **Hosted Postgres with pgvector.** Either a Supabase project (about $10 a
   month in a paid org; the MCP flow can create it and apply `sql/*.sql` as
   migrations) or any free-tier Postgres with pgvector. Load data by
   re-ingesting (`python -c "from fa.ingest import ingest_ticker; ..."` per
   ticker, cents each) or by dump and restore from the local container:

   ```bash
   docker exec filings-analyst-db pg_dump -U postgres -d postgres | psql "$CLOUD_DATABASE_URL"
   ```

2. **Streamlit Community Cloud** (free): sign in with GitHub, pick
   `mhamata/filings-analyst`, main file `app.py`, Python 3.12+. Secrets
   (App settings, Secrets) become environment variables:

   | Secret | Value |
   |---|---|
   | `DATABASE_URL` | the hosted Postgres connection string |
   | `REQUIRE_USER_KEY` | `1` (visitors bring their own OpenAI keys) |
   | `SEC_USER_AGENT` | your contact string for EDGAR |
   | `WEB_ENRICH` | `1` or `0` |
   | `SESSION_QUESTION_LIMIT` | e.g. `40` |
   | `OPENAI_API_KEY` | leave unset in shared mode |

3. Notes: the cross-encoder reranker stays off in cloud deploys
   (`sentence-transformers` is commented out of requirements; torch does not
   fit small free tiers, and `USE_RERANK` defaults off). The grading app
   (`eval/grade_app.py`) is local tooling and is not deployed.

## What shared mode changes

- Answers, the agent, and ingestion require a user key from the sidebar
  (session memory only, sent only to OpenAI, never stored).
- Dashboards, filings, and quotes stay free: they never touch an LLM.
- Per-session question cap via `SESSION_QUESTION_LIMIT`.
- Everything else (citations, refusals, enrichment labeling) is unchanged.

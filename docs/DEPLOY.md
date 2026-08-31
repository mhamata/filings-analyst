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
docker compose logs db
```

To run the application in Docker after creating `.env`:

```bash
docker compose --profile app up --build
```

The container listens on `http://127.0.0.1:8517`. `Dockerfile` installs the
hashed lock and exposes Streamlit's health endpoint. `compose.yaml` waits for
Postgres health before starting the app.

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
| `ALLOW_PUBLIC_INGEST` | `0` | Public ingestion boundary; keep off |
| `WATCHER_ENABLED` | `0` | Operator filing watcher kill switch |
| `INGEST_MAX_ATTEMPTS` | `3` | Maximum bounded filing attempts |
| `INGEST_RETRY_BASE_SECONDS` | `60` | Exponential retry base delay |

Chunk and retrieval variables are documented inline in `.env.example`.
Changing `EMBED_DIM` is a schema and corpus migration, not a runtime toggle.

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

Retry attempts and backoff are bounded by the environment settings. Review
`make health` after each batch. Never set `ALLOW_PUBLIC_INGEST=1` on an exposed
app without authentication, per-user quotas, and a durable queue.

## Production checklist

1. Use a managed Postgres 16+ service with pgvector, encryption, backups, and a
   least-privilege application role. Do not reuse the compose credentials.
2. Inject secrets through the hosting platform; do not bake `.env` into an image.
3. Run `make migrate` as a single release step before switching application traffic.
4. Set `APP_MODE=live`; verify unavailable dependencies surface as unavailable
   rather than demo data.
5. Set a real `SEC_USER_AGENT`, keep the sustained rate below SEC guidance, and
   retain the shared process limiter.
6. For shared deployments, set `REQUIRE_USER_KEY=1` and leave the operator key
   unset unless there is a separately budgeted server workflow.
7. Keep `WEB_ENRICH=0`, `ALLOW_PUBLIC_INGEST=0`, and `WATCHER_ENABLED=0` until
   each capability has an explicit owner and operating budget.
8. Terminate TLS at a trusted reverse proxy, restrict database network access,
   and monitor health, queue depth, failures, latency, token use, and cost.
9. Run the full offline CI suite. The 30 blind human grades are a separate
   release gate and are intentionally not automated here.

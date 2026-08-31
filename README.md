# Filings Analyst

Filings Analyst answers questions over SEC EDGAR filings. Structured XBRL facts
support numeric answers; filing passages support narrative answers; evidence
identity and citations stay attached to every supported claim. When the corpus
cannot support an answer, the product says so.

The v1.0 PRD is the PDF in the repository root. The decisions in
[docs/PRD-v1.1-addendum.md](docs/PRD-v1.1-addendum.md) supersede it where they
differ.

## Trust contract

| Mode | Data shown | Failure behavior |
|---|---|---|
| `APP_MODE=demo` | Synthetic fixtures only | Stays clearly labeled as demo |
| `APP_MODE=live` | Postgres, SEC, and configured model only | Reports unavailable; never substitutes demo data |
| `APP_MODE=auto` | Live only when its prerequisites are ready | Otherwise selects the explicitly labeled demo experience |

Web enrichment, public ingestion, and the filing watcher are off by default.
Market quotes are delayed display-only context and never enter the answer
pipeline. The application explains filings; it is not investment advice.

## One-command local setup

Prerequisites are Docker and Python 3.12, 3.13, or 3.14. Python 3.12 is the
reference runtime used by the container and CI.

```bash
make bootstrap
make run
```

`make bootstrap` creates `.venv`, installs the fully resolved
`requirements.lock`, copies the safe demo environment, starts a localhost-only
Postgres 16 + pgvector container, waits for it, and applies every migration.
Open `http://localhost:8517`.

The default `.env` is demo-safe. Before live SEC access, set a real
`SEC_USER_AGENT` containing a monitored email, add an OpenAI key or use BYOK,
and set `APP_MODE=live`.

## Common commands

```bash
make up                         # start Postgres, wait, and migrate
make migrate                    # apply the immutable migration ledger
make health                     # readiness and corpus health as JSON
make test                       # unit tests; DB integration skips without TEST_DATABASE_URL
make check                      # tests, golden IDs, compilation, and dependency checks
make ingest TICKER=AAPL LIMIT=4 # explicit, bounded operator ingestion
make watch-once                 # one operator-only watcher pass
```

The integration suite refuses to write unless `TEST_DATABASE_URL` names a
database exactly `filings_analyst_test`. CI creates that disposable database,
applies the real migrations, and runs tests without SEC or paid model calls.

## Dependencies

- `requirements.txt` contains exact direct runtime and test pins.
- `requirements.lock` contains the complete hashed Python 3.12 environment used
  by bootstrap, Docker, and CI.
- `requirements-rerank.txt` adds the optional local cross-encoder and local
  embedding stack. It is large and stays out of deploys.
- `requirements-crew.txt` isolates the optional CrewAI experiment in Python
  3.11; it is not part of the production answer path.

## Layout

```text
app.py, ui/       Streamlit experience and explicit backend/source boundary
fa/               SEC client, ingestion, facts, retrieval, answer graph, operations
sql/              ordered immutable Postgres migrations
eval/             golden sets, provenance-aware benchmark, human grading tool
tests/            offline behavior tests plus opt-in Postgres integration tests
scripts/          portable bootstrap and operator entry points
docs/             product decisions, deployment, build status, and handoff
```

Deployment and environment details are in [docs/DEPLOY.md](docs/DEPLOY.md).

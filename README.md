# Filings Analyst

A chat over SEC EDGAR filings: numeric answers from structured XBRL facts,
narrative answers with pinpoint citations, refusal when the evidence is missing.
Built as a learning project for RAG and agentic AI: LangGraph orchestration,
LangChain component interfaces, a custom evaluation harness, and code meant to
be read line by line.

Design docs: the v1.0 PRD (PDF in the repo root) defines the product;
[docs/PRD-v1.1-addendum.md](docs/PRD-v1.1-addendum.md) records every decision
since and the framework architecture. Where they disagree, the addendum wins.

## Status

| Piece | State |
|---|---|
| Streamlit UI (dark/light, market overview, chat with citations, BYOK key entry) | Built |
| EDGAR client, Item parser, section-aware chunking (week 1) | Built, tested |
| Postgres schema, XBRL facts layer, hybrid retrieval, golden sets (week 2) | Built, verified live |
| LangGraph answer graph, verify loop, multi-turn checkpointing, live UI (week 3) | Built; 10/10 on the numeric eval sample |
| Agent graph, EDGAR full-text tool, one-click lazy ingestion, ratings (week 4) | Built |
| Experiment harness: retrieval ablation + pipeline-vs-agent benchmark (week 4) | Built; see eval/results/benchmark.json |
| CrewAI earnings brief (isolated .venv-crew, Python 3.11) | Built, runs: `.venv-crew/bin/python -m fa.brief_crew` |

## Quickstart

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env          # fill in SEC_USER_AGENT and OPENAI_API_KEY
```

Run the UI:

```bash
.venv/bin/streamlit run app.py --server.port 8517
```

With no configuration it runs on demo data. With `.env` filled in and the
Postgres container up (`docker start filings-analyst-db`, see
[docs/DEPLOY.md](docs/DEPLOY.md)) it goes live: any SEC filer can be searched
and ingested from the UI.

Run the tests:

```bash
.venv/bin/python -m pytest tests/ -q
```

Run the first experiment (fetches one real 10-K, cached under `.cache/edgar`):
open `notebooks/01_chunking_comparison.ipynb` with the `.venv` kernel.

## Layout

```
app.py, ui/       Streamlit app: theme, components, typeahead search, backend seam
fa/               the pipeline: EDGAR client, parsing, chunking, retrieval, facts,
                  LangGraph answer graph, agent graph, web enrichment
eval/             golden sets, judge, experiment harness, calibration tooling
notebooks/        one experiment per eval axis; findings graduate into eval/
tests/            behavior tests (parser boundaries, ranking, metrics, rendering)
docs/             PRD addendum v1.1, class report, deployment guide
```

Data sources: SEC EDGAR (cited per answer). Market quotes are delayed,
display-only context and never reach the answer pipeline. This project explains
filings; it is not investment advice.

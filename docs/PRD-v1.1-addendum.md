# Filings Analyst, PRD Addendum v1.1

> Historical decision record. Preserved as written for the v1.1 build. The
> current operating decisions are in [DECISIONS-v1.2.md](DECISIONS-v1.2.md),
> which supersedes this document where they differ.

Amends: Filings Analyst PRD and Build Guide v1.0 (PDF, August 27, 2026)
Owner: Mike Hamata. Date: August 30, 2026.

This addendum records every decision made since v1.0 and rewrites the implementation
layer around LangChain and LangGraph. The product definition survives intact: a chat
over SEC EDGAR filings that answers numeric questions from structured XBRL facts,
answers narrative questions with pinpoint citations, and refuses when the evidence
is missing. What changes is how the pipeline is built, because this project is now
explicitly a learning project as much as a consumer project: the frameworks are part
of the curriculum, and the evaluation harness must be able to measure embedding
models, chunking strategies, and agent orchestration as swappable knobs.

Where this document conflicts with v1.0, this document wins.

---

## 1. Summary of changes

| Area | v1.0 | v1.1 |
|---|---|---|
| LLM provider | Anthropic SDK (Claude) | OpenAI API for all LLM calls (Responses API) |
| Frameworks | None, from scratch | LangGraph (orchestration), LangChain (components), CrewAI (one bounded module) |
| Web search | Not addressed | Rejected for v1; EDGAR full-text search becomes an agent tool instead |
| Universe | Curated 30 to 50 tickers | Any SEC filer via the ticker directory; facts ingested lazily per company, cached forever |
| Market data | Non-goal ("no prices anywhere") | Amended: delayed quotes and key statistics shown in the UI as display-only context, never passed to the answer pipeline |
| UI | Minimal Streamlit chat (Section 15.1) | Built: themed dashboard (dark and light), market overview with interactive chart, chat with route badges and citations, demo data layer behind a backend seam |
| Multi-turn | Not addressed | LangGraph checkpointer (Postgres) plus follow-up question rewriting |
| Agent layer | v2, deferred | Promoted to v1.5; pipeline vs agent is a headline eval experiment |
| Evaluation | Config knobs on a custom pipeline | Same harness, plus three framework-level axes: embeddings, chunking, orchestration |

## 2. Decision log

1. **OpenAI API for all LLM calls.** Generation, query analysis, Tier 2 extraction,
   and the LLM judge move from the Anthropic SDK to the OpenAI API. Embeddings were
   already OpenAI by default, so the stack consolidates to one key and one SDK. Use
   the Responses API with strict structured outputs for the three JSON-emitting
   components (analyzer, extractor, judge), which deletes the parse-and-retry
   fallbacks in v1.0. Model names and prices are verified against the provider docs
   at build time, never hardcoded from memory. Judge risk: with generator and judge
   in the same model family, self-agreement bias grows; mitigate with a different
   tier and prompt for the judge, calibrate against 30 hand-graded answers, and
   switch the judge to another provider only if agreement lands under 85 percent.
2. **No open-web search.** It dilutes the primary-source thesis, breaks eval
   reproducibility, and widens the prompt-injection surface. The agent gets EDGAR
   full-text search (efts.sec.gov) as a tool instead. Revisit only as a measured
   v2 experiment with domain allowlists and cached results.
3. **Frameworks are in, deliberately placed.** LangGraph runs everything stateful
   and multi-step. LangChain provides the pluggable component interfaces. CrewAI is
   confined to the earnings-season brief, which is content production, not grounded
   question answering. Ingestion (EDGAR client, parser, XBRL loader) stays plain
   Python: frameworks add nothing there, and it keeps the subtlest code fully
   readable.
4. **Any filer, lazy ingestion.** The company picker covers the full EDGAR ticker
   directory (about 10,400 entries). Selecting a company that is not in the facts
   store triggers one fetch-parse-embed pass for its recent filings (rough cost 5 to
   15 cents of embeddings), after which it is cached permanently in Postgres. Never
   pre-ingest the universe.
5. **Market overview is display-only.** Delayed Yahoo quotes, key statistics, and
   the interactive price chart give users trading-app context, clearly labeled. The
   v1.0 non-goal is amended, not deleted: price data still never reaches prompts,
   retrieval, or answers, and the not-investment-advice guardrails stand.
6. **UI voice rule.** No emojis, no em dashes, no assistant-voice first person in
   any user-facing copy. Product voice throughout. Directional arrows appear only
   as financial delta markers.

## 3. Revised stack (replaces Section 6.3)

| Layer | Choice | Why this over the alternatives |
|---|---|---|
| Language | Python 3.11+ | Unchanged |
| Orchestration | LangGraph | Explicit nodes, edges, and state; checkpointing and streaming built in; the industry default for controllable agents, and low-level enough that every line of behavior is code you wrote |
| Components | LangChain core interfaces | Embeddings, TextSplitter, BaseRetriever, Document: standard contracts that make models and strategies swappable, which the eval harness exploits |
| Multi-agent (bounded) | CrewAI | Role-based crews fit the daily brief; kept out of the Q&A path |
| LLM | OpenAI API (Responses, strict structured outputs) | One provider for generation, analysis, extraction, judging |
| Embeddings | OpenAI text-embedding-3-small default; text-embedding-3-large and local bge-m3 as eval variants | 1536 dims matches the schema; variants are one config line each |
| HTTP | requests with a token-bucket limiter | Unchanged from v1.0 |
| Parsing | beautifulsoup4 + lxml | Unchanged |
| Tokenizer | tiktoken (cl100k_base) | Unchanged |
| Database | Postgres 15+ with pgvector (Supabase) | Unchanged; also hosts the LangGraph checkpointer tables |
| Lexical search | Postgres tsvector, websearch_to_tsquery, ts_rank_cd | Unchanged, wrapped in a custom BaseRetriever |
| Fusion | LangChain EnsembleRetriever | Implements reciprocal rank fusion over the dense and lexical retrievers |
| Reranker | BAAI/bge-reranker-v2-m3 cross-encoder (local) | Unchanged; OpenAI has no rerank endpoint |
| UI | Streamlit (built; see ui/) | Unchanged choice, already shipped |
| Observability | LangSmith (optional) or LangGraph Studio (local) | Tracing for learning and debugging; LangSmith is hosted, so opt in knowingly |
| Eval | Custom harness (v1.0 Section 13) plus the new axes below | Unchanged philosophy: nothing changes without a number attached |

## 4. Architecture v1.1: the answer graph (replaces Sections 10 to 12 wiring)

The fixed pipeline and the agent become two LangGraph graphs that share nodes and
tools. Retrieval internals (Section 10 logic) and prompt rules (Section 11) carry
over; only the wiring changes.

```mermaid
flowchart TD
    Q[question + thread state] --> AN[analyze<br/>structured output: tickers, route, metric, period]
    AN -->|numeric / comparison| FA[facts<br/>XBRL lookup, Tier 2 fallback]
    AN -->|narrative / recent| RE[retrieve<br/>dense + lexical, RRF, rerank, parent expansion]
    AN -->|out_of_scope / advice| RF[refuse]
    FA --> GEN[generate<br/>grounding rules, citations]
    RE --> GEN
    GEN --> VF{verify<br/>numeric claims vs facts table}
    VF -->|pass| OUT[answer + citations + route]
    VF -->|fail, one retry| GEN
    RF --> OUT
```

Node notes:

- **analyze**: OpenAI structured output producing the same Analysis object as v1.0
  Section 10.1, with the regex ticker fallback preserved.
- **facts**: wraps financial_metric_tool and the frames lookup; unchanged logic.
- **retrieve**: the composed retriever from Section 6 below.
- **generate**: v1.0 Section 11 prompt rules verbatim (grounding, citations, no
  advice, untrusted filing text).
- **verify**: new. Extracts numeric claims from the draft, checks each against the
  facts result already in graph state, and loops back at most once with a
  correction note. This makes "the system checks its own numbers" a graph edge you
  can point at, and its effect is a row in the eval matrix.
- **State and memory**: the graph is checkpointed per conversation thread in
  Postgres. A rewrite step folds follow-up questions ("what about the year
  before?") into standalone questions before analyze runs.
- **Streaming**: node events stream to the UI so users watch the route in real
  time (Analyzing, Checking XBRL facts, Searching filings, Verifying numbers).
  The UI trace doubles as the orchestration teaching aid.

**Agent graph (v1.5).** The same tools exposed to a LangGraph agent loop: get
financial metric, search filings, compare across companies, EDGAR full-text search.
Six-step budget, read-only tools, must cite, same refusal rules. Because pipeline
and agent share nodes and tools, "pipeline vs agent" is a fair two-row comparison,
measured on answer quality, steps, latency, and cost.

## 5. Component map: v1.0 concept to v1.1 implementation

| v1.0 section | Concept | v1.1 implementation | Module |
|---|---|---|---|
| 7.3 | EDGAR client, rate limit, cache | Plain Python (no framework) | fa/edgar_client.py |
| 7.4 | Item parser | Plain Python | fa/parse.py |
| 7.5 | Parent/child chunking with contextual headers | Custom TextSplitter subclass emitting LangChain Documents with parent-window metadata | fa/chunking.py |
| 7.6 | Embeddings | LangChain Embeddings via a provider factory | fa/embeddings.py |
| 8 | XBRL facts layer | Plain Python + SQL (no framework) | fa/facts.py |
| 10.2 | Dense search | Custom BaseRetriever over pgvector SQL | fa/retrievers.py |
| 10.2 | Lexical search | Custom BaseRetriever over tsvector SQL | fa/retrievers.py |
| 10.3 | Reciprocal rank fusion | EnsembleRetriever | fa/retrievers.py |
| 10.4 | Cross-encoder rerank | Reranker stage over the fused candidates | fa/retrievers.py |
| 10.5 | Parent expansion | Post-rerank context assembly (custom) | fa/retrievers.py |
| 10.1, 11 | Analyzer, generation | Graph nodes with OpenAI structured outputs | fa/graph.py |
| 12 | Agent | LangGraph agent over shared tools | fa/agent_graph.py |
| 16 | Earnings-season brief | CrewAI crew (scout, analyst, writer) | fa/brief_crew.py |
| 13 | Eval harness | Unchanged runner, graphs invoked per config | eval/ |

Rule of thumb applied throughout: framework **interfaces**, custom **logic**. No
prebuilt end-to-end chains, no legacy LangChain agent APIs, no magic.

## 6. Retrieval composition (restates Section 10 in v1.1 terms)

1. **DenseFilingRetriever(BaseRetriever)**: embeds the query, runs the pgvector
   cosine SQL with metadata filters (cik, form, accession scope), returns child
   chunks as Documents. Your SQL, LangChain's contract.
2. **LexicalFilingRetriever(BaseRetriever)**: websearch_to_tsquery + ts_rank_cd
   SQL, same filters, same Document shape.
3. **RrfFusionRetriever([dense, lexical])**: our own reciprocal rank fusion as a
   small BaseRetriever (about twenty lines), k=60 semantics as in v1.0. LangChain
   1.x moved its EnsembleRetriever to the legacy package; owning the fusion code
   fits the learning rules better anyway.
4. **Cross-encoder rerank**: bge-reranker-v2-m3 scores (query, header + content)
   pairs for the top 30 fused candidates; keep top 8.
5. **Parent expansion**: children matched, parents read; merge overlapping parent
   windows, cap at the context token budget (6000), emit numbered context blocks.

Every stage stays independently unit-testable and independently ablatable.

## 7. CrewAI module: the earnings-season brief (bounded)

Trigger: the watcher marks new 8-K earnings filings. Crew: a filing scout (pulls
the new press release sections), an analyst (extracts what changed, with accession
references), a writer (produces the two-paragraph "what's new" digest for the UI
feed). Sequential process, temperature low, output stored with source accessions.
Hard boundary: crew output is feed content only; it is never served as an answer to
a user question and never enters the Q&A context. This is the CrewAI learning
module precisely because role-based content pipelines are what CrewAI is for.

## 8. Evaluation additions (extends Section 13)

The golden sets, metrics, judge calibration, and diagnosis loop from v1.0 stand.
Three axes join the experiment matrix, each a config swap:

| Axis | Variants | Primary metrics |
|---|---|---|
| Embeddings | text-embedding-3-small, text-embedding-3-large, bge-m3 (local) | recall@10, MRR, cost per 1M tokens |
| Chunking | generic recursive (512/64) vs section-aware parent/child with contextual headers | recall@10, faithfulness downstream |
| Orchestration | fixed graph, agent graph, agent + verify | numeric accuracy, faithfulness, abstention accuracy, steps and cost per question |

Baseline row preserved: the naive from-scratch dense-only pipeline, so the story is
"here is the 60-line version, here is the composed system, here is the measured
gap." Embedding swaps re-embed a small 10-company eval corpus only (cents to a few
dollars per variant). Optional: LangSmith tracing on eval runs for inspectable
traces; RAGAS stays an optional cross-check.

## 9. Learning-codebase rules

1. One module per pipeline stage, readable in one sitting; graph nodes are plain
   named Python functions.
2. Custom subclasses over prebuilt chains. If a framework object cannot be stepped
   through in a debugger to code this project owns, it does not ship.
3. notebooks/ holds one experiment notebook per eval axis; findings graduate into
   eval configs.
4. Exact version pins in requirements.txt. LangChain 1.x changed the agent APIs in
   late 2025, so most online tutorials are stale; current official docs are the
   only trusted reference.
5. Tests read like sentences and test behavior (parser boundaries, chunk budgets,
   fusion order), not implementation details.

## 10. Revised repo layout

```
filings-analyst/
  app.py                  # Streamlit entry (built)
  ui/                     # theme, components, demo data, data seam (built)
  fa/                     # the product pipeline
    config.py             # settings from environment
    edgar_client.py       # rate-limited, disk-cached EDGAR access (plain Python)
    parse.py              # iXBRL HTML to clean Item sections (plain Python)
    chunking.py           # section-aware parent/child TextSplitter + baseline
    embeddings.py         # Embeddings provider factory
    facts.py              # XBRL facts layer (week 2)
    retrievers.py         # dense + lexical + ensemble + rerank (week 2)
    graph.py              # LangGraph answer graph (week 3)
    agent_graph.py        # LangGraph agent (week 4)
    brief_crew.py         # CrewAI daily brief (week 4, optional)
    pipeline.py           # answer() seam the UI already calls (week 3)
  eval/                   # golden sets, metrics, judge, runner (week 2+)
  notebooks/              # experiments per eval axis
  tests/                  # behavior tests
  sql/                    # schema and indexes (week 2)
  docs/PRD-v1.1-addendum.md
```

## 11. Revised milestones

| Week | Deliverable | Definition of done |
|---|---|---|
| 1 | Ingestion foundations + chunking lab | EDGAR client and parser working on real filings with tests green; both splitters behind the TextSplitter interface; chunking comparison notebook produces the first evidence table |
| 2 | Facts + retrieval + eval v1 | Postgres schema live, one company ingested end to end; XBRL facts queries; composed retriever; numeric golden set generated; first matrix run (embeddings x chunking) |
| 3 | Answer graph + live UI | LangGraph pipeline with verify node and Postgres checkpointer; fa/pipeline.answer() wired, UI badge flips to LIVE; streaming node trace in the UI; narrative and unanswerable golden sets |
| 4 | Agent + orchestration eval + brief | Agent graph over shared tools; orchestration ablation run; lazy ingestion path; CrewAI brief if time allows; final benchmark table |

## 12. What v1.0 still governs

Problem statement and goals (1, 2.1), personas and user stories (3), the
earnings-season two-tier facts design (4, 8, 9), EDGAR mechanics and etiquette (5),
design principles (6.2) except "no framework," parsing and chunking specifications
(7.4, 7.5) as behavior contracts, prompt rules (11.1), golden set construction and
metrics (13), guardrails (14) with the market-overview amendment in Section 2 of
this addendum, deployment and cost thinking (15), risks (19).

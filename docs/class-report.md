# Filings Analyst: Measuring Retrieval and Orchestration in a Grounded RAG System over SEC EDGAR

Mike Hamata. RAG and Agentic AI course project. August 30, 2026.

> **Historical benchmark report.** The tables below describe the checked-in
> development run generated at 2026-08-30 15:46, before the v1.2 end-to-end
> hardening branch. They are preserved as course evidence, not as release
> claims. No paid v1.2 benchmark was run, the 30 blind human grades remain
> deliberately unfinished, and no external cloud deployment was performed.
> See [DECISIONS-v1.2.md](DECISIONS-v1.2.md) for the current product record.

<!-- Draft generated from eval/results/benchmark.json (run 2026-08-30 15:46).
     Review before submitting; every number traces to that file or the database. -->

## Summary of the historical development run

Filings Analyst is a question-answering system over SEC filings that routes
numeric questions to structured XBRL facts, answers narrative questions with
pinpoint citations to filing passages, and refuses when the evidence is
missing. I built the full stack: ingestion from EDGAR, a Postgres and pgvector
store, hybrid retrieval with reranking, a fixed LangGraph answer pipeline, a
tool-calling agent over the same tools, and an evaluation harness with three
golden sets. The corpus at benchmark time held 7 companies, 20 ingested
filings, 2,238 embedded chunks, and 177,933 tagged XBRL facts.

Two results are the headline. First, adding a cross-encoder reranker to hybrid
retrieval improved ranking quality (MRR 0.903 to 0.944, nDCG@10 0.843 to
0.921) even though recall@10 was already saturated at 1.0. Second, and against
the common assumption that agents beat pipelines, the fixed pipeline
outperformed the agent on almost every quality metric at equal median latency:
numeric accuracy 12/12 versus 10/12, abstention accuracy 8/10 versus 5/10,
judged citation precision 0.97 versus 0.76. The agent won only on multi-hop
questions, which my golden sets underweight. Evaluation was not an afterthought;
it found and fixed three real defects during development, documented below.

## 1. Problem and goals

Public-company filings are the highest-quality source of information about a
business and the least pleasant to read. Existing tools either summarize
without citations, so nothing can be verified, or answer numeric questions by
guessing from prose. The system's goals: answer natural-language questions
about 10-K, 10-Q, and 8-K filings with citations to the exact passage; answer
numeric questions from the filer's own tagged XBRL data and say which filing
each number came from; abstain rather than guess; and measure every
architectural choice against golden sets. Non-goals: investment advice, price
targets, and market data inside answers.

## 2. System overview

Ingestion is plain Python: a rate-limited EDGAR client (token bucket, at most
8 requests per second, disk cache that keeps immutable filings forever), an
inline-XBRL parser that cuts filings into their Items while resolving
table-of-contents duplicates, and a section-aware parent/child chunker
implemented as a LangChain TextSplitter subclass. Child chunks of about 350
tokens are what gets embedded (measured average 269 tokens); parent windows of
about 1,500 tokens are what the model reads. Every chunk carries a contextual
header (company, form, period, Item) prepended before embedding. Embeddings
are OpenAI text-embedding-3-small at 1,536 dimensions. One Postgres database
with pgvector holds vectors, a generated tsvector column for keyword search,
the facts table, query logs, and the conversation checkpoints.

Answering is a LangGraph state machine: rewrite (folds follow-ups into
standalone questions using checkpointed conversation state), analyze (a
structured-output router), then one of three branches: a facts node for
numeric and comparison routes, hybrid retrieval for narrative routes, or a
refusal node. Generation runs under strict grounding rules, and a verify node
deterministically re-checks every scaled number in the draft against the facts
actually fetched, looping back at most once with the discrepancies named.

The agent variant hands the same building blocks to the model as tools: get a
financial metric, search filings, compare a metric across companies, and EDGAR
full-text search across all filers. The loop is hand-rolled on LangGraph (an
agent node and a tools node with a six-round budget) so every step is code I
own and can defend. Framework placement was deliberate: LangGraph for
orchestration because it is explicit, LangChain for component interfaces
because they make models and strategies swappable for evaluation, and CrewAI
confined to a content-production side module (an earnings-season digest) in an
isolated environment, kept away from the grounded question-answering path.

One security note relevant to the demo deployment: users can bring their own
OpenAI key. The key lives only in session memory, is sent only to OpenAI, and
travels through the graph in a ContextVar rather than LangGraph config,
because graph configuration is persisted with conversation checkpoints and a
credential must never be.

## 3. Why numbers do not go through vector search

Embeddings carry meaning, not magnitude: "revenue was $94.9 billion" and
"revenue was $89.5 billion" embed almost identically. Numeric questions
therefore resolve against the SEC's companyfacts data, where every value
carries a concept from a controlled taxonomy, a unit, and a period. Three
gotchas shaped the implementation, each isolated in a pure, unit-tested
function: the fy and fp fields describe the filing rather than the fact, so
periods resolve from start and end dates only; every period appears several
times (original, comparatives, annual recaps), so a canonical occurrence is
picked by preferring the SEC's frame label and then the latest filed date; and
Q4 is never reported as a quarter, so it is derived as the fiscal year minus
the three quarters inside it and flagged as derived in the answer's
provenance.

## 4. Evaluation methodology

Three golden sets. The numeric set was generated from the facts table itself,
so every question had an exact expected value; phrasing varied across templates
to test period resolution rather than one string format. The historical rows
below used 12 numeric, 12 narrative, and 10 unanswerable questions. The
narrative set was hand-written; each question
carries a verbatim anchor phrase from the filing rather than a chunk id,
resolved to current chunk ids at run time. An anchor that resolves to zero
chunks is itself a finding (a parsing failure); all 12 resolve. The
unanswerable set (10 questions) covers advice requests, out-of-universe
companies, information not in filings, and one prompt-injection attempt.

Metrics: recall@10, MRR, and nDCG@10 for retrieval, scored against anchor
chunk ids; exact numeric match with tolerance and scale-word parsing for the
numeric set; abstention detection for the unanswerable set; and an LLM judge
(structured output on a small model, a different prompt and tier than the
generator) scoring faithfulness, citation precision, and correctness for
narrative answers against the same context the generator saw. The judge is
currently uncalibrated: the protocol, not yet executed, is to hand-grade 30
answers, run the judge on the same 30, and report agreement, trusting the
judge columns only above 85 percent. The harness runs each configuration as a
row and checkpointed results to `eval/results/benchmark.json` after every row.

The current runner is different: it validates 68 numeric, 30 narrative, and 30
unanswerable checked-in cases before selecting a deterministic quick subset,
checks exact source identity, supports repeats, and writes timestamped
artifacts with code/model/config/corpus/dataset provenance. That runner was not
executed as a paid v1.2 release benchmark on this branch.

## 5. Historical results

Retrieval ablation, 12 narrative questions:

| Configuration | recall@10 | MRR | nDCG@10 |
|---|---|---|---|
| Dense only | 1.000 | 0.903 | 0.843 |
| Hybrid (dense + BM25, RRF) | 1.000 | 0.903 | 0.848 |
| Hybrid + cross-encoder rerank | 1.000 | 0.944 | 0.921 |

Orchestration ablation, 12 numeric, 10 unanswerable, and 12 judged narrative
questions per row, zero runtime errors in both rows:

| Metric | Fixed pipeline | Agent |
|---|---|---|
| Numeric accuracy | 12/12 | 10/12 |
| Abstention accuracy | 8/10 | 5/10 |
| Cited-anchor hit (narrative) | 11/12 | 11/12 |
| Faithfulness (judge) | 0.94 | 0.84 |
| Citation precision (judge) | 0.97 | 0.76 |
| Correctness 0-2 (judge) | 1.25 | 1.00 |
| Median latency | 3.8 s | 3.8 s |
| Tool rounds (mean) | fixed route | 3.2 |

Reading the tables. The reranker is the one retrieval stage that still moves
ranking quality after recall saturates, which matters because the generator
reads only the top blocks. On orchestration, the fixed pipeline wins on
grounding discipline. The agent's characteristic failure is trying too hard:
on trap questions it kept searching (in one case running EDGAR full-text
search for a company outside the corpus) instead of declining, which is where
the 5/10 abstention score comes from, and its citation discipline decays
across free-form tool loops. The agent's strength is real but narrow:
multi-hop questions. Asked how NVIDIA's revenue changed year over year and
what management said drove Data Center results, the agent chained two metric
lookups and a passage search in two rounds and produced the best single answer
either system generated (a 106 percent increase, with management's own
supply-ramp explanation quoted and cited). My golden sets underweight exactly
that class of question, which is a measurement gap, not evidence that
autonomy is free.

## 6. What evaluation fixed during development

The harness earned its cost by finding defects, not just scoring them. First,
the initial numeric run scored 7/10, and all three failures were honest
abstentions: the facts node fetched only four quarters of history while golden
questions reached back to 2021. The model correctly said the facts did not
include the period instead of guessing, and the fix (fetch twenty quarters)
took the score to 10/10. The failure was at the earliest pipeline stage, not
in the prompt, which is exactly the diagnosis discipline the design intends.
Second, the agent's first benchmark run crashed on a tool error: the full-text
search endpoint documented in my own design doc was wrong. The fix returned
tool failures to the model as messages rather than exceptions, and the agent
then adapted around them. Third, exhausting the tool budget mid-plan left
dangling tool calls that the OpenAI API rejects; the fix answers pending calls
with synthetic budget-exhausted messages before the final generation. All
three fixes are in the benchmark above.

## 7. Limitations

The judge columns remain unvalidated until the calibration protocol runs. The
narrative set is small (12 questions) and its anchors are broad (some resolve
to dozens of chunks), which is why recall@10 saturates and why dense and
hybrid tie; narrower single-passage anchors would discriminate retrieval
configurations better. The corpus is seven large-cap technology companies,
which limits generality. The benchmark is a single run; the design calls for
three runs to establish a noise floor before treating small deltas as real.
Latency was measured locally, not under deployment conditions. At benchmark
time, Tier 2 press-release fact extraction had not yet been implemented; v1.2
now includes exact source spans, extraction provenance, resumable watcher work,
and reconciliation against later Tier 1 facts. Segment-level figures such as
Services revenue still come from cited MD&A rather than dimensioned Tier 1
companyfacts, but current narrative verification binds their values and
subjects to the cited passage. They are passage-verified, not authoritative
Tier 1 XBRL facts. Earnings-call transcripts and call Q&A remain outside the SEC
filing corpus.

## 8. Future work

Calibrate the judge (30 hand-graded answers). Run the remaining eval axes the
harness already parameterizes: chunking (section-aware versus generic
splitting) and embedding models (small versus large versus a local model),
each requiring a corpus re-embed. Add a multi-hop golden set where the agent's
strengths are measurable. Deploy the hosted prototype only after an operator
provisions managed Postgres, TLS, secrets, monitoring, and retention, then run
the current release benchmark three times for variance. Tier 2 extraction, the
durable watcher, narrower narrative anchors, per-session limits, and standalone
response caching were completed by the v1.2 hardening branch.

## 9. v1.2 hardening update

After the historical benchmark, the product path was hardened end to end:

- demo/live/auto modes now form an explicit trust boundary with no synthetic
  fallback in live mode;
- facts, comparisons, Tier 2 figures, narrative passages, dashboard metrics,
  and source cards preserve exact filing identity;
- numeric and narrative verification fails closed on unsupported,
  wrong-company, wrong-period, wrong-accession, or uncited claims; plain counts
  bind to their local table row, and named-person attribution binds to one cited
  source sentence;
- SEC access uses one shared limiter, bounded retries, integrity-checked cache
  publication, normalized ticker aliases, real earnings-release exhibit
  filename detection, and concurrent-safe ingestion;
- the operator-only watcher has durable jobs, leases, heartbeats, retries,
  resumable Tier 2 extraction, reconciliation, historical skipped-8-K recovery
  outside the SEC lookback, health, and acceptance-time freshness reporting;
- explicit call transcript/Q&A requests are labeled outside the corpus, while
  missing indexed or retrieved filing evidence and verification failures retain
  distinct query-scoped result states;
- runtime capacity is bounded with pooling, queueing, quotas, optional spend
  controls, timing/usage telemetry, deterministic concurrent retrieval, and a
  corpus-versioned cache for explicitly standalone public questions only;
- session identifiers are hashed, query/checkpoint retention is bounded, and
  negative feedback can carry a bounded reason and optional comment;
- dependencies, Compose, migrations, CI, source-link safety, and accessibility
  behavior are reproducible and tested.

These changes invalidate any attempt to treat the historical percentages as a
measurement of the current release. The next quality claim requires the
current runner, the intended live corpus/models, repeated paid runs, and
completion of the 30 blind human grades.

The deterministic exact vehicle-delivery table answer is shipped in `0dd7e21`.
It binds safe lookup intent, company, CIK, form, resolver-selected accession,
one recognized table span, aligned quarter column, row width, and exact counts;
ambiguous or malformed multi-table evidence fails closed. It passed the final
full suite and 5.6-sol adversarial review.

## Appendix: historical stack and scale

Python 3.14 (pipeline) with langchain-core 1.6.1, langchain-openai 1.6.0,
langgraph 1.2.11, psycopg 3.3.4, sentence-transformers 6.0.0 (BAAI
bge-reranker-v2-m3), Streamlit 1.62. Generation gpt-5.4, analysis and judging
gpt-5.4-mini, embeddings text-embedding-3-small (1,536 dims). Postgres 17 with
pgvector (HNSW, cosine). CrewAI runs in a separate Python 3.11 environment.
Corpus at benchmark time: 7 companies, 20 filings, 2,238 chunks averaging 269
tokens, 177,933 fact rows. 215 questions had been logged through the pipeline
during development and benchmarking. At that point, the 34-test suite passed.
Those counts and `eval/results/benchmark.json` are historical snapshots; use
`make health` and the current test suite for v1.2 state.

# Filings Analyst decisions v1.2

Status: current operating record

Date: August 31, 2026

Supersedes: implementation and operating decisions in the v1.0 brief and
`PRD-v1.1-addendum.md` where they differ

The v1.1 addendum remains a historical record. This document does not rewrite
that history. It records what the end-to-end hardening branch made true and why
those choices now govern the product.

## Decision summary

| Area | v1.2 decision | Consequence |
|---|---|---|
| Runtime data | `demo`, `live`, and `auto` are explicit trust modes | Live failures never substitute synthetic figures |
| Answer evidence | Exact filing/fact identity is part of every supported claim | Missing or mismatched evidence fails closed |
| Corpus scope | SEC filings and filed earnings-release exhibits only | Earnings-call transcripts and Q&A are reported as outside the corpus |
| Comparisons | Companies must share a compatible SEC frame | The system declines incompatible comparisons |
| Tier 2 | Press-release facts are provisional, span-bound, and reconciled | Fresh figures can be used without hiding their provisional state |
| Corpus writes | Ingestion and watching are operator capabilities | Public users cannot create unbudgeted SEC/model work by default |
| Runtime capacity | Concurrency, queueing, checkpoints, quota, spend, and model calls are bounded | Overload and budget failures are explicit responses |
| Reuse | Cache only explicitly standalone public SEC-grounded answers | Conversation state, web background, BYOK, and eval requests never reuse a cached answer |
| Privacy | Store hashed conversation identity and expire content in bounded batches | Operational joins remain possible without retaining raw browser IDs indefinitely |
| Evaluation | Automated release sets are provenance-bound; human calibration stays human | Old quality percentages are not promoted into a new release claim |
| Statement analysis | Reports are descriptive analytics over built statements; every figure is a cell or a computed fact with a formula | Recommendations, valuation opinions, and predictions are withheld sentence by sentence; a report is never an opinion |
| Workspace | A React app over the FastAPI answer stream, served from one origin | The Streamlit shell is deleted; presentation copy stays in tested Python; keys travel per request and are never stored |

## Current architecture

```mermaid
flowchart LR
    UI[React workspace] --> API[FastAPI answer stream]
    API --> MODE{data mode}
    MODE -->|demo| DEMO[synthetic fixtures]
    MODE -->|live ready| RT[bounded answer runtime]
    MODE -->|live unavailable| STOP[setup or unavailable state]
    RT --> ANALYZE[rewrite and analyze]
    ANALYZE -->|numeric or comparison| FACTS[Tier 1 XBRL<br/>Tier 2 fallback]
    ANALYZE -->|analysis| STATEMENTS[statement builder<br/>derived facts with formulas]
    STATEMENTS --> RETRIEVE
    ANALYZE -->|narrative or recent| RETRIEVE[dense and lexical retrieval<br/>deterministic fusion]
    ANALYZE -->|explicit call transcript or Q&A| TRANSCRIPT[call transcript not included]
    FACTS --> VERIFY[fail-closed verifier]
    RETRIEVE --> VERIFY
    RETRIEVE -->|no query-scoped evidence| GAP[evidence not available]
    VERIFY -->|supported| OUT[answer and exact source cards]
    VERIFY -->|unsupported after bounded retry| GAP
    SEC[SEC EDGAR] --> LIMIT[shared limiter<br/>retry and integrity cache]
    LIMIT --> WATCH[durable operator watcher]
    WATCH --> CORPUS[(Postgres and pgvector)]
    CORPUS --> FACTS
    CORPUS --> RETRIEVE
```

## 1. Evidence is a product boundary

Numeric evidence includes company/CIK, accession, form, filed date, exact
period or frame, taxonomy concept, unit, value, derivation inputs when needed,
and an SEC URL. Narrative evidence includes the same filing identity plus the
exact retrieved block. Dashboard metric cards use metric-specific provenance
instead of one generic filing label.

The verifier checks the answer against the evidence already fetched. Numeric
claims must match an exact fact marker on company, one complete metric subject,
period, canonical unit, value, and filing identity. Word-like tickers require
unambiguous ticker or company syntax. Narrative figures must match one local
subject, its material modifiers, value, unit, company, and exact
period/duration in the cited sentence or table row; digit co-occurrence or
modifier attachment elsewhere in a block is insufficient. Every substantive
narrative sentence needs a valid filing citation. The same numeric verifier
guards the experimental agent path. A retry is bounded; an unsupported draft
becomes a useful refusal rather than a guess.

Relative “last,” “latest,” and “most recent” quarter wording is a deterministic
quarter constraint, even if the analyzer model proposes a wider or nonnumeric
route. Narrative plain counts, including vehicle deliveries, must bind the
exact as-filed integer to the same company, requested period, and local table
row or subject. A named-person claim is supportable only when the speaker,
attribution verb, and topic occur together in one local cited source sentence.

Evidence gaps are query-scoped. No indexed accession for the requested
company/form/period is different from retrieving no matching excerpt from a
selected filing; the latter does not establish that the complete filing lacks
the disclosure. Both are distinct from a verification failure. The public
result preserves the requested ticker scope and uses explicit
`evidence_unavailable`, `outside_corpus_transcript`, or `verification_failed`
codes instead of presenting a retrieval miss as a successful answer.

The product corpus contains SEC-filed 10-K, 10-Q, and eligible 8-K material,
including filed earnings-release exhibits. It does not contain earnings-call
transcripts or call Q&A. Explicit call/transcript requests stop before filing
retrieval. Bare “earnings” wording can still search SEC-filed material; a claim
about what a named person said is returned only when a local cited passage
supports that attribution.

Revised 2026-09-02: which numbers are claims is decided by positive
definition, not by exception. A shared classifier (`fa/numbers.py`) labels
every digit string in a sentence as money, percent, per-share, scaled, count,
date, year, period, name, identifier, compound, ordinal, or citation; only
the first five are claims that the passage must support. A number inside a
name or rule reference ("Robinhood 24 Hour Market", "Rule 606") must appear in
the cited passage but is never bound as a quantity, and a count the model
copied with its neighbouring words from the passage needs no binding. The
draft contract lets the model declare each figure's subject and period as the
passage words them; a declaration is a hint that still has to pass the same
binder. Every removed sentence is recorded with its reasons, and the
benchmark counts false rejections: removed sentences the cited passage
literally contains. New surface forms are added to the labeled corpus, never
to an exception list.

## 2. Fresh figures remain provisional until reconciled

Tier 1 XBRL remains authoritative. The Tier 2 extractor reads an SEC-filed
earnings release only after ingestion, treats its text as untrusted data, and
stores a fact only when the quoted evidence is an exact contiguous substring
of the referenced chunk. Metric phrases use word boundaries, the unit must be
canonical for that metric, and the metric, period, and terminal absolute value
must share one unambiguous local clause or table row. Stored provenance
includes chunk ID, character start
and end, quote hash, extraction version, model, prompt hash, confidence,
accession, and source URL.

When later Tier 1 data is available, reconciliation matches both period end and
duration, refuses ambiguous compatible values, then marks the provisional fact
confirmed or conflicting and binds it to the authoritative fact. A crash after
filing ingestion cannot discard extraction work: unfinished accessions are
rediscovered from durable state. A missing model key defers the job without
consuming its execution-attempt budget.

## 3. SEC access is shared, bounded, and auditable

All SEC callers use one process-wide token bucket. Rates and bursts are
validated at no more than 10 requests per second, with the safe default at 8.
Retryable statuses and network failures use bounded backoff and honor
`Retry-After`. Empty or invalid responses are not accepted as valid cache
entries.

Cache writes are atomic and paired with URL, fetch time, status, validator, and
SHA-256 metadata. Corrupt pairs are quarantined for inspection. Company
registration records normalized primary and alternate ticker symbols. Filing,
chunk, fact, and provisional-fact identities are guarded by database
constraints.

The watcher uses durable jobs, idempotency keys, `SKIP LOCKED` claims, bounded
leases, a heartbeat, resumable progress, retry/dead states, and sanitized
operational events. It is disabled unless an operator explicitly enables a
one-shot or polling run.

Earnings-release discovery recognizes common real SEC filenames such as
`exhibit991*`, issuer-prefixed `*exhibit991*`, and quarterly `qNfyNNpr*`
releases while excluding images, XBRL artifacts, and the primary filing.
A true exhibit miss is recorded as an explicit retryable skipped 8-K with a
safe error code and bounded filing backoff. Due skipped rows are rediscovered
from Postgres even after they fall outside the SEC polling lookback. Recovery
uses one filing-attempt-derived job key, at most one durable terminal
reactivation for that key, and at most one live recovery job per company. A
second terminal death is not reactivated indefinitely.

## 4. Freshness is measured from SEC acceptance

The corpus stores the SEC's exact timezone-aware `acceptanceDateTime` when it
is available. Operator freshness compares that time with completed ingestion:

- 8-K target: 60 minutes
- 10-Q and 10-K target: 24 hours

The bounded report shows considered, measured, within-target, breached, and
unmeasured counts plus p50, p95, and maximum latency. Missing, malformed, or
negative measurements stay visibly unmeasured. Live “What’s New” rows show the
same acceptance-to-index lag and target result instead of inventing a value.

## 5. The answer runtime has finite capacity

The runtime uses a bounded semaphore and queue timeout, a pooled Postgres
checkpointer, per-session daily question accounting, request-size limits,
provider timeouts, token usage, per-node and first-token timing, and an optional
operator-funded daily spend ceiling. Every answer, including BYOK, installs one
aggregate input/call envelope before provider work. Its context follows dense
retrieval into worker threads. Opaque SDK retries are disabled inside the
answer envelope so every dispatch is visible; configured retries remain for
operator ingestion work outside it. Under the spend ceiling, the runtime takes
a database lock and reserves the conservative maximum answer cost before any
provider request; concurrent callers cannot reserve the same remaining budget.
It settles downward only when every billable call reports usage, including the
agent's final budget-exhaustion call. A failure or unreported embedding call
retains the reservation. Pricing is operator supplied, and web-search fees are
excluded by disabling enrichment for ceiling-funded requests; the spend gate
never guesses provider prices.

Dense and lexical retrieval run concurrently but are fused in configured
retriever order, so timing does not change ranking. The response cache is a
one-shot terminal cache: it is available only when a caller explicitly marks a
question complete and public. Its key binds normalized question, ticker,
corpus version, prompt version, and answer configuration. It stores no session
identifier or raw question, has TTL/LRU bounds, and accepts only successful
SEC-cited results. Conversational, web-enriched, BYOK, and evaluation requests
are ineligible. Evidence-unavailable, transcript-outside-corpus, and
verification-failed outcomes are also ineligible.

## 6. External context cannot impersonate filing evidence

Optional web enrichment is background only. It is displayed in a separate card
with `[W]` markers, does not enter the grounded answer or verifier, and is
disabled in evaluation. Market data remains delayed, display-only context.

Revised 2026-09-02: the card searches the open web, and every source is
classed into a tier that governs how its claims may be written. Official
(regulators, courts, governments, the company's own site) and press
(established news, analysis, and reference sites) units may carry the figures
those sources state - fines, settlements, rule numbers, dates, third parties'
figures - but never the company's own financial results, guidance, or
valuation, which belong to the filings-grounded answer. Community (forums and
social discussion) and unknown-web units are opinion: attributed as such, with
no figures at all. Lookalike hosts, credentialed URLs, IP hosts, and document
mirrors are blocked. Every bullet and source carries its tier badge, and the
user can narrow the tiers per session (everything including forums, official
and press, official only). A deterministic post-filter still removes
predictions, price targets, recommendation language, and investment opinions
from every tier.

## 7. UI safety and feedback are part of correctness

The UI escapes upstream content before custom HTML rendering and accepts only
allowlisted HTTPS source links without credentials or lookalike hosts. SEC
source cards expose company, ticker, form, accession, filed date, period,
section, snippet, and safe filing link. Demo source cards state that an SEC
browsing link does not support a synthetic claim.

Answer cards preserve company scope and distinguish `EVIDENCE NOT AVAILABLE`,
`CALL TRANSCRIPT NOT INCLUDED`, and `VERIFICATION FAILED` from ordinary
`NARRATIVE · RETRIEVAL`. A healthy global corpus is not presented as proof that
the requested company/form/period evidence was indexed.

Search implements keyboard and assistive-technology combobox semantics. Themes
include visible focus, 44-pixel touch targets, reduced-motion behavior, mobile
safe areas, and chart boundaries that reject empty or non-finite data. A
negative rating can include one bounded reason and an optional 1,000-character
comment. Positive ratings carry no stale negative detail.

## 8. Release evidence stays honest

The checked-in runner now defaults to 68 numeric, 30 narrative, and 30
unanswerable cases, validates IDs before subsetting, checks exact evidence
identity, records code/model/config/corpus/dataset provenance, supports repeats,
and writes collision-safe artifacts.

The 30 blind human grades remain deliberately unfinished and untouched by this
branch. No paid release benchmark was run, and no external cloud deployment
was performed. `eval/results/benchmark.json` predates v1.2 hardening. It and the
quality percentages in `class-report.md` are historical development results,
not claims about this release.

## 9. Statement analysis is descriptive, and every figure is a checked fact

Decided 2026-09-02. A question that asks for analysis (a trend, an
analyst-style report, margins over time, cost structure, cash generation,
balance sheet strength, the last N quarters or years) takes its own route.
The `statement_analysis` node builds the income statement, balance sheet,
and cash flow statement from XBRL facts (`fa/statements.py`: a curated
line-item catalog, columns from a spine line, Q4 and the year-to-date
quarters of cash flow statements derived, restatements and untagged lines
flagged) and computes growth, margins, expense ratios, tax rate, free cash
flow, cash conversion, leverage, liquidity, capital returned, margin moves,
streaks, inflections, and seasonality (`fa/analytics.py`). Every cell is an
`[F#]` fact and every computed figure a `[D#]` fact with its formula and
input ids, so the report cites computed figures the way it cites filed ones.

The boundary is descriptive analytics only: what the numbers show, how they
changed, what management says about them in the cited MD&A passages, and
what the risk factors flag. The generator is told so; the verifier enforces
it. A sentence with a figure must name the line or ratio, the period, and a
cited fact whose value it states in that fact's unit; a `[D#]` fact must
recompute from its inputs; a recommendation, valuation opinion, price
target, or stock prediction withholds its sentence (`advice_language`) and
the descriptive content stands; a line of markers without words is removed
(`citation_only_sentence`). Sentences that cite passages go through the
narrative verifier unchanged. The report card in the chat shows the headline
table, one chart per statement section, the narrative, and every statement
cell behind the report with its accession and filed date.

The entity guard was fixed at the source at the same time: the analyzer
names the question's subjects, and the raw-token fallback ignores the
request frame (imperative verbs, deliverable nouns) and statement
vocabulary, so "analyze" and "report" can no longer be reported as names the
filings never mention.

Measured with `eval/golden_analysis.jsonl` (twenty analysis questions and
five advice-baited ones) and `eval/analysis_grader.py`, which grades a report
without a judge: route, sections, figures bound to cited facts, cited values
recomputed from the database, citations present, and no advice language.

### 9a. A report narrates ranked findings, not the table (revised 2026-09-03)

The first reports passed 24 of 25 on binding and read like a transcribed
table: "X was A in Q3 2026, up from B", sentence after sentence, no thesis,
no reasons, management's account three sections away from the figure it
explained. Four design choices produced that output. The engine emitted
every computable fact (hundreds) with no ranking and the prompt handed the
model all of them; the binding rules required each figure sentence to carry
the fact's label and period, so paraphrases were withheld and the model
learned to copy labels; a sentence that interpreted the figures had no rule
that admitted it and was removed for lacking a citation; and the grader
measured figures bound, not whether the question was answered.

The fix sits at each source. `fa/findings.py` asks the analyst's questions
of the numbers and returns ranked findings under a *frame*: the questions a
kind of request is answered by (balance sheet strength: can it cover its
debt, how leveraged is it and why did that change, can it meet near-term
obligations, is the business generating the cash behind this; income
statement: is it growing, is growth turning into profit, where does the
money go, what is behind earnings per share; cash flow, margins, growth,
and all three statements likewise). Each finding carries a deterministic
claim whose figures bind, the facts behind it, the history that gives it
context, the words that locate management's account in the retrieved
passages, and a salience score (the frame's weight for its family times how
large the latest move is against the company's own history). New derived
facts serve the questions: trailing-four-quarter sums, net cash or net
debt, coverage of the debt by cash and by a year of operating cash flow,
the equity roll-forward that says why leverage moved, growth gaps behind
operating leverage and the buyback effect. The model receives the frame,
its headings, and the ranked findings with facts described value-first
("$128.9 billion [D362] = net income summed over the four quarters to Q3
2026"); the table stays in the payload for the verifier. The narration
contract asks for a thesis headline, one paragraph per finding (point,
evidence, management's account woven in, what it means), paraphrased
labels, a level never offered as a reason, the company named once.

The verifier binds by marker and value and fails the naming check only on a
contradiction (rule 26); a period is inherited from the paragraph or the
report's latest period (rule 25); an anchored figure-free sentence in a
paragraph with verified evidence is admitted as interpretation (rule 30);
density, repeated attribution, transcribed labels, stray exact values, and
length come back as repair notes that never remove a sentence (rules 31 to
35); every lenient path is a rule event the grader reads. The analysis
grader adds reader checks that a transcribed table cannot pass: headings
from the frame, a thesis with at most two figures, explained paragraphs,
one attribution per section, density, the transcription rate, one exact
value, multiples for ratios, a length cap. Before this revision the
previous benchmark's 25 reports scored 0 of 25 on those checks (thesis 3,
explained 2, attribution 2, density 1); the measured result after it is in
`docs/SHIPPED.md` and `docs/VERIFIER-RULES.md`.

### 9b. The conversation reaches the writer, and a question has a type (2026-09-03)

Two failures a single-question benchmark cannot see: the third answer of a
session restating the second (the same management explanation, the same
regulatory penalties on the web card, the same headline table), and a
narrow follow-up ("why did operating cash flow drop from $3.5 billion to
$720 million") answered with the full cash-flow report. The session was
checkpointed all along; only the rewrite step read it.

`fa/session_memory.py` digests every turn (the facts, passages, and flags
cited, the findings and headings, the sentences, the web items shown) and
the digest travels with the checkpointed history. The generator receives
what the reader already has and is told to refer back rather than restate;
passages the session already cited are marked; a follow-up report for the
same company is compact (no headline table or charts) and demotes findings
already reported; the web card excludes items already shown and asks for
new ones; a restated sentence is a repair note in a report and a
`repetition` event in prose.

Questions now have a type above the frames. A why-did-it-move question
about a statement line (an explanation intent, a change word, a line a
bridge explains) becomes `explain_change`: `fa/bridge.py` reads the two
periods from the figures the user quotes, matched against the line's own
cells, so "3.5B" and "720 Mill" name Q2 2025 and Q2 2026 without a date;
analytics adds the change and each component's contribution as
recomputable facts (the cash flow reconciliation lines with their bridge
signs, the income statement lines for net income and operating income)
plus the residual the components leave unexplained; the frame is one
section for the bridge and one for management's account, compact, with a
single chart of the line; retrieval reads the filing that covers the later
period, and a period end now outranks the analyzer's form guess. Measured
by `eval/golden_conversations.jsonl` (six three-turn conversations asked
under one session id) and `eval/conversation_grader.py`: type, compact
follow-up, focus, novelty against earlier answers, web-card novelty.

### 9c. Expertise is encoded as procedures the verifier can check (2026-09-03)

The model knows accounting and finance the way a well-read generalist does;
that knowledge is never allowed to produce a number. Expertise the product
can stand behind is encoded as procedures over the filed statements, each
producing recomputable facts, with a playbook note the narrator receives
and a frame whose sections are the questions a practitioner asks.

- **Analytical review** (`fa/review.py`): what an auditor's analytical
  procedures do with filed statements, never an audit. Tie-outs (the
  balance sheet against the filer's own total, EPS times shares against net
  income, the retained earnings roll-forward, the cash flow statement
  against the reported change in cash), the accruals ratio and share-based
  compensation's share of revenue, days sales, inventory, and payables
  outstanding and the cash conversion cycle, balances against revenue
  growth, and the Beneish screen under the published weights, with the
  cut-off as a cited fact. Retrieval reads the auditor's report and the
  controls item for critical audit matters, material weaknesses, policy
  changes, and restatements. The first data note states the boundary: a
  review, not an audit; a screen indicator is a statistical flag, not
  evidence. Where a filer does not tag the lines a screen needs, the report
  says so instead of skipping silently.
- **Returns, credit, and allocation** (`fa/analytics.py`): return on
  equity, assets, and invested capital on averaged balances; the DuPont
  decomposition as facts whose product is the return on equity exactly;
  EBITDA, debt and net debt to EBITDA, interest coverage; the reinvestment
  rate, capital expenditures against operating cash flow, dividend
  coverage; the efficiency ratio and credit-loss provision for banks and
  brokers. Each frame gained the question these answer, and a report keeps
  each of its frame's questions before trimming by salience.
- **Peer comparison** (`fa/peers.py`): two or more ingested companies'
  statements on disjoint id ranges, one finding per peer question, every
  sentence naming its company and its own period label.
- **Filing changes** (`fa/deltas.py`): the two latest 10-Ks' risk factors
  (or MD&A) read whole, split into the headings that lead each risk, and
  set against each other by word overlap; new, removed, and reworded
  headings go to the generator with the blocks that carry them, so every
  sentence about a change quotes and cites the text it rests on.
- **Tables in filing text** (`fa/tables.py`): segment notes and non-GAAP
  reconciliations read deterministically from the pipe-delimited text the
  store holds, one verbatim fact per cell, shares and growth computed from
  them, the answer on the report path with its verifier.

What was deliberately left out: valuation and any use of market prices in
the answer path (the product boundary stands), assurance language of any
kind, and model-extracted numbers; where a model reads a table it does so
only after the deterministic reader has produced the facts.

## 10. The workspace is a React app over the FastAPI answer stream

Decided 2026-09-06 (`docs/HANDOFF-react-fastapi.md`, section 10) and landed
2026-09-07 with the packaging in Phase 4; the wire contract is
`docs/CONTRACT-answers-v1.md`.

The decision: the product's interface is a Vite React application (`web/`,
TypeScript strict) served as static files by the FastAPI service (`api/`)
from the same origin on the same Fly machine, one image and one deploy with
no cross-origin rules. Each question is one streamed `POST /api/answers`
carried as server-sent events over the POST response and read with `fetch`
(`status`, `progress`, `answer`, `background`, `done`, `error`), because a
browser cannot send a POST body with `EventSource` and a one-shot generation
needs neither reconnection nor cancel semantics. Presentation copy (trust
lines, withheld reasons, source meta, web-card labels, rating copy) stays in
tested Python under `fa/present` and ships in the `presentation` block of
every answer, so React renders structure and never HTML strings. TanStack
Query holds the read side with `staleTime` mirroring the server caches;
Zustand holds session, chat and settings; Recharts draws the price chart,
the metric trend and the report charts from the structured series the API
already returns. The Streamlit shell (`app.py`, `ui/`, `.streamlit/`) is
deleted after the cutover rather than kept beside the workspace, because two
front ends drift immediately; `eval/grade_app.py` remains the last Streamlit
surface, a development tool installed from `requirements-dev.txt` and never
shipped in the image.

The reasons are the mandate in the handoff's section 1. Every interaction
re-executed the Streamlit script, so a collapsed expander still ran quotes,
facts and charts; the process idled near 450 MB with LangChain, pandas and
Altair loaded and grew per open session, which is why the app machine went
to 2 GB; the shell offered no HTTP surface for accounts, billing, an API,
export or an add-in; custom behavior lived in iframes speaking the component
protocol, so browser automation could not submit a question and there was no
end-to-end test; and each session kept its own bookkeeping on top of the
runtime's per-process pool and semaphore. A JSON API under a static
workspace answers each point: a click fetches only what changed, the
connection budget is one streamed request per question plus cached reads,
and the product-grade behaviors (a real combobox, citation chips that open
the evidence pane at the cited span, keyboard shortcuts, a mobile drawer)
are ordinary components with Vitest and Playwright coverage.

What carries over unchanged. Answers fail closed: the verifier's rules and
the refusal states (`EVIDENCE NOT AVAILABLE`, `CALL TRANSCRIPT NOT
INCLUDED`, `VERIFICATION FAILED`) are the same public result, and an error
route still arrives as a `done` frame with its trust line and next actions.
Draft text is never shown before verification: `progress` carries a word
count only, and the `answer` event precedes any `background` event in every
stream, pinned by a stream test. Keys are never stored or logged: a
bring-your-own key lives in browser memory (or the tab's `sessionStorage`
when remembered for the tab), is sent per request as `X-OpenAI-Key`, is used
for that request only, and is masked at the log record factory, tracebacks
included; a test asserts that captured logs never contain `sk-`. Quotas keep
their semantics: bring-your-own-key traffic carries its daily reservation
with the hashed key, operator-funded traffic is isolated per session,
refunds follow `REFUNDABLE_ROUTES`, and the pipeline's `session_usage` row
stays authoritative over the in-process counter. The trust modes (`demo`,
`live`, `auto`) decide once and label the result, and the URL rules of
section 7 are applied server side: every filing and market link passes
`safe_https_url` with its allowlist, and a rejected URL is sent as null,
never as text the client must validate. Section 7's escaping rule changes
mechanism only: the workspace escapes nothing because it injects no HTML.

Constraints the choice imposes. One uvicorn worker per machine: the
LangGraph checkpoint pool, the answer semaphore, the TTL caches, the
per-session quota, the free-retry tokens and the write limits are per
process, so capacity scales by adding machines and those counters reset on
deploy. Cookies are `fa_session` values signed with `SESSION_SECRET`
(`HttpOnly`, `SameSite=Lax`, `Secure` behind HTTPS, 30 days); a deployment
without the secret signs with a per-process random value and forgets its
sessions on restart. Every POST carries `X-Requested-With:
filings-analyst`, which a cross-site form cannot send without a preflight.
A client that disconnects stops the response, not the work: the question is
already reserved and billed, so the pipeline runs on a detached worker under
its own thread budget (`API_WORKER_LIMIT`), and a stopping process drains
those workers (`API_DRAIN_TIMEOUT`) inside uvicorn's graceful shutdown and
the platform's kill timeout. Bodies are limited to 64 KB, and the liveness
check answers on the event loop so a saturated thread pool cannot fail it.

What was retired. Of the 193 test functions that imported from `ui`, those
that asserted shell mechanics (`AppTest` runs, `st.session_state` keys, the
iframe component protocol) are retired with a one-line note each in
`docs/SHIPPED.md`, recorded by the engineer who removed them; everything
about words, numbers, links and order was ported to `tests/present/`,
`tests/api/`, Vitest or Playwright, with `tests/fixtures/symbol_ranking.json`
and `tests/fixtures/answer_rendering.json` asserted on both sides so the two
languages prove the same cases. `app.py`, `ui/`, the custom symbol-search
component, `ui/static/keyboard.html`, `.streamlit/config.toml`, the
`streamlit` and `altair` runtime pins, the Streamlit `CMD` in the Dockerfile
and the `/_stcore/health` check are gone from the runtime image.

## Explicit departures from v1.1

1. “Any filer, lazy ingestion” no longer means a public selection can trigger
   ingestion. Directory discovery can cover any filer, but corpus writes are
   operator-controlled by default.
2. Web search is permitted only as a separately rendered, source-bound,
   opt-in background card. It is not a filing-answer tool or eval input.
3. The fixed LangGraph pipeline is the product path. Agent and CrewAI modules
   remain experiments and are not deployment dependencies.
4. “Cached forever” applies only to integrity-checked immutable SEC source
   bytes. Derived answers have bounded TTL/size, and raw query/checkpoint
   content has an operator-run retention lifecycle.

## September 7, 2026 — bounded operating-metric source context

The company disclosure workspace may normalize reviewed issuer narrative shapes
when the literal value, company, source, reporting basis, dates, currency, scale
and definition have separately inspectable owners. This workspace capability does
not change the filing-answer pipeline's structured-number verification contract.

Microsoft Cloud revenue, Azure and other cloud services reported growth, and
commercial remaining performance obligations use distinct metric keys. Quarterly
revenue, annual revenue, quarterly/annual reported YoY and instant balances remain
separate. Source-provided values retain their printed resolution; an issuer's
rounded amount does not become exact underlying economic precision. An undated
release backlog headline cannot borrow the annual filing's observation date.

Each period, unit and definition reference retains its own original document.
Contemporaneous annual definitions can support a release only with explicit
attribution. Indexed passages retain original chunk offsets and hashes; cached
inline XML units, dimensions and dates remain original-source metadata with
separate offsets and hashes. They are never labelled as invented indexed text.
Changed or incomplete definitions leave the original wording available while
withholding the affected normalized value. Earlier filing versions are preserved.

History, evidence navigation, saved pins, copied citations and exports retain the
source graph. A supporting-source CSV row identifies its own filing; optional new
fields are appended after established columns. Research memos preserve saved
periods, source locations, precision, dates and unresolved save states. Unknown
metadata remains unknown. Implementation and acceptance limits are recorded in
the twenty-seventh checkpoint of `HANDOFF-full-workspace.md`.

## September 7, 2026 — personal investigations and dated updates

An investigation is a personal research question with a working conclusion,
assumptions, open questions, reconsideration conditions and complete embedded
evidence/answer snapshots. A company can have several separate investigations.
Supporting, opposing and context classifications are the author's judgment;
they do not verify a claim, approve a report or schedule monitoring. Each attached
source keeps its original company, source mode, financial meaning and citation
graph, including mixed-company or synthetic research when explicitly attached.

Drafts autosave in the current browser origin. An explicit Save update records
an immutable dated version containing the entire selected draft and its original
source snapshots. Later library changes, source removal or new conclusions do
not rewrite that update. Search runs locally across companies, including older
updates and report content inside saved answers. A draft search result opens the
matched original for inspection before an explicit editing action. Exports retain
the exact selected record, personal judgments, source details and its save status.
The existing company memo remains scoped to its note, saved pins and saved answers;
an investigation has its own draft/update export.

Each update has a separate UUID storage key and explicit parent versions. Each
editor resumes another editor's draft into its own key. Reopening the same
unchanged draft reuses that editor's existing copy without replacing later edits.
No shared mutable latest-version key decides which concurrent save wins. Separate
current updates remain visible; the client reviews their contents and deliberately
records the parents of a combined update. Combining ancestry does not merge text
or attachments. A failed explicit save retains its original pending version for
an idempotent retry, while later draft edits remain separate.

A save is confirmed only after exact storage readback. Missing, changed,
unreadable, unknown-schema or oversized records remain distinguishable from saved
work. Readable local content remains available for inspection and export; unknown
stored bytes are left untouched. Investigation envelopes have strict known fields;
source and report payloads retain their original metadata. Bounds are 300 title
characters, 50,000 characters per research field or attachment explanation,
64 attachments, and 4,000,000 serialized characters per complete record. A record
that cannot be preserved within those bounds is rejected rather than shortened.

This implementation is browser-local personal research, with explicit storage
failure recovery and portable Markdown snapshots. It does not establish account
sync, a server backup, import restoration, team access control, authorship
authentication, reviewer approval, background monitoring or institutional
durability. Those remain separate acceptance work under the standing mandate.

## September 7, 2026 — retained economic context in investigations

Published economic releases can be attached to a deliberately selected company
investigation. They are economic publisher snapshots, separate from SEC evidence
pins and saved filing answers. The company owns the research question; it does
not become the publisher of the economic readings. An attachment begins as
Context, and any supporting/opposing classification remains the client's judgment.

An economic snapshot copies one exact release together with its original response
provenance: publisher, source status, check time, coverage explanation, notes and
synthetic flag. It preserves all available readings, units, adjustment/basis,
prior-period and prior-estimate observations, revision notes, excerpts, source
links and supplied fingerprints. Missing fingerprints stay absent or null as
originally supplied. Publication timestamp, date-only publication, unstated
publication, retrieval time, source update time, policy decision date and effective
date retain separate meanings. No revision or percentage change is recalculated
while saving, searching, reopening or exporting an investigation.

The selected release must match a unique member of its supplied response. The
complete copied JSON must satisfy the supported economic release contract; an
incomplete or inconsistent snapshot is rejected without shortening it. Opening
saved economic research reads the embedded snapshot, without fetching a newer
publisher response or sending an answer request. Current-PDF, homepage and feed
links may point to changed material. Saved readings/excerpts are retained; this
feature does not promise an archive of the complete original source document.
Latest/healthy coverage flags describe the response at capture, not current
freshness or a new source verification. Search and exact-version exports include
the preserved economic content and these limitations.

Investigation envelope schema 2 admits economic attachments. Schema 1 remains
readable for its original pin/answer records, and economic content in a schema-1
record is invalid. New drafts, explicit updates and deliberate draft edits use
schema 2; hydration never migrates or rewrites earlier stored bytes. The existing
storage key namespace remains stable, and unsupported schemas remain untouched
with recovery status. Original immutable versions, failed-write recovery and
concurrent-update ancestry retain the previous investigation guarantees.

This connection uses existing supported release families and browser-local
research. It does not expand source coverage, change the filing-answer verifier,
create an economic forecast, infer an event-to-release match, schedule monitoring,
or establish account sync, team permissions or reviewer approval.

## September 7, 2026 — portable investigation recovery

A portable investigation backup contains every available draft and saved update
for the deliberately selected investigations, with original parent links and
complete embedded filing, answer/report and economic snapshots. It preserves
record IDs, source identities, timestamps and capture-time save states. It does
not include separate company notes, unattached library items, alerts or account
state. Preparation freezes a dated selection; downloading that prepared file does
not silently include later edits. Unreadable or unavailable history remains a
visible limitation, and an incomplete file is never called a complete history.

The version-1 transfer envelope is strict and bounded to 25,000,000 UTF-8 bytes
and 10,000 records. Existing record bounds continue to apply. Unsupported schemas,
duplicate IDs or decoded JSON field names, invalid/nonfinite data, non-JSON
metadata and records that normalization would alter are rejected without
shortening them. Imported text remains literal and existing safe-link rules apply.
A file import does not authenticate its author, verify financial claims, refresh
source coverage or archive a publisher's complete original document.

Restore first previews the chosen investigations, source classes, dates, counts,
capture limitations, duplicates and conflicting identities. A separate explicit
action adds that exact reviewed selection. Relevant destination changes require
another preview and action. Existing identities with different content, removed
drafts or pending edits are preserved; the import cannot overwrite them. Identical
records are idempotent. Missing parents can be recovered later, with the original
incomplete record available for inspection in the meantime. Contradictory known
ancestry is rejected; separate concurrent updates never acquire a timestamp winner.

Recovery writes only previously absent records into one immutable batch under a
new UUID in the `fa-investigation-restore-v1:` namespace. A single localStorage
write avoids partially written per-record histories and never writes another
editor's draft/update key. Complete readback is required. A retry after a lost
acknowledgement checks the exact retained set; no rollback deletes concurrent
work. If a concurrent native write or another recovery batch supplies different
content for an ID, both stored payloads remain intact and that identity is
unconfirmed or unavailable rather than selected arbitrarily. Earlier app builds
do not index recovery batches; the updated app is required to use this history.

The existing Markdown export can recover its one unambiguous top-level exact
record. This is explicitly single-record recovery with unverified original save
status, not a complete backup. Parent updates are not inferred from IDs or prose.
Recovering compatible parents can make the original history continuable. Editing
a recovered draft resumes a separate editor-owned copy; original records and
earlier source snapshots remain unchanged.

This is portable recovery of browser-local personal investigations. It does not
establish server backup, account synchronization, shared permissions, authenticated
authorship, reviewer approval or persistent background monitoring. Verification
and remaining limits belong in the dated workspace checkpoint.

## September 7, 2026 — calendar preparation and publication review

The next local workflow connects both calendars to investigation history. An
explicit preparation captures the complete selected schedule event and its
non-event response provenance. The original event remains fixed when the schedule
changes or disappears. Later schedule observations are separate client-selected
records; they never overwrite the original date, estimate, time, source or context.
An economic event's research company remains separate from its publisher.

Each preparation owns individually identified questions, personal expectations,
references to prior attached evidence, subsequent review text and unresolved
questions. Later publications are explicitly selected complete reported-earnings
or economic snapshots. Their sources retain their original issuer/publisher,
document and period, release/filing date distinctions, unknown times, revisions,
financial units, original source text and capture provenance. Schedule matching
by ticker, date or release family does not prove an event-publication relationship;
the relationship is labelled a client association. Wrong issuer or known wrong
release family cannot be presented as the event's follow-through publication.

Question review status is client judgment, not answer verification or reviewer
approval. An addressed or partly addressed question requires an explanation and
an explicit reference to retained publication or evidence; a partly addressed
question also retains what remains unresolved. Referenced sources must exist in
the same investigation record. Removing a referenced attachment requires the
client first to revise the question's references and review. Source identities
cannot be repurposed for different snapshots through draft edits.

Investigation schema 3 requires the calendar preparations property, including an
explicit empty array when present. Schema 1 and 2 cannot carry that property and
remain readable with their exact original content and bytes. Records without
calendar preparations continue to use schema 2 for new edits; adding calendar
research selects schema 3. Hydration never migrates old records. Existing bounds,
immutable update ancestry, concurrent-edit review and reviewed backup/restore
continue to apply. Preparation, observations and question review must remain
readable in original drafts/updates, local search, exports and recovered histories.

This is personal research using existing supported sources. It creates no
background check, notification, provider dispatch, generated answer, forecast,
account synchronization or shared approval. Explicit existing filing questions
retain their selected filing scope and normal allowance. Implementation and
acceptance status are recorded separately in the dated workspace checkpoint.

Source capture preserves all plain JSON response metadata or rejects the complete
capture; it never evaluates getters or silently discards array properties.
Ambiguous duplicate decoded JSON keys are rejected in native investigation records
as well as recovery files, with original stored bytes retained. Abbreviated demo
economic schedule labels may identify synthetic publication families only; they
do not expand official publisher matching or verify an event relationship.

## September 8, 2026 — exact original economic source retention

The existing bounded economic readers retain their exact HTTP response body
after transport decoding. They preserve original byte-order marks and encodings;
decoded text is not re-encoded and called an original. Older text-only inputs
remain without captured bytes. Existing parser fingerprints, financial values,
periods, revisions and missing structured hashes retain their meanings. A parsed
text fingerprint can differ from a body fingerprint, and some older parsers keep
their source digest in notes rather than in `source_sha256`.

Newly returned releases add optional `original_sources` metadata. Its explicit
requirements identify the primary document and every separately sourced displayed
comparison by original URL, role and reading dependency paths. A capture belongs
to the displayed release but retains its own input's clock, original header,
body hash/length, parser identity and extracted-view hash. FOMC's prior statement
is a distinct comparison input. Captured feeds remain complete feed responses,
not their linked release pages; the FOMC selection calendar is not a publication.
Existing saved snapshots are neither migrated nor supplemented from current URLs.

Each canonical immutable manifest has its own SHA-256 identity. Bodies and inert
views are deduplicated in a separate SQLite archive beneath the configured cache
directory (`economic-originals-v1.sqlite3`). A transaction reserves writer access
before checking the 250,000,000-byte retained-payload and 5,000-capture limits.
These are payload/count limits, not a maximum physical database-file size. No
automatic eviction removes retained originals. The original download/extraction
limits remain unchanged; PDF worker output adds only the bounded base64 allowance.

Archive failure does not turn verified readings into a publisher outage or permit
fallback to a different publication. Retained, partial and unavailable statuses
describe only the required original-file set. Complete capture commits are atomic;
retrieval verifies manifest, body, view and ownership identities. Normal reads
require no write access. An explicit SQLite rollback-required error permits one
bounded existing-file recovery attempt after an interrupted writer, without a
new capture or source fetch. Missing archives are never created by reads.

The exact-source API accepts capture IDs, never caller-supplied URLs or paths.
It serves verified metadata and inert page/text views separately from exact
original downloads. HTML originals download as non-executable attachments with
`nosniff` and a restrictive response policy. Text renditions do not claim to
reproduce all original layout, images or table geometry. Missing/inconsistent
stored data is reported instead of replaced by a current publisher response.

Checkpoint 32 establishes the local reader/archive/API foundation. Browser-local
original saving, explicit reference validation, offline viewing and portable
asset recovery remain under the [source-preservation contract](SOURCE-PRESERVATION-CONTRACT.md)
and [workflow proposal](SOURCE-PRESERVATION-WORKFLOW.md); they are not yet accepted
client capabilities. This does not establish server disaster recovery, account
synchronization, shared access, authenticated imported authorship, redistribution
rights, institutional retention or deployment.

## September 8, 2026 — browser original files and explicit source saving

Optional original-source references are validated as a complete reading dependency
graph when a snapshot is captured or normalized. Release ownership, separately
sourced comparisons, primary provenance and microsecond retrieval precision remain
intact. Synchronous record validation checks structure and relationships; it does
not establish that a source file exists or that its digest is valid. Browser file
operations verify canonical manifest identity and exact body/view hashes before
using or retaining their copied inputs. Imported file integrity does not establish
publisher authenticity.

Public original bytes, inert extracted views and complete manifests use separate
content-addressed stores in `fa-economic-source-assets-v1` IndexedDB. The browser's
quota governs total bytes; each explicit copy is bounded to 25,000,000 unique
payload bytes and 128 requested capture identities, with 5,000 retained captures
per database. This copy limit differs from the eventual encoded portable-file
ceiling. There is no automatic eviction. Complete sets commit in one transaction,
deduplicate only verified equal objects, and require readback. Missing or altered
objects never authorize a current publisher fetch or overwrite corrupt data.

Attaching a release or associating a publication explicitly copies exact archived
files before updating research metadata. Both forms freeze their source and
destination and recheck the complete investigation, history and save state after
asynchronous copying. A changed destination requires review even when a failed
copy is followed by the explicit keep-readings choice. Failed attempts retain the
exact snapshot in the mounted form for retry; persistent interrupted-operation
receipts remain unfinished. Existing research and any verified shared files remain
available if metadata saving fails.

Reading a retained original checks local storage first. A missing file offers an
explicit exact-archive retrieval. Rendering a saved record alone makes no source
request. Text is inert; original HTML is never rendered as an executable page.
Original downloads use a fixed filename and an octet-stream blob. Publisher links
remain separately labelled as current sources. Local availability, original
server capture status and research-save status are distinct.

Existing version-1 backups and Markdown remain research-only. New reference-bearing
selections expose an explicit research-only backup action and carry a missing-file
warning; restore previews derive that limitation from record content even if a
supplied warning is absent. These formats keep references, readings and prior
record bytes, but do not carry IndexedDB assets. Portable source bundles and
two-store recovery remain unfinished under the standing source-preservation
contract. Implementation, test evidence and remaining gaps belong in checkpoint 33;
these decisions do not establish deployment or the complete item-2 workflow.

## September 8, 2026 — verified portable originals and reviewed recovery

Checkpoint 34 supersedes the earlier unfinished portable-transfer status. Strict
version-2 recovery files carry complete selected research plus deduplicated
original bodies, extracted views and capture manifests, within the unchanged
25,000,000-byte UTF-8 encoded transfer limit. Version-1 and Markdown remain
explicitly research-only. Validation checks exact source closure, ownership,
canonical encoding, digests and required comparisons before review or writes.

Offline import validates all selected originals, commits the complete set in one
append-only IndexedDB transaction, and reads it back. Recovery intent uses a
separate bounded local database; it is not an account service. Reviewed metadata
batches bind the exact attempt, metadata digest and source-set digest, and never
include binaries. The sequence saves intent, originals and research, checks both
parts, then acknowledges completion. A failed or interrupted attempt preserves
existing work and reusable files. Reload requires explicit fresh review.

Completed receipts are historical acknowledgements, not current availability
proof. Pre-restore inspection uses the exact verified file or saved-review assets;
it cannot silently substitute other browser/archive copies. Restored records keep
their original identity and financial meaning. Source integrity does not verify
authorship, publisher authenticity or factual accuracy.

The dated checkpoint records the actual source API exit and fresh-browser recovery
of retained publication bytes. It does not establish deployment, organizational
durability or the complete original-source workflow. Initial attachment/publication
save recovery remains the next implementation under the
[stage 35 workflow contract](SOURCE-PRESERVATION-WORKFLOW.md).

## September 8, 2026 — exact initial saves and explicit recovery

Checkpoint 35 extends durable intent to initial economic attachments and calendar
publication associations that declare retained originals. Before reading/copying
files, the action retains and reads back the exact source, private entered fields,
starting record, history baseline and complete proposed draft. One fixed operation
identity supplies its result draft identity. Starting from a draft or saved update
creates one separate complete draft with the selected content and ancestry; later
edits in a resumed editor require explicit selection. Zero-capture legacy paths
retain their existing useful behavior.

The bounded `fa-economic-source-save-intents-v1` journal keeps at most 256 attempts,
each at most 12,000,000 UTF-8 encoded bytes, with five-second storage operations,
browser quota and no automatic eviction. It stores references/private research,
never original binaries. Verified headers can be listed without decoding every
complete proposal. Full intent and header identities are checked before review.
A failed journal save offers an explicit readings-only fallback without claiming
durable recovery or confirmed originals.

The Navigator exposes explicit discovery and review of interrupted source saves.
The client can inspect the complete proposed research, original/current starting
records and exact attempted publication in an expanded reading view. Current
destination and ancestry are checked again before saving. Missing originals offer
deliberate exact-archive retrieval; unreadable originals remain untouched and do
not hide valid research or its readings-only option. No private question travels
to an original-source endpoint.

After metadata is saved, every declared available original is checked again.
Final metadata confirmation is read-only: a concurrently deleted or changed result
is never recreated or overwritten by acknowledgement. Unconfirmed attempts retain
the exact identity for review/retry. Earlier completed clocks remain historical;
partial originals and readings-only completion remain distinct. Closing a view
removes authority for a new research write; an already authorized write may finish
readback/acknowledgement without another research mutation.

These are locally implemented personal preservation decisions. Full-scope proof,
remaining source coverage and deployment status belong in the dated checkpoint;
none of this establishes account synchronization, institutional retention,
professional review permissions or new sharing/source rights.

## September 8, 2026 — earnings attribution follows original inputs

Parent earnings, consolidated earnings including noncontrolling interests, and
earnings available to common stockholders remain separate measures. The recorded
US GAAP concept establishes attribution, independently of the issuer's printed
row wording. Amount ordering does not establish an ownership adjustment or EPS
numerator. Source annotations survive financial cells, formulas, citations,
saved research and readable exports without changing earlier saved records.

Quarter/YTD/Q4/TTM derivations and dependent analytics require complete, compatible
earnings inputs. The selector may recover a derivation from available same-basis
originals; otherwise it withholds that derived amount and explains the gap while
keeping useful filed observations. Headline year-ago comparisons retain their
complete current/prior graphs, exact values and native units, and matching fiscal
quarters in adjacent years. Current source selection remains intact; a comparable
prior may be selected explicitly without rewriting statement history. Invalid
optional comparisons do not replace usable headline amounts.

Loss-to-profit, profit-to-loss, changing losses and zero bases receive distinct
descriptions. Cash conversion requires positive earnings and names its actual
denominator, including the distinction between consolidated cash flow and parent
or common-stockholder earnings. Return on equity requires compatible earnings
and equity attribution. Small nonzero multiples retain six significant digits
and their exact source values. Filtering calculations preserves identifiers;
subsequent companies allocate after the largest retained derived identifier.

These decisions are verified at the bounded source and workflow scopes in
[checkpoint 38's evidence](research-benchmark/EARNINGS-MEANING-VERIFICATION-2026-09-08.md).
Cross-issuer peer membership and peer output/answer qualification are addressed
by the separately recorded attribution repair below; the same-definition median
convention is not accepted across differing earnings bases. The full research, client,
confidentiality, deployment and competitive gates remain separate and open.

## September 8, 2026 — peer earnings and grouped research identity

An earnings-sensitive peer median is conditional on the selected company's
complete original graph, known earnings attribution and ratio role. Net margin,
cash conversion and ROE require the same supported basis in each admitted peer.
An unavailable selected basis leaves the comparison unassessed; it is never
inferred from available peers. Existing population, fiscal-date and snapshot
rules remain. Matching attribution does not establish economic equivalence.

Valid excluded observations retain their own amount, original source bundle and
reason outside the median. Missing or invalid graphs cannot establish source
support. Research peer rows preserve useful separately qualified observations
and their complete comparison notes instead of producing unsupported rankings
or pooled statistics. A numeric net-income comparison can return supported
original amounts even when differing attribution prevents the requested ranking.
Source-only deterministic replies remain subject to source/value verification.

The native statement and analytical source shapes remain distinct. Legacy
embedded originals inherit only absent native owner/unit fields; explicit child
values take precedence. Missing fields in an identifier-linked graph do not
gain invented source metadata. Multi-sentence source-builder limitations must
survive sentence-level answer verification in full. Earnings-change prose names
the absolute prior-year denominator, and small percentages retain sufficient
precision for source verification.

A peer report's group label is not a single-company storage key or source owner.
Saving requires explicit unique group members consistent with the answer and
report rows; original citations retain their own issuer. The selected member is
the saved-research company, while the original request context and full company
group remain recorded. Summary report rows cannot overwrite complete original
calculation citations. An absent headline title is valid for a peer-only report.
Research versions and exports retain the exact saved group, sources and
qualifications; earlier records are not rewritten.

Implementation and verification scope are recorded in
[the peer earnings evidence](research-benchmark/PEER-EARNINGS-VERIFICATION-2026-09-08.md).
The separately diagnosed analytical TTM start dates and chronological-input
metadata remain an open correctness defect. Peer attribution and preservation
checks do not certify every analytical duration, the full institutional task,
shared review permissions, deployment, or the wider benchmark.

## October 15, 2026 — desktop shell, research account and server alerts

The desktop app is a Tauri 2 shell around a loopback proxy, `fa-desktop-proxy`. The proxy serves the same `web/dist` the browser receives and forwards `/api` to the hosted service. The web code keeps same-origin paths, the session cookie, the CSRF header and SSE unchanged. Web content gets no native commands. The proxy rejects foreign `Host` and `Origin` values and rewrites upstream cookies for the loopback origin. It never writes cookies to disk.

The proxy's local cache stores only allowlisted, session-independent GET responses. They are revalidated with entity tags while online. They are served only when the service is unreachable, marked with the time they were fetched, and the web shows an offline banner. `/api/runtime` is stored solely as an offline fallback and never answers an online request. Cached figures keep their own as-of dates, so the evidence boundary is unchanged. Updates install only after the updater verifies a signature. Code signing, the production updater key and the public update feed are pending (gate G7). Details: [the phase 6 spec](desktop/PHASE-6-SPEC.md).

A research account is created explicitly. The server returns a recovery key once and stores only its SHA-256. A device is bound by an `fa_owner` cookie, signed with the session secret under its own context label and carrying a generation, so rotation can sign out other devices. Another browser or device joins by entering the key. The account holds no personal data, and it does not establish authorship authentication, team access or reviewer approval.

Saved work on the server consists of immutable records holding the exact JSON text the browser stored. Every save is confirmed by comparing SHA-256 values. A database trigger rejects every update. Deletion happens only when the owner deletes the whole account. The browser stays local-first:
- Explicit saves are confirmed locally first and then mirrored.
- A failed or mismatched account copy is shown as unconfirmed, never as saved.
- Restoring from the account goes through the existing preview and explicit restore. The earlier recovery guarantees therefore apply unchanged.

The work tables live in `sql/work/` and are applied with `migrate.py --work`, optionally to a separate database. The corpus ledger and its health check do not depend on them. Production use needs gate G8.

Thesis checks are graded on the server with the same rules as the browser grader, from the company-metrics values the terminal shows. Every grade names its evidence id, period and filing. Grades can be saved as dated, immutable history. Exports are rendered from one saved version:
- The author's judgment is labelled separately from sourced claims.
- The client audience excludes it unless chosen.
- A lint requires every sourced claim, and every table row, to resolve to a dated source.

Alert rules, watchlists and an inbox are owner-scoped and evaluated on the server while the app is closed. Discovery reads the SEC current-filings feed and company submissions into a ledger separate from the corpus, so ingestion and its cost are unchanged. A cursor evaluator with deduplicated events makes reruns and missed-run recovery exact.

Each alert explains:
- the rule;
- the filing, with its SEC acceptance time;
- what matched;
- when it was checked.

Revisions are filed values restated in a later filing, and both filed values are shown. Guidance alerts flag Items 2.02 and 7.01 without comparing guidance, because no cited, dated guidance values exist. Estimate revisions wait on consensus data (G3). Delivery is in-app and through desktop notifications only.

The time from SEC acceptance to an alert being shown is measured and published with SLOs on a public status page. Unmeasured values stay unmeasured. Production evaluation needs gates G8 and G9; an external availability probe needs G10.

## October 15, 2026 — team spaces, exact-version review and revocation

A team space is a named group of research accounts with the roles viewer, author, reviewer and admin ([the phase 9 spec](collaboration/PHASE-9-SPEC.md)). An admin invites with a single-use `fai1_` code, shown once and stored only as its SHA-256. A member is a research account plus a display name the member types. Names are not verified (gate G11), so every name is shown with the member's short id. Control, format and bidi characters are refused, and so are names that imitate a short id.

Sharing copies one exact saved version into the space after its SHA-256 is checked against the version the sharer confirmed. The copy is immutable and independent of the sharer's account. A newer version is a new item. The review trail is append-only, with a gap-free sequence per space:
- A decision names the item's SHA-256 and the newest trail entry the reviewer saw.
- A decision made without having seen newer discussion is refused.
- A sharer can never review their own item, under any membership period.

Approval therefore never carries over to edited content. Retraction hides an item; its bytes leave only when the space is deleted.

Every space request resolves the caller's active membership inside its transaction. Writes lock the space row first, so a revoked member's write can never follow the revocation. Non-members get the same not-found answer as for a missing space. Space alert rules fan out to active members inside the evaluator's single insert, and the inbox shows an alert only while the membership that received it is active. Revocation therefore stops both access and alert delivery at the next request or evaluator run.

Deleting an account ends its memberships. Spaces it was the only member of are deleted. Elsewhere its shared items stay, attributed to "Deleted member" (the reading of Q15).

Limits:
- per space: members, invites, items, characters, rules and a write budget charged only to active members;
- per owner across spaces: shared copies count against the record limits, and space rules against the rule cap;
- space creation: a daily limit that survives space deletion.

No search, answer or generation path reads space data. Every space route is `no-store`, and the desktop proxy never caches it. Organisational knowledge, firm administration beyond spaces, licensed sources and integrations are not built, because no client evidence yet justifies them. Production use needs gate G8, which now includes `sql/work/020` and `021`.

## October 16, 2026 — free public market data in the terminal

The Markets chain ([plan](MARKETS-BUILD-PLAN.md)) adds windows that read free public publishers whose terms allow display to paying clients. Yahoo price bars in `G` are unchanged and remain unlicensed for paying clients. The licence register in the plan is the source of truth for each publisher's terms, notices and gates.

- **Primary publishers, not aggregators.** FRED is not used, because its terms bar commercial use without the St. Louis Fed's written consent and bar caching (gate G19). ECST reads the NY Fed, the Federal Reserve Board and BLS directly. FXC reads the ECB Data Portal rather than Frankfurter, whose v2 blends 104 central banks. Series owned by private parties (Freddie Mac, S&P, ICE, Cboe, University of Michigan, Optimal Blue) are excluded.
- **Notices travel with the data.** Each payload names its sources and carries their required notices verbatim, shown under "Notices" in the window footer: the NY Fed terms-of-use and non-affiliation lines with the DTCC sentence, the BLS "cannot vouch" line, the ECB's free-of-charge and information-only statements.
- **Derived numbers say so.** Treasury changes are exact decimal differences in bp against the nearest observation on or before 1W, 1M and 1Y back; the payload names those dates. CPI and core CPI 12-month changes use the not seasonally adjusted indexes, as BLS publishes them, rounded half-up to 0.1. M2 YoY uses the seasonally adjusted series. Payroll change is consecutive-month difference. FX crosses without the euro are quote-per-EUR divided by base-per-EUR.
- **Stale is never current.** Reads are cached in memory only (no disk mirror). A failed refresh serves the last good read with an amber "Stale · … · last good" line until the source's maximum age, then withdraws the numbers and shows one unavailable line. A source that answers but has not moved for longer than its cadence allows is marked degraded.
- **Demo mode** serves recorded 2026-10-16 samples from `api/markets_samples/`, labelled "DEMO · recorded 2026-10-16 sample, not current data", with the comparison date frozen at the sample date.
- **Saved layouts** from before the Macro page keep their pages and gain the Macro page with fresh window ids (`completePages`), instead of being discarded as unreadable.

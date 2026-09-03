# Shipped implementation ledger

This ledger records the completed local-product units on
`codex/end-to-end-hardening`. “Shipped” here means checked into the branch with
automated coverage; it does not mean cloud-deployed or paid-benchmarked.

| Date | Commit | Unit | Evidence |
|---|---|---|---|
| 2026-08-30 | `7a4ed5a` | Operations and provenance foundation | Corpus versions, query/source telemetry, durable job schema |
| 2026-08-30 | `71e14ef` | Source-bound Tier 2 facts | Exact press-release facts and reconciliation path |
| 2026-08-30 | `4c40f1e` | SEC safety and retry | Shared limiter, bounded backoff, retryable ingestion claims |
| 2026-08-30 | `314520e` | Exact filing evidence | Answer facts and filing blocks bind their source identity |
| 2026-08-30 | `54d3dbf` | Explicit data provenance | Demo/live/auto boundary and honest availability states |
| 2026-08-30 | `81f8cd0` | Reproducible evaluation | Full-set validation and collision-safe run provenance |
| 2026-08-30 | `2a7d89f` | Reproducible runtime | Hashed lock, Compose, migrations, bootstrap, CI |
| 2026-08-30 | `bd32201` | Bounded answer execution | Pooling, concurrency/queue bounds, quota/spend/timing telemetry |
| 2026-08-30 | `60b3d86` | Hard release sets | 68 numeric, 30 narrative, 30 unanswerable cases |
| 2026-08-30 | `46b3e8b` | Durable filing watcher | Leases, heartbeats, retries, resumable Tier 2 work |
| 2026-08-30 | `e6dc153` | Source-bound web background | Allowlisted HTTPS citations and separate non-evidence rendering |
| 2026-08-30 | `0201b87` | Provider configuration bounds | Startup validation, timeouts, retries, request-size contract |
| 2026-08-30 | `858c219` | Narrow narrative anchors | Exact one/two-block evidence anchors across the narrative set |
| 2026-08-30 | `503ae73` | Fail-closed narratives | Every claim/citation and numeric literal checked before display |
| 2026-08-30 | `1367e7a` | Privacy lifecycle | Hashed session identity and bounded query/checkpoint retention |
| 2026-08-30 | `2d651c5` | Oversized request rejection | Question length enforced before paid work |
| 2026-08-30 | `25a4a6e` | Auditable ingestion | Cache hashes/quarantine, aliases, identities, DB constraints |
| 2026-08-30 | `f717c09` | Dashboard filing provenance | Each metric card links to its own exact source filing |
| 2026-08-30 | `e243e0d` | Safe accessible UI | Escaping, URL allowlists, source cards, ARIA, focus/motion/mobile rules |
| 2026-08-30 | `347ca1c` | Portable local launch | Repository-relative launch configuration |
| 2026-08-30 | `22d116e` | API-key validation | Invalid keys fail before live query execution |
| 2026-08-30 | `80b8e20` | Citation identity preservation | Exact accession/form/period survives answer assembly and rendering |
| 2026-08-30 | `5f0f0a2` | Valid SEC index links | Filing navigation uses real SEC filing pages |
| 2026-08-30 | `b91797f` | Safe one-shot answer reuse | Corpus/config-bound standalone terminal cache |
| 2026-08-30 | `eb37e40` | Tier 2 span integrity | Source offsets remain exact through parsing and storage |
| 2026-08-30 | `b6fa750` | Freshness telemetry | SEC acceptance-to-ingestion SLA measurement |
| 2026-08-30 | `56492f6` | Actionable answer feedback | Bounded negative reason/comment with retention handling |
| 2026-08-30 | `c7a94a6` | User-facing freshness | Live feed shows met/missed/unmeasured SEC indexing lag |
| 2026-08-30 | `8f356cd` | Migration integration coverage | Disposable DB exercises migrations 009–011 together |
| 2026-08-30 | `420660b` | Adversarial runtime closure | Exact subject/unit/period binding, hard provider envelope, durable watcher recovery, embedding integrity, retention safety, migration 012 |
| 2026-08-30 | `fa9c07c` | Adversarial regression suite | Every reported critical reproduction covered offline or against disposable Postgres |
| 2026-08-31 | `2387646` | Production-shaped fact verification | Company-suffix-aware citations and exact-plus-rounded values bind to one fact identity |
| 2026-08-31 | `55f8452` | Visible corpus and verification failures | Pending/skipped health warnings, ticker scope, and verification-failed UI/runtime state |
| 2026-08-31 | `8c3a66a` | Retryable earnings-exhibit discovery | Real SEC exhibit filename variants, bounded skipped-8-K recovery, and migration 013 |
| 2026-08-31 | `737c2d9` | Explicit evidence availability outcomes | Evidence, transcript, and verification result codes survive logging, cache exclusion, and UI rendering |
| 2026-08-31 | `4477752` | Historical skipped-filing recovery | Database-backed discovery outside the SEC lookback, capped terminal reactivation, live-job uniqueness, and migration 014 |
| 2026-08-31 | `26c596c` | Narrative evidence hardening | Plain counts, table-row subjects, named attribution, transcript scope, and query-scoped evidence gaps |
| 2026-08-31 | `1cdb1bc` | Stable latest-revenue routing | Simple last/latest-quarter revenue questions deterministically retain company, metric, quarter, and numeric route |
| 2026-08-31 | `0dd7e21` | Stable cited delivery breakdowns | Safe intent plus exact company, CIK, form, accession, table span, quarter column, row width, and count binding; ambiguous multi-table evidence fails closed |
| 2026-09-02 | `68ae075` | Answer before web background, cited passages | Graph runs verify, finish, enrich; the UI renders the verified answer while the web search continues; source cards show the exact passage and deep-link into the document |
| 2026-09-02 | `28a4e83` | Value-bound verification, fiscal calendars | Comparative sentences, per-figure units, conflict-based qualifiers, loss wording, repair-style retries, visible omitted sentences; quarter and year labels resolve on the filer's fiscal calendar (`fa/fiscal.py`) |
| 2026-09-02 | `803db32` | Structured drafting with verbatim quotes | JSON sentences with citations and quotes; quotes are a second acceptance path and fabricated quotes fail; verification contract and examples in the prompt |
| 2026-09-02 | `e87b515`, `284940e` | Statement-table binding | Monetary and percent claims bind to table cells through declared scale, row label, heading, header dates and durations |
| 2026-09-02 | `3f8abec` | Outcome-code grading and production retrieval eval | Unanswerables graded on outcome codes; relative rows re-resolve; false abstention, omitted sentences, cost, readability; `eval/retrieval_eval.py` on the production path |
| 2026-09-02 | `3bb3029` | Lexical OR fallback and iterative HNSW scan | Thin AND results widen to OR; filtered dense queries scan iteratively under a savepoint guard; parent expansion skips oversized windows |
| 2026-09-02 | `0b30328` | Next actions on every refusal | Switch console, retry, ask instead, ingest; refusals and failures refund the question; held questions; indexed-aware examples |
| 2026-09-02 | `5ae03f4` | Table-preserving ingest and re-embed script | Spanning headers, reattached marks, header rows repeated on split tables, fiscal labels and subsection headings in chunk headers; `fa/reembed.py` with Tier 2 re-linking |
| 2026-09-02 | `f8d1dde`, `2a0eecd` | Ingestion fidelity fixes found by the re-embed | Only period headers repeat across spanned columns; header-row repetition bounded (a 17,006-fragment 10-K became 312 chunks); running "(Continued)" Item headers merge into one section (Ford's 10-Q keeps 98% of its text instead of 10%) |
| 2026-09-02 | `1347ce9` | No web search for non-answers | Evidence gaps, failed verification, and transcript refusals return without a background search |
| 2026-09-02 | `b9e254e`, `3516291`, `fc43386` | Benchmark-found verifier and scoping fixes | Explicit period ends settle scoping; fiscal labels only when the question says fiscal; JSON drafts fall back to prose at the output cap; document phrases, abbreviations, coordinated clauses, 8-K period windows, reference numbers, XBRL spacing in quotes, distinct subjects; partial-form and fiscal-window filing resolution; grounded-absence grading; `--engines` and `--sets` runner flags; Decimal-safe query logging |
| 2026-09-02 | `bed20b8` | Web background as labeled bullets with regulatory figures | The card no longer bans every digit ("Rule six oh six"): only the company's own financial results are excluded; fines, settlements, rule numbers, and dates appear as digits; three to six labeled bullets attributed per bullet; search filtered to credible domains at query time; more regulators and outlets allowlisted; tracking parameters stripped; readable EDGAR titles |
| 2026-09-02 | `42f5c38` | Follow-ups about a named entity keep their answer | The count binder no longer reads the 24 in "Robinhood 24 Hour Market" as a count; the company is never a "speaker" whose quote must be found; rare names from the question that retrieval missed are fetched lexically and re-ranked by embedding distance, with a FOCUS line to the generator; narrow follow-ups stay narrow in the rewrite; the repair prompt never leaks into the answer; omitted sentences are logged |
| 2026-09-02 | `0e3732f`, `f4f2654` | Tiered open-web background | Sources are classed official / press / community / web; only lookalikes, credentialed URLs, IP hosts, and document mirrors are blocked; community and unknown-web units are opinion without figures; fan-out prompt with dated labeled bullets newest first, a who-is line, and typed follow-ups; the card streams under the verified answer with tier badges on every bullet and source; sidebar web-sources setting (default everything including forums); `WEB_SOURCE_TIERS` |
| 2026-09-02 | `7e0213c` | Web-card benchmark | `eval/web_card_eval.py`: relevance, beyond-filing value, framing, readability (judge), distinct domains, tier mix, dropped units, follow-up count, latency on the narrative set |
| 2026-09-02 | `fa/numbers.py` series | Numbers are claims by positive definition | One classifier decides whether a digit string is a quantity (money, percent, per-share, scaled, count) or a date, period, name, identifier, compound, ordinal, or citation; the verifier binds only quantities, accepts counts copied verbatim with their neighbouring words, and requires names and rule numbers to appear in the passage; the web card uses the same classifier; the draft contract gains declared figures used as a second chance through the same binder; removed sentences carry reasons and quote coverage; benchmark reports false rejections and omission reasons; `eval/number_sweep.py` checks real filing text (4,000 chunks: no genuine name misclassified) |
| 2026-09-02 | `89055af` | Every verifier decision recorded and gradable | Rule events with token, reason, and passage excerpt for each check; stored with the query (migration 015), redacted with it; benchmark reports per-rule hits, false rejections, and figures-present omissions; `eval/rule_grader.py` scores sampled decisions with a judge; `docs/VERIFIER-RULES.md` inventories all rules |
| 2026-09-02 | `4daad85` | Figure binder reads normalised evidence | Distributive filing sentences expand per item, conversions drop, subjects come from the figure's own segment, stray words conflict only when attached to another figure or used as a relabel, appositives inherit subject and period, bullets take the filing's period, euro and sterling are money; seven dump cases as regression tests; nearest-miss reasons recorded |
| 2026-09-02 | `4a22e18` | Figure subjects by nearest label; rounding and periods as filed | A figure's subject is the metric label nearest to it; a subject named elsewhere in the sentence satisfies an unlabeled figure; rounded figures compare at displayed precision; inflection is ignored in word-set comparisons; label-less figures are narrowed only by the adjacent word; non-period dates in evidence cannot fix a period; duration claims count the filer's fiscal year; parenthetical figures of other facts are dropped |
| 2026-09-02 | `0067d54` | List items inherit the heading's citation | A bullet under a cited heading is checked against the heading's block instead of being removed as uncited; the qualifier stemmer unifies recognize/recognized/recognizes |
| 2026-09-02 | `fc98058` | Re-cite instead of remove; subjects from the figure's clause; table-row quotes; durations | A sentence whose figures, counts, names, and quotes all bind to another retrieved block is re-cited to it (`citations_repaired`, `citation_repaired` event) instead of being removed; a figure's subject is the nearest label in its own window, falling back to its clause, never a neighbouring clause; table-row quotes match cell by cell even when columns were skipped; "12 months" and "5-year" are durations, not counts; the rule grader asks each rule's own question |
| 2026-09-02 | `e6324e2` | Conversation-first chat surface | The conversation renders first and the market console folds into a Company snapshot expander; the answer card carries a plain-language trust line ("From X's filings · 2 passages verified") instead of route badges and latency; withheld sentences and corrected citations get a disclosure with a plain reason per sentence; source cards show form, period, and section with accession and filed date behind Filing details; progress is one stage label; indexing telemetry is operator-only; `scripts/demo_ui.py` runs the UI on synthetic data |
| 2026-09-02 | `5f9424f` | Explanation intent routes to prose; dead numeric answers fall back once | Why, driver, how-did-X-describe, what-does-X-say-about questions are answered from passages whatever metric they name (`route_guard` event); a numeric answer that finds facts but nothing verifiable restarts once on the narrative path (`numeric_fallback` node, `route_fallback` event) and is labelled narrative; a numeric question without a known metric is relabelled when it falls back to retrieval |
| 2026-09-02 | `e87cbd2` | Explicit period end settles filing selection | Filings for an explicit period end are chosen by date (periodic reports on that day, current reports in the following quarter) before any year label; a fiscal-year label that matches the filer's calendar for that date is read as fiscal; `filing_resolution` event. Fixes the NVIDIA "by July 26, 2026" refusal that occurred two runs in three |
| 2026-09-02 | `d5d7528`, `45712c8` | Decimal counts verbatim; facts kept on fallback; "last year" is the latest 10-K | A bare decimal must appear verbatim in the cited passage and can no longer raise inside the count binders (found by the first full benchmark run); the numeric fallback keeps the XBRL facts beside the added passages so a figure still cites its fact; "last year" without a year resolves to the latest annual filing; the benchmark grades "does not state / include / name" and "is missing from" as honest absences |
| 2026-09-02 | `2e8498d` | Numeric-route decisions recorded; first-word company mentions | Fact-route discrepancies (period, company, metric, value, unit, identity, marker) are rule events; "Micron" and "Robinhood" name their companies in the analyzer |
| 2026-09-02 | `174e3a3`, `1534f54` | Patent numbers are identifiers; a missed company revives a scope refusal | "the '912 patent" and "the 912 patent" classify as identifiers, not counts; when the analyzer model returns no ticker and calls a question out of scope although it names an ingested company by its distinctive word, the question is answered from filings unless it is advice, a prediction, or about a future period (`route_guard`) |
| 2026-09-03 | `7199135` to `1c157a5` | Statement analysis: analyst reports from built statements, descriptive only | `fa/statements.py` builds the income statement, balance sheet, and cash flow statement from XBRL facts (spine-line columns, Q4 and year-to-date quarters derived, restatement and untagged-line flags); `fa/analytics.py` computes growth, margins, expense ratios, tax rate, free cash flow, cash conversion, leverage, liquidity, capital returned, margin moves, streaks, inflections, and seasonality as `[D#]` facts with formulas that recompute; the `analysis` route and `statement_analysis` node; report rules and a compact FACTS block; `_verify_analysis` with rules 24 to 28 (`derived_value`, `derived_period`, `derived_inputs`, `advice_language`, `citation_only_sentence`); the entity guard uses the analyzer's subject terms and ignores the request frame; the report card (headline table, statement charts, facts used) in `ui/report.py`; `eval/golden_analysis.jsonl` (20 reports, 5 advice baits) with `eval/analysis_grader.py`. Benchmark at `1c157a5`: 24/25 strict, 25/25 answered, figures bound 1007/1007, cited values recomputed 971/971, advice baits descriptive 5/5 (8 recommendation sentences withheld), p50 49 s; round one at `868c6f4` was 11/25. Deployed as Fly release v37 |
| 2026-09-03 | `00c801e` to `61046d1` | Statement reports narrate ranked findings under the question's headings | The first reports passed binding and read like a transcribed table. `fa/findings.py` asks the analyst's questions of the numbers and returns ranked findings under a question frame (balance sheet strength, income statement, cash flow, margins, growth, all three); the frame's questions are the report's headings; `fa/analytics.py` adds trailing-four-quarter sums, net cash or net debt, coverage of the debt by cash and by a year of operating cash flow, the equity roll-forward, growth gaps, and multiples display; the catalog gains non-current marketable securities (Apple's cash pile was understated by about $84 billion without it). The prompt lists findings value-first with management's passages matched by topic; the report system prompt names the company once and lets interpretation go uncited. The verifier binds by marker and value and fails naming only on a contradiction (rule 26), inherits periods (rule 25), admits anchored interpretation (rule 30), and turns density, repeated attribution, transcribed labels, exact values, and length into repair notes (rules 31 to 35). `eval/analysis_grader.py` adds reader checks (frame headings, thesis, explained paragraphs, attribution, density, transcription rate, exact values, ratio format, length). Measured on the 25-report set: the previous design's reports scored 0/25 on the reader checks (thesis 3, explained 2, attribution 2, density 1); round one at `7851745` 8/25 (thesis 18, transcription 0.118 to 0.014); round two at `d07b5e0` 9/25 (thesis 25/25, mean 788 words); round three at `61046d1` 10/25 with 21 answered (thesis 25/25, explained 25/25, plain language 25/25, length 23/25, density 19/25, attribution 20/25, mean 605 words, transcription 0.0), figures bound 449/449, cited values recomputed 486/486, citations 25/25, no advice language; 4 reports lost to OpenAI transport errors (SSL read errors and read timeouts on the local network), 6 of 75 across the three rounds. Deployed as Fly releases v38 and v39 |
| 2026-09-03 | `9d7985f` to `a8effd7` | Conversations: later answers hear earlier ones; a why-did-it-change question gets a bridge | `fa/session_memory.py` digests every turn (facts, passages, flags, findings, headings, sentences, web items) and the digest travels with the checkpointed history; the generator is told what the reader already has, passages already cited are marked, a follow-up report is compact and demotes reported findings, the web card excludes items already shown, and a restated sentence is a repair note (reports) or a `repetition` event (prose, rule 36). Questions have a type above the frames: `fa/bridge.py` reads the two periods of a change question from the figures the user quotes, analytics adds the change and each component's contribution as recomputable facts (cash flow reconciliation lines, income statement lines) plus the residual, the `explain_change` frame is one section for the bridge and one for the filing's account, compact, with one chart; retrieval reads the filing covering the later period and a period end outranks the analyzer's form guess; a why question about a line without components is prose. The future-period guard reads quarter labels on the filer's fiscal calendar. Measured with `eval/golden_conversations.jsonl` (6 three-turn conversations under one session id) and `eval/conversation_grader.py`: round one at `e9a6b05` 2/6 (type 14/18, compact 18/18, novelty 18/18, web novelty 18/18); round two at `8b97e1c` 2/6 (type 15/18); round three at `a8effd7` 5/6 (type 18/18, compact 18/18, focused 18/18, novelty 17/18, web novelty 18/18, answered 18/18, mean repeat share 1.9%, p50 40 s); the one miss restated four sentences of an earlier answer. The live Robinhood conversation that prompted the work now answers its third turn with a bridge (receivables and payables to customers took $5.9 billion from the change; securities loaned added $3.6 billion), compact, with new web items. Deployed as Fly releases v42 to v44 |
| 2026-09-02 | `fb0e05a` | Speed: pooled connections, cached console reads, lazy pipeline import, blue-green deploys | A page render opened about twelve database connections at about 230 ms each on the hosted pooler; connections are now pooled per process with unchanged call sites, console reads are cached one to five minutes, the pipeline loads on first use, the company snapshot renders only while open, Streamlit stops polling for source changes, deploys are blue-green, and the UI machine has 2 GB |
| 2026-09-03 | `52ec7c5` to `c59a980` | Analytical review: the auditor's procedures as checked facts | `fa/review.py` recomputes the tie-outs (assets against liabilities plus equity, EPS against income, retained earnings, the cash roll-forward), earnings against cash (accruals ratio, stock compensation to revenue), the working-capital cycle (DSO, DIO, DPO, cash conversion), unusual fluctuations against revenue growth, and the Beneish eight-index screen with its cut-off as a cited constant; the review frame's headings ask what an analytical review asks and its last section reads the auditor's critical audit matters, control weaknesses, and policy changes from the filing. Every report says it is a review, not an audit. Six review questions added to the golden set. |
| 2026-09-03 | `e35ff04` | Returns, the credit view, capital allocation, and a bank pack | ROE with its DuPont decomposition, ROA, asset turnover, return on invested capital over equity plus debt, EBITDA and net debt to EBITDA, interest coverage, the reinvestment rate, capex to operating cash flow, dividend coverage; efficiency ratio and provision to revenue for banks; findings for each in the full and balance-sheet frames. |
| 2026-09-03 | `7288b8d`, `35c2f84` | Peer comparison | Two or more companies named with comparison language build each company's statements on disjoint id ranges; `fa/peers.py` writes the side-by-side findings in plain sentence templates with a comparison table; a figure-free sentence needs no company check. |
| 2026-09-03 | `6f018b4` | What changed between two filings | `fa/deltas.py` reads the two latest 10-Ks' risk factors or MD&A whole, diffs their headings by word overlap (kept, reworded, new, removed), and hands the generator the changed passages under a counts-are-orientation-only note; the Tesla diff found five new, two removed, and four reworded headings. |
| 2026-09-03 | `e86c5b6` | Real prices; cached-input and web-search pricing; the card's usage in the answer's cost | The deployment carries OpenAI's list prices, cached input is priced at the cached rate, the web search tool per call, and the web card's Responses API usage joins the answer's usage; the card's model and search depth are settings. |
| 2026-09-03 | `cb7f96f` | A repair returns only the sentences it changes | Edits named by sentence text are applied to the previous draft's sentence objects and re-rendered; unchanged sentences stay verbatim; a report's output tokens fell fifty-eight percent on the measured question and the analysis benchmark rose from 21/31 to 27/31 with no other change. Full redraft remains the fallback when an edit names no sentence. |
| 2026-09-03 | `fly.toml` | Web card on the fast model at low search depth | Measured on 30 cards: a third of the cost, half the latency, judge level on relevance and readability, slightly lower on framing and source breadth. |
| 2026-09-03 | `97c45ed` to `70ca294` | Refusals offer the nearest answerable questions; revenue-mix questions read the revenue table | When verification withholds an answer or the evidence is not there, the outcome carries two or three restated questions written from the question's own words and the company's name (`fa/clarify.py`), shown as chips beside the retry with a line inviting the reader to name the line, the period, and the filing. "How does X make money" and "what share of revenue does each line generate" read the filing's revenue note deterministically: group labels attach to their rows, each line's share of the filing-wide total is a recomputable ratio across blocks, and the largest line is named. A question naming an ingested company that reads a table or asks for analysis stays in scope whatever the analyzer concluded. Retrieval follows a passage that ends inside a table into the passages that carry the rest of it; a passage-cited money figure the table carries is re-cited to its cell when it matches exactly one; the note as ingested (colon group lines, the scale in the header row, a split across passages) reads as one table. |
| 2026-09-03 | `446fcc4` | Connection pool survives a module reload | Streamlit reloads an edited module and each reloaded `fa.db` started a fresh pool while the old ones kept their connections; a dev server edited a dozen times held all 100 local connections. The pool is registered on the interpreter by database URL. Production, which never reloads, was not affected. |
| 2026-09-03 | `5c74b19` to `219c914` | Review reads the auditor's matter; the filing's own voices are not transcript speakers | The critical-audit-matter description is fetched when retrieval brings only the auditor's boilerplate; a report's passage sentences are verified without the missing-entity verdict; the auditor, the firm, management, the board, a metric, a statement, and the numbers are never treated as a person who spoke on a call; a removed passage sentence keeps the verifier's own reason. |
| 2026-09-03 | `898ab01` to `6f56e1f` | Tables in filing text read into checked facts | `fa/tables.py` reads segment notes and non-GAAP reconciliations deterministically: pipe tables with spanned headers, press-release tables flattened by PDF conversion, tables cut by passage boundaries rejoined, a filing's scale shared across its tables; each cell is a verbatim-quoted `[F#]` fact cited to its passage, shares, growth, and the adjusted-to-GAAP gap are recomputable `[D#]` facts, and the findings tell the table's story in two-figure sentences. Verifier: density per section, a second rewrite for dense reports, a deterministic trim for long ones. |

## Not recorded as shipped

- The 30 blind human grades are unfinished and their files were untouched.
- Full benchmark, 2026-09-02, three repeats at `e7e993d` on the re-embedded
  local corpus (68 numeric, 30 narrative, 30 unanswerable), pipeline engine:
  numeric 171/204 (every miss a verification refusal from a fiscal-year bug
  fixed in `b9e254e`), unanswerable 81/90 (the misses are cited "not
  disclosed" answers, now graded as grounded absence), cited anchor hit 38/90,
  false abstention 20/90, faithfulness 0.79, citation precision 0.68,
  correctness 1.18/2, readability 2.0, p50 2.1 s. Production-path retrieval:
  recall@10 0.50, parent-window hit 45/90; removing the lexical leg drops it to
  33/90 and removing the analyzer queries to 36/90. Agent engine: numeric
  4/204, unanswerable 25/90 (experimental path, unchanged).
- Pipeline-only re-run at `f5424b9` after the fixes (credits restored):
  numeric 66/68, unanswerable 30/30 (5 graded as grounded absence), cited
  anchor hit 13/30, false abstention 4/30, faithfulness 0.83, citation
  precision 0.75, correctness 1.23/2, readability 2.0, judge errors 0,
  p50 2.3 s. An earlier attempt at `b9e254e` lost its narrative rows to the
  account's credit balance running out mid-run; its numeric (65/68) and
  unanswerable (28/30) rows completed first.
- Narrative-only re-run at `3516291` after the second round of verifier
  fixes: false abstention 3/30, faithfulness 0.87, citation precision 0.82,
  correctness 1.40/2, readability 2.0, cited anchor hit 13/30 (the retrieval
  ceiling, unchanged).
- Narrative-only re-run at `fc43386` (distinct subjects, fiscal-year filing
  windows): false abstention 4/30, faithfulness 0.80, citation precision
  0.71, correctness 0.97/2, readability 2.0, cited anchor hit 11/30, judge
  abstained 8/30 (5/30 before). A question-by-question comparison against
  the `3516291` run attributes the drop to run-to-run routing and judge
  variance rather than to the two fixes: nar-020 was routed numeric and
  failed fact verification (daily active people is not an XBRL fact),
  nar-025 was misrouted out of scope by the analyzer, nar-030 refused on
  verification, and nar-022 improved from a refusal to a cited answer. A
  single 30-question trial cannot separate a 0.07 move from noise; the
  next measurement should use three repeats.
- Web-card benchmark (`eval/web_card_eval.py --limit 6 --tiers all --fresh`,
  first six narrative questions, one trial): 6/6 cards, 5.7 bullets and 4.5
  distinct domains per card, every card cited three or more sites and at
  least one community source, 0.33 units dropped per card, 4 follow-ups per
  card, judge relevance 2.0/2, beyond-filing value 2.0, framing 2.0,
  readability 2.0, p50 latency 23.5 s. Before the figure-rule fix the same
  questions produced 3.8 bullets, 3.0 domains, no community sources, and
  2.2 dropped units per card, because dated bullets and product names were
  read as figures. Full 30-question run not yet performed.
- Narrative-only re-run at `f4393a5` after the number-classifier redesign
  (round four): faithfulness 0.88 (0.80 in round three), citation precision
  0.74 (0.71), correctness 1.27/2 (0.97), cited anchor hit 13/30 (11/30),
  judge abstained 6/30 (8/30), omitted sentences 11 (14), false rejections
  2 (new metric: removed sentences the cited passage literally contains),
  false abstention 5/30 (4/30) of which one was a service error on the NVIDIA
  repurchase question rather than a refusal. Omission reasons: 26 money or
  percent figures the binder could not place in the cited block, 5 quoted
  spans not found, 1 name not in the passage. The money and percent binder is
  now the dominant source of removed sentences and the next design target.
- Narrative-only re-run at `0067d54` after the figure-binder redesign and
  the measurement layer (round five): false abstention 1/30 (5/30 in round
  four), correctness 1.53/2 (1.27), citation precision 0.89 (0.74),
  faithfulness 0.86 (0.88), cited anchor hit 14/30 (13/30), judge abstained
  5/30 (6/30), omitted sentences 7 (11), figure rejections 10 (26), false
  rejections 2 (2), removed sentences whose figures the passage states 3,
  p50 latency 5.9 s (9.8 s). Rule hits: figure_bound 79 pass / 17 fail,
  quote_verbatim 223 / 9, citation_required 127 / 0, count_bound 3 / 0. The
  two false rejections are euro fines in Alphabet's antitrust note written
  as "reduced the fine from €4.3 billion to €4.1 billion" and "annulled the
  €1.5 billion fine in September 2024"; the binder names the failing check
  (qualifier conflict, period) in the reason.
- Narrative-only re-run at `fc98058` (round six: re-citation, table-row
  quotes, durations): false rejections 0 (2), removed sentences whose figures
  the passage states 0 (3), omitted sentences 4 (7), faithfulness 0.87 (0.86),
  citation precision 0.83 (0.89), correctness 1.27/2 (1.53), false abstention
  3/30 (1/30), cited anchor hit 11/30 (14/30), judge abstained 7/30 (5/30),
  p50 5.7 s. The three changed outcomes are routing, not verification: two
  questions the analyzer sent down the numeric route (one answered, one
  refused for lack of a matching XBRL fact) and one filing-resolution refusal;
  a numeric route that finds no fact should fall back to narrative retrieval.
  Rule hits: figure_bound 71 pass / 22 fail, quote_verbatim 168 / 1,
  citation_required 113 / 1, name_in_passage 3 / 0.
- Full three-set re-run at `45712c8` (round eight): numeric 68/68 (66/68 in
  the first full run, 64/68 in round seven before the facts were kept on
  fallback), unanswerable 29/30 with no unanswerable question answered
  (outcomes: 17 policy refusals, 6 evidence refusals, 7 grounded absences),
  narrative false abstention 4/30, faithfulness 0.84, citation precision
  0.81, correctness 1.37/2, omitted sentences 7, false rejections 1, p50 2.6 s.
  Narrative judge metrics move by several tenths between single-trial runs
  (round seven: 1/30, 1.57, 0.86); the numeric and unanswerable sets are the
  stable signal. Round seven's first attempt found a crash (a bare decimal
  parsed as an integer count) and one network timeout in generation.
- Rule grader on the decisions recorded during that run (8 per rule and
  decision): figure_bound rejections 0 of 5 correct (euro fine with a
  doubled currency code, and Reality Labs table cells stated as $(8,647)
  million), quote_verbatim rejections 1 of 3 correct (table-row quotes),
  count_bound 1 false rejection and 1 false accept (a "12 months" duration
  read as a count), name_in_passage accepts graded against the sentence's
  other figure rather than the name. These are the next design targets, and
  the grader's per-rule prompt needs to ask about the token it was shown.
- The `42f5c38` fixes were verified by tracing the reported Robinhood
  follow-up ("tell me more about their risk and problem with Virtu") on the
  local corpus with HOOD ingested: before, the verifier dropped the one
  sentence about Virtu; after, the answer opens with the Virtu concentration
  risk from the correct 10-K passage with no omitted sentences, and the web
  background lists Robinhood's Rule 606 routing shares, the SEC's $45 million
  January 2025 settlement, and FINRA's March 2025 order with amounts. Not
  yet re-benchmarked.
- Production corpus re-embedded 2026-09-02 with `python -m fa.reembed --all
  --apply`: 275 filings, 46,638 chunks, all 49 Tier 2 citations re-linked,
  no failures. HOOD ingested (26 filings) at a user's request.
- No external cloud deployment was performed.
- The old `eval/results/benchmark.json` remains historical evidence only.

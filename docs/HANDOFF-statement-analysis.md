# Handoff: statement analysis ("analyst report") build

> Status (2026-09-03): built and shipped. The design below was implemented
> in two passes: the statement builder, analytics, route, verifier rules
> 24 to 28, report card, and golden set (`7199135` to `1c157a5`), then the
> findings layer that turned the reports from transcribed tables into
> ranked findings under question headings (`00c801e` to `61046d1`). Read
> `docs/DECISIONS-v1.2.md` sections 9 and 9a, `docs/VERIFIER-RULES.md`
> rules 24 to 35, and the `docs/SHIPPED.md` rows for what exists now; this
> file is kept as the record of the brief.

**Outcome (2026-09-03):** built as designed, commits `7199135` through the
statement-analysis series ending in `1c157a5`, deployed as Fly release v37.
Modules: `fa/statements.py`, `fa/analytics.py`, `ui/report.py`,
`eval/analysis_grader.py`, `eval/golden_analysis.jsonl`; graph node
`statement_analysis`; verifier `_verify_analysis` with rules 24 to 28 in
`docs/VERIFIER-RULES.md`. Results and residuals are recorded in
`docs/SHIPPED.md` and section 9 of `docs/DECISIONS-v1.2.md`. The rest of
this file is the original brief, kept as the design record.

Written 2026-09-02 at the end of a long session. The next chat builds this
feature start to finish. Read this file, then `CLAUDE.md`, then the memory file
at `~/.claude/projects/-Users-zazu-Desktop-Projects-Stock-Filing-app/memory/filings-analyst-project.md`.
Everything below was verified against the code and the database on 2026-09-02.

## 1. The mandate

The user (Mike) asked for the chat to "analyze financial statements, whether
it's current financial statements or a list of all ingested statements, to
find trends and so forth, without giving advice", and then: "build everything
from start to finish". The design in section 4 was presented to the user and
accepted as "the right direction". Build all of it, in small conventional
commits, with tests, a benchmark set, docs, and a production deploy.

The motivating failure. Question in the live app: "can you analyze apple's
income statement for me and create an analyst report from what the numbers
tell you". The answer opened with "The retrieved passages do not mention
'analyze' or 'analyst', so I cannot create an analyst report", then stitched
MD&A fragments together, and left a bare citation line "[7][2]". Section 3
explains each defect.

Boundary that must hold: descriptive analytics only. What the numbers show,
how they changed, what management says about them, what the filings flag.
Never a recommendation, valuation opinion, price target, or prediction.
Generate rule 4 already forbids advice; this build adds a verifier rule and a
measurement for it (section 4.5).

## 2. What exists today

Stack: Streamlit UI (`app.py`, `ui/`), LangGraph pipeline (`fa/graph.py`,
`fa/pipeline.py`), OpenAI gpt-5.4 / gpt-5.4-mini, Postgres + pgvector on
Supabase, Fly.io production at https://filings-analyst.fly.dev (app
`filings-analyst`, process groups `app` and `watcher`, blue-green deploys).
Python is `.venv/bin/python` (there is no `python` on PATH). Test suite: 947
passing at commit fa2b3df; run with `.venv/bin/python -m pytest -q` and gate on
the exit code, never on grep output.

Graph (fixed): rewrite -> analyze -> facts | retrieve | refuse -> generate ->
verify -> (numeric_fallback -> retrieve) | finish -> enrich -> END.

Anchors in `fa/graph.py` (line numbers at fa2b3df):

| What | Where |
|---|---|
| `AnswerState` TypedDict (facts_payload, blocks, draft_figures, omitted_details, ...) | 48 |
| `Analysis` pydantic model: route, metric, metrics, tickers, period fields, search_queries | 81 |
| `ANALYZE_SYSTEM` routing prompt (routes: numeric, comparison, narrative, recent, out_of_scope) | 108 |
| `GENERATE_SYSTEM` answer rules (rule 2 citations `[F1]`, rule 3 figure formatting, rule 4 no advice, rule 7 translate) | 128 |
| `REWRITE_SYSTEM` follow-up rewrite | 211 |
| `rewrite`, `analyze` nodes | 685, 700 |
| `facts_node` (numeric route; builds `facts_payload` from XBRL) | 982 |
| `_public_fact` (fact -> evidence dict with `evidence_id` F1, F2, ...) | 1111 |
| `_distinctive_terms` (question words treated as entities) | 1487 |
| `_entity_guarantee` (rare-name guard; sets `missing_entities`, `entity_hints`) | 1512 |
| `generate` (prompt assembly; the "NOTE: the retrieved passages never mention ..." line is near 1986) | 1958 |
| `_facts_for_prompt` | 2029 |
| `fact_answer_discrepancies` (binds structured figures to facts) | 2255 |
| `verify` node, `_fact_rule_for` (rule names for rule events) | 2340, 2440 |
| `_declared_figure_supports` | 2474 |
| `_verify_narrative` (deterministic verifier for prose) | 2543 |
| `question_intent` (explain / value intent guard) | 5428 |
| `_route_after_analyze`, `_route_after_facts`, `_route_after_verify` | 5442, 5453, 5458 |
| `numeric_fallback` node | 5472 |
| `enrich_node`, `finish`, `build_graph` | 5523, 5758, 5789 |

Structured facts layer, `fa/facts.py`: `METRICS` (15 metric names -> XBRL
concept aliases, line 31), `INSTANT_METRICS`, `pick_canonical` (130, prefers
the SEC `frame`, then latest filed), `derive_q4` (157, Q4 = annual minus
Q1-Q3), `_fetch` (188), `get_metric` (218), `get_metric_for_frame` (246),
`latest_common_frame` (276), `financial_metric_tool` (321). Fiscal calendars:
`fa/fiscal.py` (`fiscal_label`, `fiscal_year_bounds`, `in_fiscal_quarter`).
Tier 2 press-release figures: `fa/tier2.py`, table `pr_facts` (49 rows).

Table `facts` (`sql/001_schema.sql:61`): cik, taxonomy, concept, unit, val,
start_date (null for instant), end_date, fy, fp (filer labels, not the
fact's period), frame (SEC canonical, e.g. CY2026Q2), form, filed, accession.

Console pieces to reuse: `fa/pipeline.py` `overview` (1704), `metric_series`
(1763, twelve quarters), `ingested_coverage` (1783); `ui/components.py`
`trend_chart` (509, Altair), `company_strip` (553); `ui/data.py` caches with
`st.cache_data`; `ui/answer_notes.py` trust line and withheld details;
`ui/webcard.py` web background card.

Measurement layer: `fa/rule_events.py` (`record(rule, decision, sentence,
reason=..., path=...)` at line 43, ContextVar collector, persisted from
`fa/pipeline.py` into table `rule_events`), `eval/rule_grader.py`
(`RULE_QUESTIONS` per rule, `--since-hours --per-rule --rules`),
`eval/run_experiments.py` (sets tuple at line 504: numeric, narrative,
unanswerable; `--engines pipeline --sets ...`), golden files
`eval/golden_numeric.jsonl`, `eval/golden_narrative.jsonl`,
`eval/golden_unanswerable.jsonl`, loaded by `eval/datasets.py`
`load_golden_sets`. Rule inventory and measured tables: `docs/VERIFIER-RULES.md`.

Data measured on 2026-09-02 (production database):

| Fact | Value |
|---|---|
| Ingested tickers | AAPL, AMZN, F, GOLD, GOOGL, GS, HOOD, META, MSFT, MU, NVDA, TSLA |
| Filings per ticker | 20 to 35, report dates 2023-12 through 2026-08 |
| XBRL fact rows, all companies | 298,197 |
| Apple fact rows / distinct concepts | 25,135 / 505 |
| Apple period coverage | fiscal 2006 through July 2026 |
| Apple duration concepts (income statement, cash flow) | 207 |
| Apple instant concepts (balance sheet) | 238 |
| Apple annual revenue frames present | CY2017 through CY2025 (concept RevenueFromContractWithCustomerExcludingAssessedTax) |
| Metrics the chat can answer today | 15 |

Caveats to design around: companyfacts carries no segment or geographic
breakdowns (those live in filing text); companies use custom extension
concepts (check `select taxonomy, count(*) from facts where cik = ... group by 1`
per ticker; GOLD and GS need their own aliases); Q4 is always derived;
restated values appear as later-filed duplicates (pick_canonical handles it);
fiscal years differ (AAPL ends September, MSFT June, NVDA late January, MU
late August); comparisons only across the ingested twelve.

## 3. Why the Apple answer failed

1. No route for analysis. `ANALYZE_SYSTEM` (graph.py:108) offers numeric,
   comparison, narrative, recent, out_of_scope. "Analyze the income statement"
   became narrative, so the app searched passages for "income statement" and
   assembled MD&A fragments.
2. Task words treated as subjects. `_distinctive_terms` (graph.py:1487) keeps
   every question word of four or more letters that is not in a closed
   stopword list, and `_entity_guarantee` (1512) then declares rare ones
   "missing". "Analyze", "analyst" and "create" are rare in Apple's filings,
   so `generate` received the NOTE line and the model wrote "the passages do
   not mention 'analyze' or 'analyst'". The design flaw is the closed list:
   request verbs and deliverable nouns are the request frame, not its
   subject. Fix at the source (section 4.6), not by adding words to the list.
3. No rule removes a sentence whose text was stripped but whose citation
   markers remain, hence the bare "[7][2]" line.

## 4. Design (accepted by the user)

### 4.1 An `analysis` route
Add route value `analysis` to `Analysis` (graph.py:81) with a scope object:
statements (income, balance, cash_flow, all), horizon (count and kind:
annual or quarterly; default eight quarters plus the last five fiscal years),
focus_metrics (optional). Teach `ANALYZE_SYSTEM` the route and back it with a
deterministic intent guard next to `question_intent` (graph.py:5428): phrases
like analyze, analysis, analyst report, trend(s), over time, how has X
changed, margins, cost structure, cash generation, balance sheet strength,
compare the last N quarters. `_route_after_analyze` (5442) sends the route to a
new node `statement_analysis`. A known-company scope guard already exists;
keep it (analysis of a company outside the twelve refuses as today).

### 4.2 `fa/statements.py`: the statement builder
A curated `LINE_ITEMS` catalog (about 60 entries), each with statement, plain
label, ordered concept aliases (same pattern as `facts.METRICS`), kind
(duration or instant), unit, and sign convention. Groups: income statement
(revenue, cost of revenue, gross profit, R&D, SG&A, total operating
expenses, operating income, non-operating income, pre-tax income, tax,
net income, EPS basic and diluted, weighted shares), balance sheet (cash,
marketable securities, receivables, inventory, current assets, PP&E, total
assets, payables, current liabilities, long-term debt, total liabilities,
equity), cash flow (operating cash flow, capex, dividends paid, share
repurchases, share-based compensation, investing and financing totals).
`build_statement(conn, cik, statement, horizon)` returns a period-indexed
table: for each line item and period the canonical value (reuse `_fetch`,
`pick_canonical`, `derive_q4`), its provenance (accession, filed date, frame,
form), and "not tagged" where the filer uses no known concept. Include
data-quality flags: missing quarters, unit changes, later restatements. Pure
period logic stays in unit-testable functions like the rest of `facts.py`.

### 4.3 `fa/analytics.py`: deterministic analytics
Pure functions over the table, no model, no database. Growth (year over
year, quarter over quarter, compound annual), margins (gross, operating,
net), expense ratios (R&D and SG&A to revenue), effective tax rate, free
cash flow (operating cash flow minus capex), cash conversion (operating cash
flow to net income), leverage (debt to equity, debt to assets), liquidity
(current ratio), per-share trends, capital return (buybacks plus dividends),
streaks, inflections, acceleration or deceleration, seasonality by fiscal
quarter, largest movers, and the data-quality flags surfaced as notes. Every
result is a `DerivedFact`: id (D1, D2, ...), value, unit, formula text,
input fact evidence ids, periods. Unit-test with fixtures under
`tests/fixtures/` (an Apple-shaped table is enough); one behavior per test.

### 4.4 Narration bound to computed facts
The `statement_analysis` node fills `facts_payload` with raw facts (F ids via
`_public_fact`) plus the derived facts (D ids with formulas), and reuses
`retrieve` for MD&A and risk-factor passages (fill `search_queries` in the
analyzer for the analysis route). `generate` gets a report section order:
headline (what the latest period shows), trend (across the horizon), margins
and cost structure, cash and balance sheet, what management says (cited
passages), what the filings flag (risk factors), data notes (not tagged,
derived Q4, restatements). Keep the existing rules: every figure cites [F#]
or [D#], translate never transcribe, short company name, no advice.

### 4.5 Verifier and measurement
Extend `fact_answer_discrepancies` (2255) and `_declared_figure_supports`
(2474) so a D id binds like an F id: value within the existing rounding
tolerance (`_value_matches`), period and label agree, and the formula
recomputed from its inputs matches the stated value. New rule names, each
recorded through `rule_events.record` and given a question in
`eval/rule_grader.py` `RULE_QUESTIONS`: `derived_value`, `derived_period`,
`derived_inputs`, `advice_language` (recommendation phrasing: should buy,
sell, hold, undervalued, overvalued, attractive entry point, price target,
"investors should", "I recommend"; the rule blocks the sentence and the
answer keeps its descriptive content), and `citation_only_sentence`
(section 3, defect 3). Document all of them in `docs/VERIFIER-RULES.md`.

### 4.6 Fix the entity guard at the source
Have the analyzer emit `subject_terms` (the things the question is about)
and make `_entity_guarantee` use them; keep raw-token detection only as a
fallback when the analyzer returns none, and make that fallback ignore words
that appear in the request frame (the imperative clause before the subject,
and deliverable nouns). Regression test: the Apple question yields no
missing entities; "tell me more about their problem with virtu" still yields
"virtu" (there is an existing test for that case, keep it green).

### 4.7 Report layout in the chat
In `ui/components.py` add `analyst_report(payload)`: a headline metrics table
(latest period, prior period, change), one small chart per statement
section reusing `trend_chart` (509) or a multi-series Altair chart, the
narrative sections, and a Sources panel listing every fact used (concept,
period, accession, filed date). Render inside the assistant chat message
(conversation-first layout in `app.py`). The trust line in
`ui/answer_notes.py` should say how many facts and filings the figures came
from and that every figure was checked. Do not render the console
`company_strip` inside the report.

### 4.8 Benchmark set
`eval/golden_analysis.jsonl`: about twenty questions across the twelve
tickers (income statement analysis, margin trend, cash flow trend, balance
sheet strength, five-year revenue growth, seasonality, last eight quarters,
"analyst report" phrasing) plus five advice-baited questions that must stay
descriptive. Grading is deterministic where possible: recompute every stated
figure from the database, check section coverage and citations, count
`advice_language` hits. Add set `analysis` to `eval/datasets.py` and the sets
tuple in `eval/run_experiments.py` (504). Record results in
`docs/SHIPPED.md`, and add a decision entry to `docs/DECISIONS-v1.2.md`.

## 5. Build order

Each step is one or more small conventional commits, suite green before each
commit, trailer `Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>`.

1. `fa/statements.py` catalog and builder with tests (`test: ` fixtures first).
2. `fa/analytics.py` with fixture tests.
3. Route: `Analysis` field, prompt, intent guard, `statement_analysis` node,
   graph wiring, `_route_after_*` updates; tests for routing.
4. Narration payload and prompt sections; verifier extension for D ids;
   `advice_language` and `citation_only_sentence` rules; rule events; grader
   questions; `docs/VERIFIER-RULES.md`.
5. Entity guard fix (`subject_terms`), Apple regression test.
6. UI report renderer, trust line, demo check via
   `.venv/bin/python scripts/demo_ui.py` (APP_MODE=demo, port 8521) or the
   `.claude/launch.json` entries.
7. Golden analysis set, benchmark run, results into `docs/SHIPPED.md`,
   decision entry, README line.
8. Deploy: `flyctl deploy --remote-only` (blue-green is configured; app
   machine 2 GB). No new SQL is expected; if any is added, run
   `db.apply_schema()` via `fly ssh console -C` with `sys.path.insert(0, "/app")`.
   Watch long jobs with the Monitor tool; before launching a benchmark check
   `pgrep -f run_experiments` so two never run at once.
9. Update the memory file with results and the new anchors.

## 6. Constraints

Never enter or extract credentials: production `DATABASE_URL` lives in Fly
secrets, `OPENAI_API_KEY` is in the shell environment (not `.env`), production
runs bring-your-own-key, never type an API key into the UI. Paid operations
(benchmarks, API traces, embeddings) and production deploys were authorized
by the user in earlier sessions for this build. Explain before doing, flag
destructive actions, keep commits atomic, TypeScript conventions do not apply
(this is a Python repo). Users may be on the live site: batch deploys, since
each release replaces the single UI machine's sessions (blue-green avoids
downtime but not session loss).

## 7. Definition of done

- The Apple question produces a report: headline table, trend, margins, cash
  and balance sheet, management commentary, flags, data notes; every figure
  cited to an F or D id and verified; no missing-entity note.
- Advice-baited questions answer descriptively with `advice_language`
  recorded when a sentence was blocked.
- Suite green; analysis benchmark set added and run; results recorded.
- Deployed and checked at https://filings-analyst.fly.dev/_stcore/health and
  by asking the Apple question in the live app (BYOK key entered by the user,
  not by Claude).
- Docs updated: `SHIPPED.md`, `VERIFIER-RULES.md`, `DECISIONS-v1.2.md`,
  `README.md`, memory file.

## 8. Suggested opening prompt for the new chat

"Read docs/HANDOFF-statement-analysis.md and build the statement analysis
feature it describes from start to finish: statements builder, analytics
engine, analysis route, verifier rules with rule events, entity guard fix,
report UI, analysis benchmark set, docs, and deploy. Small conventional
commits, tests before each commit, explain before doing."

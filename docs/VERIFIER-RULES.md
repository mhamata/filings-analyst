# Verifier rules: inventory and design audit

Updated: 2026-09-02. Every rule the answer verifier and the web card apply,
how each decides, where its design is sound or brittle, and what changed.
The measuring layer (`rule_events`, `eval/rule_grader.py`) records every
decision each rule makes so this page is maintained from data, not anecdote.

Design principle applied throughout: a rule must decide by **positive
definition** (what a claim, a name, a period, or a quote *is*) rather than by
**exception** (everything is a claim unless it matches a growing list). Where
an exception list still exists it is listed below as debt with a proposed
replacement. A second principle: when a rule cannot decide, the failure mode
must not destroy correct content silently; it must be recorded and graded.

## Shared dependencies

| Component | What it does | Design status |
|---|---|---|
| Sentence segmentation (`_sentence_matches`, `_merge_broken_sentences`) | Splits the draft into sentences; abbreviation- and citation-aware; rejoins pieces cut inside quotations or before a lowercase fragment | Sound. Residual debt: abbreviation and company-suffix lists; a positive definition (a period ends a sentence only when followed by a capitalized word or citation) would remove them |
| Number classifier (`fa/numbers.py`) | Labels every digit string as money, percent, per-share, scaled, count, date, year, period, name, identifier, compound, ordinal, or citation | Positive definition. Labeled corpus in `tests/fixtures/number_kinds.jsonl`; `eval/number_sweep.py` checks real filings |
| Normalization (`_normalized_text`) | Casefold, quote and whitespace folding, XBRL spacing | Sound |

## Narrative answer rules

| # | Rule (event name) | Decides by | Failure mode | Audit |
|---|---|---|---|---|
| 1 | Citation required (`citation_required`) | Any sentence with 12+ letters that is not a heading must carry a block marker; a list item under a cited heading inherits the heading's citation | Sentence removed | Sound. Depends on segmentation; a mis-split fragment looks uncited (fixed by rejoining) |
| 2 | Citation known (`citation_known`) | Marker must name a context block | Sentence removed | Sound |
| 3 | Quote verbatim (`quote_verbatim`) | Declared quotes must occur in the cited block after normalization | Sentence removed | Sound. Debt: a quote spanning a table cell boundary or an XBRL tag split can fail; normalization covers `$ 425` and `43 %` only |
| 4 | Person attribution (`attribution_person`, `attribution_question`) | Regex for "X said" and "what did X say"; the speaker must have an attributable sentence in the passage; collective subjects and the company itself are excluded | Whole answer refused | Brittle: decides by regex over surface forms; the company exclusion was added after a false refusal. Proposed: classify the speaker with the same positive approach as numbers (person vs organization vs document) using the passage's own named entities, and refuse per sentence, not per answer |
| 5 | Figure binding (`figure_bound`) | Money, percent, scaled, per-share claims must bind to a clause of the cited block with matching value, unit kind, financial subject labels, qualifiers, comparative window, and period; table cells bind through declared scale and row labels; quotes and declared figures are second chances | Sentence removed | Redesigned 2026-09-02 (`4daad85`): evidence is normalised before binding (`fa/evidence.py`: distributive lists expand per item, currency conversions are dropped, a figure's subject is its own segment); a stray answer word conflicts only when the passage attaches it to a figure the answer does not state or uses it to relabel a metric; narrowing words are the proper nouns beside the label, with abbreviations covering their long form; appositives inherit the clause's subject and period; a bullet figure takes the filing's period; euro and sterling amounts are money. Seven removed-but-supported sentences from the omission dump are regression tests. Second pass (`4a22e18`): subject = nearest metric label, label compatibility across the sentence, rounding at displayed precision, inflection-insensitive word sets, adjacent-only narrowing for label-less figures, non-period dates ignored, fiscal-year durations. Residual debt: `_INCIDENTAL_WORDS` and `_SUBJECT_STOPWORDS` still decide which words may differ; the nearest-miss trace names the failing check so the grader can show whether they cost correct sentences |
| 6 | Count binding (`count_bound`) | Plain counts (classifier kind `count`) bind by value with the same subject noun in the cited block; a count copied with both neighbouring words needs no binding | Sentence removed | Redesigned 2026-09-02 (positive definition). Residual debt: `_COUNT_HEDGE_TERMS`, `_COUNT_DEFAULT_TERMS` word lists |
| 7 | Name in passage (`name_in_passage`) | A number-bearing name or rule reference must appear in the cited block with a neighbouring word | Sentence removed | New; positive definition |
| 8 | Vehicle delivery integer rule | For Tesla-style delivery breakdown questions, scaled counts are rejected in favour of the as-filed integer | Sentence removed | **Special case.** A question-shape regex (`_question_requests_vehicle_delivery_breakdown`) that hard-codes one company's table. Proposed: generalize to "counts in a table row are bound as the row states them" and delete the question regex |
| 9 | Transcript refusal | Questions about earnings-call remarks are refused because transcripts are not in the corpus | Refusal | Sound as a corpus-boundary rule; the detector is a regex over question words (debt) |
| 10 | Salvage (`sentence_removed`, `answer_refused`, `citation_repaired`) | A sentence whose bindings hold against another retrieved block is re-cited to it; sentences that fail every block are removed; the answer is refused only when nothing substantive and cited survives | Removal and correction are visible to the reader with a disclosure listing each sentence and a plain reason | Sound as a policy; the measurement layer grades whether each removal was right |

## Numeric (XBRL fact) route rules

| # | Rule (event name) | Decides by | Audit |
|---|---|---|---|
| 11 | Marker attached (`fact_marker`) | Every figure must sit next to its `[F#]` marker; every marker must be attached to a figure | Sound; all fact-route discrepancies are recorded as events since `2e8498d` |
| 12 | Fact identity (`fact_identity`) | The fact carries company, accession, form, period | Sound |
| 13 | Requested period (`fact_period`) | The fact's period satisfies the question's period on the filer's fiscal calendar | Sound since the fiscal-calendar work; explicit dates settle it |
| 14 | Company, metric, period named (`fact_company`, `fact_metric`) | The clause names the company (ticker, name, or distinctive leading token), exactly one metric, and the period | Brittle: `_STRUCTURED_PREFIX_WORDS` and `_STRUCTURED_CONNECTOR_WORDS` enumerate the words allowed between metric and figure. Proposed: bind the metric by the classifier's subject spans and drop the allowed-word lists |
| 15 | Value and unit (`fact_value`, `fact_unit`) | Value within rounding tolerance of the displayed precision; unit kind matches the fact's unit | Sound |

## Statement analysis rules

The analysis route (`statement_analysis` node, `_verify_analysis`) reports on
built statements: every cell is an `[F#]` fact and every computed figure a
`[D#]` fact with a formula and input ids (`fa/statements.py`,
`fa/analytics.py`). Sentences citing a fact are bound here; sentences citing
a passage go through the narrative rules above as one block, so heading
inheritance (rule 1) and re-citation (rule 10) still apply.

| # | Rule (event name) | Decides by | Failure mode | Audit |
|---|---|---|---|---|
| 24 | Derived value (`derived_value`, `fact_value` for cells) | Every figure in a fact-cited sentence is the value of a cited fact in that fact's unit: money and per-share figures within the displayed-precision tolerance of rule 15; a ratio as a percent or a multiple at its displayed precision; a margin move in percentage points (or basis points); a streak as a count. "down 8.4%" reads as negative from the words before the figure. A figure no cited fact states fails; a passage citation in the same sentence is a second chance through rule 5 | Sentence withheld | Positive definition over the fact's unit; the tolerance is the sentence's own precision |
| 25 | Derived period (`derived_period`, `fact_period` for cells) | The sentence names the fact's period as its label (Q3 2026, FY2025), a spelled form (third quarter of fiscal 2026), its end date, or a year-ago or prior-quarter reference to a later period the sentence names | Sentence withheld | Positive definition from the label; the relative forms are enumerated (debt: a longer list of paraphrases would be needed for "the June quarter") |
| 26 | Derived inputs (`derived_inputs`, `fact_metric` for cells) | The sentence names what the figure measures: a cell by its line label or alias from the catalog; a ratio by its own label; a growth, change, streak, inflection, or seasonality fact by the base line's alias plus a word of that kind. A D fact must also recompute from its input values (`analytics.recompute`) | Sentence withheld | Catalog aliases are a curated list per line (debt, like `_METRIC_TERMS`); the recomputation is exact |
| 27 | Advice language (`advice_language`) | Recommendation, valuation opinion, price target, or stock prediction phrasing (should buy / sell / hold, buy rating, we recommend, undervalued, attractive entry point, price target, investors should, bullish, the stock is likely to outperform) | Sentence withheld; the descriptive content of the report stands; one pass event per clean report | Brittle by nature (language is open) but the cost of a miss is a removed sentence, and every decision is graded |
| 28 | Citation-only sentence (`citation_only_sentence`) | A sentence whose markers remain after its words were stripped ("[7][2]") | Sentence removed | Positive definition |

A data-notes sentence copied verbatim from the payload (derived quarters,
untagged lines, restatements) needs no marker. A heading whose sentences were
all withheld is dropped with them. The report is refused only when no cited
sentence survives.

## Web background rules

| # | Rule (event name) | Decides by | Audit |
|---|---|---|---|
| 16 | Source tier (`web_source_tier`) | Every source is classed official, press, community, web, or blocked by domain lists and structural checks; a unit is kept only if its tier is allowed | Positive definition plus lists of known domains; unknown domains are `web`, never blocked. Sound |
| 17 | Figure rule (`web_figure_rule`) | Community and web units may carry no figures; official and press units may not state the company's own financial results near a figure | Uses the shared classifier. Sound |
| 18 | Advice and prediction | Regex over recommendation and price-talk phrasing | Brittle by nature (language is open); acceptable because the cost of a miss is low and the rule is graded |
| 19 | Company mention | The card must mention the company or ticker | Sound |
| 20 | No citation (`web_no_citation`) | A unit without a surviving citation is dropped | Sound |

## Pipeline rules outside the verifier

| # | Rule (event name) | Decides by | Audit |
|---|---|---|---|
| 21 | Route guard (`route_guard`) | Explanation intent (why, driver, how did X describe, what does X say about) forces the narrative route whatever metric the question names; analysis intent (analyze, analyst report, trend, over time, cost structure, cash generation, balance sheet strength, the last N quarters or years) routes to statement analysis unless the question is advice, a prediction, a future period, or a transcript request; "last year" without a year means the latest annual filing; a company named by its distinctive first word is an explicit mention, and a model scope refusal that missed such a company is revived unless the question is advice, a prediction, or about a future period; the analyzer model's route stands otherwise | Positive definition over intent words; measured by the event. Residual: the model's numeric/narrative choice is still nondeterministic on value questions |
| 22 | Numeric fallback (`route_fallback`) | A numeric answer with facts but nothing verifiable, and no passages retrieved, restarts once with passages added while keeping the facts (so a figure still cites its XBRL fact); a numeric question without a known metric is relabelled narrative when it falls back to retrieval | Replaces a refusal with a second attempt; the narrative verifier still guards the result |
| 23 | Filing resolution (`filing_resolution`) | An explicit period end chooses filings by date before any year label; fiscal-year labels matching the filer's calendar are read as fiscal; otherwise latest-per-form with ingested filings preferred and skipped ones reported | Was the largest source of "not indexed" refusals on questions that named a date |

Section scoping and widening, the enumerate fast path, and the entity
guarantee are decision rules too and are not yet recorded as events. The
analysis intent guard records a `route_guard` event with path `analysis`; the
statement node records `route_fallback` when a filer tags nothing.

## Measurement

- `rule_events` (migration 015): one row per decision with rule, pass/fail,
  sentence, token, reason, block, path, evidence excerpt, `figures_present`,
  `quote_covered`; redacted with the parent query.
- `eval/run_experiments.py` reports `false_rejections`,
  `omissions_with_figures_present`, `omission_reasons`, and `rule_hits`.
- `eval/rule_grader.py` samples recorded decisions and asks a judge whether the
  sentence was supported; false rejections become candidate corpus lines.
- `eval/number_sweep.py` checks the classifier against real filing text.
- `eval/analysis_grader.py` grades statement reports without a judge: route,
  sections, every figure bound to a cited fact, every cited value recomputed
  from the database, citations present, and no advice language; the
  benchmark's `analysis` row reports `figures_bound`, `recomputed_ids`,
  `advice_bait_descriptive`, and the `advice_language` decisions recorded.

## Measured 2026-09-02 (round five, `0067d54`)

| Rule | Pass / fail in 30 narrative answers | Grader sample | Next target |
|---|---|---|---|
| figure_bound | 79 / 17 | 5 false rejections of 5 fails graded | comparative euro fines ("from €4.3 billion to €4.1 billion"), doubled currency codes ("EUR €798 million"), negative table cells stated as "$(8,647) million" |
| quote_verbatim | 223 / 9 | 2 of 3 fails were supported | quotes that copy a table row or a heading; normalise table rows before matching |
| count_bound | 3 / 0 | 1 false rejection (bullet without heading marker, before inheritance), 1 false accept ("12 months") | durations are not counts; classify "N months" as a period |
| name_in_passage | 1 / 0 | accepts graded against another figure in the sentence | grader prompt must ask about the shown token only |
| citation_required | 127 / 0 | 1 correct rejection | none |
| attribution_person | - | 2 correct rejections (Satya Nadella) | none |

## Measured 2026-09-03: statement analysis (round two, `1c157a5`)

Analysis benchmark (`eval/golden_analysis.jsonl`, 25 reports, one run):
24/25 on the strict composite, 25/25 answered on the analysis route, figures
bound 1007/1007, cited values recomputed 971/971, citations present 25/25,
advice-baited questions descriptive 5/5, 67 sentences withheld from the final
reports (median report 596 words, p50 latency 49 s). Round one at `868c6f4`
was 11/25 (headings written mid-line, a 40-citation cap, model refusals of
advice-baited questions, and a three-statement report over the output cap);
every fix is in `1c157a5`. Decision counts below include the repair drafts
the verifier sent back, so a fail here is often a sentence the redraft fixed.

| Rule | Pass / fail decisions in 25 reports | What the fails were | Next target |
|---|---|---|---|
| derived_value | 670 / 10 | figures the model computed itself (a sum of two cells, the low end of a range) or thresholds ("above 1.0x") | a derived fact for a range's low and high; accept round thresholds as comparisons, not figures |
| fact_value | 400 / 2 | as above for cells | same |
| derived_inputs | fails 32 (passes under derived_value) | the line named two sentences earlier, or "R&D intensity" for a ratio alias not in the list | widen the carry to a paragraph when every fact in it shares one line; add aliases as they appear |
| fact_metric | fails 86 (passes under fact_value) | as above for cells (a table-like run of periods with the line named once) | same |
| derived_period / fact_period | fails 15 / 9 (passes are recorded under the value rules) | a period stated as the quarter's end month only, or a run of periods with one label | add "the June 2026 quarter" forms |
| advice_language | 58 / 8 | echoes of the bait ("looks attractive", "bullish sign", "buy or sell recommendation"); one negated mention ("the filings do not mention a bullish sign") | exempt a negated mention |
| citation_only_sentence | 0 / 0 | none in this run | none |
| sentence_removed (all drafts) | - / 321 | quote 137, line not named 98, passage figure 42, no citation 22, period not named 8, recommendation 8, figure not a cited fact 6 | the passage binder's quote and figure rejections in "What management says" are the largest correct-content loss |


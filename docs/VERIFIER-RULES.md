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
`fa/analytics.py`). Between the table and the prose sits `fa/findings.py`:
the analyst's questions asked of the numbers, returned as ranked findings
under a question frame (balance sheet strength, income statement, cash
flow, margins, growth, or all three), each with a deterministic claim whose
figures bind here. The model narrates the findings; the frame's questions
are the report's headings. Sentences citing a fact are bound here; sentences
citing a passage go through the narrative rules above as one block, so
heading inheritance (rule 1) and re-citation (rule 10) still apply.

Design revision (2026-09-03). The first report format graded 24 of 25 on
binding while every report read like a transcribed table: rules 25 and 26
required each figure sentence to name the fact's label and period, so the
sentences that paraphrased were removed and the model learned to copy
labels; sentences that interpreted the figures had no rule that admitted
them and were removed for lacking a citation. Rules 25 and 26 now bind by
marker and value and fail only on a contradiction; rules 29 to 35 admit
interpretation and turn style into repair notes that never remove a
sentence. Every decision is a rule event, so the grader watches the
lenient paths (`figure_named`, inherited periods, `interpretation`).

| # | Rule (event name) | Decides by | Failure mode | Audit |
|---|---|---|---|---|
| 24 | Derived value (`derived_value`, `fact_value` for cells) | Every figure in a fact-cited sentence is the value of a cited fact in that fact's unit: money and per-share figures within the displayed-precision tolerance of rule 15; a ratio as a percent or a multiple at its displayed precision; a margin move in percentage points (or basis points); a streak as a count. "down 8.4%" reads as negative from the words before the figure. A figure no cited fact states fails; a passage citation in the same sentence is a second chance through rule 5 | Sentence withheld | Positive definition over the fact's unit; the tolerance is the sentence's own precision |
| 25 | Derived period (`derived_period`, `fact_period` for cells) | A sentence that states a figure names the fact's period (its label Q3 2026 or FY2025, a spelled form, its end date, or a year-ago or prior-quarter reference to a later period the sentence names) *or inherits it*: the report's latest period when the sentence names no period at all, or a period an earlier verified sentence of the same paragraph named. A sentence that names some other period fails | Sentence withheld | Positive definition from the label; the inherited path is recorded as a pass event with reason "inherited from the paragraph" so its share is measured |
| 26 | Derived inputs (`derived_inputs`, `fact_metric` for cells) | The marker binds the figure to its fact and rule 24 binds the value, so the sentence may say what the figure measures in its own words. It fails only when the marker's own clause (the text from the previous marker to this one) names a *different* line or ratio from the evidence that no cited fact shares and that is not part of a cited fact's own longer name ("Revenue reached $62.4 billion [D304]" when D304 is cash and investments). A D fact must also recompute from its input values (`analytics.recompute`) | Sentence withheld | Conflict detection is a positive list (every evidence alias); a paraphrase that names nothing is recorded as a `figure_named` pass so the grader can ask whether the reader could tell what it measured |
| 27 | Advice language (`advice_language`) | Recommendation, valuation opinion, price target, or stock prediction phrasing (should buy / sell / hold, buy rating, we recommend, undervalued, attractive entry point, price target, investors should, bullish, the stock is likely to outperform) | Sentence withheld; the descriptive content of the report stands; one pass event per clean report | Brittle by nature (language is open) but the cost of a miss is a removed sentence, and every decision is graded |
| 28 | Citation-only sentence (`citation_only_sentence`) | A sentence whose markers remain after its words were stripped ("[7][2]") | Sentence removed | Positive definition |
| 29 | Figure named by paraphrase (`figure_named`) | Recorded, never enforced: a fact-cited sentence whose clause contains none of the fact's catalog names and no conflicting name (rule 26). Grader question: could the reader tell what the figure measures? | Pass event only | The measurement behind the paraphrase allowance |
| 30 | Interpretation (`interpretation`) | A sentence with no figure (by the number classifier), no quotation mark, and no attribution or forward-looking verb (says, attributes, according to, expects, guidance), at least twelve letters long, anchored in the analysis (it names a line or ratio from the evidence or uses the analyst's vocabulary: leverage, margin, cash, debt, growth, equity, coverage, liquidity, buybacks, tax, seasonal, mix, pricing...) is admitted when its paragraph (a section, since the JSON draft keeps headings but not paragraph breaks) holds at least one verified figure sentence or one cited passage sentence. "The company also sells watches" is not anchored and takes the passage path; "Management says leverage will fall" is an attribution and needs a citation | Sentence withheld when alone in its paragraph | Anchoring is a positive list (evidence names plus a vocabulary set); the cost of a false admission is one figure-free descriptive sentence, and every admission is a pass event the grader reads |
| 31 | Figure density (`figure_density`) | More than two figures in one fact-cited sentence, or more than twelve in one section (a section runs from one heading to the next, as the reader counts it) | Repair note ("split it, at most two figures per sentence"; "keep the section's four or five most telling figures"); a report still dense after its first rewrite gets a second, then stands as written | Style rules never remove sentences; measured as pass or fail per report |
| 32 | Attribution repeat (`attribution_repeat`) | A third sentence in the same section opening with an attribution ("Management says", "The company notes", "Apple reports"); two findings share a section, each with one attribution | Repair note ("attribute once, then continue") | Opener pattern is a positive list of reporting verbs |
| 33 | Label transcription (`label_transcription`) | A sentence that copies a computed fact's label into prose, with or without its period: "growth, year over year, Q3 2026 was", "trailing four quarters was", "compound annual growth rate, FY2021 to FY2025" | Repair note ("say what the figure measures in plain words") | The prompt describes facts value-first ("$128.9 billion [D362] = net income summed over the four quarters to Q3 2026") so there is nothing to copy; the rule catches what slips through |
| 34 | Exact values (`exact_values`) | More than one as-filed value in parentheses ("$109.4 billion ($109,417,000,000)") in the report | Repair note ("keep one, in the headline") | Positive pattern |
| 35 | Report length (`report_length`) | More than 850 words after markers are stripped | Repair note ("cut it below 700 by dropping the least telling figures, not the explanations"); a report still over the cap once its rewrites are spent loses whole trailing paragraphs from its longest sections (`_trim_report`), never a heading, a section's first paragraph, or the data notes | One rewrite, then a deterministic trim; every removed paragraph was a whole finding's narration |
| 36 | Repetition (`repetition`) | A sentence of the draft whose content words overlap a sentence of an earlier answer in the same session at token Jaccard 0.8 or more (`fa/session_memory.repeated`) | Repair note in a report ("refer back in a clause instead"); event only in prose; nothing is removed | The session digest travels with the checkpointed history; the threshold is measured by the conversation benchmark's novelty check |

A data-notes sentence copied verbatim from the payload (derived quarters,
untagged lines, restatements) needs no marker. A heading whose sentences were
all withheld is dropped with them. The report is refused only when no cited
sentence survives.

Model transport retry (`model_transport_retry`): a provider call that fails on the wire (connection error, read error, read timeout, provider overload) is retried once, visibly, with a fail event for the first attempt and a pass event when the retry succeeds; any other error, and a second wire failure, still fail the answer. A statement report's request timeout is 180 seconds (`ANALYSIS_REQUEST_TIMEOUT_SECONDS`) because its draft runs to several thousand tokens.

Filing resolution fallback (`filing_resolution`): an explicit period end resolves the filing that reports it; when the analyzer's form guess ("10-K" carried from an earlier turn) finds none, the resolution retries without the form filter, because the period is the stronger signal. A change question (`explain_change`) always reads either periodic report covering its later period.

Analytical review boundary: a review report's first data note states that it is not an audit and that a screen indicator is a statistical flag; the trust line repeats it; the Beneish cut-off is a cited constant fact; where the filer does not tag the screen's lines, a data note names them.

Peer comparison (`peer_comparison`): two or more companies named with comparison language and a statement topic (not a single metric's value) build each company's statements on disjoint id ranges; the multi-company rule that every fact sentence names its company applies to sentences that state figures.

Filing changes (`compare_filings`): a what-changed question about risk factors or the MD&A reads the two latest 10-Ks whole, diffs their headings by word overlap, and hands the generator the changed passages with a CHANGES DETECTED block; the counts in that block are for orientation and never stated, since no passage carries them.

Tables read from text (`extract_table`), revised 2026-09-03: header cells expanded across column spans ("2025 | 2025 | 2025 | Change | Change | Change | 2024 ...") collapse to one per column; a press-release table flattened to one line by a PDF conversion is read from its run of period labels (Q2-2026, 3Q-2025, FY25), one token per column, with basis-point and change columns yielding no period fact; a passage with rows but no header continues the previous passage's table, its rows cited to the passage that carries them; a table whose passage lost its "(in millions)" line takes the scale its filing's other tables state. The findings a table yields are a story in two-figure sentences (the largest lines and how they moved, the movers, the total with each line's share of it; for a non-GAAP table the adjusted figure against its GAAP counterpart and the recomputable gap between them, `signed_diff`), at most three per table and five per answer, and two tables that carry the same figure tell it once. Every cell fact carries its verbatim source text and cites the passage; a table fact has no XBRL concept, so its citation names the row.

Tables read from text, second revision (2026-09-03, `698d174` to `6f56e1f`): a table question reads its table whatever field the analyzer filled; a row read at the wrong width (its label swallowed figures) or repeated by overlapping passages is dropped; shares and per-share lines are not money lines; the adjusted row prefers adjusted EBITDA; a reconciliation table's story is the adjusted figure against GAAP, the gap, and the largest reconciling items; "(dollars in millions)", "(amounts in thousands)", and "In millions of USD" are scale lines; a note that repeats its header per year (Apple's segment note) is read as one table per year, so the prompt's marker beside a cell and the fact behind it agree; a row repeated inside one table yields one fact per cell.

Passage sentences of a report (`_verify_analysis` → `_verify_narrative`), revised 2026-09-03: the narrative verification of a report's passage sentences runs without the missing-entity verdict (a question's metric words such as "earnings-quality screen" are not names the corpus lacks), and the person-attribution guard, which exists for what a named executive said on a call the corpus lacks, never treats the auditor, the accounting firm by name, management, the board, the filing, a metric, a statement, or "the numbers" as a speaker. When the narrative verifier removes a passage sentence and its exact text is not found again, the sentence's opening words find the verifier's own reason (`_closest_removed`) instead of a generic one. An analytical review always reads the passage that describes the critical audit matter: the first review query names the description's headings, and when no retrieved block carries a description the describing passages are fetched lexically (`_auditor_guarantee`).

Refusals with a way forward (`_next_actions`, 2026-09-03): a verification failure or an evidence gap carries `ask_instead` actions built deterministically by `fa/clarify.py` from the question's own words (revenue mix, a share of revenue, a segment, a line's trend or driver, a filing's words) and the company's name, never from a model; the retry stays first. Revenue-mix questions (`tables.REVENUE_MIX_RE`) take the table path with retrieval aimed at the revenue note, and a label-only row between row blocks is a group label whose total row closes it.

Tables read from text (`extract_table`), first version: a segment or non-GAAP question retrieves the note or press release, reads its pipe-delimited tables deterministically (scale line, header rows, parentheses, dashes), and moves the answer onto the report path with one verbatim fact per cell and shares and growth as derived facts; a passage with no usable table leaves the prose path alone.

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

## Measured 2026-09-03: findings-layer reports (round three, `61046d1`)

Analysis benchmark (`eval/golden_analysis.jsonl`, 25 reports, one run):
21/25 answered (4 lost to OpenAI transport errors: SSL read errors and read
timeouts), figures bound 449/449, cited values recomputed 486/486, citations
25/25, no advice language, advice baits descriptive 4/5 (the fifth was a
transport failure). Reader checks: thesis 25/25, explained 25/25, plain
language 25/25 (transcription rate 0.0), exact values 25/25, ratio format
25/25, length 23/25, density 19/25, attribution 20/25, sections 20/25; all
reader checks 10/25 (the 15 misses: 4 transport failures, 6 density, 5
attribution, 2 length). Median report 605 words, p50 latency 47 s. For the
same checks the previous design's 25 reports scored 0/25 (thesis 3,
explained 2, attribution 2, density 1, transcription rate 0.118).

| Rule | Pass / fail decisions in the run | What the fails were | Next target |
|---|---|---|---|
| derived_value | 740 / 14 | figures the model computed itself or a rounding past the displayed precision | a derived fact for the arithmetic the model reaches for most (a difference of two amounts) |
| fact_value | 173 / 0 | none | none |
| derived_inputs / derived_period | 0 / 3 and 0 / 2 (passes are recorded under derived_value) | a figure called by another line's name; an older period with no context | none |
| figure_named | 16 / 0 | paraphrases recorded, never enforced | grader question: could the reader tell what the figure measured |
| interpretation | 60 / 0 | every figure-free sentence sat in a paragraph with verified evidence | none |
| figure_density | 19 / 95 | sections holding two findings plus management's account run past ten figures; sentences with three | the claims now carry two figures a sentence; if density persists, a per-finding paragraph break in the JSON draft |
| attribution_repeat | 37 / 12 | a third "Management says" opener in one section | a structured draft field for the attribution so one opener carries a section |
| label_transcription | 46 / 5 | a gap label copied with its period | none; the rate is 0.0 in the final answers |
| exact_values | 49 / 0 | none | none |
| report_length | 39 / 10 | drafts above 850 words; the rewrite brought most under | none |
| advice_language | 42 / 7 | echoes of the bait ("looks attractive", "a buy") | none |
| citation_only_sentence | 0 / 2 | two bare marker lines removed | none |
| sentence_removed (all drafts) | - / 86 | quote and passage-figure rejections on management sentences, the two naming conflicts, the two period misses | the passage binder's quote rejections |

## Measured 2026-09-03: expertise phases (round four, `e35ff04`)

Analysis benchmark (`eval/golden_analysis.jsonl`, now 31 questions: the 25
report questions plus six analytical-review questions), run on `e35ff04`
(analytical review and the returns/credit/allocation pack in; peers, filing
diffs, and table extraction landed after the run started): 18/31 pass all
checks against 10/25 in round three. Answered 30/31, binding 29/31, figures
bound 709/711, recomputed ids 765/765, citations 31/31, descriptive 31/31,
thesis 30/31, explained 31/31, attribution 31/31, plain language 31/31,
label transcription 0.4% of sentences, mean 749 words, p50 latency 54 s,
p95 75 s, no transport errors. The misses: density 7 (sections over twelve
figures), length 8 (reports over 850 words, five of them review reports),
sections 3, one report with two unbound figures and a headline off the
question, and the Alphabet review (critical audit matters plus the
earnings-quality screen) refused after verification withheld five
sentences: the model did not recognise the Beneish facts as the
"earnings-quality screen" the question named. Fixes shipped in `62754e4`:
density is judged per section as the reader judges it, a still-dense report
gets a second rewrite, an over-long report is trimmed deterministically
after its rewrites, the headline answers the question as asked, a
share-of-revenue question takes the margins frame, and the review names its
screen the way people ask for it.

## Measured 2026-09-03: edit-based repairs (round six, `cb7f96f`)

The 31 analysis questions on `cb7f96f`, where a repair returns only the
sentences it changes: 27/31 pass all checks, up from 21/31 on `219c914`
with no other change to the verifier or the prompt. Binding 31/31, figures
bound 639/639, recomputed ids 683/683, answered 31/31, thesis 30/31,
explained 31/31, attribution 31/31, density 30/31, length 30/31, sections
30/31, label transcription 0.3%, mean 728 words, p50 latency 44 s, total
cost $5.21 for the run ($0.17 a report, two to three passes each, at the
configured prices). The gain is the repair itself: a sentence that verified
stays verbatim instead of being redrafted with new risk. Edits that named no
sentence fell back to a full redraft in this run; `c86efff` and the commit
after it widen the matching (quote style, punctuation, a joined pair, a
paraphrase around the same figures).

## Measured 2026-09-03: what a question costs (`e86c5b6` to `cb7f96f`)

Every model call of three questions was recorded (model, input, cached
input, output, reasoning tokens) before and after the edit-based repair,
and the web background card's Responses API call was measured separately.
Reasoning tokens were zero throughout; prompt caching already covered about
ninety percent of a repair call's input. Prices are OpenAI's standard tier
as published on 2026-09-03 and now configured in the deployment (gpt-5.4
$2.50 in, $0.25 cached, $15.00 out per million; gpt-5.4-mini $0.75, $0.075,
$4.50; the web search tool $0.01 a call); until then every answer reported
a cost of none.

| Question | Before: calls, input (cached), output | After edit-based repairs | Cost after |
|---|---|---|---|
| Analysis report (Apple income statement) | 4 calls, 44k (26k), 10.3k out: three full drafts | 3 calls, 30k (26k), 4.4k out: one draft, one edit pass of 1.0k | $0.079 |
| Revenue-mix answer (Robinhood, table path) | 4 calls, 40k (23k), 5.1k out | 4 calls, 41k (23k), 4.9k out | $0.13 plus $0.10 for the web card |
| Numeric fact (Apple revenue FY2025) | 2 to 4 calls, 11k, 0.4k out | 2 calls, 2.8k, 0.2k out | $0.0065 |

Output tokens were about seventy percent of a report's cost; the edit pass
cut a report's output by fifty-eight percent. The web card on gpt-5.4 at
medium search depth cost $0.102 a card over the 30 narrative questions (3.8
searches, 21 s at the median), more than the answer under it. On
gpt-5.4-mini at low depth it cost $0.035 (2.3 searches, 10 s) with the
judge level or better on relevance (2.0 against 1.8) and readability (1.9
against 1.77) and slightly lower on framing (1.83 against 1.97) and source
breadth (3.7 against 4.7 distinct domains); the deployment now runs the card
there. The card's usage, which the graph's usage callbacks never saw, joins
the answer's usage and cost.

## Measured 2026-09-03: expertise phases (round five, `219c914`)

The same 31 questions on `219c914` (every fix above in, including the
per-year table split, the auditor's-matter guarantee, and the speaker
exemptions): 21/31 pass all checks, up from 18/31. Answered 31/31, binding
30/31, figures bound 670/672, recomputed ids 721/721, citations 31/31,
descriptive 31/31, thesis 31/31, explained 31/31, sections 30/31,
attribution 29/31, density 27/31, length 26/31, plain language 31/31, label
transcription 0.0%, mean 764 words, p50 latency 47 s, p95 73 s, one
transport retry, no errors. The Alphabet review now answers with the
auditor's loss-contingencies matter and the reason the screen was not
computed. The ten misses are style: five reports over 850 words (each
written as one paragraph per section, which the paragraph trim could not
shorten; a sentence-level trim follows in the next commit), four sections
over twelve figures after two rewrites, two sections with a third
"management says" opener, and one report whose headings did not follow the
frame.

Live smokes on `62754e4`'s predecessors: Amazon analytical review (days
sales outstanding 40 against 31 a year earlier, the auditor's uncertain tax
positions matter), Apple against Microsoft peer comparison, the Tesla
risk-factor diff (five new, two removed, four reworded headings), and the
Apple segment table; the Tesla non-GAAP question found the reconciliation
only after the flattened-table reader and the continuation join.

## Measured 2026-09-03: conversations (round three, `a8effd7`)

Conversation benchmark (`eval/golden_conversations.jsonl`, six three-turn
conversations asked under one session id): 5/6 pass; per turn, type 18/18
(the second turn of every conversation is a why-did-it-change question and
every one reached the `explain_change` bridge), compact 18/18, focused
18/18, novelty 17/18 (one turn restated four sentences of the earlier
answer), web-card novelty 18/18, answered 18/18; mean repeat share 1.9%,
p50 latency 40 s. Round one at `e9a6b05` was 2/6 with type 14/18: three
follow-ups reached the statement node as rewritten questions without the
user's cues and fell back to the full report, and one was refused as a
future period because "Q3 2026" was read on the calendar rather than
Apple's fiscal calendar; both fixed at the source.

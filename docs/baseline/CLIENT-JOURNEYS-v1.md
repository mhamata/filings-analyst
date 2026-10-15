# Client journeys v1

Written 2026-10-15 (UTC) by a Session 1 worker on branch `build/session-1`. This serves phase 0 exit clause "client journeys ... written down" (inventory `docs/baseline/phase0-eval-inventory.md`, clauses 2.1 to 2.4). Nothing was executed for this document: no browser run, no Playwright run, no database, network or model call.

**Client outcome.** Every intended audience has a written end-to-end research journey that the build and the benchmark can be checked against. Each step states whether it is planned, implemented, verified or deployed, and cites the evidence for that word.

**What this document is not.** It does not grade usefulness, does not measure time, and does not claim that any journey works on live issuer data. Six of the seven journeys are drafts that need user confirmation (see each journey's header).

## 1. How to read the status words

| Status | Meaning in this document | Evidence that must be cited |
|---|---|---|
| planned | Required by `docs/PRODUCT-GOAL.md` or `docs/goal-progress.json`, but no implementation evidence exists, or the capability matrix lists it as not built. | Goal line or goal-progress item, or the capability-matrix "remaining limit" text. |
| implemented | Code entrypoints exist per the capability matrix, but no Playwright scenario exercises this step; only unit or API tests, or nothing step-specific. | Capability-matrix row and its named test file. |
| verified | A named Playwright scenario in `web/e2e/` exercises the interface behaviour of this step. **All of these scenarios run on synthetic demo data** (`APP_MODE=demo`, fixtures in `fa/demo_data.py` for AAPL, AMZN, F, GOOGL, HOOD, META, MSFT, MU, NFLX, NVDA, TSLA). They show that the interface behaves as described. They do not show that research results are correct for a live issuer. | Spec file and scenario title exactly as listed in inventory Appendix A. |
| deployed | The behaviour has been checked on production. | A dated production check of that behaviour. |

**Where the "verified" evidence comes from.** The scenario titles below were taken from inventory Appendix A. The capability matrix (`docs/PROTOTYPE-CAPABILITY-MATRIX.md`, stage 34, 2026-09-08) records the full suite of 143 browser scenarios as passing; that report sits in `/tmp` and is not kept in the repository. CI runs Playwright on every push and pull request (inventory section 4.1). No run was made for this document. The next useful check is a local Playwright run on this branch's current commit.

**Why no step is marked deployed.** Production runs image `community-pass-20260911-465fa7b` (`docs/baseline/PRODUCTION-CUTOVER-CHECK-2026-10-15.md`). All 45 spec files cited here already existed at commit `465fa7b` (checked with `git cat-file` for this document). However, that production check covered only `GET /`, the health endpoints and OpenAPI; none of these journey behaviours was checked on production. So **0 steps are marked deployed**, and none may be described as deployed until a dated production check exists.

**What "live" means.** No journey has been replayed on live issuer data (inventory clause 2.5, which needs approval and spend). The two bounded institutional tasks (Gold.com, HPE) have frozen source packs and rubrics, but neither has been executed. HPE currently has zero indexed documents or passages (capability matrix, "Next independent client task").

**Phone variant.** "390px" means a 390 CSS-pixel viewport. The Playwright `mobile` project uses the Pixel 5 device profile (393 px) and runs only `mobile.spec.ts`. Every other phone check in the specs sets its viewport explicitly; the widths used are 390, 360 and 320 px. For each journey, the phone section names the steps that have an explicit 390px (or narrower) scenario and the steps that have none.

**Screen names.** These are the feature areas under `web/src/features/`, as named in the capability-matrix entrypoint column. They are not checked against visible UI labels, except where a scenario names them (for example the "Financials" tab).

### 1.1 Capability-matrix row identifiers

The matrix table runs from line 15 to line 41 of `docs/PROTOTYPE-CAPABILITY-MATRIX.md`, which is 27 rows. (The inventory says 25 rows; the line count gives 27.) Each row is cited here as `CM` plus its line number.

| ID | Matrix row (short) | ID | Matrix row (short) |
|---|---|---|---|
| CM15 | Find a company, watchlist, three panes | CM29 | News filters, 8-K events, Form 4 details |
| CM16 | Theme, keyboard, mobile switching, reset, keys | CM30 | Earnings calendar |
| CM17 | Ask, streaming, source chips, withheld answer | CM31 | Prior reported revenue/EPS, exact filing Brief |
| CM18 | Reader: exact filing, find, select, pin | CM32 | Economic calendar and neutral company filing mentions |
| CM19 | Search company/watchlist/indexed with filters | CM33 | Published economic readings, periods, revisions |
| CM20 | Annual risk-wording comparison | CM34 | Calendars → saved preparation → later publication → review |
| CM21 | Statements, quarterly/annual/TTM, cell sources, export | CM35 | App-open alert rules, reminders |
| CM22 | Nineteen metrics and watchlist medians | CM36 | Notes, pins, bookmarks, saved answers |
| CM23 | Segment tables and exact-table comparisons | CM37 | Investigations: question/thesis versions, supporting/challenging evidence |
| CM24 | Company-specific operating KPIs | CM38 | Exact economic originals, save and recovery |
| CM25 | Charts | CM39 | Verified Grid (four questions, up to five companies, CSV) |
| CM26 | Quote extras and market context | CM40 | Six report blueprints |
| CM27 | Valuation formulas, relative performance | CM41 | Print/PDF, cited copy, CSV, research memos |
| CM28 | Ownership, holders, dividends, repurchases | | |

### 1.2 Mandatory failure criteria (apply to every journey)

Any one of the following fails the journey, whatever else succeeds. They come from PRODUCT-GOAL line 179 ("Critical correctness") and `prospective_matrix.mandatory_acceptance` in `docs/research-benchmark/BASELINE-INVENTORY-2026-09-08.json`.

1. **Identity.** Wrong company, wrong CIK, ticker-based substitution, or loss of the contemporaneous filer name.
2. **Period.** Quarter, year-to-date, annual and trailing amounts confused; a derived quarter shown as directly reported; a point-in-time balance summed across quarters; a quarterly rate silently replaced by an annual rate ending on the same date.
3. **Unit.** Wrong scale or currency; percent confused with percentage points; rates confused with counts.
4. **Source location.** A citation that does not contain the claim, a source silently replaced by a newer document, or a missing dependency hidden.
5. **Arithmetic.** A calculation that does not reproduce at native precision from its stated inputs.

Every journey also fails on these goal-level conditions (PRODUCT-GOAL lines 17, 66, 96): a confident conclusion the evidence does not support; an unexplained missing value; an unnecessary refusal when supported evidence exists; "no matching passage found" turned into "the filing contains no such disclosure"; browsing that consumes a generated-answer request; and private work leaving the local workspace without the user's explicit action (mandatory acceptance item 8).

### 1.3 Benchmark task-ID sets

These come from `prospective_matrix.tasks` (100 tasks, all `prospective_unexecuted`, `source_pack_id` null). The matrix has only three audience labels: individual, institutional and advisor. Assigning the four other audiences to these tasks is a fit judgement made in this document. It does not give those audiences their own benchmark coverage.

| Set | Audience / workflow in the matrix | Task ids (complete) |
|---|---|---|
| S1 | individual / company_understanding (20) | `PROPOSED-AAPL-01`, `PROPOSED-AMZN-01`, `PROPOSED-F-01`, `PROPOSED-GOLD-01`, `PROPOSED-GOOGL-01`, `PROPOSED-GS-01`, `PROPOSED-HOOD-01`, `PROPOSED-META-01`, `PROPOSED-MSFT-01`, `PROPOSED-MU-01`, `PROPOSED-NVDA-01`, `PROPOSED-TSLA-01`, `PROPOSED-LULU-01`, `PROPOSED-HPE-01`, `PROPOSED-LOW-01`, `PROPOSED-HD-01`, `PROPOSED-JNJ-01`, `PROPOSED-JPM-01`, `PROPOSED-XOM-01`, `PROPOSED-DHI-01` |
| S2 | individual / calendar_and_durability, earnings event (10) | `PROPOSED-AAPL-05`, `PROPOSED-F-05`, `PROPOSED-GOOGL-05`, `PROPOSED-HOOD-05`, `PROPOSED-MSFT-05`, `PROPOSED-NVDA-05`, `PROPOSED-LULU-05`, `PROPOSED-LOW-05`, `PROPOSED-JNJ-05`, `PROPOSED-XOM-05` |
| S3 | institutional / historical_analysis (20) | `PROPOSED-AAPL-02`, `PROPOSED-AMZN-02`, `PROPOSED-F-02`, `PROPOSED-GOLD-02`, `PROPOSED-GOOGL-02`, `PROPOSED-GS-02`, `PROPOSED-HOOD-02`, `PROPOSED-META-02`, `PROPOSED-MSFT-02`, `PROPOSED-MU-02`, `PROPOSED-NVDA-02`, `PROPOSED-TSLA-02`, `PROPOSED-LULU-02`, `PROPOSED-HPE-02`, `PROPOSED-LOW-02`, `PROPOSED-HD-02`, `PROPOSED-JNJ-02`, `PROPOSED-JPM-02`, `PROPOSED-XOM-02`, `PROPOSED-DHI-02` |
| S4 | institutional / peer_and_thesis (20) | `PROPOSED-AAPL-04` (vs MSFT), `PROPOSED-AMZN-04` (vs GOOGL), `PROPOSED-F-04` (vs TSLA), `PROPOSED-GOLD-04` (vs XOM), `PROPOSED-GOOGL-04` (vs META), `PROPOSED-GS-04` (vs JPM), `PROPOSED-HOOD-04` (vs GS), `PROPOSED-META-04` (vs GOOGL), `PROPOSED-MSFT-04` (vs AMZN), `PROPOSED-MU-04` (vs NVDA), `PROPOSED-NVDA-04` (vs MU), `PROPOSED-TSLA-04` (vs F), `PROPOSED-LULU-04` (vs LOW), `PROPOSED-HPE-04` (vs MSFT), `PROPOSED-LOW-04` (vs HD), `PROPOSED-HD-04` (vs LOW), `PROPOSED-JNJ-04` (vs AAPL), `PROPOSED-JPM-04` (vs GS), `PROPOSED-XOM-04` (vs GOLD), `PROPOSED-DHI-04` (vs HD) |
| S5 | advisor / client_explanation (20) | `PROPOSED-AAPL-03`, `PROPOSED-AMZN-03`, `PROPOSED-F-03`, `PROPOSED-GOLD-03`, `PROPOSED-GOOGL-03`, `PROPOSED-GS-03`, `PROPOSED-HOOD-03`, `PROPOSED-META-03`, `PROPOSED-MSFT-03`, `PROPOSED-MU-03`, `PROPOSED-NVDA-03`, `PROPOSED-TSLA-03`, `PROPOSED-LULU-03`, `PROPOSED-HPE-03`, `PROPOSED-LOW-03`, `PROPOSED-HD-03`, `PROPOSED-JNJ-03`, `PROPOSED-JPM-03`, `PROPOSED-XOM-03`, `PROPOSED-DHI-03` |
| S6 | advisor / calendar_and_durability, economic event (10) | `PROPOSED-AMZN-05`, `PROPOSED-GOLD-05`, `PROPOSED-GS-05`, `PROPOSED-META-05`, `PROPOSED-MU-05`, `PROPOSED-TSLA-05`, `PROPOSED-HPE-05`, `PROPOSED-HD-05`, `PROPOSED-JPM-05`, `PROPOSED-DHI-05` |
| BS-GOLD | Bounded slice of `PROPOSED-GOLD-02` | `docs/research-benchmark/GOLD-CLIENT-TASK-2026-09-08.md` (source pack frozen, unexecuted) |
| BS-HPE | Bounded slice of `PROPOSED-HPE-02` | `docs/research-benchmark/HPE-CLIENT-TASK-2026-09-08.md` (source pack frozen, unexecuted, blocked by missing indexed prose) |

Of the 20 issuers, only AAPL, AMZN, F, GOOGL, HOOD, META, MSFT, MU, NVDA and TSLA have demo fixtures. GOLD, GS, LULU, HPE, LOW, HD, JNJ, JPM, XOM and DHI have **no** browser-scenario evidence of any kind.

---

## 2. Journey IN: individual investor (earnings-driven company understanding)

**Basis.** PRODUCT-GOAL lines 28 (audience row) and 150 to 154 (worked example). This journey follows the worked example closely, so it is not labelled draft. The user may still correct it.

**Who and starting situation.** A self-directed investor who follows a handful of watched companies and wants professional depth with inspectable sources. The company (in the worked example, a retailer; LULU and LOW are the retailer issuers in S2) is already on their watchlist. Earnings are coming up, and the investor wants to know whether improving profitability is sustainable.

**Trigger.** The company's upcoming earnings event appears on the earnings calendar.

| # | Step | Screens and sources | Status | Evidence |
|---|---|---|---|---|
| IN-1 | Open the earnings calendar scoped to the watchlist; read whether the event date is confirmed, estimated or has an unknown time. | Calendar. Issuer announcement or schedule source. | verified | `calendar.spec.ts` "earnings week navigation and economic filters use the demo calendar API"; `calendar-company-pages.spec.ts` "calendar company pages retain the exact last-company exhibit and empty scopes never expand earnings". CM30. |
| IN-2 | Open the company from the event and start a research action scoped to it without spending a question. | Calendar, Navigator. | verified | `calendar.spec.ts` "a saved event survives reload and a research action scopes the question to its company"; `research-workspaces.spec.ts` "command navigation and the mixed calendar preview open the intended view without charging". CM30, CM15. |
| IN-3 | Review prior reported revenue and EPS with fiscal context and streaks. | Reported earnings history. Prior earnings releases and periodic filings. | implemented | CM31 (`reported-earnings/ReportedEarningsHistory.tsx`; unit test `web/tests/reported-earnings.test.tsx`). No Playwright scenario covers the history panel. Matrix limit: dated retained acceptance spans five tickers only. |
| IN-4 | Open the exact prior filing Brief and its source filing. | Reader. Prior 10-Q/10-K. | verified | `filing-scope.spec.ts` "an older filing brief keeps its exact source after the console company changes"; `workspace-completion.spec.ts` "calendar risk-heading context reopens its exact prior annual filing". CM31. |
| IN-5 | Review statements by quarter, annual and trailing period; open a cell's source and the formula behind a trailing amount. | Financials, Evidence pane. XBRL facts and filed statements. | verified | `financial-completion.spec.ts` "demo balance and cash-flow statements show quarterly, annual and trailing source cells"; `source-history.spec.ts` "trailing statement amounts open their full source formula without using a question". CM21. |
| IN-6 | Save preparation questions (pricing, inventory, costs) against the event. | Calendar preparation, Research pane. | verified | `calendar-preparation.spec.ts` "${journey} preparation keeps two questions, explicit follow-through and original sources through browser loss" (journeys "confirmed earnings" and "estimated earnings"). CM34. |
| IN-7 | After publication, explicitly link the published release to the prepared event, open it in the Reader, find within it, and pin a passage. | Reader, Research pane. Earnings release (8-K exhibit) or 10-Q. | verified | `calendar-preparation.spec.ts` (explicit follow-through, as IN-6); `reader-placement.spec.ts` "the exact filing moves beside search and back without replacing the source or search"; `documents.spec.ts` "company notes and an evidence pin survive reload and reopen the saved source". CM34, CM18, CM36. Limit (CM34): the link is the user's judgement, not verified event matching. |
| IN-8 | Open the company metrics panel (margins, quarterly and TTM, year-over-year) and inspect each metric's source evidence. | Company metrics, Evidence pane. | verified | `alerts.spec.ts` "the company metrics panel preserves accessible sections and source evidence". CM22. |
| IN-9 | Ask which evidence supports or challenges the margin-improvement explanation; open each citation. | Ask/answer, Evidence pane. | verified | `ask.spec.ts` "asks a question and reads the demo answer card"; `evidence.spec.ts` "a citation chip opens the evidence pane and ] steps to the next citation". CM17. Limit: a canned demo answer only. Live answers need configured model access and the indexed corpus; answer quality is unmeasured. |
| IN-10 | Create an investigation with the question, a personal view, assumptions, supporting, challenging and context evidence, and unresolved questions; save V1. | Research pane → Investigations. | verified | `investigations.spec.ts` "two investigations per company retain and find the exact earlier update after source deletion, reload and phone export". CM37. |
| IN-11 | Export the memo as Markdown or print it with source references. | Research export, Print. | verified | `investigations.spec.ts` (phone export, as IN-10); `research-workspaces.spec.ts` "printing includes source references and allows the complete conversation to flow across pages". CM41. |
| IN-12 | While the app is open, an alert reports a new exact source for the watched company. | Alerts. SEC filing index. | verified | `alerts.spec.ts` "alerts establish a quiet baseline then save a new exact source without charging a question". CM35. |
| IN-13 | Review the new source and save an updated view (V2) without replacing V1; reopen V1. | Investigations. | verified | `investigations.spec.ts` "search inspects and exports the exact original draft before explicitly continuing an editor copy with later changes". CM37. |
| IN-14 | Back up the research to a file and restore it after browser loss. | Research transfer/recovery. | verified | `investigation-recovery.spec.ts` "a selected research-only backup survives browser loss with embedded source snapshots, old exact export and explicit continuation". CM37. |
| IN-15 | Be told about relevant new sources while the app is closed. | (none) | planned | Goal item 10 (partial; closed-app part not built). CM35 limit: "No closed-app scheduling/delivery". |
| IN-16 | Open the same research on another device or from a server backup. | (none) | planned | Goal item 7 next action ("define the cross-device durability and migration contract before claiming that service"); DECISIONS-v1.2, 2026-09-07 personal investigations ("does not establish account sync, a server backup ..."). |

**Deliverable.** A dated research memo: investigation V1, and V2 after new evidence, exported as Markdown. It carries the evidence, assumptions, contrary signals and unresolved questions (PRODUCT-GOAL line 154).

**Success criteria.**
1. Every figure in the memo opens the correct filing, issuer and period at its source location (line 150).
2. Company statements, calculated observations, AI interpretation and the investor's own view are kept and labelled separately (line 152).
3. V1 stays readable and exportable after V2 is saved (line 154).
4. Partial support is stated with a concrete next step rather than refused (line 17).
5. The investor finishes the cycle without developer help.

**Failure criteria.** The mandatory criteria in 1.2, plus:
- a quarterly margin replaced by a TTM margin;
- a Q4 derived from annual minus nine months shown as reported;
- V2 overwriting V1;
- an alert that implies monitoring while the app was closed.

**Desktop variant.** All steps, at 1440 px (the width most specs set).

**390px phone variant.** Expected phone use: check the calendar, read the release, review saved questions, read the memo.
- Explicit phone scenarios exist for:
  - IN-1: `calendar.spec.ts` "the calendar stays usable on a phone without overflowing the page", and the 390/320 loop in `calendar-company-pages.spec.ts` (company-page selector visible and reachable, no horizontal overflow).
  - IN-5 and IN-7: `documents.spec.ts` "the document reader and financial tables fit a phone viewport"; `reader-placement.spec.ts` "a phone can switch the same reader between its side pane and workbench".
  - IN-6: `calendar-preparation.spec.ts` sets 390.
  - IN-10 and IN-11: `investigations.spec.ts` phone export.
  - IN-14: `investigation-recovery.spec.ts` sets 390.
  - Pane switching: `mobile.spec.ts` "the bottom pane bar switches between navigator, workbench and evidence" (Pixel 5, 393 px).
- No phone scenario: IN-2, IN-3, IN-4, IN-8, IN-9, IN-12, IN-13.

---

## 3. Journey HF: hedge-fund analyst to portfolio-manager reviewer

> **Draft — needs user confirmation.** PRODUCT-GOAL gives this journey one sentence (line 156). Line 40 adds requirements (analyst-to-reviewer handoffs, opposing views, versioned briefs), line 23 gives the audience outcome, and line 177 names the journey. The steps below also draw on the two frozen institutional tasks.

**Who and starting situation.** A buy-side analyst covering a sector; the reviewer is the portfolio manager. The analyst has a working view on an issuer. The PM wants a source-backed brief with a recorded contrary view before the next catalyst.

**Trigger.** A quarter is filed with a large change. Examples: Gold.com, where quarterly revenue rose while quarterly operating cash flow fell; HPE, where the quarter is the first full one after the Juniper acquisition. The next earnings date is on the calendar.

| # | Step | Screens and sources | Status | Evidence |
|---|---|---|---|---|
| HF-1 | Open the company; inspect current and prior quarterly observations, unavailable values and the cash-flow input tree. | Financials, Evidence pane. XBRL facts; 10-Q statements. | verified | `financial-completion.spec.ts` "demo balance and cash-flow statements show quarterly, annual and trailing source cells". CM21. |
| HF-2 | Reproduce a quarter from year-to-date filings (nine months minus six months) and open each input's source. | Financials, Evidence pane. Current and prior 10-Q. | implemented | CM21 ("filed, derived and missing cells"). The Playwright evidence covers the formula of a trailing amount (`source-history.spec.ts` "trailing statement amounts open their full source formula without using a question"), not the year-to-date difference specifically. |
| HF-3 | Open the current 10-Q, prior 10-Q and annual 10-K in the Reader; find the MD&A explanation and the incorporated risk factors; keep both filings open while asking a wording question. | Reader, Search. | verified | `research-interactions.spec.ts` "literal source selection survives saved research and placement while a wording question keeps both exact filings"; `reader-placement.spec.ts` "the exact filing moves beside search and back without replacing the source or search". CM18. Live limit: HPE has zero indexed documents or passages. |
| HF-4 | Search the issuer's indexed filings with form and Item filters for terms (forward sales, synergies, segment realignment). | Search, Reader. | verified | `documents.spec.ts` "search opens exact filing passages and preserves the source when company context changes"; `search-scope.spec.ts` "changing the selected company or watchlist membership restarts search at page one with the submitted filters". CM19. Limit: indexed passages only; no match does not mean no disclosure. |
| HF-5 | Compare annual risk wording with the prior annual filing. | Changes, Reader comparison. | verified | `source-history.spec.ts` "reader comparison follows the selected annual filing and refuses a newer pair for the oldest source"; `research-workspaces.spec.ts` "risk changes preserve the exact prior filing when opening its source". CM20. |
| HF-6 | Inspect segment and KPI history and definitions across exact filing versions. | Disclosures. | verified | `disclosure-navigation.spec.ts` "historical disclosure values and comparison selections survive exact evidence visits"; `source-history.spec.ts` "historical disclosure cells reopen the selected filing version and exact source". CM23, CM24. Limit: eight observed period keys are not eight consecutive quarters. |
| HF-7 | Run the Analytical review or What changed blueprint. | Report. | verified | `financial-completion.spec.ts` "the ${blueprint.name} blueprint returns its promised report with source evidence" ("Analytical review", "What changed"). CM40. |
| HF-8 | Ask for supporting and challenging evidence; inspect the citations. | Ask/answer, Evidence pane. | verified | `ask.spec.ts` "asks a question and reads the demo answer card"; `evidence.spec.ts` "a citation chip opens the evidence pane and ] steps to the next citation". CM17. Demo answer only. |
| HF-9 | Create the named investigation (for example "Gold.com Q3 FY2026: earnings and cash conversion") with question, personal working view, assumptions, supporting, challenging and context evidence, and reconsideration triggers; save V1. | Investigations. | verified | `investigations.spec.ts` "two investigations per company retain and find the exact earlier update after source deletion, reload and phone export". CM37. |
| HF-10 | Make a declared change and save V2; reopen and export both V1 and V2. | Investigations, Research export. | verified | `investigations.spec.ts` "a changed saved record remains readable and exports its unavailable save status without replacing the retained update"; `investigation-recovery.spec.ts` "a genuine single-update Markdown export stays incomplete until its original parent is separately recovered". CM37, CM41. |
| HF-11 | Attach a follow-up question to the next earnings event (catalyst preparation). | Calendar preparation. | verified | `calendar-preparation.spec.ts` "${journey} preparation keeps two questions, explicit follow-through and original sources through browser loss" ("confirmed earnings", "estimated earnings"). CM34. |
| HF-12 | Hand the brief to the PM inside the product: exact-version review status, reviewer identity, a recorded contrary view from the reviewer, assigned follow-up. | (none) | planned | Goal item 9 (planned; next action: "Define one analyst-to-reviewer workflow, exact-version approval and access/attribution contract before implementing shared state"). DECISIONS-v1.2 sections "personal investigations and dated updates" and "portable investigation recovery" (both 2026-09-07): no reviewer approval, no authenticated authorship. |
| HF-13 | A later edit by the analyst creates a new version that needs fresh review (PRODUCT-GOAL line 40). | (none) | planned | Goal item 9. |

**Boundary: preparation artifact only (HF-12, HF-13).** Today the analyst can export V1 and V2 as Markdown (HF-10) or print (CM41). The PM reads that file outside Filings Analyst. Review comments, approval, the reviewer's contrary view and follow-up assignments live outside the product, and the product records none of them. Nothing in this journey may be described as an approval trail or a reviewed brief.

**Deliverable.** An analyst working memo with reproducible calculations and contrary evidence (the deliverable of S3 tasks), as V1/V2 exports. Bounded forms: BS-GOLD and BS-HPE. It is not an investment recommendation, and it is not material approved for distribution.

**Success criteria.**
1. All critical gates in the BS-GOLD or BS-HPE rubric pass, with at least 9/10 on the dimensions and usefulness judged independently. This threshold is predeclared; it has not been measured.
2. The PM can check every important claim from the export alone, without the originating conversation (PRODUCT-GOAL line 136).
3. The contrary evidence and the unresolved questions are present and sourced.

**Failure criteria.** The mandatory criteria in 1.2, plus:
- parent, consolidated or common-stockholder earnings substituted for one another;
- a nine-month or six-month amount called a quarter;
- management expectations (for example HPE's synergy objective) reported as realized;
- segment labels from before and after a realignment joined;
- an organic-growth claim the sources do not support;
- a missing Q2 or annual-risk dependency hidden;
- the A-Mark/Gold.com name or CIK 1591588 lost.

**Desktop variant.** All analyst steps at 1440 px.

**390px phone variant.** Expected phone use: the PM reading the exported memo; the analyst checking a source between meetings.
- Explicit phone scenarios exist for:
  - HF-3: `reader-placement.spec.ts` phone switching.
  - HF-6, narrative disclosures only: `narrative-disclosures.spec.ts` "filing-text metrics keep explicit bases, exact sources and historical selection on wide and phone views"; `microsoft-disclosures.spec.ts` phone exports.
  - HF-9 and HF-10: `investigations.spec.ts` phone export.
  - HF-11: `calendar-preparation.spec.ts` sets 390.
- No phone scenario: HF-1, HF-2, HF-4, HF-5, HF-7, HF-8. `disclosure-navigation.spec.ts` sets only 1440.

---

## 4. Journey AD: financial advisor client brief

> **Draft — needs user confirmation.** PRODUCT-GOAL gives this journey one sentence (line 156). Line 40 adds requirements (client-facing explanations derived from reviewed research; private working notes kept distinct), and line 177 names the journey.

**Who and starting situation.** A financial advisor or wealth manager with a client meeting coming up. A client has asked about a company's results (S5 tasks) or about a scheduled economic release (S6 tasks).

**Trigger.** A scheduled economic release (for example PPI or CPI), or a company's earnings release, that the advisor needs to explain.

| # | Step | Screens and sources | Status | Evidence |
|---|---|---|---|---|
| AD-1 | Find the scheduled release on the economic calendar, with its importance and its known or unknown Eastern time. | Calendar. Official schedule sources. | verified | `calendar.spec.ts` "earnings week navigation and economic filters use the demo calendar API". CM32. |
| AD-2 | Open the published reading with its reference period, units, seasonal-adjustment basis and revisions; open the publisher source. | Economic release history. BLS, BEA, Census, Federal Reserve, Michigan, DOL. | verified | `ppi-readings.spec.ts` "producer-price baskets and monthly versus annual changes stay distinct on wide and phone screens"; `michigan-readings.spec.ts` "sentiment index levels and publication precision remain clear on wide and phone screens"; `source-history.spec.ts` "published economic readings remain reachable when the schedule source fails". CM33. |
| AD-3 | See which client-relevant companies mention the topic in their filings (neutral mentions, no exposure score). | Economic mentions. Company filings. | implemented | CM32 (`economic-mentions`; unit test `web/tests/economic-mentions.test.tsx`). No Playwright scenario. Matrix limit: prototype exposure mappings are not measured sensitivity. |
| AD-4 | Open the company; compare the latest release with the prior comparable fiscal period; open cell sources. | Financials, Evidence pane. | verified | `financial-completion.spec.ts` "demo balance and cash-flow statements show quarterly, annual and trailing source cells"; `documents.spec.ts` "financial cells open evidence and export exact values with their source columns". CM21. |
| AD-5 | Read the exact release passage in the Reader and pin it. | Reader, Research pane. | verified | `reader-placement.spec.ts` "the exact filing moves beside search and back without replacing the source or search"; `documents.spec.ts` "company notes and an evidence pin survive reload and reopen the saved source". CM18, CM36. |
| AD-6 | Ask for a plain-language explanation with citations. An advice question (buy, sell or hold) is declined. | Ask/answer. | verified | `ask.spec.ts` "asks a question and reads the demo answer card"; `refusal.spec.ts` "an advice question is declined and the counter follows the contract". CM17. Demo answer only. |
| AD-7 | Save the explanation with its economic context as a personal investigation; unknown publication times stay unknown and revised counts stay in their original snapshots. | Investigations, economic originals. | verified | `economic-investigations.spec.ts` "an advisor's saved explanation keeps Michigan's unknown publication and employment's revised job counts in their original source snapshots". CM37, CM38. |
| AD-8 | Keep private working notes separate from source evidence in the saved record. | Investigations, Notes. | implemented | CM37 (personal view and assumption fields) and CM36 (whose next action still reads "keep private judgment and external bookmarks separate from filing evidence"). No scenario title asserts this separation. |
| AD-9 | Produce a client-facing brief from one reviewed research version, choosing which sections and sources go in and leaving private notes out. | (none) | planned | Goal item 8 (partial; next action: "Specify a reusable brief from one immutable research version, deliberate source/section inclusion and private-note exclusion"). CM40 limit: "No reusable advisor/committee deliverable with authorship and reviewed-version boundaries yet." |
| AD-10 | Compliance or supervisory review and approval of the exact brief version. | (none) | planned | Goal item 9. |
| AD-11 | Deliver the brief to the client (email, CRM, client portal). | (none) | planned | Goal item 12 (integrations "where client evidence justifies them"); CM41 limit ("Reviewed/shareable deliverables remain separate"). |
| AD-12 | Before or after the meeting, reopen the dated record of what was prepared. | Investigations. | verified | `investigations.spec.ts` "search inspects and exports the exact original draft before explicitly continuing an editor copy with later changes". CM37. |

**Boundary: preparation artifact only (AD-9 to AD-11).** What exists today is an export or print of a personal investigation. Per the Gold task rubric, that export also carries private fields. So the advisor must edit a copy outside the product before anything reaches a client. Filings Analyst does not check what reaches a client, does not record approval, and does not deliver anything.

**Deliverable.** "Draft client explanation for later human review; no external sharing or approval implied" (the deliverable of S5 tasks).

**Success criteria.**
1. Plain language throughout.
2. Printed results, calculations, uncertainty and private notes are separated (S5 prompt).
3. The economic reading's period, units and seasonal-adjustment basis are correct.
4. Any link between the company and the release comes from a filing mention or is labelled as analysis.
5. The exact exported version is preserved.

**Failure criteria.** The mandatory criteria in 1.2, plus:
- recommendation, valuation-opinion or price-target language (DECISIONS-v1.2 sections 6 and 9);
- private notes or another client's information in the client-facing text (PRODUCT-GOAL line 156);
- a monthly change confused with an annual change;
- an unknown publication time shown as known;
- a consensus figure or forecast presented as a reported value;
- an invented company exposure to the release.

**Desktop variant.** All steps at 1440 px.

**390px phone variant.** Expected phone use: an advisor reviewing the reading and the saved explanation just before or during a client meeting.
- Explicit phone scenarios exist for:
  - AD-1: `calendar.spec.ts`, three phone scenarios.
  - AD-2: `ppi-readings.spec.ts` and `michigan-readings.spec.ts` 390/320 loops; `census-readings.spec.ts` sets 390.
  - AD-4 and AD-5: `documents.spec.ts` "the document reader and financial tables fit a phone viewport"; `reader-placement.spec.ts` phone switching.
  - AD-7: `economic-investigations.spec.ts` sets 390 (phone reload); `research-reading-view.spec.ts` "verified file originals remain exact in the ${width}px ${colorScheme} reading view" (360 and 1440, light and dark).
  - AD-12: `investigations.spec.ts` phone export.
- No phone scenario: AD-3, AD-6, AD-8.

---

## 5. Journey AM: asset-manager investment-committee preparation

> **Draft — needs user confirmation.** PRODUCT-GOAL gives this journey one sentence (line 156: "reuse the analysis in a sector comparison or investment-committee review"). Line 25 gives the audience outcome; line 38 adds coverage universes and holdings with an as-of date; line 40 adds versioned investment-committee briefs; line 177 names the journey. The benchmark matrix has no asset-manager label.

**Who and starting situation.** An analyst or portfolio manager at an asset manager who maintains a coverage universe. Two candidates in one industry compete for a committee slot; S4 examples are LOW vs HD and MU vs NVDA. One of them may already be held.

**Trigger.** A scheduled investment-committee meeting.

| # | Step | Screens and sources | Status | Evidence |
|---|---|---|---|---|
| AM-1 | Add the candidates to the watchlist, used as a proxy for the coverage universe. | Symbol search, Navigator. | verified | `symbol-search.spec.ts` "keyboard ${activation} adds a watched company without changing company context"; `research-workspaces.spec.ts` "watchlist Add and keyboard help are reachable from visible controls". CM15. |
| AM-2 | Load a supplied holdings list with an as-of date, kept separate from the watchlist. | (none) | planned | PRODUCT-GOAL line 38. No capability-matrix row or test was found. |
| AM-3 | Read watchlist metric medians, with pending coverage shown explicitly. | Company metrics. | verified | `metric-watchlist.spec.ts` "all watched companies contribute once to sourced medians with explicit pending coverage and retry". CM22. |
| AM-4 | Compare candidates in the Grid (four fixed questions, up to five watched companies); open the evidence; export CSV. | Grid. | verified | `comparison-selection.spec.ts` "chosen Grid companies and statement display survive research navigation without changing the watchlist"; `research-workspaces.spec.ts` "grid values open company-specific evidence and the new workspaces fit a phone". CM39. Limit: fixed columns only; custom questions are not wired. |
| AM-5 | Run the Peer comparison blueprint; incompatible frames are declined. | Report. | verified | `financial-completion.spec.ts` "the ${blueprint.name} blueprint returns its promised report with source evidence" ("Peer comparison"). CM40. DECISIONS-v1.2 summary: incompatible comparisons are declined. |
| AM-6 | Inspect each candidate's statements, segments and KPIs with their sources. | Financials, Disclosures. | verified | `financial-completion.spec.ts` "demo balance and cash-flow statements show quarterly, annual and trailing source cells"; `disclosure-navigation.spec.ts` "historical disclosure values and comparison selections survive exact evidence visits". CM21, CM23. |
| AM-7 | Review valuation inputs with market inputs and filed inputs kept distinct (no price target). | Company metrics (valuation). | implemented | CM27 (`web/tests/company-metrics.test.tsx`, `tests/api/test_company_metrics_api.py`). No Playwright scenario. |
| AM-8 | Inspect price and peer-relative chart context. | Charts. | verified | `research-workspaces.spec.ts` "the chart supports inspection, comparison and fullscreen without attaching real filings to demo prices". CM25. |
| AM-9 | Reopen the existing thesis investigation for a held name, add challenging evidence, and save a new version without replacing the old one. | Investigations. | verified | `investigations.spec.ts` "search inspects and exports the exact original draft before explicitly continuing an editor copy with later changes". CM37. |
| AM-10 | Assemble one versioned committee paper with question, scope, findings, contrary evidence and limitations, using a template with authorship. | (none) | planned | Goal item 8 (partial; reusable brief not specified); CM40 limit (no committee deliverable with authorship or reviewed versions). |
| AM-11 | Assign analyst work and named coverage responsibilities. | (none) | planned | Goal item 9; PRODUCT-GOAL lines 40 and 126. |
| AM-12 | Committee review and approval of the exact version; a later edit needs fresh review. | (none) | planned | Goal item 9. |

**Boundary: preparation artifact only (AM-10 to AM-12).** Today the user puts the committee paper together outside the product from four pieces: a blueprint report (CM40), investigation exports (CM37), Grid CSV (CM39) and print (CM41). The product records no authorship, assignment, committee review or approval.

**Deliverable.** "Peer-comparison/thesis update with explicit comparable and noncomparable evidence" (the deliverable of S4 tasks), plus versioned candidate memos, assembled into a committee paper outside the product.

**Success criteria.**
1. Comparable and noncomparable evidence are separated explicitly.
2. Fiscal frames are aligned, or the misalignment is explained.
3. A reconsideration trigger is versioned.
4. A committee member can check the claims from the exported files.

**Failure criteria.** The mandatory criteria in 1.2, plus:
- different fiscal calendars or definitions compared without disclosure;
- the watchlist treated as actual holdings;
- portfolio exposure computed without holdings and pricing inputs (line 38);
- a valuation opinion or price target.

**Desktop variant.** All steps at 1440 px.

**390px phone variant.** Expected phone use: committee members reading the comparison.
- Explicit phone scenarios exist for:
  - AM-3: `metric-watchlist.spec.ts` 390/320 loop.
  - AM-4: `research-workspaces.spec.ts` "grid values open company-specific evidence and the new workspaces fit a phone"; `comparison-selection.spec.ts` sets 390.
  - AM-9: `investigations.spec.ts` phone export.
- No phone scenario: AM-1, AM-5, AM-6, AM-7, AM-8.

---

## 6. Journey RT: research team or independent research firm (repeatable sector review)

> **Draft — needs user confirmation.** PRODUCT-GOAL has no journey text for this audience. It has two audience-table rows: line 23 ("Hedge funds and investment research teams") and line 27 ("Independent analysts and research firms: repeat company and sector reviews, compare evidence consistently, and produce defensible reports with less manual assembly"). This draft follows line 27. Whether a research team inside a hedge fund should instead follow Journey HF is an open question.

**Who and starting situation.** A small research team or an independent analyst who publishes repeatable company and sector reviews. For example, a quarterly review covering LOW, HD and DHI.

**Trigger.** Reporting season for the covered sector.

| # | Step | Screens and sources | Status | Evidence |
|---|---|---|---|---|
| RT-1 | Track the sector's report dates on the calendar company pages for the watchlist or tracked pool. | Calendar. | verified | `calendar-company-pages.spec.ts` "calendar company pages retain the exact last-company exhibit and empty scopes never expand earnings". CM30. |
| RT-2 | For an issuer that is not yet covered, look it up, review the ingestion cost, and read partial results while it runs. | Company ingestion. SEC EDGAR. | verified | `company-ingestion.spec.ts` "lookup, cost review, pinned progress and partial result at ${width}px" (1440 and 320). No capability-matrix row; CM15 notes that searchable symbols are not indexed companies. Production ingestion needs spend approval. |
| RT-3 | Run the same statement report and blueprints for each issuer. | Financials, Report. | verified | `financial-completion.spec.ts` "the Financials ${statement.button.toLowerCase()} report action returns its own statement report" and the blueprint scenario; `report.spec.ts` "a statement analysis shows the headline table, a derived tag and charts"; `answer-reuse.spec.ts` "a completed report copies and saves its sources and survives ${clear} as personal research" ("new conversation", "reload"). CM40, CM36. |
| RT-4 | Export statement tables as CSV with source columns. | Financials export. | verified | `documents.spec.ts` "financial cells open evidence and export exact values with their source columns". CM21, CM41. |
| RT-5 | Compare disclosure tables across exact source versions and export the selected table. | Financials, Disclosures. | verified | `source-history.spec.ts` "filing tables compare exact source versions from the Financials workspace" and "financial research links reach historical disclosures and export the selected table". CM23. |
| RT-6 | Search the watchlist's indexed filings for a theme, with form and Item filters. | Search. | verified | `search-scope.spec.ts` "changing the selected company or watchlist membership restarts search at page one with the submitted filters". CM19. Limit: indexed passages only, not all of SEC. |
| RT-7 | Pin passages under different companies and find them again. | Research pane (Pins). | verified | `cross-company-pins.spec.ts` "a pin saved under another active company is discoverable and restores its exact sentence without a question". CM36. |
| RT-8 | Save one investigation per issuer, keeping the same structure by hand. | Investigations. | verified | `investigations.spec.ts` "two investigations per company retain and find the exact earlier update after source deletion, reload and phone export". CM37. |
| RT-9 | Reuse a saved investigation template across issuers. | (none) | planned | PRODUCT-GOAL line 40 ("reusable investigation templates"); goal item 8 (partial). No matrix row. |
| RT-10 | Keep a shared team library with named contributors and edit history. | (none) | planned | Goal item 9. |
| RT-11 | Produce the published report: print or PDF with source references, plus CSV appendices. | Print, CSV export. | verified | `research-workspaces.spec.ts` "printing includes source references and allows the complete conversation to flow across pages". CM41. Limit: native `.xlsx` is not implemented. |

**Boundary: preparation artifact only (RT-10).** Team sharing does not exist. Each team member's records are browser-local (DECISIONS-v1.2, 2026-09-07). The published report is assembled and distributed outside the product.

**Deliverable.** Per-issuer analyst memos with reproducible calculations (S3) and peer comparisons (S4), assembled outside the product into a sector review.

**Success criteria.**
1. The same method is applied to every issuer.
2. Every number can be reproduced from the export.
3. Definition differences are disclosed per issuer.

**Failure criteria.** The mandatory criteria in 1.2, plus:
- issuers with different fiscal year-ends compared as if their periods matched;
- a partial ingestion result presented as complete coverage;
- absence from search results presented as absence of disclosure.

**Desktop variant.** All steps at 1440 px.

**390px phone variant.** Expected phone use: checking a source or a pin, not producing the review.
- Explicit phone scenarios exist for:
  - RT-2: 320 px in `company-ingestion.spec.ts`.
  - RT-7: `cross-company-pins.spec.ts` sets 390.
  - RT-8: `investigations.spec.ts` phone export.
- No phone scenario: RT-1 (the 390/320 loop in `calendar-company-pages.spec.ts` covers layout only), RT-3, RT-4, RT-5, RT-6, RT-11.

---

## 7. Journey FO: family office (durable decision history)

> **Draft — needs user confirmation.** PRODUCT-GOAL has only an audience-table row (line 26: "Maintain durable research across watched public companies, preserve decision history, and share appropriately scoped findings with investment stakeholders"). BUILD-MANDATE line 26 is similar. There is no journey text.

**Who and starting situation.** Investment staff at a family office, or a principal, who keep research on watched public companies, some of them held. They must document why positions are held, and share a summary with family stakeholders.

**Trigger.** A quarterly holdings review, or a decision point (add, hold, trim) that needs a recorded rationale.

| # | Step | Screens and sources | Status | Evidence |
|---|---|---|---|---|
| FO-1 | Maintain the watchlist of watched companies. | Symbol search, Navigator. | verified | `symbol-search.spec.ts` "keyboard ${activation} adds a watched company without changing company context". CM15. |
| FO-2 | Record actual positions with an as-of date, separately from the watchlist. | (none) | planned | PRODUCT-GOAL line 38. No matrix row or test found. |
| FO-3 | Download watched companies' earnings dates into a personal calendar. | Calendar download. | verified | `activity.spec.ts` "calendar downloads contain a real importable event and a display reminder". CM35. Limit: imported reminders do not update automatically. |
| FO-4 | Review capital returns and holders, each with its exact source row. | Ownership. Proxy statements and filings. | verified | `financial-completion.spec.ts` "a summarized holder opens and focuses its exact printed source row". CM28. Limit: this is not a complete 13F census. |
| FO-5 | Review filed events and insider transactions, with external headlines kept separate. | Activity, Charts. 8-K, Form 4. | verified | `activity.spec.ts` "company activity keeps external headlines separate and opens exact filed events"; `workspace-completion.spec.ts` "insider chart events open exact transaction dates and complete filed details". CM29. |
| FO-6 | Check quote context (price, 52-week range, volume) with observation and retrieval times. | Market overview. | verified | `market-context.spec.ts` "quote details preserve the demo snapshot and its twenty-session volume calculation". CM26. Limit: unofficial market data, not a real-time entitlement. |
| FO-7 | Record the decision rationale as an investigation (thesis, assumptions, opposing evidence, reconsideration triggers) and save V1. | Investigations. | verified | `investigations.spec.ts` "two investigations per company retain and find the exact earlier update after source deletion, reload and phone export". CM37. |
| FO-8 | At the next review, reopen V1, add new evidence, and save V2 without changing V1. | Investigations. | verified | `investigations.spec.ts` "search inspects and exports the exact original draft before explicitly continuing an editor copy with later changes". CM37. |
| FO-9 | Back up the research and restore it after browser loss, including economic originals. | Research transfer/recovery. | verified | `investigation-recovery.spec.ts` "a selected research-only backup survives browser loss with embedded source snapshots, old exact export and explicit continuation"; `economicSourceRecovery.spec.ts` "a downloaded selected backup restores exact originals in another browser and survives reload at 360px". CM37, CM38. |
| FO-10 | Open the same records from another device or from a server backup. | (none) | planned | Goal item 7; DECISIONS-v1.2, 2026-09-07 portable recovery ("does not establish server backup, account synchronization ..."). |
| FO-11 | Share scoped findings with family stakeholders, with permissions and revocation. | (none) | planned | Goal item 9. |
| FO-12 | Monitor watched companies while the app is closed. | (none) | planned | Goal item 10. App-open alerts exist (`alerts.spec.ts`, see IN-12). |

**Boundary: preparation artifact only (FO-11, FO-12).** Today the user can export or print an investigation and share the file themselves. The product does not scope, track or revoke what is shared. Monitoring runs only while the app is open.

**Deliverable.** A dated decision record (investigation V1 and V2, plus a backup file) and a stakeholder summary prepared outside the product.

**Success criteria.**
1. Decision history can be rebuilt later from unchanged V1 records and their original sources.
2. The backup restores.
3. The stakeholder summary contains only what the user chose to include.

**Failure criteria.** The mandatory criteria in 1.2, plus:
- V1 rewritten by a later edit;
- the watchlist presented as holdings;
- private notes in the stakeholder summary;
- browser-local storage described as a backup or a shared record.

**Desktop variant.** All steps at 1440 px.

**390px phone variant.** Expected phone use: a principal reading the decision record.
- Explicit phone scenarios exist for:
  - FO-7 and FO-8: `investigations.spec.ts` phone export.
  - FO-9: `investigation-recovery.spec.ts` sets 390; `economicSourceRecovery.spec.ts` uses 360.
- No phone scenario: FO-1, FO-3, FO-4, FO-5, FO-6. Header reachability for FO-1 is covered by `mobile-header.spec.ts` "the ${width}px header keeps search and all phone actions reachable" (390, 320).

---

## 8. Journey CR: corporate research, strategy or investor relations (peer brief)

> **Draft — needs user confirmation.** PRODUCT-GOAL has only an audience-table row (line 29: "Investigate public peers and competitors, follow disclosures and market developments, and prepare evidence-backed internal briefs"). BUILD-MANDATE line 27 is similar. There is no journey text.

**Who and starting situation.** A corporate strategy or investor-relations analyst at a public company who tracks public peers. For example: an analyst at a home-improvement retailer tracking LOW and HD, or at a homebuilder tracking DHI. Executives want a competitor brief before their own company's earnings call.

**Trigger.** A peer files quarterly results or an annual report.

| # | Step | Screens and sources | Status | Evidence |
|---|---|---|---|---|
| CR-1 | Add peers to the watchlist and see their report dates (confirmed or estimated). | Navigator, Calendar. | verified | `calendar.spec.ts` "earnings week navigation and economic filters use the demo calendar API"; `calendar-company-pages.spec.ts` "calendar company pages retain the exact last-company exhibit and empty scopes never expand earnings". CM15, CM30. |
| CR-2 | Follow industry-relevant economic releases (housing starts, durable goods) with their units and dated sources. | Economic release history. Census. | verified | `census-readings.spec.ts` "housing and durable readings retain distinct units and dated sources on wide and phone screens". CM33. |
| CR-3 | Open the peer's newly filed 8-K items and the release in the Reader. | Activity, Reader. | verified | `activity.spec.ts` "company activity keeps external headlines separate and opens exact filed events"; `reader-placement.spec.ts` "the exact filing moves beside search and back without replacing the source or search". CM29, CM18. |
| CR-4 | Compare the peer's risk-factor wording with its prior annual filing. | Changes, Reader comparison. | verified | `source-history.spec.ts` "reader comparison follows the selected annual filing and refuses a newer pair for the oldest source"; `research-workspaces.spec.ts` "risk changes preserve the exact prior filing when opening its source". CM20. |
| CR-5 | Review the peer's segment and operating KPI disclosures, including filing-text metrics with explicit bases. | Disclosures. | verified | `narrative-disclosures.spec.ts` "filing-text metrics keep explicit bases, exact sources and historical selection on wide and phone views"; `disclosure-navigation.spec.ts` "historical disclosure values and comparison selections survive exact evidence visits". CM23, CM24. |
| CR-6 | Compare peers in the Grid and with the Peer comparison blueprint. | Grid, Report. | verified | `comparison-selection.spec.ts` "chosen Grid companies and statement display survive research navigation without changing the watchlist"; `financial-completion.spec.ts` "the ${blueprint.name} blueprint returns its promised report with source evidence" ("Peer comparison"). CM39, CM40. |
| CR-7 | Review peers' capital returns and holders. | Ownership. | verified | `financial-completion.spec.ts` "a summarized holder opens and focuses its exact printed source row". CM28. |
| CR-8 | Save an internal brief as an investigation, then export or print it. | Investigations, Print. | verified | `investigations.spec.ts` "two investigations per company retain and find the exact earlier update after source deletion, reload and phone export"; `research-workspaces.spec.ts` "printing includes source references and allows the complete conversation to flow across pages". CM37, CM41. |
| CR-9 | Add the company's own approved internal material alongside public peer evidence. | (none) | planned | Goal item 12 (planned); PRODUCT-GOAL line 34 (internal knowledge needs additional sources and acceptance criteria). |
| CR-10 | Share the brief internally, with access boundaries and edit history. | (none) | planned | Goal item 9. |

**Boundary: preparation artifact only (CR-9, CR-10).** The brief is a personal export. Internal sharing and any internal-data context happen outside the product.

**Deliverable.** An evidence-backed internal peer brief, exported and then distributed outside the product.

**Success criteria.**
1. Every peer figure has its exact source.
2. Fiscal-calendar and definition differences between the peers are disclosed.
3. Changes in disclosure wording are described as wording changes.

**Failure criteria.** The mandatory criteria in 1.2, plus:
- added risk wording presented as a proven new business risk (PRODUCT-GOAL line 104);
- peer KPIs compared as if their definitions were identical, without checking;
- external headlines treated as filing evidence (DECISIONS-v1.2 section 6).

**Desktop variant.** All steps at 1440 px.

**390px phone variant.** Expected phone use: an executive reading the brief; the analyst checking a release.
- Explicit phone scenarios exist for:
  - CR-1: `calendar.spec.ts` phone scenarios.
  - CR-2: `census-readings.spec.ts` sets 390.
  - CR-3: Reader only, via `reader-placement.spec.ts` phone switching.
  - CR-5: `narrative-disclosures.spec.ts` sets 390.
  - CR-6: Grid only, via `comparison-selection.spec.ts` sets 390.
  - CR-8: `investigations.spec.ts` phone export.
- No phone scenario: CR-4, CR-7, and the Activity part of CR-3.

---

## 9. Status totals

| Journey | Steps | verified | implemented | planned | deployed | Label |
|---|---:|---:|---:|---:|---:|---|
| IN individual investor | 16 | 13 | 1 | 2 | 0 | confirmed basis (worked example) |
| HF hedge-fund analyst to reviewer | 13 | 10 | 1 | 2 | 0 | draft, needs user confirmation |
| AD financial advisor client brief | 12 | 7 | 2 | 3 | 0 | draft, needs user confirmation |
| AM asset-manager committee preparation | 12 | 7 | 1 | 4 | 0 | draft, needs user confirmation |
| RT research team or research firm | 11 | 9 | 0 | 2 | 0 | draft, needs user confirmation |
| FO family office | 12 | 8 | 0 | 4 | 0 | draft, needs user confirmation |
| CR corporate research, strategy, IR | 10 | 8 | 0 | 2 | 0 | draft, needs user confirmation |
| **Total** | **86** | **62** | **5** | **19** | **0** | |

"Verified" here always means: verified locally, on synthetic demo data, as interface behaviour. No step is verified on live issuer data, and no step is verified on production.

## 10. Mapping table: journey step → capability-matrix row → e2e spec → benchmark task ids

**All e2e evidence in this table runs on synthetic demo data.** Benchmark ids are assigned by audience and workflow fit, using the sets in section 1.3. "none" means no benchmark task measures that step. That holds for every planned collaboration, approval and closed-app monitoring step, because the matrix allows institutional and advisor tasks to assess preparation artifacts only (`prospective_matrix.scope_boundaries`).

| Step | Capability-matrix row | e2e spec | Benchmark task ids |
|---|---|---|---|
| IN-1 | CM30 | `calendar.spec.ts`, `calendar-company-pages.spec.ts` | S2 |
| IN-2 | CM30, CM15 | `calendar.spec.ts`, `research-workspaces.spec.ts` | S2 |
| IN-3 | CM31 | none (unit test only) | S1, S2 |
| IN-4 | CM31 | `filing-scope.spec.ts`, `workspace-completion.spec.ts` | S1 |
| IN-5 | CM21 | `financial-completion.spec.ts`, `source-history.spec.ts` | S1 |
| IN-6 | CM34 | `calendar-preparation.spec.ts` | S2 |
| IN-7 | CM34, CM18, CM36 | `calendar-preparation.spec.ts`, `reader-placement.spec.ts`, `documents.spec.ts` | S1 (open two exact sources), S2 |
| IN-8 | CM22 | `alerts.spec.ts` (metrics panel scenario) | S1 |
| IN-9 | CM17 | `ask.spec.ts`, `evidence.spec.ts` | S1 |
| IN-10 | CM37 | `investigations.spec.ts` | S1 (save unresolved questions), S2 |
| IN-11 | CM41 | `investigations.spec.ts`, `research-workspaces.spec.ts` | S1, S2 |
| IN-12 | CM35 | `alerts.spec.ts` | none (app-open alerts are not a benchmark task) |
| IN-13 | CM37 | `investigations.spec.ts` | S2 (V1/V2) |
| IN-14 | CM37 | `investigation-recovery.spec.ts` | S2 (restore exported history) |
| IN-15 | none (CM35 limit) | none | none |
| IN-16 | none | none | none |
| HF-1 | CM21 | `financial-completion.spec.ts` | S3; BS-GOLD, BS-HPE |
| HF-2 | CM21 | none for year-to-date differences (`source-history.spec.ts` covers trailing formulas) | S3; BS-GOLD (nine-month and six-month cash), BS-HPE (nine-month minus six-month operating cash flow) |
| HF-3 | CM18 | `research-interactions.spec.ts`, `reader-placement.spec.ts` | S3; BS-GOLD, BS-HPE |
| HF-4 | CM19 | `documents.spec.ts`, `search-scope.spec.ts` | S3 |
| HF-5 | CM20 | `source-history.spec.ts`, `research-workspaces.spec.ts` | S3; BS-GOLD (annual risks), BS-HPE (annual and Q2 risks) |
| HF-6 | CM23, CM24 | `disclosure-navigation.spec.ts`, `source-history.spec.ts` | S3; BS-HPE (segment realignment) |
| HF-7 | CM40 | `financial-completion.spec.ts` | S3 |
| HF-8 | CM17 | `ask.spec.ts`, `evidence.spec.ts` | S3, S4 |
| HF-9 | CM37 | `investigations.spec.ts` | S3, S4; BS-GOLD, BS-HPE |
| HF-10 | CM37, CM41 | `investigations.spec.ts`, `investigation-recovery.spec.ts` | S4 (versioned reconsideration trigger); BS-GOLD (V1/V2) |
| HF-11 | CM34 | `calendar-preparation.spec.ts` | S2 (event preparation pattern; no institutional calendar task exists) |
| HF-12 | none (goal item 9) | none | none |
| HF-13 | none (goal item 9) | none | none |
| AD-1 | CM32 | `calendar.spec.ts` | S6 |
| AD-2 | CM33 | `ppi-readings.spec.ts`, `michigan-readings.spec.ts`, `source-history.spec.ts` | S6 |
| AD-3 | CM32 | none (unit test only) | S6 |
| AD-4 | CM21 | `financial-completion.spec.ts`, `documents.spec.ts` | S5 (latest release vs prior comparable period) |
| AD-5 | CM18, CM36 | `reader-placement.spec.ts`, `documents.spec.ts` | S5 |
| AD-6 | CM17 | `ask.spec.ts`, `refusal.spec.ts` | S5 |
| AD-7 | CM37, CM38 | `economic-investigations.spec.ts` | S6 |
| AD-8 | CM37, CM36 | none | S5 (separate private research notes) |
| AD-9 | CM40 limit (goal item 8) | none | S5 (draft only; "no external sharing or approval implied") |
| AD-10 | none (goal item 9) | none | none |
| AD-11 | none (goal item 12) | none | none |
| AD-12 | CM37 | `investigations.spec.ts` | S5 (exact export version), S6 (reopen V1/V2) |
| AM-1 | CM15 | `symbol-search.spec.ts`, `research-workspaces.spec.ts` | S4 |
| AM-2 | none | none | none |
| AM-3 | CM22 | `metric-watchlist.spec.ts` | S4 |
| AM-4 | CM39 | `comparison-selection.spec.ts`, `research-workspaces.spec.ts` | S4 |
| AM-5 | CM40 | `financial-completion.spec.ts` | S4 |
| AM-6 | CM21, CM23 | `financial-completion.spec.ts`, `disclosure-navigation.spec.ts` | S3, S4 |
| AM-7 | CM27 | none (unit and API tests only) | S4 |
| AM-8 | CM25 | `research-workspaces.spec.ts` | S4 |
| AM-9 | CM37 | `investigations.spec.ts` | S4 (thesis update) |
| AM-10 | CM40 limit (goal item 8) | none | none |
| AM-11 | none (goal item 9) | none | none |
| AM-12 | none (goal item 9) | none | none |
| RT-1 | CM30 | `calendar-company-pages.spec.ts` | S3 |
| RT-2 | none (CM15 note) | `company-ingestion.spec.ts` | S3 for issuers outside the demo fixtures |
| RT-3 | CM40, CM36 | `financial-completion.spec.ts`, `report.spec.ts`, `answer-reuse.spec.ts` | S3 |
| RT-4 | CM21, CM41 | `documents.spec.ts` | S3 (reproducible calculations) |
| RT-5 | CM23 | `source-history.spec.ts` | S3 |
| RT-6 | CM19 | `search-scope.spec.ts` | S3, S4 |
| RT-7 | CM36 | `cross-company-pins.spec.ts` | S4 |
| RT-8 | CM37 | `investigations.spec.ts` | S3 |
| RT-9 | none | none | none |
| RT-10 | none (goal item 9) | none | none |
| RT-11 | CM41 | `research-workspaces.spec.ts` | S3, S4 |
| FO-1 | CM15 | `symbol-search.spec.ts` | S1 |
| FO-2 | none | none | none |
| FO-3 | CM35 | `activity.spec.ts` | S2 |
| FO-4 | CM28 | `financial-completion.spec.ts` | S1 |
| FO-5 | CM29 | `activity.spec.ts`, `workspace-completion.spec.ts` | S1 |
| FO-6 | CM26 | `market-context.spec.ts` | none (market context is not a benchmark task) |
| FO-7 | CM37 | `investigations.spec.ts` | S1, S2, S6 |
| FO-8 | CM37 | `investigations.spec.ts` | S2, S6 (V1/V2) |
| FO-9 | CM37, CM38 | `investigation-recovery.spec.ts`, `economicSourceRecovery.spec.ts` | S2, S6 (restore exported history) |
| FO-10 | none (goal item 7) | none | none |
| FO-11 | none (goal item 9) | none | none |
| FO-12 | none (goal item 10) | none | none |
| CR-1 | CM15, CM30 | `calendar.spec.ts`, `calendar-company-pages.spec.ts` | S4: `PROPOSED-LOW-04`, `PROPOSED-HD-04`, `PROPOSED-DHI-04`, `PROPOSED-LULU-04` |
| CR-2 | CM33 | `census-readings.spec.ts` | none (no economic task names housing or durables; S6 is the nearest pattern) |
| CR-3 | CM29, CM18 | `activity.spec.ts`, `reader-placement.spec.ts` | S1 for the peer (`PROPOSED-HD-01`, `PROPOSED-LOW-01`, `PROPOSED-DHI-01`) |
| CR-4 | CM20 | `source-history.spec.ts`, `research-workspaces.spec.ts` | S3 for the peer |
| CR-5 | CM23, CM24 | `narrative-disclosures.spec.ts`, `disclosure-navigation.spec.ts` | S4 |
| CR-6 | CM39, CM40 | `comparison-selection.spec.ts`, `financial-completion.spec.ts` | S4: `PROPOSED-LOW-04`, `PROPOSED-HD-04`, `PROPOSED-DHI-04`, `PROPOSED-LULU-04` |
| CR-7 | CM28 | `financial-completion.spec.ts` | none |
| CR-8 | CM37, CM41 | `investigations.spec.ts`, `research-workspaces.spec.ts` | S4 |
| CR-9 | none (goal item 12) | none | none |
| CR-10 | none (goal item 9) | none | none |

**Coverage observations from this table.**
1. No benchmark task is written from the family-office, research-team or corporate perspective, and none distinguishes the asset manager from other institutional users.
2. No institutional task uses either calendar.
3. 38 of the 45 spec files are cited in the journey steps or phone variants above. The 7 not cited are `keys.spec.ts`, `keyboard-accessibility.spec.ts`, `economicSourceAssets.spec.ts`, `economicSourceRestoreReceipts.spec.ts`, `economicSourceSaveJournal.spec.ts`, `economicOriginalSources.spec.ts` and `economicSourceInitialJourney.spec.ts`. They cover key handling, accessibility, and the storage integrity and recovery of saved economic originals, which sit underneath steps AD-7 and FO-9 rather than forming a journey step themselves.

## 11. Open questions for the user

1. Do the six draft journeys (HF, AD, AM, RT, FO, CR) describe the clients you intend? In particular, should RT follow line 27 (independent research firms), as drafted, or the research team inside a hedge fund (line 23)?
2. Should "financially curious users" (PRODUCT-GOAL line 30) get their own journey, or share Journey IN? It was not in the requested list and is not drafted here.
3. Should the four audiences without matrix labels (asset manager, research team, family office, corporate) get their own benchmark tasks, or keep the fit-based mapping above (inventory clause 2.2)?
4. For AD-9, should a client brief exclude private notes by default in the export, before the broader item-8 deliverable work? Today the export carries private fields.
5. Which journey should get the first live-data replay once an authorised run is approved (inventory clause 2.5)? BS-GOLD is the only bounded task whose sources are already indexed. BS-HPE is blocked on indexing.

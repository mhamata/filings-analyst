# Filings Analyst: recovered full workspace build handoff

Recovered on September 7, 2026. This document reconstructs the unfinished handoff from the saved prototype, the implementation, project memory, and the original workflow record. It is a build map for completing the full app, including both calendars and every other prototype surface. It is not the missing original document, a completed implementation claim, or a production deployment approval.

The [updated product goal](PRODUCT-GOAL.md), written September 7 at the user's request, combines this full-workspace vision with AlphaSense-inspired connected research, durable research records, monitoring, and deliverables. The user clarified that hedge funds, financial advisors, asset managers, research teams, family offices, and individual investors are intended audiences; professional review and communication workflows are part of the core vision. Use it for product direction and prospective success criteria. This handoff remains the dated implementation and coverage record; existing operating/evidence constraints remain in force until specifically revised and verified.

The [standing build mandate](BUILD-MANDATE.md) records the user's subsequent instruction to pursue a trusted, useful portal that earns greater client value than AlphaSense. It defines the agent's client outcomes, quality standards, fair comparison requirements, and milestone completion criteria. Continue actual implementation from the checkpoints below.

The interactive design reference is [filings-analyst-web.html](prototype/filings-analyst-web.html). All of its prices, dates, financial figures, news, ownership data and filing passages are synthetic examples. Its `TODAY` constant is September 6, 2026. Preserve the design and interactions; use the existing financial engine and real source identities when implementing live behavior. Prototype function names below are stable search anchors; line numbers describe the saved September 7 version.

## 1. Recovery evidence and scope

The original `full-workspace-handoff` workflow survives locally at:

- `/Users/zazu/.claude/projects/-Users-zazu-Desktop-Projects-Stock-Filing-app/278de36b-68f1-4c70-8274-93549964ea96/workflows/wf_28ea5c2a-205.json`
- The adjacent `workflows/scripts/full-workspace-handoff-wf_28ea5c2a-205.js` contains the six-reader, critic, six-writer, assembler and two-reviewer plan.
- Project memory: `/Users/zazu/.claude/projects/-Users-zazu-Desktop-Projects-Stock-Filing-app/memory/filings-analyst-feature-map.md` and `filings-analyst-project.md`, especially the final September 7 entry.

The workflow's outer status says `completed`, but its logs report session-limit failures for the writers, assembler and reviewers. Its result contains `written: []`, `assembled: null` and `reviews: []`. The reader-name list is not evidence that all readers completed; the workbench reader also logged failure. On recovery, `docs/handoff-full/` was empty and this assembled document did not exist. Do not report an original completed draft or successful original review.

The latest project-memory instruction says the user wants **every prototype feature built**, including calendars, news/events/insiders, charts, reader, search, changes, financials, grid, company statistics and personal research tools. Earlier feature tiers describe a sequence, not permission to abandon those features. The present user has authorized continuing the build. Provider purchases, sending notifications to other people, paid benchmarks and production deployment are separate actions; no approval for them is established by the old workflow.

The workflow's prompts occasionally ask readers to investigate features the actual prototype does not contain, including earnings consensus/estimates and economic consensus. Use the saved prototype and feature memory to resolve this: **no consensus estimates or price targets by design**. A research prompt mentioning a provider does not establish a chosen or licensed provider.

## 2. Current architecture and baseline

This is an existing product with a working answer engine. Expand its workspace rather than rebuilding the engine.

| Layer | Existing implementation |
|---|---|
| Browser | `web/`: React 19, TypeScript, Vite 6, Zustand, TanStack Query, Recharts; Vitest and Playwright |
| HTTP | `api/`: FastAPI, uvicorn, typed JSON routes and streamed answers; production serves `web/dist` from the same origin |
| Filing engine | `fa/`: SEC ingestion, structured facts, retrieval, LangGraph answer runtime, deterministic analytics and verification |
| Storage | Postgres + pgvector; additive migrations under `sql/`; operator-only ingestion/watcher by default |
| Presentation | Pure Python answer copy and safety helpers under `fa/present/`; React renders returned structure |
| Deployment | Docker/Fly configuration already exists; deployment history is in `docs/PRODUCTION.md` |

Read `requirements.txt` and `web/package.json` before changing dependencies. Streamlit's old product shell has been retired; its development grading tool is a separate concern. `docs/HANDOFF-react-fastapi.md` starts with an old plan header, but its later build log, current source, README and shipped ledger show the migration completed. Do not restart migration phases based on that header.

Baseline at the beginning of this recovery, before the calendar continuation:

| Capability | Implementation status |
|---|---|
| Ask, streamed statuses, verified answer, separately streamed web background | Implemented; `web/src/features/chat/`, `api/routes/answers.py`, `api/services/answers.py` |
| Source chips, evidence pane, copy with citation, withheld explanations and feedback | Implemented; `features/evidence/`, `features/chat/`, `fa/present/` |
| Report blueprints | Implemented: income, balance, cash flow, analytical review, peer comparison, risk-factor changes; `features/report-tab/ReportTab.tsx` |
| Statement/report computation, bridges, peer analysis, risk diffs, filing table extraction | Existing engine capabilities; dedicated workspace screens are mostly absent |
| Symbol search, local watchlist, company metadata, filing/feed lists, metric cards/trends | Implemented; `features/console/`, `features/symbols/` |
| Delayed quote, close-price history, basic market stats/profile | Implemented; `api/services/market.py`, `features/console/MarketOverview.tsx` |
| Theme, density, keyboard help, BYOK, settings, mobile pane navigation | Implemented; extend existing behavior |
| Workbench tabs | `App.tsx` has Ask and Report; Search is disabled. `WorkTab` initially contains only `ask` and `report` |
| Calendar, Financials, Search, Changes, Grid, full Document and Chart screens | Prototype only at this baseline |
| Advanced company panels, personal notes/pins/alerts and actual exports | Full prototype behavior is not implemented; some underlying data or copy actions already exist |

Record subsequent increments in section 10 so this baseline remains a dated audit rather than an inaccurate assertion about later code.

## 3. Trust and data requirements

1. Preserve `demo`, `live` and prerequisite-aware `auto` modes in `api/runtime.py`. Synthetic fixtures belong only to a synthetic runtime. A live provider failure must be unavailable, never silently replaced with demo data.
2. A filed fact retains company/CIK, accession, form, fiscal period, duration, unit, metric and source cell identity. A passage retains its exact filing and chunk/span identity. Derived facts retain every input and formula. Missing data remains missing.
3. Delayed prices, news, economic releases and provider statistics are display context. They never enter the verified filing-answer corpus merely because a card or calendar shows them. A ratio combining a market price with filed figures must identify both sources and their observation times; it is not an entirely SEC-filed fact.
4. Draft answer text stays on the server until verified. Use the existing `POST /api/answers` flow for generated summaries and follow-up questions. Preserve status/progress/answer/background/done/error semantics, quota/refund behavior and cancellation policy in `docs/CONTRACT-answers-v1.md`.
5. A live earnings date is confirmed only when its source establishes confirmation. Expected dates need an explicit method and uncertainty; a copied prototype boolean is not confirmation. Economic date-only data must not acquire an invented release time, previous value or importance rating.
6. Every external-data response needs explicit source, observation/update time, synthetic status and availability. Missing, stale, partial and unavailable are distinct from zero or an empty successful schedule. Use the existing error envelope and availability conventions rather than inventing silent fallbacks.
7. No fabricated live account features: a browser reminder preference is not scheduled delivery. Notes/pins saved locally say so. Email/Slack delivery, cross-device accounts and server persistence require actual implementations.
8. Keep credentials out of URLs, logs, persisted application state and exports. Existing OpenAI BYOK stays in memory or opt-in tab session storage, sent in `X-OpenAI-Key` for the request only. Reuse safe-link validation and escape upstream text.
9. Do not port synthetic financial shortcuts as live formulas: `xseries()` invents D&A, EBITDA, liabilities and other numbers; `net_income / EPS` is a demo share-count proxy; synthetic segment allocation and ownership percentages are not extraction methods. Preserve actual fiscal calendars and the engine's reported/derived/withheld distinctions.

Current source candidates are not a provider commitment. SEC-backed features should reuse `fa/edgar_client.py`, its shared limiter/cache and existing local corpus. Calendar schedules can be integrated from authoritative company announcements and the agencies named in the prototype once their current access and terms are verified. The existing unofficial yfinance integration supplies display context, not proof of redistribution rights or service availability. News, expanded market data and ownership need source/access decisions before live claims. No new provider was researched or purchased during this document recovery.

## 4. Full feature checklist and prototype anchors

Current parity snapshot, September 7, 2026; this replaces the recovered baseline's unchecked inventory. **Complete locally** means the local workflow is implemented and verified, not that every external source or issuer is available. **Partial locally** means an identified interaction still needs implementation. **Partial live** means the workflow exists but the stated source coverage or extraction bounds remain material; missing evidence stays unavailable. **Deferred optional** identifies staged integrations or interactions that were not functioning requirements of the saved prototype. None of these statuses declares the full program, corpus recovery or deployment complete.

Paths beginning `features/` are under `web/src/`. Prototype line anchors refer to the frozen HTML.

| Status | Surface and implemented behavior | Prototype reference | Current implementation and remaining limit |
|---|---|---|---|
| Complete locally | Three-pane shell, command bar, Ask, theme/density, mobile pane switching and demo reset | Shell 338–474; `renderAll`, `setMobile`, `applyTheme` | `web/src/App.tsx`, `features/settings`, `state/`; 320/390px phone headers retain readable search and 44px controls. Appearance remains in Settings and keyboard shortcuts. Reset includes Financials/Grid choices and synthetic disclosure navigation, preserving live/shared research, credentials, quota and protected pending conversations. |
| Partial live | Ask, report cards, evidence, source navigation, refusals and separate web background | `renderAnswer`, `renderEvidence`, `ask`, 1992 onward | `features/chat`, `report`, `webcard`, `evidence`; live generation requires configured access and available indexed evidence. Demo responses are explicitly synthetic. |
| Complete locally | All six Report blueprints ask through the answer flow; latest completed report reopens for its verified company | `renderReportTab`, 1209 | `features/report-tab/ReportTab.tsx`, `fa/demo_data.py`; statement-specific reports, analytical review, two-company peer table and exact annual risk-heading comparison work in demo. Report retains the latest verified result for the selected company in the current conversation, with original request context identified when different. Explicitly saved answers retain full report data after clearing/reloading. Unknown companies/unsupported explicit periods cannot silently substitute another fixture. Live reports use the existing grounded pipeline. |
| Complete locally | Command palette actions for views, Items, disclosures, chart and export; numbered workbench shortcuts | `COMMANDS`, 2030; keyboard 2186–2198 | `features/symbols/commands.ts`, `lib/hotkeys.ts`; shortcuts cover the current nine workbench tabs. |
| Complete locally | Navigator Item shortcuts, mixed calendar preview, filing Open/Brief, watchlist overview/feed, cross-company pins, alerts and notes | `renderNav`, 1136; `renderAlertsNotes`, 1474 | `features/console/Navigator.tsx` and `features/research/SavedPinIndex.tsx`; ten saved pins per page with company filtering. Open saved source preserves the active company; the separate company-notes action changes it explicitly. Exact saved evidence is revalidated before opening, including concurrent deletion and unreadable-storage cases. Source coverage and on-demand Brief behavior remain disclosed. |
| Partial live | Narrow/wide Reader, exact filing/document/Item identity, anchors and cited highlights, Item search, sentence and passage ask/pin/copy and comparison navigation | `ITEM_TITLES`, 1556; `fullItem`, 1575; `documentHTML`, 1608; `openDoc`, 1627 | `features/documents`, `api/services/documents.py`; one Reader moves between side pane and workbench, retaining exact source and Find state. Literal Find searches the available whole Item and navigates original blocks across pages; newer page/source intent cancels an older jump. Sentence selection preserves literal text offsets and source identity, supports keyboard navigation, and reopens from saved pins across company changes. Cached complete documents and partial indexed-passage fallbacks remain distinct. |
| Partial live | Company/watchlist/all-indexed Search, form/Item filters, highlighted results and exact-source Open/Ask/Pin | `renderSearch`, 1178 | `features/documents/SearchTab.tsx`; safe literal highlights follow submitted terms/quoted phrases without modifying stored snippets or claiming synonym matches are literal. Searches the available local corpus, not every SEC filing or an unconnected external search service. |
| Partial live | Exact latest/prior annual identities, added/removed/reworded/unchanged heading counts, show unchanged, source quotes and follow-up questions | `renderChanges`, 1190; reader redline 1612 | `features/changes`, `ReaderComparison.tsx`, `fa/deltas.py`; bounded heading comparison is labelled as such, not a complete redline or proof that an underlying business risk appeared/disappeared. Grounded summaries and individual wording questions retain both exact filing identities, including added/removed rows and historical Reader comparisons. Missing or conflicting pair identities disable the question. |
| Partial live | Income/Balance/Cash flow, quarterly and annual+TTM, horizontal tables, cell evidence, derived/missing treatment, coverage, Report and CSV actions | `STMTS`, 1438; `renderFinancials`, 1450; `openFinCell`, 1463 | `features/financials`, `fa/statements.py`; all eleven demo companies share coherent books. Live cells require compatible tagged periods/units; unsupported EPS/share derivations stay missing. Filing tables opens source disclosures. The thirteenth checkpoint corrected issuer fiscal identity from source metadata: LULU Q2 FY2026 and NVIDIA Q2 FY2027 retain their different conventions, explicit questions enforce the requested period, and all 581 LULU cells preserve their complete numerical/source values. Unsupported fiscal identities remain exact-date labels. Statement, period and scale choices survive workbench/company changes; exact cell-source selections remain local to their company and view. |
| Partial live | Segment/KPI source history, Values/Share/Growth where supported, source drill-in and comparison matrix, native units, annual-only/discontinued examples; bounded Meta narrative observations | `segSeries`, 1631; `KPIS`, 1635; `renderSegments`, 1652 | `features/company-disclosures`; compare at most four exact filing tables and eight observed period keys. Versions and duration/instant bases stay separate: this does not promise eight consecutive quarters or inferred cross-filing restatements. Synthetic revenue groups close to shared books. Historical selections survive evidence visits and are revalidated. `api/services/disclosure_meta.py` adds monthly-average DAP and separately reported quarterly/annual ad-impression and price-per-ad YoY changes from indexed Meta primary periodic filings, with literal quotes, exact sources and CSV. Ambiguous or unsupported clauses stay unavailable; other issuers' narrative KPIs and normalized cross-version comparisons remain outside this slice. |
| Partial live | Nineteen metrics in six groups, Quarterly/TTM, YoY, sparklines, qualified watchlist ratio medians, definitions, evidence, flags and revenue-mix links | `METRICS`, 1311; `metricAt`, 1332; `renderMetrics`, 1376 | `features/company-metrics`; missing/incomparable filed inputs and incomplete peer populations are explained rather than substituted. Every other watched company is assessed in sequential batches of twenty with no total population cap. Medians use eligible raw values from unique verified issuers, retain exact sources and the 45-day fiscal-end rule, and expose pending/excluded peers and retry controls. Read timestamps remain separate from filing periods (checkpoint 20). Checkpoint 21 adds explicit compatible revenue-minus-cost gross-profit calculations, mixed-quarter TTM sums and financing-scope exclusions shared with Grid/Financials/Overview, preserving original statement cells. |
| Complete locally | Five chart styles, nine ranges, supported intervals, technical overlays/subpanes, compare, keyboard/crosshair inspection, log, filing/transaction markers, wide/fullscreen and compact Company chart | `RANGES`, 1825; indicators 1835–1840; `chartSVG`, 1848; toolbar 1906 | `features/charts`; shared settings, bounded OHLCV reads, explicit price adjustment, warm-up and source dates. Provider history and indexed event coverage constrain available intervals/markers. |
| Complete locally | Company sections and quote extras: observed/retrieved times, day/52-week range positions, prior-20-session average/relative volume, beta, dated short interest, earnings range and ex-dividend/after-hours context | `renderCompany`, 1113; `quoteStats`, 1938; `renderCompanyExtras`, 1956 | `features/console/MarketOverview.tsx`, market service; quote/statistics/history timestamps are distinct. Missing currency, session history, release confirmation or observation times remain unavailable/qualified. |
| Partial live | Source-aware valuation arithmetic, window returns and benchmark-relative percentage points | `valuationCite`, 1944; `performanceRows`, 1949 | `features/company-metrics/CompanyMetrics.tsx`; formulas retain price/filing inputs, currencies, dates and adjustment basis. Incompatible denominators or missing history are withheld; no targets or investment opinions. |
| Partial live | Disclosed beneficial-holder summary with literal classes/footnotes and exact-row jump; sourced authorization, dividends, repurchases and share-count change | `ownership`, 1955; extras 1969 | `features/ownership`, ownership services; available proxy tables and direct financial disclosures are supported. A complete ranked 13F census and aggregate institutional/insider percentages are not asserted from partial holdings; remaining authorization needs an explicit source. |
| Partial live | News/Events/Insiders panels, filters, dated publishers/source tiers, external bookmarks, Check against filings, actual 8-K Items and Form 4 transactions | `newsFor`, 1392; `ITEMS8K`, 1405; `renderCoPanel`, 1423 | `features/activity`; bounded provider metadata and available SEC sources. Article bodies are not scraped; headlines are external context, and awards/exercises are not relabelled purchases or sales. |
| Partial live | Earnings week/list views, tracked/watchlist selection, estimates/ranges and source-backed confirmations, reported history, fiscal/context periods and source/Brief actions | `EARN`, 1667; `earningsRows`, 1668; `renderCalendar`, 1701 | `features/calendar`, `reported-earnings`; the full saved watchlist and tracked pool are navigable in pages of at most twenty companies per request, not whole-market coverage. Schedule, reported history and mixed preview share the page; empty watchlists retain economic schedules without earnings reads. Reported dates require printed release wording; otherwise SEC filing dates remain separately labelled. Per-metric evidence, strict growth streaks and lazy added-heading wording context are implemented. |
| Partial live | Economic week/list and importance filters, known ET times, agency/source status, dated published readings and neutral filing mentions | `ECON`, 1674; `EXPOSURE`, 1697; `renderCalendar`, 1701 | Official BEA/BLS/Census/Fed schedules, BEA GDP/Income/PCE snapshots, BLS CPI, DOL initial-claims, BLS Employment Situation and Census Retail Sales PDF readings are connected. Employment binds monthly payroll jobs and unemployment levels to printed month/year, seasonal adjustment and same-release revised priors; only PDF transport outages permit a clearly degraded feed fallback. CPI preserves four printed changes with their SA/NSA bases, explicit reference month/year, embargo and same-release prior comparisons; its feed is now a degraded transport-only fallback with missing years/priors kept absent. DOL readings preserve exact week-ending dates and prior revisions; its schedule covers explicit dated holiday exceptions only, with no inferred regular Thursdays. Michigan's next-notice and ISM annual-table adapters are implemented; ISM fetching currently encounters a publisher verification page. Ambiguous schedule clocks stay unverified with all-day export. Retail retains combined nominal monthly sales in USD, printed changes, uncertainty and same-release priors; only the current PDF is fetched, with no HTML fallback. Treasury has a corroborated next refunding date with future time unverified. FOMC reads its official calendar and latest two published policy statements, retaining both target-range bounds, dated publication and separately sourced prior decision. Unsupported latest evidence is withheld; a missing or incompatible prior degrades only the comparison. No effective date, market rate or complete history is inferred. Census Housing Starts now retains the national annualized rate, printed monthly/yearly changes, revised prior and sampling margins; actual monthly counts remain a separate series. Durable Goods retains monthly new-order totals and printed changes for total orders and orders excluding transportation, with exact same-table revised priors and source qualifications. Both read only fixed current PDFs, require complete supported source identities and withhold unknown layouts. Michigan sentiment now reads the official current homepage's three headline index levels, six prior-month/year comparisons and six printed percentage changes. Publication date/time remain explicitly unknown, with separate retrieval time and source hash; the reference month has no invented observation boundaries. Preliminary/final stage is explicit, but no historical archive or preliminary-to-final change is reconstructed. PPI now supplies four exact final-demand and foods/energy/trade-services-exclusion rates, with separate monthly SA and annual NSA bases, two same-release monthly priors, preliminary flags and exact PDF evidence. It reads only the fixed current PDF; January archive proof is an offline regression. ISM Manufacturing/Services published readings remain missing. |
| Complete locally | Prev/Today/Next, next event, selected week, mixed preview, event jump and company switch | `mondayOf`, 1699; `calendarPreview`, 1724; handlers 2099–2103 | `features/calendar/CalendarTab.tsx`, `CalendarPreview.tsx`; published readings and reported earnings remain reachable independently of upcoming schedule outages. Company paging is separate from week navigation; preview jumps preserve the selected scope/page and focus the exact event. |
| Complete locally | Filing, risk-heading, watchlist-keyword and large insider-sale rule checks; source notices and calendar reminder downloads | `ALERT_DEFS`, 1473; reminder handler 2103 | `features/alerts`, `CalendarDownload.tsx`; checks establish a baseline and run while the app is open. Calendar files must be imported; their dates do not update automatically. |
| Complete locally | Per-company notes, source-bound pins, complete saved answers/reports and external headline bookmarks; reopen/remove/copy, save/conflict state and memo export | `renderAlertsNotes`, 1474; `addPin`, 1990; notes handler 2175 | `features/research`, activity bookmarks; browser-local records retain company, source and creation time, with cross-tab record protection. Completed answers copy with citations or save immutable report tables, chart values, notes and source dependencies. Saved sources reopen independently of the old conversation; ambiguous, incomplete or conflicting source graphs stay readable with navigation unavailable. Notes and headlines remain distinct from filing evidence. |
| Complete locally | Verified Grid with four source-backed columns, watchlist companies, filed/derived/heading cells, explicit withholding, evidence and CSV | `renderGrid`, 1202 | `features/grid`; choose up to five watched companies without changing the watchlist. Draft Apply/Cancel, intentional empty selection and removed-company reconciliation retain exact displayed/exported/source company identities. Choices survive workbench visits. Heading wording is not called a proven new risk; exports preserve source/formula context. |
| Partial live | Exact-accession Brief actions in Navigator and reported-earnings history | `filings`, 695; `briefFor`, 953; handlers `data-brief` | `features/documents/FilingQuestions.tsx`, answer scope validation; on-demand grounded requests preserve the selected filing, including its exhibits. Demo shows explicitly fictional source excerpts, not a generated real-company brief. |
| Complete locally | Conversation print/PDF with source references; financial/Grid/disclosure CSV and notes/pins memo export | Print CSS; `exportbtn`, 2143; `fincsv`, 2131; `gridcsv`, 2141 | Print/export helpers retain source metadata, formula dependencies, periods, units and missing states; CSV handles formula-like untrusted text. These are working exports rather than prototype toasts. |
| Deferred optional | Closed-app/server monitoring, email/Slack delivery, accounts/cross-device research and automatic reminder updates | Delivery note in `renderAlertsNotes`; staged contract §5.5 | No external delivery/account integration is claimed. These need actual destinations, persistence, scheduling and authorization. |
| Deferred optional | Durable precomputed briefs, custom Grid questions and other nonworking prototype extensions | `briefFor`, 953; Grid note 1207; staged contract §5.5 | Exact on-demand briefs and fixed Grid columns satisfy the implemented local workflows. Queued brief generation needs explicit spend/state controls; custom columns were not wired in the prototype. |

The full build remains active. Live corpus gaps, source-specific schedule/reading coverage and unresolved source access are not empty successful datasets. No paid corpus recovery, new paid provider, external notification delivery or deployment is implied by this checklist. Drawing tools, ATR/stochastic indicators, consensus forecasts and price targets are not missing prototype requirements. The prototype's fabricated aggregate ownership/exposure mappings and financial shortcuts must not be recreated as live claims.

## 5. Feature contracts and acceptance

The endpoint names in this section are **proposed additions**, not claims that routes already exist. Before implementing, reconcile them with any newer increment in section 10 and the generated OpenAPI file. Avoid parallel edits to shared `App.tsx`, schema, query, store and theme files without an assigned owner.

### 5.1 Calendars: first continuation

Create a Calendar workbench feature that reuses the watchlist and ticker state. Start with typed, deterministic demo schedules and a truthful live-unavailable response until live sources are connected. Keep the view available in live mode so its state explains availability rather than displaying synthetic rows.

Suggested service surface: `GET /api/calendar/earnings` with bounded `tickers`, `from`, `to`; `GET /api/calendar/economic` with bounded `from`, `to`. An equivalent bounded combined response is acceptable if it avoids duplicate queries. The backend owns synthetic mode and source provenance; the browser owns view selection and filters.

Common schedule metadata: `source`, `is_synthetic`, `availability`, `as_of`, `message`, explicit reference date for stable demo navigation, and rows. Earnings rows need a stable event ID, ticker/name, date, optional time, timezone, before/after/unknown session, fiscal period, confirmed/expected/reported status and optional source URL. Last reported revenue/EPS, growth streak and risk-change context must each retain their own evidence/period or remain absent. Economic rows need stable ID, date, nullable time/timezone, title, agency, importance plus attribution/method, nullable previous value and its reference period, source URL and topic. Exposure associations are not proof of sensitivity: the action should open or ask about the company's actual filing text.

Acceptance:

1. Both subviews render stable labeled synthetic examples in demo mode without keys, database, external calls or paid model use.
2. Watchlist/all-indexed and high-importance filters visibly change rows and respect an empty watchlist. Selected-company changes and Ask actions retain the correct company.
3. Prev/Today/Next/next-event crosses month/year boundaries correctly; timestamps use explicit timezones and date-only releases stay date-only. No events is distinct from unavailable.
4. Demo dates remain useful on future test dates; use the response's reference date or generate dates relative to an injected clock. Never silently re-label a static historical schedule as current live data.
5. Source/status labels cannot imply confirmation from absent evidence. Live provider absence/failure never invokes synthetic fixtures.
6. Do not activate a control labeled as scheduled delivery until delivery exists. A locally saved reminder preference must state its actual behavior. PDF/ICS/download or real notification delivery can be a later complete increment.
7. Stage richer context/brief links behind real evidence and brief availability. Do not manufacture “brief ready” for a filing without a brief.

### 5.2 Reader, search and changes

Build the reader next because search results, financial cells, calendar context, pins, changes and chart markers need a common source destination. Proposed metadata route: `GET /api/filings/{accession}`; Item content route: `GET /api/filings/{accession}/items/{item}` with bounded pagination. Return actual filing identity, ordered block IDs/text, Item labels, citation anchors and completeness/coverage. The prototype's fabricated whole Item is not the live source. If ingestion lacks a complete Item, explain partial coverage and provide a safe source link rather than claiming the whole Item is present.

Use exact accession and chunk/span identity from the originating citation; switching the console ticker must not replace the document with its latest 10-K. Preserve selected Item, highlight and position when moving between narrow/wide readers. Test a historical citation, absent Item, partial document, escaped HTML, keyboard navigation and return to pane.

Search should initially expose existing local retrieval/chunks under `GET /api/search`, with bounded query, ticker scope, forms, Items and pagination. Prototype search has scope/form/Item filters, not a date-filter UI. Date filters and remote EDGAR full-text search are possible later extensions, with their own explicit result provenance. Do not route ordinary passage browsing through a generated answer. Exact/lexical search can satisfy “no model in the loop”; embedding-backed hybrid search must accurately explain any embedding call and reuse current retrieval rather than reimplementing prototype synonyms as production semantics. Empty copy: “No passages match in this scope. Widen the scope or the form filter.” Test filter enforcement and cross-company source identity.

`fa/deltas.py` already supplies `latest_filings`, `section_chunks`, `headings_of`, `compare` and `detect(cik, section_labels, form="10-K")`. Expose a bounded changes response carrying both accessions and added/removed/reworded/unchanged heading or paragraph identities. Initial parity is latest two 10-K risk factors; other Items/forms can follow once supported. A generated explanatory summary uses the verified answer stream. If fewer than two comparable filings exist, explain that requirement instead of comparing unrelated forms/periods. Test unchanged-only results, unavailable prior filing, correct old/new source links and the summary's evidence.

### 5.3 Financials, metrics, segments and grid

Reuse `fa/statements.build_statements(conn, cik, statements, horizon=Horizon(), year_end_month=..., end_before=...)`, `LINE_ITEMS`, analytics and report contracts. Proposed `GET /api/companies/{ticker}/statements` takes a validated statement and horizon. Responses need period columns, line identities/units, cell values, provenance, derivation inputs and flags. Preserve period-compatible quarterly/FY/TTM arithmetic, annual-only data and reconstructed Q4/YTD distinctions. A ratio in TTM uses sums of compatible inputs, not the average of quarterly ratios. Stocks use period-end balances, never sums of balances. Test irregular fiscal years, missing cells, negative values, zero denominators, source identity and report action.

The 19 prototype metrics are revenue, net income, gross/operating/net margin, operating cash flow, free cash flow, FCF margin, cash conversion, capex/revenue, stock compensation/revenue, cash+securities, debt, net cash/debt, debt/TTM EBITDA, diluted EPS, diluted shares, repurchases+dividends and TTM ROE. Formula definitions live in `METRICS` and `metricAt`; use them as interface labels while retaining stronger existing engine semantics. For example, the prototype's ROE uses ending equity and its shares are inferred from income/EPS; the live engine/source must determine appropriate accounting inputs and disclose the chosen denominator. Do not describe inferred shares as reported outstanding shares. Keep absent gross profit absent. Comparisons must use compatible periods/units and show their included population.

Segments/KPIs require filing text/table extraction; companyfacts alone does not justify all dimensional disclosures. Reuse `fa/tables.parse_tables` and `extract`, preserve source cells across periods, and report classification changes rather than merging incompatible segment definitions. Values/share/growth need the matching total and prior-year segment. A dash may mean absent, annual-only or discontinued; show the actual reason instead of treating every missing value as discontinuation. The prototype includes distinct KPI families for HOOD, AAPL, MSFT, NVDA, TSLA, AMZN, META, GOOGL, F, MU and NFLX; those examples do not establish current real disclosures.

Grid parity begins with up to five indexed watchlist companies and four columns: latest revenue, gross margin, net cash/debt and newest risk factor. `fa/peers.peer_findings` and the verifier already supply useful ingredients. Cells must have value/evidence or an explicit withheld reason; differing fiscal dates remain visible. Custom questions introduce bounded multi-answer work and quotas, so use the existing runtime/job patterns. Acceptance includes a company without gross profit, no newly added risk, an empty watchlist and a source-preserving export. Do not assume the prototype's `risk.h` always exists.

### 5.4 Charts, statistics, valuation and ownership

Current market history returns close-only `{ts, price}` points. Candles need a new typed OHLCV response with timestamp, open/high/low/close, volume, exchange timezone, adjustment policy, provider, currency and freshness. Existing caching is 120 seconds for quotes/intraday history, 3,600 seconds for daily history, 1,800 seconds for statistics/profile. New intervals should be allowlisted and respect provider history limits; never fabricate missing candles or market sessions.

Prototype chart parity:

| Control | Specification |
|---|---|
| Types | Candles, OHLC bars, line, area, baseline |
| Ranges | 1D, 5D, 1M, 3M, 6M, YTD, 1Y, 5Y, MAX |
| Intervals | 5m/30m intraday and 1D/1W/1M where supported; validate combinations |
| Overlays | SMA 20/50/200, EMA 21, Bollinger 20 with 2 standard deviations, intraday VWAP |
| Subpanes | Volume with 20-period average, RSI 14, MACD 12/26/9 |
| Interactions | OHLC/change/volume/indicator crosshair readout, log scale, normalized peer comparison, K/Q/E/Form 4 markers, company-pane pop-out, workbench Chart and fullscreen with Escape |

Prototype formulas: SMA averages the last N closes; EMA uses alpha `2/(N+1)` and starts from the first close while suppressing initial values; Bollinger uses population standard deviation; RSI uses initial average gains/losses followed by Wilder smoothing; MACD is EMA12 minus EMA26 with EMA9 signal and their difference as histogram; VWAP sums `((high+low+close)/3)*volume` divided by volume and resets each trading date. The prototype zero-fills MACD warm-up values before the signal EMA. Treat that warm-up as a documented demo implementation detail to review, not a requirement to preserve an analytical defect. Test known series, warm-up, flat prices, no volume, splits/adjustments, missing sessions and nonpositive values in log mode. Any chart-library change needs a concrete compatibility/size/license assessment; this handoff does not select a new dependency.

Quote extras need open/previous close, day/52-week ranges, volume and 20-day average/relative volume, market cap, share count with definition, beta with methodology, short interest with observation date, next earnings, ex-dividend and genuine after-hours data. A provider's “live” internal field is not an exchange real-time entitlement.

Valuation arithmetic: P/E is price/TTM diluted EPS when meaningful; P/S is market cap/TTM revenue; EV is market cap+debt−cash/securities; EV/EBITDA uses compatible TTM EBITDA; FCF/dividend yields divide their TTM cash amounts by market cap; earnings yield is inverse P/E. Show formula/input provenance and incompatible/missing denominator states. The demo market cap uses an income/EPS proxy for shares: replace it with a sourced share definition and do not silently mix currencies, dates or units. Valuation cards remain descriptive display context and never authorize investment recommendations.

Performance is end/start−1 for one week, one/three months, YTD, one/five years; relative performance is the stock return minus benchmark return in percentage points. Align dates and adjustment conventions, and label price return versus total return. Ownership requires dated source records; do not sum overlapping 13F holdings into a falsely precise ownership percentage or invent buyback authorization from repurchase spending. Form 4 records need owner/role, date, transaction code, shares, price, acquired/disposed direction and accession; awards are not open-market purchases.

### 5.5 News, events, briefs and personal research

Retain the company News/Events/Insiders panel location. News has All/Company/Regulatory/Community filters, dated source-tier labels, safe article links, Pin and Check against filings. The last action asks a fresh grounded question; it must not insert a headline as evidence. Article fetching/redistribution requires an actual provider policy. EDGAR Events can reuse filings and parsed 8-K Items: 2.02 results, 9.01 statements/exhibits, 5.02 directors/officers, 1.01 material agreement, 7.01 Regulation FD, 8.01 other events and 5.07 shareholder votes. Display actual event data and filing accessions.

Filing briefs are keyed by exact accession, corpus/content version and verified generation state. Generate only within existing bounded work/spend rules. Opening a historical filing's brief must not show a latest-quarter answer. A durable precomputed brief at ingestion needs queued/completed/failed states and invalidation; an explicit on-demand brief may be the first complete behavior. No “brief ready” badge until a verified brief exists.

Notes/pins can begin in a versioned browser-local store without an account backend. Notes key by ticker and save time; pins retain excerpt, source/citation identity, accession and creation time. The prototype keeps at most 20 pins; if keeping a cap, make its behavior clear instead of silently deleting research. Reopening must retain the original document and company, even after a ticker change. Notes are user content, not filing evidence.

Prototype alert rules are new filing for console company, risk-factor changes in a new 10-K, keyword on watchlist and insider sale above $1M. A price-move alert appeared in a workflow prompt but is not an existing prototype rule. Browser toggles alone do not implement monitoring. Later server evaluation can use the operator watcher and filing events with deduplication, per-user rules, timezone-aware delivery, retries and explicit delivery state. External message delivery requires the user's authorization and actual account/destination configuration.

Exports must preserve citation metadata, safe source hyperlinks, units, periods and withheld/missing states. Conversation PDF should include footnotes and print-safe charts; table CSV/Excel needs durable source columns or hyperlinks and spreadsheet-formula injection handling for untrusted text. Prototype export toasts are not export functionality. Notes/pins memo exports distinguish user commentary from quoted evidence.

## 6. Implementation conventions

- Routes stay thin in `api/routes/`; reusable reads live in `api/services/`; core filing computation stays in `fa/`. Register additions in `api/main.py` and define Pydantic outputs in `api/schemas.py`.
- Use `api.cache.cached` for bounded TTL/single-flight caching; mirror appropriate freshness in TanStack Query. Be explicit about failure caching and clear caches in tests. Runtime mode must be part of separation so demo responses cannot contaminate live results.
- Follow existing `DataUnavailable`, `LookupError`, validation and error-envelope handling. Use bounded lists/date windows/pagination. A normal empty result is not an exception; unknown or unavailable source identity must not return a substituted filing.
- Keep read routes read-only. Reuse signed sessions, CSRF (`X-Requested-With: filings-analyst`), ownership and limits on writes. Long generated work uses existing detached SSE workers rather than new unbounded background tasks.
- Add paths/models/query hooks in `web/src/api/`; run `make types` when the API contract changes, and keep hand-maintained `models.ts` aligned with generated types.
- Extend `state/store.ts` for lightweight workspace UI, `state/chat.ts` for conversation/evidence coordination and `state/settings.ts` for current settings. Prefer a separate personal-research store for notes/pins. Do not persist keys with watchlist or notes.
- Mount tabs in `App.tsx` with matching tab/panel IDs and accessible selection behavior. Preserve in-progress Ask state while browsing. Use existing CSS tokens, responsive pane layout, reduced-motion rules and keyboard conventions. Do not fire global shortcuts while typing in inputs; new conversation remains Shift+N.
- Small changes and conventional commits: `feat:`, `fix:`, `test:`, `docs:`, `refactor:`, `chore:` as appropriate. Inspect the shared worktree and stage only owned changes. Explain any code retirement in a comment/change record; do not silently delete another session's work.

## 7. Local run and test commands

Run commands from the repository root unless the command specifies `web`. Existing local `.venv`, `web/node_modules` and `web/dist` were present during recovery. Dependency installation is not necessary simply to inspect the prototype.

1. View the full standalone prototype with a localhost-only static server:

   ```bash
   .venv/bin/python -m http.server 8590 --bind 127.0.0.1 --directory docs/prototype
   ```

   Open `http://127.0.0.1:8590/filings-analyst-web.html`. The original launch configuration is named `prototype-static`.

2. Run the actual application in two terminals:

   ```bash
   make demo-api
   ```

   ```bash
   make web
   ```

   API: `http://localhost:8530`; Vite: `http://localhost:5173` with `/api` proxied to the API. Demo mode needs no database or model keys. `make api` is the non-forced-demo launcher and may use local live configuration; choose deliberately.

3. Frontend checks, from `web/`:

   ```bash
   npm run lint
   npm test
   npm run build
   ```

4. Offline Python checks in the same safe mode CI uses:

   ```bash
   APP_MODE=demo WEB_ENRICH=0 ALLOW_PUBLIC_INGEST=0 WATCHER_ENABLED=0 .venv/bin/python -m pytest tests --ignore=tests/integration -q
   ```

   Use focused feature suites while iterating. API test fixtures under `tests/api/conftest.py` provide established clients and runtime handling. Avoid duplicate test module basenames across un-packaged test directories. Do not add `tests/api/__init__.py` casually because the application itself is named `api`.

5. Regenerate contracts and exercise the built app:

   ```bash
   make types
   make e2e
   ```

   If browsers are not installed, run `npm run e2e:install` once from `web/`. `web/playwright.config.ts` starts the demo API on `127.0.0.1:8531`, serves `web/dist` and disables web enrichment/public ingestion/watcher. The Make target builds first and passes the Python path. Do not mistake a reused stale server for the just-edited implementation.

6. For a new contributor, README documents `make bootstrap`, `npm ci` and local Compose. Bootstrap starts a database and applies migrations, so it is more than a dependency check. Integration writes require `TEST_DATABASE_URL` to name exactly `filings_analyst_test`. `make check` includes tests, compilation, golden-ID checks and dependency checks; integration tests require their disposable database setup.

CI jobs are `test`, `web`, `e2e` and `image` in `.github/workflows/ci.yml`. Do not claim CI or deployment success from local checks. No fresh tests were run solely to reconstruct this document; new implementation verification belongs in its build-log entry.

## 8. Staged build order

1. **Recover and demonstrate:** retain the original prototype, this handoff and a clear feature checklist. Open the full prototype separately from the narrower actual app so both are reviewable.
2. **Initial calendar increment:** implement typed Earnings/Economic views and stable demo data, watchlist/importance filters, navigation and honest live availability. This addresses the user's explicitly named feature while preserving the full scope. Then wire source-backed schedules and context in bounded follow-up increments.
3. **Reader foundation:** exact filing/Item identity, ordered content, cited anchors and narrow/wide views. This unlocks dependable source actions everywhere else.
4. **Search and Changes:** expose existing local retrieval/diffs; connect every result to the reader and generated summary to verification.
5. **Financials, metrics and segments:** expose existing deterministic statement engine and extracted disclosure history; add table/cell evidence and real source-preserving exports.
6. **Market chart and company detail:** OHLCV/provider contract, chart interactions and tested indicators, source-aware stats/valuation/performance; then ownership and Form 4 parsing. Isolate market context from answers.
7. **News, events, filing briefs and calendar enrichment:** real source adapters, source/date status, verified briefs, watchlist context and source actions. Integrate current provider capabilities only after checking access and actual fields.
8. **Personal research and delivery:** local notes/pins, actual exports; then accounts-backed alerts/reminders and configured delivery. Preserve the distinction between local preferences and background service behavior throughout.
9. **Verified Grid and integrated acceptance:** fixed evidence-bound columns first, then bounded custom columns and export. Verify the whole navigation grammar, mobile pane behavior and cross-feature source identity.

Independent work can proceed in the reader/search lane, statement/metrics lane and market/calendar adapter lane once contracts and shared-file ownership are fixed. Complete one reviewable vertical slice before expanding shared abstractions. No phase is a justification to replace missing live functionality with permanent demo fixtures.

## 9. Definition of done

A feature is complete when its real behavior works against its stated source, its demo fixture is clearly synthetic, unavailable/missing states are honest, every advertised action works, and tests cover meaningful user behavior. Demo-only increments must remain marked demo-only; a live-unavailable state preserves trust but does not complete the live feature.

For each increment, record changed files/contracts, completed behavior, remaining gaps and actual validation. Test source identity across company changes; incompatible fiscal periods; absent data; slow/error responses; empty watchlists; keyboard and mobile navigation; safe links/text; and unwanted network/model invocation in demo mode. Use existing shared fixtures where Python and TypeScript must agree. Do not add implementation-mirroring tests to inflate counts.

Before considering the full program complete, reconcile every unchecked row in section 4 against the app, verify calendar freshness and provider sources, prove real delivery/export behavior, and review accessibility/layout at desktop and mobile widths. Update README, `docs/SHIPPED.md`, decisions and provider/environment instructions in `docs/DEPLOY.md`; update production records only after a real deployment. Keep historical benchmark counts and deployment claims labeled with their original date and scope.

## 10. Continuation log

| Date | Increment | Completed | Validation / remaining work |
|---|---|---|---|
| 2026-09-07 | Handoff recovery | Located complete saved prototype, current React/FastAPI app, memory and failed original workflow; reconstructed this document | Read-only source audit before documentation write. Original section outputs were absent. Calendar implementation begins as a separate increment; no live-provider or deployment completion is claimed here. |
| 2026-09-07 | Initial Calendar increment, local working tree | React Calendar tab with Earnings/Economic views, seven-day week overview and matching event list, watchlist/all-company and importance filters, upcoming/reported periods, browser-saved events, company selection and scoped research actions. Typed `GET /api/calendar` supplies 11 upcoming earnings, 8 supported reported quarters and 21 economic events. View state survives research navigation; week events move keyboard focus to details; phone shell overflow corrected. | Production build and regenerated OpenAPI types passed; 168 API tests, 191 frontend tests and all 10 Playwright browser tests passed. Desktop earnings/economic screens inspected in the browser. Live calendars remain unavailable with empty arrays; no real reminder delivery, live-provider connection or deployment is claimed. |

### Resume after the initial Calendar increment

The user confirmed: **full prototype in stages, starting with calendars**.
The baseline inventory above records the state before this increment; this
log is the update for Calendar. The full workspace is not complete.

- API implementation: `api/calendar_schemas.py`, `api/services/calendar.py`,
  `api/routes/calendar.py`; router registered in `api/main.py`. Financial
  context reuses the existing demo company figures, with a separate
  `context_period`. `revenue_yoy` is a fraction (0.05 means 5%), not a percent
  value. Missing context and risk counts are null.
- Frontend: `web/src/features/calendar/` and the Calendar tab in
  `web/src/App.tsx`. `useCalendar` keys its cache by runtime mode and rejects
  a source-mode mismatch. Error/unavailable views suppress cached event rows.
  `viewState.ts` keeps the current calendar position while researching;
  `savedEvents.ts` persists only event bookmarks. A research action changes
  the console ticker before sending a normal question through the existing
  pipeline, consuming the normal question allowance.
- Verification: `tests/api/test_calendar_api.py`,
  `web/tests/calendar.test.tsx`, `web/e2e/calendar.spec.ts`. The browser tests
  cover week/list synchronization, economic filters, saved-event persistence,
  request `context_ticker`, phone overflow and touch targets. The frontend
  tests cover unavailable/error data suppression, growth fractions, UTC date
  arithmetic across DST/leap/year boundaries, research return state and focus.
- Reviewable local outputs: the original prototype runs on
  `http://127.0.0.1:8590/filings-analyst-web.html` (`make prototype`), and the
  updated built app was launched separately in demo mode on
  `http://127.0.0.1:8532/`. These URLs require their local processes to remain
  running. Existing development processes on 8530/5173 were not restarted.
- Next calendar work: connect and verify real company-announcement and agency
  schedule sources, with provenance, source timestamps, missing/failure
  behavior and actual freshness checks. Do not copy the prototype's dates,
  confirmation labels, previous readings or exposure mappings into live
  mode. Then follow the reader/search/financials stages in section 8.
- Reminder delivery, direct filing-reader exposure links, filing briefs and
  the mixed Navigator calendar preview remain open. Current research buttons
  ask the filing assistant; they do not pretend to open a complete reader or
  an already generated brief. Changes are local and uncommitted at this log
  entry; no cloud deployment, paid benchmark or new external account was run.

### Second continuation: live sources and research workspaces (2026-09-07)

This entry supersedes the earlier Calendar-only runtime status. The full build
goal remains active; these are completed increments, not full prototype parity.

- Live calendar services now combine BEA, Census, selected Federal Reserve
  releases, a BLS ICS adapter, and bounded Yahoo earnings-date retrieval. Feed
  status, observation timestamps, coverage windows, estimated date ranges and
  separate SEC quarter-context sources are exposed. Live smoke checks returned
  actual economic events and expected earnings dates in about two seconds.
  BLS returned HTTP 403 and is explicitly unavailable; no synthetic replacement
  is used. Schedule feeds do not supply historical earnings, economic readings
  or filing-based exposure mappings. Those gaps remain open. No consensus
  estimates or price targets were added.
- `GET /api/search` performs bounded local lexical passage search, with company,
  watchlist, form and Item filters. Blank queries avoid scanning the corpus.
  `GET /api/documents/{ticker}/latest` explicitly selects latest; the exact
  accession route never substitutes another filing. Verified cached originals
  are rendered as safe text/tables; indexed-passage fallbacks disclose partial
  coverage. Chunk IDs preserve historical and exhibit destinations. React
  Search/Document screens support source actions, sections, pagination and
  finding text on the loaded page without spending a question.
- `GET /api/companies/{ticker}/financials` exposes the existing statement and
  analytics engines, with quarterly/annual tables, exact source cells, full
  formula dependencies, original filing tables where extractable, and safe CSV
  exports retaining values, units, dates and source references. Standalone
  evidence bundles open figures without fabricating chat answers.
- `GET /api/companies/{ticker}/changes` compares Item 1A heading candidates in
  the latest two distinct annual periods. Exact old/new identities, all four
  categories, source actions, coverage and matching limitations are visible.
  AAPL and NVDA real-corpus comparisons and sampled source destinations passed.
  Explanatory summaries continue through the normal question allowance.
- The number review found and fixed invalid annual/YTD subtraction for EPS and
  weighted-average shares. Only additive USD totals are derived across periods.
  The company console now agrees with statement fiscal labels and exact
  quarter durations, preserves unavailable values instead of zeroes, aligns
  metrics to the displayed quarter, and compares the matching prior fiscal
  quarter. AAPL, MSFT and MU were checked against the corpus. Missing MSFT Q4
  EPS remains unavailable; no prior-quarter substitute is used. Frontend and
  service caches now distinguish demo/live financial data; refresh errors
  suppress stale displayed values.
- Verification at this checkpoint: 1,546 non-integration Python tests passed
  (11 disposable-database integration tests deselected). The previous browser
  run passed all 13 tests, covering Calendar, exact search-to-reader navigation,
  Financials evidence/CSV and phone layouts. Additional Notes/Chart work and
  frontend integration checks are ongoing; rerun the relevant suites after
  those changes before claiming them verified.
- Research notes/pins and the full Chart feature are currently being completed
  in independent file lanes. Research review identified span-only formula
  dependencies, malformed stored citations and cross-tab overwrite risks;
  fixes and behavior tests are in progress. Chart uses actual OHLCV provenance,
  explicit adjustment conventions and independently tested indicators.
- Existing database container `filings-analyst-db` was restarted without a
  migration or reset. Its actual volume is `filings_analyst_pgdata`, exposed on
  localhost:5433. The separate newly created compose container was left stopped.
  Audit: 501 companies have XBRL facts; 331 have indexed prose, 170 do not.
  Of 6,099 failed filings, 5,951 failed for provider quota and 148 for connection
  errors; 5,959 exhausted their retry attempts. Another 2,715 8-Ks were skipped
  for absent press-release exhibits. These are not complete successful coverage.
  No failed filings were re-armed, no ingestion/model call was run, and no
  production deployment was performed in this continuation. A bounded recovery
  plan is being written separately before any paid backfill approval.
- Branch: `codex/full-workspace`. Saved commits so far: recovered handoff
  `4b5d46c`, non-additive quarter fix `e50ea2b`, console accuracy/cache correction
  `d50ef3b`. Other completed workspace features are still in the local working
  tree at this checkpoint. Local demo preview is :8532; a separate live preview
  is :8533. Both require their processes and the local database to stay running.

### Third continuation: company research and saved workflows (2026-09-07)

This checkpoint supersedes the in-progress implementation statements in the
previous log. The full build goal remains active; prototype parity is not yet
complete. No paid ingestion, generation, backfill, or deployment was performed.

- Saved the calendar, reader/search, Financials, Changes, Charts and Grid API
  increment in `a9a121c`, and the integrated research workspace in `32c9c9f`.
  The Grid keeps exact inputs, fiscal dates, unavailable values, and safe CSV
  exports. Company metrics share verified statement evidence and do not sum
  EPS or weighted-average shares across quarters.
- Chart provides nine ranges, five styles, real OHLCV provenance, bounded
  comparisons, supported indicator warm-up/missing-data behavior, exact filing
  markers, keyboard inspection, and fullscreen. Monthly/weekly aggregation
  uses actual daily provider bars, preserving adjustment conventions.
- Calendar includes the next four mixed watchlist/agency events, chronological
  same-day times, date navigation and exact event focus. Calendar downloads
  (`a0fc218`) use UTC for known Eastern release times, correct DST conversion,
  date-only events when timing is unknown, tentative expected earnings ranges,
  separate synthetic identities and an importable one-day reminder.
- The command bar opens tools, filing Items, settings, notes and selected-company
  questions; digits 1–9 select workbench tabs. Printing preserves complete
  source references and unclamps screen overflow. Notes and evidence pins use
  independent records and preserve failed writes and conflicting notes. Reader
  and search passages can be pinned/copied with citations; saved original
  paragraph positions reopen the exact filing (`1a0109a`).
- Company News & activity and Metrics are saved in `9072de0`. Headlines retain
  publisher/date/link and are separate from filing evidence. Events preserve
  exact filing IDs. Insider activity reads a bounded five-Form-4 window and
  retains ownership roles, codes, derivatives, amendments and footnotes; it
  does not infer full-market net insider trading or a missing currency.
- Metrics expose quarterly/TTM histories, year-over-year calculations, up to
  four watchlist peers with eligible period dates, separate timestamped market
  and filed valuation inputs, and SPY split-adjusted price returns. Returns
  require a common session on or before each start boundary within seven days;
  shorter history is unavailable. Dividends are excluded and an unfinished
  daily bar is disclosed. The short-history correction has its own regression.
- Saved alert rules support filing lists, added/reworded risk-heading candidates,
  ranked keyword matches, and actual code-P/code-S insider transactions. The
  first successful scan establishes a quiet baseline; failed reads preserve
  it. Source coverage is explicit, including the six-filing list's 30-minute
  upstream cache. Rules/notices remain in the browser, with 12 rules, 4,000
  seen identities per rule, and 50 recent notices per rule. Generation-aware
  queued operations preserve newer rules, deletions, paused state and read
  flags across failed writes and supported browser-tab locks. No external
  notification delivery or closed-app checking is claimed.
- Ownership/capital returns is integrated locally and has 35 API/source plus
  15 UI tests passing. It retains printed proxy ownership qualifiers, source
  observation dates, actual SEC table spans and footnotes, and directly
  disclosed remaining authorization only when unambiguous. It does not invent
  aggregate institutional ownership or authorization from spending. Browser
  inspection and the final integration commit are pending at this checkpoint.
- Exact filing-scoped questions/briefs are being implemented across API,
  retrieval, checkpoint/cache scope, final evidence guards, and UI. The runtime
  capability defaults false until backend checks pass. The client carries
  scope through retries/held questions, rejects mismatched answer scope, and
  disables web background. Do not claim this feature verified or exercise live
  paid questions until the scope lane reports completion. Shared compact
  Company/full charts and an Annual + TTM Financials view are also in progress.
- Validation accumulated for these increments: 199 workspace API checks;
  39 dedicated metrics checks before the additional short-history regression;
  38 activity/source and 19 activity UI checks; 46 alert behavior/persistence
  checks; a browser alert flow verified quiet baseline, one notice per exact
  source, reload persistence, source navigation and no question charge. The
  wider company-metrics browser flow is being finalized; rerun the assembled
  relevant suites after in-flight changes. Earlier totals are historical
  checkpoints, not validation of every later file.
- Recovery audit is saved separately in `docs/INGESTION-RECOVERY.md` and the
  immutable `docs/INGESTION-RECOVERY-latest-2026-09-07.json` manifest: 339 missing
  latest reports, 34,250,908 exact embedding-input tokens, no unknown source
  sizes after verified cached parsing. The smallest selected candidate is
  LULU 10-Q accession `0001397187-26-000127`, 59,717 tokens, 178 chunks.
  Actual recovery still requires verified provider price/quota, exact selected
  retry/rearm execution, and a specifically approved bounded paid run.
- Explicit embedding reservations are saved in `a716093`; separate optional
  Tier 2 generation reservations in `71219db` passed 244 regressions. They use
  configured model-specific prices, reserve before dispatch, disable retries,
  retain uncertain-call reservations, and share allowances across watcher jobs
  and polling. All new allowance defaults are unconfigured/off.
- Remaining major parity work: complete the active scoped-brief/TTM/shared-chart
  lanes; expand sourced segment/KPI history, calendar historical releases and
  actual readings/confirmation/exposure where valid sources exist; complete
  reader comparison/remaining source actions; finish UI/export/keyboard/mobile
  QA; and resolve actual corpus gaps through the separately authorized process.
  Email/Slack/account delivery remains an additional integration, not a working
  prototype toggle. No consensus estimates or price targets are intended.

### Fourth continuation checkpoint — September 7, 2026

This supersedes the third checkpoint's in-progress statements; earlier validation
counts remain historical rather than claims about later changes.

- Exact filing-scoped Ask/briefs are complete across API, retrieval, checkpoints,
  cache identity and client held/retry paths. Runtime capability is now true.
  Missing or mismatched scope suppresses returned prose and citations. A browser
  test opens an older AAPL filing, switches console context, then verifies the
  request still contains that exact AAPL accession and uses its normal allowance.
  Scope backend validation: 111 focused checks plus 272 graph/runtime regressions.
  No live paid question was used for validation.
- Ownership/capital returns and expanded company/research panes are committed
  and inspected in the live browser. Source dates and proxy ownership qualifiers
  remain visible; derived capital-return figures retain every filing input.
- `5dbc9fe` shares source-aware compact/full chart controls and settings. Quote
  price, currency and observation time come from the same bounded Yahoo response;
  retrieved time remains separate. Controls/details follow the compact plot so it
  appears promptly in the company pane. The quote does not inherit a daily-bar
  timestamp or silently default to USD.
- `286a23a` adds Annual + TTM Financials and exact CSV source graphs. The shared
  financial value builder validates complete four-quarter windows. Balances stay
  as-of; EPS/weighted shares require a directly filed annual value matching the
  exact window. Live AAPL source checks confirmed four-input trailing revenue,
  net income and operating cash flow, a single-date cash balance, and unavailable
  midyear trailing EPS. 72 Financials/metrics API and 23 Financials UI checks passed.
  This also fixes short price history being mislabeled as one-week performance.
- `27cd6b8` adds reader heading comparison against the preceding indexed annual
  fiscal period filed by the selected filing's date. Older/unknown/wrong-company
  sources cannot become the latest pair. Partial indexed coverage and missing
  earlier periods are explicit. Read-only AAPL checks selected 2024→2023 and
  2025→2024 correctly; 56 Changes/reader API checks and 28 related UI checks passed.
- `1f0a026` preserves full trailing dates in evidence cards. `e43016f` refreshes
  company/reader caches when live availability changes without a mode change.
  An optional recovery migration briefly blocked live readiness during local QA;
  staging it under `sql/optional/` restored serving without applying a migration
  or weakening the existing migration checks.
- Historical disclosures and published economic readings are integrated locally
  and receiving final source/browser review. Disclosures preserve up to 12 report
  versions plus six eligible earnings-release versions, original labels/definitions,
  exact source blocks, and compatible within-table share/growth only. Ambiguous
  column geometry remains original raw text. BEA history is bounded to three
  releases per family; monthly/yearly PCE and annualized quarterly GDP never share
  a generic previous-value field. Publication date differs from observation period.
- The selected-accession recovery executor remains code-only and under independent
  transaction/replay review. Its migration is staged and unapplied. No filing has
  been re-armed and no real provider execution has been authorized or performed.
  Follow `docs/INGESTION-RECOVERY.md` for the concrete preview and remaining gates.
- The complete earlier 24 browser walks passed; seven assembled calendar/alerts/
  reader/TTM browser walks passed after this checkpoint's additions. A wider
  frontend run passed 474 checks and found one obsolete calendar-navigation
  expectation; it was updated to retain access to published sources during a
  schedule outage, and 51 affected checks then passed. Final assembled totals
  should be recorded after the active source/recovery lanes finish.

Assembled validation after these fixes: **1,980 non-integration Python tests,
494 frontend tests and all 28 browser walks passed**; production build passed.
The recovery reviewer found and fixed lost acknowledgement after a successful
corpus commit: durable ingested/partial/unreadable state is now left stopped and
reported uncertain, never blindly relabeled failed. Its final focused suite has
117 checks passing and independent re-review has no remaining actionable findings.
Saved as `6f635b7`, code-only; the optional migration remains unapplied.
Historical disclosure implementation is saved as `98510dd`; browser validation
followed an older table cell through Evidence back to the same exact filing.
The next active calendar increment is separately sourced reported earnings history,
per-metric calendar context, and explicitly labeled economic-topic filing mentions.

### Fifth continuation checkpoint — September 7, 2026

The following increments are saved; this checkpoint does not mark the full build
or a production deployment complete.

- `f8309e9` adds bounded, dated BEA GDP and personal income/PCE release readings.
  The independent review now rejects wrong-month readings, conflicting table
  values, mismatched GDP estimate stages and archive/title period mismatches.
  Its focused checks passed 50 API and 16 UI cases. Agency release snapshots
  remain separate from current revised series and company filing evidence.
- `de5e706` adds reported earnings from exact indexed Item 2.02 exhibits, up to
  four eligible filings per company. Printed release dates differ from SEC filing
  dates; absent printed dates remain unverified. Future earnings-call notices and
  delivery/production announcements are excluded. Annual/half-year/quarter labels
  bind to the current opening statement rather than a later prior-year comparison.
  Independent review passed 33 API and 13 UI cases. The Ask action explicitly uses
  the whole selected filing; Read opens the exact exhibit and chunk.
- `e0c701f` completes modal focus trapping, background shortcut suppression,
  workbench/evidence arrow/Home/End navigation, and reactive system appearance.
  Its focused 43 frontend checks and five actual browser walks passed.
- `2ed3969` and `691782b` retain report-only source cells, missing dependency
  notices and untruncated source text in PDF exports. Conflicting citations stay
  distinct. Print colors no longer inherit white dark-theme figures, and charts
  and source references avoid unnecessary splits. A real two-page A4 demo PDF
  was generated, both pages visually inspected, and 17 source-export checks passed.
- `066cf48` adds source-preserving CSV export for the selected historical filing
  table, including raw printed text, ambiguous-cell reasons, definitions, exact
  normalized values when justified, and formula dependencies. Its export and UI
  checks passed 29 cases. No missing units or dates are inferred for export.
- `3e0d445` adds Navigator Business and exact-filing Brief actions. `c1b3c57`
  connects Financials to the existing report blueprints, revenue-mix questions,
  and historical Segments & KPIs via shared company-section state and commands.
  The report action uses the normal question allowance and latest available
  filing context, not a claim that table filters constrain generated analysis.
- `bcc1cc8` adds visible keyboard help and Settings PDF export. `c885320` fixes
  the confirmed-browser-disconnect case at the real Starlette middleware boundary;
  connected routes returning no response and genuine route errors still raise.
  All 32 session/security checks passed after reproducing the original failure.
- Calendar/source integration browser checks passed 35 of 36 cases initially;
  the remaining print assertion targeted a source heading instead of the numeric
  answer span. The correct numeric selector then passed all six relevant browser
  walks. These totals precede the new watchlist integration and are not a final
  assembled-suite claim.

Active work: source-specific calendar financial context and economic-topic filing
mentions; selected-watchlist quotes/registered filing feed; and an independent
review's shared fourth-quarter dependency fix. In a Q4 reconstruction, Q2/Q3 may
already be derived from YTD reports. Retain their nested calculation graph and
raw YTD source leaves instead of describing the intermediate quarter amounts as
directly filed facts. Calendar YoY/streak comparisons additionally require matching
concepts and durations. Re-run the full assembled suites after these lanes settle.

The full prototype and continued build remain the target. Paid ingestion recovery,
provider purchases, new account/notification delivery and production deployment
have not been performed or authorized by this checkpoint.

### Sixth continuation checkpoint — September 7, 2026

The complete prototype remains the active target. These increments are saved:

- `88d53e0` and `6542433`: selected-watchlist names, delayed quotes, and a bounded
  exact registered-filing feed. Empty watchlists do no company/provider work;
  unavailable quotes stay unavailable. The quote batch has a 12-second deadline
  and bounded background admission. Feed freshness is measured only where actual
  acceptance/ingestion timestamps support it.
- `c36ac8b`: economic-topic filing mentions from exact indexed passages. Reads
  start on expansion and do not claim to measure company exposure.
- `5026b4b` and `2e481ca`: complete per-metric calendar sources, same-snapshot
  revenue YoY/streak context, independently reachable reported earnings and
  economic reading histories, and lazy annual risk-heading comparisons. The
  heading count is explicitly wording candidates, with both exact annual filings,
  not a count of proven new business risks.
- `989d1f9`: Q4 reconstruction and YTD-normalized quarters preserve nested source
  arithmetic. Raw filed leaves stay separate from intermediate calculated
  quarters in Financials, Metrics and both Ask collectors. Invalid units, dates,
  accessions, graph arithmetic, overlapping/gapped annual partitions and short
  residual quarters are withheld. Numeric public/SSE values remain numbers while
  Decimal source fingerprints remain exact. The final focused source suites
  passed 397 core and 158 API checks; the independent reviewer accepted the
  original malformed-source cases and the additional residual-duration case.
- `7a2c180`: opt-in non-derivative Form 4 purchase/sale chart markers use actual
  transaction dates, retain filing dates/owners/footnotes, and open their complete
  source details. The final observed daily date survives weekly/monthly
  aggregation. Partial latest-five-filing coverage, unknown execution time and
  amendment/joint-owner limits are explicit; no net-buying total is inferred.
- `bac591a`: Settings offers a reviewed demo reset. It restores presentation
  defaults and removes synthetic source/headline pins while preserving personal
  notes, live research, keys, alert rules, calendar bookmarks, question counts
  and pending/live conversations. Explicit idempotent bookmark removal prevents
  cross-tab tombstones from being recreated. No reset was executed on the user's
  browser data; isolated tests cover the action and its preservation boundaries.
- `cde8d49`: notes record a last-saved timestamp only after successful storage
  writes. Legacy times remain unknown. Pending changes, conflicts and unreadable
  note storage have separate truthful status without treating an unrelated pin
  failure as a failed note save. Local text and prior timestamps survive errors;
  47 focused persistence/UI checks passed.

Assembled validation at this checkpoint: the full Python run passed 2,177 tests
with 11 integration tests excluded, and the full frontend run passed 608 tests.
Those broad totals preceded the final notes/reset/risk-heading increments, whose
focused suites passed separately. The expanded 39 browser walks initially passed
36; two keyboard checks still expected the old final Settings control and one
chart selector matched both the full and compact chart. After correcting those
selectors, all eight affected/new browser walks passed (`9c766f6`). Re-run the
assembled suites after the next source/ownership lanes settle.

Active next work is company-confirmed upcoming earnings announcements and a
compact source-preserving beneficial-holder summary with explicit demo examples.
The bounded current indexed-announcement audit found no still-future confirmation
among 24 filings/24 documents/70 passages for the 11 starter companies; this is a
coverage limit, not evidence that no company announcements exist. A historical
as-of check recovers Tesla's explicitly stated July 22 release from exact indexed
material. Independent parser review is checking negation, company subjects,
conference-call dates, quarter-end dates and changed/cancelled notices before
the new confirmation path is committed. A dynamic Micron official IR index and
article reader has been verified as a practical subsequent coverage source;
the current official headline gives September 30, not the prototype's example
September 23. A call time alone must never establish the release session.

The existing local demo/live servers may still hold older Python code. Restart
only the verified processes for ports 8532/8533 after the source lanes settle;
the unrelated 8530/5173 services remain untouched. Paid ingestion recovery,
optional recovery migration application, provider purchases and production
deployment remain unexecuted and outside the current authorization.

### Seventh continuation checkpoint — September 7, 2026

The full-prototype goal remains active. This checkpoint closes the announcement,
ownership and financial-demo slices; it does not authorize paid corpus recovery
or production deployment.

- `9e101f8` and `fd38a1a`: upcoming earnings can be confirmed by an exact indexed
  SEC passage or a supported official company announcement. The Micron adapter
  dynamically reads the latest 20 official index entries and at most two matched
  articles, with a 12-second aggregate deadline, bounded shared admission and
  cached reads. Article and index identities/publication dates must agree.
  Separate typed IR and SEC source records prevent fabricated reader targets.
  Provider estimates remain separately labelled, including conflicting ranges.
  Conference-call time and an unstated fiscal year remain unannounced. Negative
  notices, including cancellation-only sources and corrections late in an
  article, prevent another source from reviving an old confirmation. Outages
  and missing announcements are distinct from sourced conflicts.
- The actual official-source/browser check shows Micron's September 30, 2026
  release date, Q4 with year unannounced, and release time unannounced. The
  [company announcement](https://investors.micron.com/news/press-release/2026/Micron-Technology-to-Report-Fiscal-Fourth-Quarter-Results-on-September-30-2026/default.aspx)
  is published August 26. The index publication timestamp has no stated timezone.
  Indexed-only coverage remains bounded; lack of a match is not proof that no
  announcement exists. Announcement/parser/integration review passed 234 checks.
- `bf36f61`: compact beneficial-holder summaries retain literal classes, shares,
  percentages, qualifiers, named observation dates and source order. Exact-row
  actions open, highlight and focus the original table row. Ambiguous class
  totals, numeric spans covering distinct holders, similarly named footnotes,
  prose footer rows and truncated tables do not become guessed summaries.
  Identical physical tables retain their own surrounding source context. Live
  Apple source-row navigation was exercised in the browser. No institutional
  aggregate or 13F census is inferred.
- `625e4fb`, `3ca142e` and `81bb9b9`: shared synthetic books now power all three
  financial statement tabs, their reports and ownership cash-return examples.
  Eight displayed quarters and five calendar years preserve the original demo
  income series. Income subtotals, cash, working capital, debt, PPE, equity,
  annual cash flows and weighted-share annual EPS reconcile. FY2025 capex also
  matches the existing Ask comparison exactly, including dollar rounding.
  All eleven prototype companies are available; HOOD's gross margin remains
  unsupported. Statement report actions select the requested income, balance
  or cash-flow report and retain every displayed value's source/formula inputs.
  Synthetic sources have no acquired SEC document URL/accession or actual filing
  count. Readable source labels retain the raw accounting concept in evidence.
- `063b4d8`: refreshed the shared presentation fixture and replaced stale
  hardcoded source-card assumptions with exact selected-cell bindings. Tests
  for incomplete report evidence now construct omissions explicitly, preserving
  fallback coverage while the real demo source graph is complete.

Assembled backend validation passed **2,457 tests**, with 11 database integration
tests excluded. The complete browser suite passed **44 desktop/mobile workflows**,
including all three report actions, populated quarterly/annual/TTM tables,
source-row navigation, export, keyboard controls and research preservation.
The final full interface suite passed **681 tests**. Stale demo-fixture
expectations were corrected while retaining explicit incomplete-source cases.

Active next work: issuer-specific synthetic segment/KPI examples and a source-
preserving filing-version comparison matrix. The existing disclosure schema has
period ends/durations but does not establish complete metric/dimension/currency
identity or start dates. Do not silently build a normalized cross-filing series.
Keep printed rows grouped by exact filing/table, separate period bases and show
revisions side by side. Unknown or ambiguous columns stay in the original view.
The read-only live audit found some normalized Apple cells labelled only
"reported dollars" and no normalized cells in the sampled HOOD/MSFT tables;
do not promise USD or eight consecutive observed quarters from that coverage.

### Eighth continuation checkpoint — September 7, 2026

The full-prototype goal remains active. The historical disclosure comparison is
now locally implemented and verified; the source coverage limits described in
the seventh checkpoint still apply.

- `03f5e96` and `d9e0bef`: all eleven companies now have distinct synthetic
  revenue groups and operating metrics in the existing Reader disclosure chunks.
  Printed revenue categories close exactly to shared quarterly/annual books.
  Rows retain their own units and duration/instant basis, including annual-only
  installed-base examples and explicitly discontinued fictional memberships.
  No live data, actual company classification or fiscal calendar is implied.
  Browser inspection caught long context notes being selected as titles; source
  text now places readable headings beside the printed columns.
- `5677954`: comparison selects at most four exact filing tables and eight
  observed period keys. Three/six/nine/twelve-month flows and instant readings
  stay separate. Equal labels in different versions remain separate rows.
  Invalid dates, ambiguous alignment and repeated period keys route to the
  original source. Each cell opens its own bundle and evidence ID; each table
  exports its original CSV. Raw figures retain full normalized amounts where
  valid, preventing a printed value in millions from being labelled as base
  dollars. Independent adversarial review and 53 focused disclosure tests pass.
- `a37c677`: Financials → Filing tables opens historical disclosures when the
  legacy statement response has no tables; existing supplied legacy tables are
  retained. A browser workflow selects the exact table and follows its value
  through evidence into the original document without spending a question.

The assembled build and type checks pass. Complete validation: **2,538 backend
checks**, 11 database integration checks excluded; **706 interface checks**;
**45 browser workflows**. The live and demo preview servers on 8533/8532 were
restarted with current source/ownership/disclosure code; the prototype remains
on 8590. No paid/model calls, ingestion/corpus writes, recovery execution,
optional migration application, external notifications or deployment occurred.

A fresh parity audit found three remaining demo Report blueprint gaps:
Analytical review, Peer comparison and What changed still produce generic or
single-company fallbacks. This is active next work with independent source and
financial review. The broader scope and UI audits continue; earlier unchecked
baseline rows are historical, not a current assertion that every listed feature
is absent. Preserve pre-existing untracked handoff drafts and local PDF QA files.

### Ninth continuation checkpoint — September 7, 2026

The full build remains active, with the user's added requirement for long-term
reliability. The remaining boundary is live coverage and production acceptance;
the local app must not be described as fully deployed or data-complete.

- `1f112b2`: all six demo Report blueprints now work. Analytical review, all
  110 ordered pairs of the eleven demo companies, and exact annual risk-heading
  changes use shared fictional financial books and source identities. Reviews
  retain formulas, statement tie-outs, missing inputs and separately dated annual
  screens. Changes reuse the exact Reader text. The eighth checkpoint's three
  blueprint gaps are closed.
- `8e502ee`, `ea9ec32`: market context distinguishes quote observation,
  statistics retrieval and history retrieval. Day/52-week ranges use the same
  quote snapshot and currency; relative volume uses twenty supplied prior
  sessions, excluding the current session. Earnings ranges remain estimates,
  and short interest needs an observation date. Synthetic quote/range values
  use cent precision and reconcile with the stated change.
- `e7227be`, `24ed772`: Michigan next-notice and ISM annual-calendar parsers
  are implemented, with changed/withdrawn notices withheld and uncertain clocks
  kept null. BLS's official CPI feed now supplies up to four explicitly printed
  headline/core monthly/yearly readings. Feed time is not the embargo time;
  SA/NSA bases, feed/HTTP update metadata and feed/full-release links remain
  separate. A missing measured year remains unknown. No older entry silently
  substitutes for an invalid newest entry, and no prior value is inferred.
- `4f62ff5`, `e8f7437`: phone evidence controls and keyboard Watch actions work.
  One background quote worker leaves capacity for the selected company's
  market reads; initial/manual/polling watchlist requests respect runtime and
  interactive-query readiness. Local slot contention is immediately retryable;
  actual source outages retain their short cache. Global download/admission
  limits remain bounded.
- `0af1498`, `1dd2ee8`, `d83d01a`: Reader placement preserves its exact filing
  and restores the previous workbench beside it, with only one Reader mounted.
  Find searches literal text across the available selected Item and returns one
  matching original block/page destination at a time. It distinguishes matching
  blocks from occurrences and full-source from indexed-passage coverage. Search
  state is bounded to twenty exact mode/company/filing/document/Item keys.
  Queries abort or withhold obsolete responses after source/mode/query changes;
  manual paging and another source opening supersede a pending jump. Resolved
  latest documents become exact targets. Demo reset clears only synthetic Find
  state and retains live research and protected state.
- `de3510f`, `b4f9daf`: CI now regenerates the server contract and checks the
  checked-in TypeScript output for drift; remaining CI actions are pinned to
  verified commit IDs. Temporary local artifacts are excluded from image build
  inputs. Unknown API GETs return JSON 404 rather than successful app HTML.
  Relative static roots work, and traversal, outside symlinks, invalid filenames
  and symlink loops do not disclose outside files or become unhandled errors.

Final assembled validation: **2,802 backend tests** passed, with 11 tests marked
integration excluded from that command; **774 interface tests** in 60 files passed;
**54 browser workflows** passed. The separate disposable PostgreSQL 16 database
passed all **10 database integration tests**, including fresh and repeat schema
application. The remaining corpus integration behavior was checked through an
explicit read-only connection: **30/30 narrative anchors** resolved correctly.
Generated contract drift verification, TypeScript, Python compilation and
installed dependency consistency passed.

The pinned production image built successfully and was checked locally in demo
mode: liveness, JSON runtime, all four linked assets, synthetic financials,
exact-filing Find and original-block reopening, offline CPI, and JSON 404s for
missing API and invalid paths. Image tag `filings-analyst:workspace-qa-20260907`,
ID `sha256:7d04a417911adaed6ed4a6cae363b8e1ef1d5e5d407d251f72cc9820b3fbe308`.
This is local packaging verification, not a production deployment or hosted CI
run. Both temporary test containers were removed after verification. The native
test environment uses Python 3.14; the packaged runtime uses
the pinned Python 3.12 image. The existing main-bundle size advisory remains
informational; no dependency was added in this checkpoint.

The refreshed demo/live previews are on 8532/8533, with the recovered prototype
on 8590. Live first-load inspection now shows the AAPL chart rather than local
busy state. Live CPI visibly renders its feed source and unknown-year labels.
Live Reader Find for AAPL accession `0000320193-25-000079`, Item 1A, finds two
matching tariff blocks in the verified full cached source and reopens the exact
returned block. These read-only checks spend no model questions.

`f7813c6` saves a concrete **unexecuted** LULU recovery preview in
`INGESTION-RECOVERY-pilot-LULU-2026-09-07.json`, with verified public model pricing,
59,717 exact embedding input tokens and a proposed $0.002 USD ceiling. The
original manifest, current selected filing snapshot, cached source and actual
payload hashes match. Account credit/rate eligibility is still unverified.
See `INGESTION-RECOVERY.md` for the exact plan ID and approval boundary.

Next required work: obtain approval and account readiness for the reviewed
embedding-only pilot and recovery-ledger setup, verify its actual result before
any backlog expansion, then perform bounded live-generation acceptance and
production rollout after the chosen access/deployment scope is settled. Source
coverage remains partial: current CPI HTML is HTTP 403 (the official feed works),
ISM currently returns a verification page, DOL future dated schedules are not
connected, other economic priors/actuals and broader company-confirmed earnings
need supported sources, and corpus/ownership extraction is not complete. Optional
closed-app delivery, accounts and precomputed briefs remain staged as in §4.
No paid provider/model calls, live corpus writes, recovery execution, recovery
migration application, external notifications or deployment occurred. Schema
tests wrote only to the isolated disposable test database. Preserve the original
untracked handoff section drafts and local PDF QA artifacts.

### Tenth continuation checkpoint — September 7, 2026

The user explicitly approved the reviewed single-filing LULU recovery pilot,
including the previously stated $0.002 USD ceiling and recovery-ledger setup.
The exact saved preview was revalidated successfully. The optional ledger was
applied and recorded in `schema_migrations` at 14:51:42 UTC; the source migration
remains under `sql/optional/` so ordinary app startup does not enable recovery.

Recovery `lulu-pilot-20260907-145142` made its one authorized embedding attempt
and stopped with `AuthenticationError` at 14:52:01 UTC. The retained reservation
is 59,717 input tokens and $0.00119434 USD; settled provider billing is unknown.
There was no successful embedding response, no stored document/chunk and no
automatic retry. The filing is now failed at 4/4 attempts, non-retryable, with
no next retry. The original row and allowance remain in the durable ledger.

Read-only verification proves that all unrelated filing rows, total
filing/document/chunk/fact counts and LULU's fact rows are unchanged. The
sanitized execution, migration and verification evidence is saved in
`INGESTION-RECOVERY-result-LULU-2026-09-07.json`. Existing local test/build results
remain the ninth checkpoint's results; no application code changed here.

Next required recovery action: correct configured OpenAI API authentication,
prepare a fresh read-only manifest for the now-changed attempt state, and review
a new plan before another separately approved attempt. Never replay this
recovery ID or old audited entry. The broader backlog, generation acceptance
and deployment are still outside this single-filing approval. See
`INGESTION-RECOVERY.md` for the current state; ninth-checkpoint statements that
the ledger is unapplied or the pilot unexecuted are historical.

A bounded independent parity audit found no additional missing local workflow.
Other economic readings still need verified adapters, and direct company IR
discovery currently covers Micron while other confirmations rely on indexed
announcements. A read-only source check reached DOL's published September 3
claims PDF but did not establish future dated releases; no DOL adapter or
inferred recurring schedule was added in this checkpoint. The full goal
remains active. Preserve the original untracked handoff drafts and PDF QA files.

### Eleventh continuation checkpoint — September 7, 2026

The full build remains active. This increment adds official DOL claims coverage
without another recovery attempt, paid model/provider call, corpus write,
notification or deployment. The tenth checkpoint's LULU authentication failure
and required credential correction remain current.

- `29896e3` adds one latest official DOL PDF snapshot to Economic → Published
  readings → Jobless claims. It exposes seasonally adjusted initial claims and
  their four-week average as counts, with separately labelled weekly changes,
  revised prior values and formerly published prior values. Narrative values,
  regular-program tables, dated history and revision/average arithmetic must
  agree. The exact measured week-ending date comes from full-date source rows;
  publication year does not supply a missing measured year. No week start,
  consensus forecast, insured-unemployment series or historical release archive
  is inferred. The publisher's mutable current-PDF link is labelled visibly.
- The source reader uses hash-pinned `pypdf` 6.17.0 in a separate bounded child.
  It permits one concurrent read per API process, rejects redirects and non-PDF responses,
  limits download/pages/decoded streams/text, applies CPU and wall deadlines,
  kills and reaps timed-out workers, and prevents external decoder processes.
  A 512 MiB memory limit applies where supported; macOS can reject memory
  limits, so decoder/input/output caps and child deadlines remain necessary.
  Source failures, conflicting narratives, duplicate or qualified embargo
  blocks, ambiguous dates/columns and mismatched arithmetic fail unavailable.
  Raw-source SHA-256, retrieval time and supplied Last-Modified are retained.
- `a280339` adds DOL's explicit dated schedule exceptions from the official
  archive page. The current source lists November 25, 2026 at 08:30 EST.
  Its adjacent ordinary-release archive is for 2025 and is not projected
  forward. Feed and event copy retain the exception-only coverage limit,
  including when the requested window is empty or the source is unavailable.
  Withdrawn, corrected, rescheduled, qualified or conflicting layouts are
  rejected. A calendar event can open the matching published-readings family.
- `7b2ca11` sets local browser-test concurrency to the same two-worker limit
  as CI. An initial unrestricted run passed 53 workflows with two report-loading
  timeouts; the two reports passed individually with two workers, followed by
  all 55 workflows in the assembled two-worker run. Assertions were not relaxed.

Final assembled verification: **2,914 backend tests passed**, with 11 marked
integration tests excluded; **780 interface tests** in 60 files and **55 browser
workflows** passed. The focused claims suite contains 61 passing cases.
Generated OpenAPI types and the production interface build succeeded;
`pip check` and `git diff --check` passed. The existing main-bundle size warning
is informational. The ninth checkpoint's 10 disposable-database tests and 30
read-only corpus-anchor checks remain historical evidence, not reruns here.

The current local image `filings-analyst:claims-qa-20260907` was built successfully
(image SHA-256 `16779d7ddb49d6767ae913349223ebee50324c344ebf46ade77d4beee9b1cb85`).
Its Linux worker parsed the saved official PDF in a read-only container with
network disabled. A separate temporary demo container served healthy
`/api/health/live`, the root page and current assets, returned an explicit
unavailable synthetic claims response and a JSON 404 for an unknown API route.
The temporary containers were removed after checking; no deployment occurred.

The official September 3, 2026 PDF was fetched directly and its first-page
narrative and page-six historical table were visually inspected. Both the saved
PDF and a fresh live fetch yielded publication at 08:30 Eastern, week ending
August 29, initial claims of 206,000 and a four-week average of 207,250. Revised
prior values were 204,000 and 205,750; their formerly published values were
203,000 and 205,500. Source fingerprint:
`ddb5f2aab6d64a23f703b5dc93c830e9e9c625476a2addcac35e9fe1ff67ac5c`.
The refreshed live API and screen display these dated values and source limits;
the live calendar also displays the explicit November 25 exception. These are
observations of that fetched source, not a guarantee that the mutable PDF will
retain that release. Local previews remain demo :8532, live :8533 and saved
prototype :8590.

Remaining work is still bounded by real source access, corpus coverage and the
pending authentication correction described in the tenth checkpoint. There is
no authorization for another paid recovery attempt or broader backlog run.
Preserve the pre-existing untracked handoff drafts and local QA files.

### Twelfth continuation checkpoint — September 7, 2026

**The newly authorized LULU retry succeeded.** The user specifically asked to
retry with `OPENAI_API_KEY` from `.env`. A private equality check showed that a
different inherited process key took precedence; selecting the local key before
settings import fixed authentication. An official model-metadata request passed.
No key value or identifying fragment was printed, recorded or committed, and
no credential file or global loading rule changed.

The fresh one-accession manifest and preview revalidated the failed 4/4 state,
same cached source, same exact payload, 178 passages and 59,717 input tokens.
Plan `14fa3e116222c5c22941cd18079e25d21803f0d15fe22526447f5aebdcb7ebe6`
ran as `lulu-retry-20260907-envkey`: one dispatch, $0.00119434 reserved within
the $0.002 cap, successful at 15:36:37 UTC. The exact filing is now ingested at
5/5 attempts with automatic retry disabled. No new migration, backlog run,
fact refresh, Tier 2 work, generated answer or deployment occurred. Settled
provider billing was not retrieved. The old failed record remains preserved;
no old recovery/entry/plan identity was replayed.

Read-only checks confirm one new document, 178 distinct passages with contiguous
ordinals 0–177, 1,536-dimensional finite nonzero vectors, source fingerprint
`d82ac26825a36d3ad843baa47cfa2b2b68a46fcaeb5e8669dfe17f411645ec6d`,
and exact source/form/report/filing identities. Stored text and headers reproduce
the approved payload hash and token count. The document and passages use corpus
version 13022. Unrelated filing rows and all existing LULU facts are unchanged;
filing and fact counts did not change. See the fresh manifest, preview and
successful retry result under `docs/INGESTION-RECOVERY-*-LULU-retry-2026-09-07.json`.

The exact Reader serves the integrity-checked complete source. Its revenue table
prints 2,415,631 in thousands of USD, matching the Financials cell of
2,415,631,000 USD for May 4–August 2, 2026. The live Search screen returned the
recovered filing and opened a selected passage in its exact document with zero
model questions used. The live preview on :8533 now explicitly uses the local
file key (`env -u OPENAI_API_KEY` before startup); demo :8532 and prototype :8590
were preserved.

`eb67df9` fixes an existing All-forms Search timeout found during that UI check.
Filtering only the joined company could scan/rank roughly 127,458 corpus phrase
matches before restricting LULU. Selected primary/alias tickers now resolve once
on the same read-only connection, and the existing chunk CIK index restricts
ranking. Unknown selections remain empty; form/Item filters, exact source
identity, ordering and limit-plus-one pagination are preserved. Original All
forms timed out at five seconds; the candidate query completed in 349 ms, the
final service check in 106 ms and the final HTTP check in 92 ms. Its ranked IDs
and scores matched the original working 10-Q query. These are local observations,
not general latency guarantees. No database schema or timeout was changed.

Verification: **2,919 backend tests passed**, with 11 integration-marked tests
excluded; **38 focused Reader/Search checks passed**, with independent review.
The real corpus/API/browser path passed after restarting the live preview.
The eleventh checkpoint's 780 interface tests, 55 browser workflows and Docker
image remain historical evidence; the interface was unchanged, those suites
were not repeated, and that image predates this server-only search fix.

**Next priority: source-backed issuer fiscal-year identity.** The pilot uncovered
an existing correctness defect: LULU's quarter ending August 2, 2026 is Q2 FY2026,
but Financials displays Q2 2027. Its year ending February 1, 2026 is FY2025,
displayed as FY2026. Exact document 11767 from filing accession
`0001397187-26-000127`, Item PI-2 block
`document-11767-4-8100803a4e38`, states that fiscal 2026 ends January 31, 2027.
Verified cached inline DEI says fiscal-year focus 2026, fiscal-period focus Q2
and period end August 2, 2026. Sampled amounts and exact date keys agree with
the filing. The root error is `fa/fiscal.py`'s universal ending-calendar-year
naming assumption, used by statements, contextual labels and explicit Ask
period matching. NVIDIA's January-ending fiscal-year naming differs from
LULU's, so a global one-year subtraction or ticker-specific string fix is unsafe.

Use a shared identity resolver keyed by CIK and exact report-period end, backed
by consistent own-filing fiscal-year/period metadata and, where available,
verified DEI. A fact's `fy`/`fp` identify its containing filing, not necessarily
its measured period: both current and prior-year comparative facts in this LULU
filing carry `fy=2026`. Do not use that value for a comparative period unless
an exact own-period anchor proves it. Preserve keys, dates, values and formulas;
show an exact-date label when issuer identity cannot be verified. Carry the same
contract through statements/calculations/citations, Console/Calendar context,
explicit fiscal-period matching and future ingestion headers. Review existing
legacy headers without silently rewriting or reembedding the corpus. Cover
LULU current/prior/Q4/FY, NVIDIA, Apple, Microsoft, calendar issuers, missing or
conflicting anchors and fiscal-calendar changes. The initial correction can be
read-time code with no corpus rewrite, paid call or DB migration. Detailed
read-only evidence is also retained in `/tmp/lulu-fiscal-label-audit-20260907.md`.

A separate bounded calendar source audit reached the official BLS Employment
Situation feed at `https://www.bls.gov/feed/empsit.rss`; the full summary and exact
archive return HTTP 403 through the app's reader. Its latest feed supports only
payroll change and unemployment-rate level, month without year, unspecified
seasonal adjustment, and feed-entry timing distinct from embargo time. Older
feed values cannot stand in for revised priors. No employment adapter was added;
prioritize the confirmed fiscal-identity defect before this next coverage slice.
The full goal remains active. Broader recovery and generation still require
their own concrete approved scope. Preserve pre-existing untracked drafts/QA files.

## Thirteenth continuation checkpoint — verified issuer fiscal identity

The twelfth checkpoint's fiscal-label priority is complete locally. Commits
`9609acf`, `de1430f` and `df0b9f2` replace the universal ending-year naming
assumption on live paths with consistent SEC own-period identity. Full evidence,
contracts and limitations are in [FISCAL-IDENTITY-2026-09-07.md](FISCAL-IDENTITY-2026-09-07.md).

LULU now displays Q2 2026 for August 2, 2026 and FY2025 for February 1, 2026.
NVIDIA retains Q2 2027 for July 26, 2026; Apple and Microsoft retain their own
correct names. All 581 LULU statement cells, including complete date, value,
source and derivation fields, match the pre-correction API snapshot exactly.
The real lookup returns 2,415,631,000 USD for LULU Q2 FY2026 from the recovered
accession and no fact for the wrong Q2 FY2027. The live Financials screen and
Revenue evidence link show the corrected quarter and exact source; questions
remain zero. Four real issuer reads retain populated TTM calculations.

The shared resolver rejects comparative shortcuts, mismatched accession/CIK/
report-end anchors, conflicting fiscal focus, repeated fiscal names across
changed calendars and capped results. It loads only bounded distinct metadata
for selected issuers. Live statements, citations, Console trends and Calendar
context use verified names or exact-date labels. Fiscal-label-dependent derived
outputs can be unavailable when identity is missing; this remains an honest
coverage limit, not a reason to infer a year.

Explicit fiscal queries no longer depend on a model supplying the year.
Selection and verification recheck actual dates/FY/Q, including after frame
alignment; a correct date cannot excuse a wrong fiscal label. Historical
single-company fiscal reports are bounded by the requested exact end. Historical
Changes requests cannot substitute the latest pair. Historical peer reports
use scoped filing retrieval, and multi-year cross-company numeric comparisons
explicitly require one fiscal period at a time. Table columns keep their own
comparative dates and duration; printed Q/FY labels can be verified without
inventing an exact date. Multiple requested issuer quarters remain separate.

Legacy contextual headers are corrected in memory from verified identity while
the stored header and exact body/span remain intact. Future ingestion, recovery
planning and execution share an inline-DEI header helper bound to the exact
source issuer/context/report date/document type. Recovery settings now hash the
fiscal-header implementation. Existing pilot/retry manifests/results remain
unchanged; any new run needs a fresh manifest/preview and its own approved scope.

Final checks: **3,101 backend tests passed**, with 11 integration-marked tests
excluded; all 165 golden IDs, Python compilation and dependency checks passed.
Independent reviews covered core metadata, source headers, table period edges
and query verification. The final code was loaded in live :8533 using the local
file credential through `env -u OPENAI_API_KEY`; demo :8532 and prototype :8590
remain unchanged. The previous 780 UI tests, 55 browser workflows and Docker
image are historical evidence, not a packaged check of these server changes.
No schema migration, corpus rewrite, reembedding, Tier 2, generated acceptance
answer, additional paid call or deployment was run for this correction.

Local evidence: `/tmp/fiscal-live-verification.json`,
`/tmp/lulu-fiscal-corrected-financials.json`,
`/tmp/lulu-fiscal-corrected-overview.json`, and
`/tmp/fiscal-final-complete-tests.log`. Continue the existing full-workspace
objective; do not mark it complete. Next coverage work remains the bounded
Employment Situation source audit described above and remaining prototype
acceptance gaps. Preserve pre-existing `docs/handoff-full/` and `tmp/` drafts.

## Fourteenth continuation checkpoint — verified Employment Situation readings

`d2173a6` adds the official Employment Situation PDF reader/parser and transport-only
feed fallback. `ee15f45` adds the Employment family to published readings, signed
monthly job counts, unemployment-rate levels, monthly prior revisions and the
calendar event shortcut. No additional credentials or model calls are needed.
The successful `.env` LULU retry in the twelfth checkpoint remains the completed
single-filing operation; this stage made no further recovery or corpus changes.

The ordinary backend can now retrieve the official current BLS PDF, although
the HTML summary/archive endpoints still returned HTTP 403 in the source audit.
The exact PDF was 585,655 bytes, 39 pages and 173,188 plain-text characters,
SHA-256 `3307e36fa600e4f9ade4eb61d60b34814d6547d3e5c7533cda7221babb7ae10c`.
Visual checks of pages 1, 3, 4 and 5 independently verified the source contract:

- August 2026 total nonfarm payroll change: **+162,000 jobs**, seasonally adjusted,
  preliminary. Summary B prints 162 in thousands in its monthly-change section;
  the separate three-month average and private-payroll rows cannot substitute.
- July 2026 payroll change: **+21,000**, revised and still preliminary, formerly
  **−23,000**. The same PDF's June +11,000 and July +44,000 revisions reconcile
  to its combined +55,000 revision. The prior original value is quoted from this
  release, not fetched from an older feed or treated as an earlier August estimate.
- August unemployment rate: **4.1%**, a seasonally adjusted monthly level. Its
  July prior is also 4.1%. Summary A's rate rows and printed 0.0 percentage-point
  difference reconcile; its thousands heading does not scale percentages.
- Publication is **September 4, 2026, 08:30 EDT / 12:30 UTC**, from the actual
  embargo. HTTP Last-Modified and the feed's 11:51:08.695 UTC timestamp remain
  separate provenance. August 2026 is an explicit reference month with null
  interval boundaries: household and establishment surveys use different periods.

The current PDF URL is mutable. The UI identifies the retrieved dated snapshot,
links the publisher's current PDF and preserves its fingerprint, retrieval time,
preliminary status, source excerpts and same-release priors. No consensus forecast
or complete historical release series is supplied. The transport fallback retains
only the latest official Atom entry: this actual feed omits measured year,
seasonal adjustment and revised priors. It therefore has a visibly degraded state,
feed-specific clock and literal month with those missing fields left absent.
Malformed, corrected, conflicting or unsupported fetched PDFs cannot trigger the
feed fallback; changed source wording/layout is withheld pending review.

The Employment reader shares one PDF admission slot with claims and retains
process isolation, 18-second wall/8-second CPU bounds, 2 MB input and decoder
limits, no nested helpers, and 512 MiB memory limits where supported. Its 45-page,
400,000-character plain-text bounds are source-specific. Existing DOL defaults
remain 12 pages, 150,000 characters and layout extraction. Independent review
caught and closed qualified row-label, late conflicting headline/revision,
case-normalization and wrapped adjustment-note gaps; all eight adversarial probes
now reject, while the unchanged actual document still parses correctly.

Final validation: **3,305 backend tests passed**, with the integration directory
excluded and one opt-in corpus-anchor test skipped; **789 interface tests** passed;
generated API types, production web build, all **165 golden IDs**, compilation
and dependency checks passed. The current live :8533 API is healthy and the actual
Calendar → Economic → Published readings → Employment screen visibly matches
the source, including both July payroll versions and zero questions used.
The final local Linux image `filings-analyst:employment-qa-20260907`, image
`sha256:cade65252afb9c224d5b43fe61dd5938ece90616c7d5282d246fdd7a675c74cc`,
passed offline extraction plus parsing of the exact read-only mounted PDF under
Python 3.12.10 in 0.854 seconds; all six checked packaged source hashes match
the workspace. This was a local image check, not a deployment. Earlier 55 browser
workflows and disposable-database/optional corpus checks were not rerun here.

Local evidence: `/tmp/employment-source-review-20260907.md`,
`/tmp/employment-source-pdf-20260907.pdf`, `/tmp/employment-pdf-pages/`,
`/tmp/employment-final-live-api.json`, `/tmp/employment-final-complete-tests.log`,
`/tmp/employment-web-tests.log`, and `/tmp/employment-linux-qa-20260907/`.
The final live process on :8533 continues to explicitly select the local file
credential; demo :8532 and prototype :8590 remain available. No broad recovery,
reembedding, Tier 2, generated acceptance answer, notification or deployment ran.

Continue the active full-workspace objective; this checkpoint does not declare
the entire program complete. Remaining coverage work includes other prototype
economic actual/prior readings and broader external-source acceptance, preserving
the explicit unavailable states when a source does not support the requested data.
Preserve the pre-existing untracked `docs/handoff-full/` and `tmp/` drafts.

## Fifteenth continuation checkpoint — full CPI releases and reusable answers

`a5065bf` shares bounded official BLS PDF retrieval between Employment and CPI;
`2fcc00e` adds CPI parsing and the PDF-primary service; `9f965a7` exposes its
reference month, publication time and sourced prior comparisons in the calendar.
This stage made no further recovery or paid model calls. The user's `.env`
credential retry remains the completed single-filing LULU operation recorded
above: one document and 178 passages.

The official current CPI PDF was retrieved successfully through the ordinary
backend: 532,325 bytes, 38 pages, 197,487 extracted plain-text characters,
SHA-256 `6b22335813df900e7c379e8db8d2459463744d6530f28626dfd377a314c0c0ab`.
Independent visual/source checks verified its July 2026 reference month and
August 12, 2026, 08:30 EDT / 12:30 UTC embargo. Its feed timestamp is separate.
The release supplies these current readings and same-release June comparisons:

| CPI reading | July 2026 | June 2026 prior |
|---|---:|---:|
| All items, monthly change, seasonally adjusted | 0.1% | −0.4% |
| All items, annual change, not seasonally adjusted | 3.4% | 3.5% |
| Core, monthly change, seasonally adjusted | 0.2% | 0.0% |
| Core, annual change, not seasonally adjusted | 2.5% | 2.6% |

Table 1 corroborates all four current readings and both monthly priors. Table 5
supplies the CPI-U annual prior; the core annual prior is explicitly sourced to
the narrative. The parser does not substitute the C-CPI-U series, the separate
monthly unadjusted change, or a value calculated from rounded indices. Table A
is graphical in this PDF and is not parsed. Printed indices corroborate printed
NSA changes through overlapping rounding intervals only. These are same-release
prior-month comparisons, not earlier estimates of the current month. Reference
month boundaries stay null; the publisher's mutable current URL is identified
with its retrieved date, fingerprint and source excerpts.

Only a transport failure permits the visibly degraded Atom fallback. Fetched
but malformed, contradictory, amended or unsupported PDFs withhold readings.
Independent adversarial review closed qualified/duplicate rows, late conflicting
headlines, wrapped adjustment qualifiers, amended headings and competing monthly
NSA claims. The unchanged actual 38-page source still passes. CPI and Employment
share a fixed source allowlist and checked worker source identity, the existing
claims admission slot, isolated process, 18-second wall/8-second CPU bounds,
2 MB input and 45-page/400,000-character extraction bounds, with 512 MiB memory
limits where supported. Demo requests and ordinary tests remain offline.

The backend suite passes **3,441 tests**, with the integration directory excluded
and one opt-in corpus-anchor test skipped. All **165 golden IDs**, generated API
types, compilation and dependency checks pass. The live :8533 API returned
healthy full CPI and Employment releases after loading the final backend.
Evidence: `/tmp/cpi-source-20260907-review.md`,
`/tmp/cpi-source-20260907-pdf.pdf`, `/tmp/cpi-source-20260907-pages/`,
`/tmp/cpi-primary-service-saved-20260907.json`,
`/tmp/cpi-full-release-live-20260907.json`,
`/tmp/employment-full-release-live-20260907.json`, and
`/tmp/cpi-complete-tests.log`.

`87373cb` adds **Copy with citations** and **Save answer**. A saved
answer is a separate immutable browser-local record, with original question,
request context, verified answer company, result identity, narrative, full report
and presentation, tables, chart values, data notes and the complete supplied
source graph. The Notes & pins view and company memo expose readable values,
units, periods, missing data and references; reopening evidence does not depend
on the conversation remaining in memory. Formula inputs, uncited report-only
sources and missing narrative references are preserved. Conflicting source
records remain visible but cannot navigate to a chosen document or passage.

Report also retains the selected company's latest verified completed report in
the current conversation without another answer request. Its owner follows the
report's primary ticker only when it agrees with the returned answer companies.
A Microsoft answer asked while Apple was selected therefore appears under
Microsoft, with Apple labelled as original request context. Clearing or reloading
the conversation removes this in-memory report; an explicitly saved answer
remains in Notes & pins. Unsupported/conflicting report identities are visibly
omitted from snapshots, not silently attached to the selected company.

Browser storage uses separate immutable answer records and removal tombstones.
Failed writes keep the answer in the current tab with retry/export guidance;
malformed stored records are not overwritten. Concurrent-tab protection, bounded
records, missing/conflicting/cyclic source graphs, report ownership and exact
table/chart dimensions have focused tests and independent review. Saved answers
are browser-local research, not a server backup or a promise that a removed
corpus source remains available indefinitely.

Demo reset previews the synthetic saved-answer count before confirmation and
uses the same per-record removal path. Live answers and notes survive reset and
reload; streaming, held or mixed conversations retain their existing safeguards.
Failed removals stay visibly retryable. The reset extension passes all 15 focused
tests, including four new persistence and preservation cases, with independent
review.

Saved tables show formatted values by default. **Show exact values** reveals
the original amounts, ratios and percentage-point changes without changing the
snapshot or copied/exported text. Real browser screenshots verified the narrow
research pane remains readable with this default.

Final assembled validation: **834 interface tests**, the production web build
and all **57 browser workflows** pass. The two new workflows verify complete
copy/save, reuse without another answer request, clearing/reloading conversation
state and independent saved-source reopening. They use isolated synthetic demo
contexts with a runtime-mode guard and a page-local clipboard capture; no paid
answer or user-browser research was generated or changed. The actual live CPI
screen also visibly matches the source's four current/prior readings, explicit
reference month and embargo, with zero questions used.

The final local image `filings-analyst:bls-answers-qa-20260907`,
`sha256:29beb92de343e6aa6a0173a472abf9a11eba9168c86d66a08cedac39e75a72f5`,
builds and passes offline extraction/parsing of both exact official PDFs under
Linux Python 3.12.10. The container has network disabled, a read-only filesystem
and read-only mounted source PDFs. CPI's 38 pages pass in 0.968 seconds and
Employment's 39 pages in 0.785 seconds. All six measures, dates, reference-month
precision and supported priors reconcile; all 11 checked backend/source/lock
hashes and all five built web assets match the final workspace. This supersedes
the older Employment-only packaged check, and is not a deployment.

Final evidence: `/tmp/bls-answer-web-tests-complete-20260907.log`,
`/tmp/bls-answer-web-build-complete-20260907.log`,
`/tmp/bls-answer-browser-complete-20260907.log`,
`/tmp/answer-reuse-retained-report-20260907.png`,
`/tmp/answer-reuse-saved-report-20260907.png`, and
`/tmp/bls-linux-qa-20260907/`. The live :8533, demo :8532 and prototype :8590
remain available. No broad recovery, reembedding, Tier 2, paid generated answer,
notification or production deployment occurred. Earlier optional corpus-anchor
and disposable-database checks were not rerun for this stage.

Continue the existing full-workspace objective; this checkpoint does not declare
the whole app complete. Remaining limits are recorded in the feature matrix:
other economic actual/prior series, broader external-source acceptance and live
features constrained by indexed corpus coverage. Preserve explicit unavailable
states and the pre-existing untracked `docs/handoff-full/` and `tmp/` drafts.

### Sixteenth continuation checkpoint — September 7, 2026

The full-workspace goal remains active. The `.env` retry is already complete:
the twelfth checkpoint records one recovered LULU filing and 178 searchable
passages. Do not repeat that paid operation because the original request is
still visible after context restoration. This stage adds public read-only
calendar sources and local research interactions; no new paid call, broad
recovery, reembedding, Tier 2 work or deployment occurred.

`ab22f22` adds Treasury's next Quarterly Refunding Announcement. Its fixed
most-recent-refunding index and uniquely linked Policy Statement must agree on
the next date and current statement publication. The actual index and
`https://home.treasury.gov/news/press-releases/sb0590` agree on November 4, 2026,
following the August 5 statement. The future clock remains null; the previous
release's 08:30 is not transferred. Importance is medium and editorial.
Financing estimates and dealer-agenda dates are separate events. Same-host URL,
publication identity, weekday/date, duplicate, conflict and withdrawal checks
passed independent review. Only two bounded cached source reads are used.
The final ordinary live request passed. The live November 2 week visibly places
Treasury on November 4 with Release time unverified.

`b9f30b3` completes three research interactions. Reader sentence selection uses
literal original UTF-16 boundaries and supports keyboard navigation. Ask, Pin
and Copy retain company, accession, document, Item and block identity. Saved
pins validate and restore selections across company/placement changes; stale
source/page/Item changes clear selections. Sentence text adds question context;
retrieval still covers the selected exact filing and available exhibits.
Search highlights submitted literal terms and quoted phrases safely without
altering copied/saved snippets; exclusions, operators and unmatched synonyms
do not become false literal matches. Individual Changes questions retain both
selected filings, including one-sided rows and historical Reader comparisons.
Missing/conflicting pair identities disable the action. Heading differences
never prove the underlying business risk began or ended.

`898c1c7`, `a96fa88` and `1388cf3` add Census Retail Sales. The bounded BLS worker
is shared with a fixed Census source; the BLS compatibility interface still
accepts only CPI/Employment. The current source is
`https://www.census.gov/retail/marts/www/marts_current.pdf`, 372,889 bytes,
seven pages, SHA-256
`d11ac4c5faf5518932b6b77461bf68c61d2bc39c3d291932efb1b9e009dc5be7`.
The July 2026 release was published August 14 at 08:30 EDT / 12:30 UTC,
separately from HTTP Last-Modified. Reference month boundaries stay null.

| Combined retail and food services measure | July 2026 | June 2026 prior |
|---|---:|---:|
| Monthly sales, nominal adjusted USD | 763,602,000,000 | 768,072,000,000 |
| Month-over-month change | −0.6% | 0.2% |
| Change from the same month one year earlier | 5.0% | 6.8% |

Table 1 retains million-dollar precision, displayed as $763.602B USD. Table 2
supplies printed changes; rounded arithmetic only corroborates them. Seasonal,
holiday and trading-day adjustment is retained, without inflation adjustment
or annualization. Unadjusted, year-to-date and excluded-category series are
not substitutes. Current monthly/annual 90% sampling margins are ±0.4/±0.5
percentage points. The prior monthly change is explicitly unrevised, with
±0.3 points including zero and its uncertainty caveat visible. The prior level
is preliminary in the table and revised in the summary; both are preserved.
No former dollar/annual-change estimate or monthly dollar confidence interval
is invented. Table 3 describes historical variability and revision statistics.

Four actual Census layouts passed independent review. Official archived
`adv2512.pdf`, `adv2601.pdf` and `adv2602.pdf` under
`www2.census.gov/retail/releases/historical/marts/` verify December/January/
February year crossings. December's tables both have the February 10, 2026
publication date; an initial adjacent-image misread was corrected against the
original PDF. Archives are offline fixtures only. Production fetches one
mutable current PDF, not a historical service or revised time series.
Missing, changed, contradictory or unsupported PDFs withhold readings, with
no HTML/feed substitute. Review covered duplicate tables, late headlines,
column-year ownership, units, adjustment/annualization wording and complete
footnotes. Shared admission and extraction limits remain; no corpus write or
new dependency is needed.

Final assembled checks passed: **3,614 backend tests**, **868 interface tests**,
all **58 browser workflows**, **165 golden IDs**, generated API types,
production web build, compilation and dependency checks. The integration
directory was excluded and one opt-in corpus-anchor test skipped. Earlier
disposable-database and corpus-anchor suites were not rerun. Independent
focused reviews passed for all new sources, the shared reader and research
actions. The new browser scenario verifies saved sentence/source restoration
while another company is selected, literal highlights, exact Changes scope,
and wide/phone placement. Questions and clipboard capture use isolated demo
contexts with a runtime-mode guard; no paid answer was generated. The actual
live Retail screen visibly matches all three values, prior comparisons,
uncertainty, publication/reference dates and source caveats, with 0/40 questions.

The final local image `filings-analyst:retail-qa-20260907`,
`sha256:bbabe96035d34592aed8f759c6f499d0cd0ebe7631240cf7f9dbbdd444238867`,
built in 18.899 seconds and passed six actual PDFs in 3.801 seconds under
Linux/Python 3.12.10: CPI (38 pages), Employment (39) and four Retail snapshots
(seven each). Network was disabled, root and source mounts read-only, with no
envfile, credentials or database. Exact source hashes, values, priors, units,
adjustments and dates passed; all 14 checked backend/source/lock hashes and
five web asset hashes matched the final workspace. This supersedes the prior
two-PDF packaged proof and is not a deployment.

Evidence: `/tmp/treasury-schedule-20260907-review.md`,
`/tmp/treasury-final-live-20260907.json`,
`/tmp/retail-source-20260907-independent-review.md`,
`/tmp/retail-source-20260907-archives.json`,
`/tmp/retail-final-live-api-20260907.json`,
`/tmp/retail-research-backend-complete-20260907.log`,
`/tmp/retail-research-web-tests-complete-20260907.log`,
`/tmp/retail-research-web-build-final-20260907.log`,
`/tmp/retail-research-browser-complete-20260907.log`,
`/tmp/research-interactions-reader-wide-20260907.png`,
`/tmp/research-interactions-reader-phone-20260907.png`, and
`/tmp/retail-linux-qa-20260907/RESULT.md`. Temporary evidence may be removed by
the operating system; source fixtures and acceptance details above are committed.
Live :8533, demo :8532 and prototype :8590 remain available. The live process
selects the `.env` key before settings import; never print credential values.

Continue the existing full-workspace objective from the feature matrix.
Broader source and indexed-corpus coverage remain bounded; this stage does
not declare the full app finished. Preserve unavailable states and the
pre-existing untracked `docs/handoff-full/` and `tmp/` drafts.


### Seventeenth continuation checkpoint — September 7, 2026

The full-workspace goal remains active. The earlier `.env` retry already
recovered one LULU filing and 178 searchable passages; do not repeat that paid
pilot. This stage uses public read-only Fed sources and local UI work.

`facf05e` and `e7d2aac` add FOMC published decisions. The official calendar
selects the latest two already-published Statement links, with exact owning
meeting dates, year and paired PDF identity. Current official sources are
`https://www.federalreserve.gov/newsevents/pressreleases/monetary20260729a.htm`
and `https://www.federalreserve.gov/newsevents/pressreleases/monetary20260617a.htm`.
Both adopted **3.50–3.75%**, published **14:00 EDT / 18:00 UTC** on their
respective July 29 and June 17, 2026 decision dates. Effective dates remain
null; no next-day rule or linked implementation-note date is imported. The
July dissenters' preferred increase is not the adopted range.

Each policy band is one reading with lower/upper endpoints. The prior has
its own source and publication clock. Latest-source ambiguity is unavailable,
never an older replacement. An unavailable prior or one inconsistent with
the printed maintain/raise/lower action or amount withholds the comparison
and degrades the result while preserving the verified latest decision. The
calendar plus two statement reads are bounded, same-host and redirect-free.
This is neither a current market rate nor a complete policy history. Only
matching Fed decision/meeting schedule rows offer the FOMC shortcut; minutes,
press conferences, other agencies and synthetic events do not.

Independent acceptance passed 115 focused tests, ten malformed/conflicting
source probes and seven endpoint-comparison cases. The actual saved calendar
and both statements pass the offline service. Ordinary live HTTP and the
updated :8533 API return healthy readings; the visible calendar switches
between both decisions with the right dates, range, exact source and prior
context. The single reading spans the available width. Questions remain 0/40.

`a22beca` retains exact historical disclosure navigation: accession, category,
table identity, original/comparison mode, up to four selected tables and
Values/Share/Growth view. A bounded in-memory store keeps only selection
identity, not source values. Refreshed document, period, table and evidence
identities are checked before restoration; unsupported or changed selections
show a prompt rather than substituting another filing. Synthetic/live and
company contexts remain separate. The browser test opens both derived and
input evidence, then returns to the selected historical table and comparison.

`1638087` lets Grid choose up to five watched companies without editing the
watchlist. Apply/Cancel, a deliberately empty choice and removed-company
reconciliation preserve the displayed/exported source identities. Financials
retains statement, period and scale choices across workbench/company visits;
exact cell evidence remains local. Demo reset now reviews and resets those
presentation choices and synthetic disclosure navigation, preserving live
research, credentials, quota and protected pending conversations.

`4b06b53` fixes two actual browser findings. Nested keyboard hints no longer
cover the mouse Watch button. At 320 and 390 pixels, search remains at least
130 pixels wide, results span the header, and Evidence/Settings/Help have
44-pixel targets. Theme and density remain in Settings and keyboard shortcuts.
The accessible app heading and desktop controls are preserved. Independent
review and the actual phone screenshot accepted the final layout.

Final checks: **3,729 backend tests passed**, one opt-in corpus-anchor skipped
and the integration directory excluded; **904 interface tests**, all **62
browser workflows**, **165 golden IDs**, generated API types, compilation and
dependency checks passed. The production build passed after the final CSS-only
single-card width adjustment; that adjustment was additionally inspected in
the real live screen. The full browser/interface runs precede only that CSS
rule. Questions and clipboard capture in browser acceptance use isolated demo
contexts with a runtime guard. Earlier disposable-database and corpus-anchor
suites were not rerun. No paid generated answer was used as acceptance.

Final local image `filings-analyst:fomc-qa-20260907`,
`sha256:45f9ab05b04044cdc0fa975e80522d644689b5135eb08c26fbbc767e359d1fc0`,
built in 8.513 seconds. Its 4.308-second offline, read-only Linux/Python 3.12.10
run passed the three actual FOMC HTML sources plus all six prior CPI,
Employment and Retail PDF snapshots. No keys, envfile, database or network
were present. All 18 checked runtime/lock hashes and five final web assets
match the workspace. This supersedes the earlier Retail-only package proof
and the intermediate FOMC image; it is not a deployment.

Evidence: `/tmp/fomc-source-20260907-independent-review.md`,
`/tmp/fomc-final-live-api-20260907.json`,
`/tmp/fomc-backend-tests-20260907.log`,
`/tmp/fomc-workspace-web-tests-complete-20260907.log`,
`/tmp/fomc-workspace-web-build-final-20260907.log`,
`/tmp/fomc-workspace-browser-complete-20260907.log`,
`/tmp/mobile-header-search-20260907.png`,
`/tmp/grid-company-choice-wide-20260907.png`,
`/tmp/grid-company-choice-phone-20260907.png`, and
`/tmp/fomc-linux-qa-20260907/RESULT.md`. The Grid phone screenshot predates
the separate final header correction. Temporary evidence may be removed by
the operating system; source-shaped fixtures and acceptance details are committed.

Concrete next work identified at this checkpoint by comparing the saved prototype
and real sources. Items 1 and 2 were subsequently completed within the bounded
contracts in checkpoint 18; item 3 remains open:

1. **Meta narrative operating metrics — completed by checkpoint 18.** Table-only extraction missed indexed
   prose KPIs. In accession `0001628280-26-050705`, primary document 15,
   `meta-20260630.htm`, Item PI-2 passage 98231 supplies DAP **3.60 billion**
   averaged over June 2026, ad-impression growth **14% y/y** in Q2 2026 and
   average-price-per-ad growth **12% y/y** in Q2 2026. Passage 98228 repeats
   the quarter growth observations. Add a bounded narrative observation lane
   with literal quote, issuer, exact period/basis and source identity; do not
   manufacture a table, infer unprinted boundaries or compute growth of growth.
   Recognize narrative-only filing versions and preserve exact source navigation.
   See `/tmp/filing-readiness-narrative-kpi-20260907.md` for the read-only audit.
2. **Cross-company pin discovery — completed by checkpoint 18.** Notes & pins filtered to the
   selected company. The prototype's Navigator pin index was missing,
   making a pin from another company hard to find. Retain the owning company
   when offering to open saved research, or add a bounded cross-company index.
3. **Remaining published series.** PPI, Michigan sentiment, Housing starts,
   Durable goods and ISM Manufacturing/Services remain absent. The audit found
   a PPI ordinary-source 403 and ISM publisher verification; do not bypass them.
   Michigan's current/prior index values need verified publication/period
   identity before adding a release snapshot. Existing schedules do not prove
   actual readings. Broader live corpus and ownership coverage also remain bounded.

Live :8533, demo :8532 and prototype :8590 remain available. The live process
selects the `.env` key before settings import; never print credential values.
No broad recovery, reembedding, Tier 2 work, new paid provider, notification or
production deployment occurred. Preserve the pre-existing untracked
`docs/handoff-full/` and `tmp/` drafts. Continue the full-workspace objective;
this checkpoint does not declare the whole app finished.

### Eighteenth continuation checkpoint — September 7, 2026

The full-workspace goal remains active. This stage closes checkpoint 17's first
two next actions using existing indexed filing passages and local browser state.
It does not extend the completed one-filing LULU recovery authorization.
Saved commits are `886cb14` (Meta backend/types), `452a1b8` (narrative UI/export),
`3d7f75e` (preferences/reset), `0114c52` (global pins/source guard) and
`ead185f` (ingestion-status test timing).

**Meta narrative KPIs.** `api/services/disclosure_meta.py` adds separate narrative
observations to the existing disclosure response; existing tables retain their
own contract. Selection is bounded to twelve indexed primary 10-K/10-Q versions,
24 matching passages per version plus immediate neighbors, 20,000 characters
per passage and eight evidence records per observation. Exact company, accession,
document, filing/report dates and original passage offsets remain attached.
Conflicting or qualified claims withhold normalization; literal agreeing overlap
is deduplicated without losing a differing witness. Unsupported formats retain
source text and an unavailable reason.

Current META accession `0001628280-26-050705`, document 15, Item PI-2 passage
98231 establishes **3.60 billion DAP averaged over June 2026**, **14% Q2 2026
ad-impression YoY growth**, and **12% Q2 2026 average-price-per-ad YoY growth**.
DAP is an issuer estimate of unique people, not accounts, a quarter average or
an exact period-end count. The advertising measures are reported percentage
changes, not absolute impressions, a dollar price or percentage-point changes.
Annual observations stay annual; no Q4 substitution, inferred daily boundaries,
growth-of-growth or cross-version methodology normalization is introduced.

Rebuilding 225 saved actual source rows produced 33 observations across eleven
periodic versions: 31 available and two older 2023 annual advertising observations
explicitly unavailable. Independent checks matched every emitted quote and offset
to its original chunk. The accepted parser fixes reject hypothetical, corrected,
revised and scope-qualified claims and current conflicts naming a prior period
first. A valid 2024 Q1 price/ad 6% observation now survives exact truncated
overlap; a changed overlap still withholds it. This is bounded Meta coverage,
not a general narrative KPI extractor or proof of complete issuer history.

`NarrativeMetrics.tsx`, `narrative.ts` and `narrative-export.ts` show the original
printed amount and monthly-estimate or reported-YoY basis, retain unavailable
quotes, and export selected-filing observations with full source metadata and
CSV injection defenses. Source navigation requires a unique matching filing-text
root, literal quote containment, exact chunk/document identity and consistent
supplied value, unit and period. Narrative-only filing versions are selectable;
historical selection survives evidence visits without substituting a new source.

**Global saved pins and durable preferences.** `SavedPinIndex.tsx` and
`pinNavigation.ts` expose browser-local pins across companies, newest first,
with a company filter and ten rows per page. Opening exact saved evidence keeps
the active company; opening the owning company's notes is a separate action.
The click rechecks saved state so an obsolete row cannot reopen a concurrently
deleted or unreadable record. Full source graphs remain independent of the
original conversation; missing or conflicting evidence cannot become a valid
source merely through navigation.

`preferenceStorage.ts` makes ordinary preference writes nonthrowing, merges only
changed fields, retains retryable intent and preserves unreadable, unknown or
future records. Settings and Navigator expose saving problems and retry actions;
credentials are not included. Two independent failure reproductions drove fixes:

- A reviewed demo reset after an initial storage-read failure previously queued
  no change when in-memory defaults already matched. Explicit scoped reset intent
  now survives the outage and retry, while ordinary edits preserve unrelated
  saved fields. Reset keeps live research and protected pending conversations.
- A saved pin with root value 10 and source-span value 20 was previously
  normalized into an apparently valid 20. Pin creation and hydration now reject
  conflicts before normalization, retain the unreadable original record and
  show a recovery warning. Valid span-only zero remains supported.

An assembled test exposed a separate **test-only ingestion timing race**: the
initial label matched the later streamed status before its detail arrived.
`ingest-button.test.tsx` now waits for the unique status detail, verifies no early
completion/cache invalidation, then verifies the completed frame. No ingestion
runtime behavior, retry allowance, provider request or corpus state changed.

Final assembled checks: **3,806 backend tests passed**, one opt-in corpus-anchor
test skipped; **165 golden IDs**, **973 interface tests across 66 files** and
**all 64 browser workflows passed**. Production compilation passed after the
accepted reset/pin fixes; only test corrections followed, with no later production
changes. Independent focused acceptance passed 109 Meta/disclosure API
tests, 30 narrative UI tests and 97 final pin/preferences/reset tests with
TypeScript lint. Both original persistence failure probes pass using isolated
memory storage. The first assembled browser run passed 63 and exposed one test
selector that became ambiguous after Navigator gained a second pin control; it is now scoped
to Notes & pins, and the final complete rerun passed in 49.9 seconds. This was a
test correction, not a missing source control.

Actual live browser checks verified the current three observations and opened
DAP evidence for accession `0001628280-26-050705` in exact Reader document 15.
Selecting the 2025 annual filing showed December DAP **3.58 billion** and annual
advertising changes **12% / 9%**, with source accession
`0001628280-26-003942`. Returning retained that annual filing and Operating
metrics selection. These checks did not generate a paid answer.

Final local package `filings-analyst:meta-narrative-qa-20260907`,
`sha256:4389c7dea5bc81deb9b93f30a5a6c8f2580e690125721b0eedf79c8cb1ba2a5f`,
passed its isolated runtime proof. All 25 checked runtime/lock files and five
web assets match the workspace. The packaged parser reproduced 33 observations
from the 225 saved Meta rows, with 31 available and two unavailable; the prior
three FOMC HTML and six CPI/Employment/Retail PDF snapshots also passed. This
supersedes checkpoint 17's package proof without constituting deployment.

Source/review artifacts: `/tmp/filing-readiness-narrative-kpi-20260907.md`,
`/tmp/meta-narrative-kpi-source-review-20260907.md`,
`/tmp/meta-narrative-live-rows-20260907.json`, and
`/tmp/pin-graph-independent-review.ts`; assembled interface log
`/tmp/narrative-pins-web-tests-final-20260907.log`, browser log
`/tmp/narrative-pins-browser-final-20260907.log`, build log
`/tmp/narrative-pins-web-build-verified-20260907.log` and package proof
`/tmp/meta-narrative-linux-qa-20260907/RESULT.md`. Source-shaped fixtures and focused
tests live in the repository; temporary artifacts may be removed by the operating system.

Next work remains the missing published economic series identified in checkpoint
17 and source-bounded expansion of real filing coverage, including other issuers'
narrative KPIs. No broader corpus recovery, paid generation or embedding, new
provider purchase, database mutation, notification delivery or deployment is
authorized by this checkpoint. Preserve `docs/handoff-full/` and `tmp/` drafts.

### Nineteenth continuation checkpoint — September 7, 2026

The full-workspace goal remains active. This stage adds two published Census
families and corrects Search pagination when its company population changes.
Commits are `0a992f6` (Census backend and contracts), `a6e1271` (calendar UI)
and `e90603a` (Search scope). The completed one-filing LULU retry was not repeated.

**Housing Starts.** The fixed official current New Residential Construction PDF
binds the national total starts series to Table 3a, the headline paragraph,
publication block and complete supported explanatory notes. July 2026 was
published **August 18, 2026 at 08:30 EDT**. Its annualized rate is **1,239,000
housing units/year**, compared with revised June **1,415,000**. Printed changes
are **−12.4% month over month** with a **±9.5 percentage-point** sampling margin,
and **−13.5% year over year**, with **±11.0 points**. Those are printed 90%
sampling margins, not complete uncertainty intervals accounting for nonsampling
error. The comparison-year rate is 1,432,000. Current PDF SHA-256 is
`9f32a656726861715beb047b5d7cf9799c2b8089b8448a6c67a122db8dbee3d9`.

Table 3a's thousands become whole housing units at the source's precision. The
annual pace never becomes Table 3b's actual monthly count or an annualized
percentage change. Permits, completions, regional and building-size subsets
remain separate and excluded. Rounded level intervals corroborate the printed
changes without replacing Census's calculation on unrounded estimates. Prior
unrevised levels and prior-month percentage changes remain absent where not
printed. Reference months do not establish exact survey observation dates.

The actual January 2026 archive verifies delayed publication on March 12,
year rollover, 1,487,000 starts versus revised December 1,387,000, and printed
changes whose sampling intervals include zero. An actual May archive verifies
its observed `May.` punctuation and June 16 publication without a speculative
parser change. The special December 2025 release covering two initial months
remains intentionally withheld. Runtime fetches only the current PDF; these
archives are offline source fixtures, not complete historical coverage.

**Durable Goods.** The fixed current advance M3 PDF binds total new orders and
new orders excluding transportation to their own Table 1 rows, dated headings,
seasonally adjusted columns, footnotes and narrative. July 2026 was published
**August 26, 2026 at 08:30 EDT**. Total new orders are **$339.250 billion**, up
**1.1%**, with revised June **$335.653 billion / +0.5%**. Excluding transportation,
orders are **$223.066 billion**, up **0.4%**, with revised June **$222.095 billion /
+1.1%**. Native million-dollar table precision survives the headline's rounded
billions. Current PDF SHA-256 is
`b5530aa7b4a7e92f8d1d1fb7c080f4dfa2b25f10d1d082804cc8cf3b75b0d786`.

These are nominal monthly flows, net of cancellations, seasonally adjusted and
not inflation adjusted; new orders exclude semiconductor manufacturing.
Shipments, unfilled orders, inventories, defense exclusions, core capital goods
and unadjusted year-to-date growth cannot supply these readings. The source's
all-manufacturing revision note cannot become a durable-only prior. This
non-probability survey does not provide a measurable sampling error or confidence
interval. The actual January archive verifies its delayed March 13 publication,
year rollover and qualified rounded zero, which is neither missing nor exact
equality. Only the current PDF is fetched in production.

**Source review and service boundary.** Independent review reproduced late
qualifications that the first parser drafts missed: changed dollar scale,
seasonal adjustment, population and revisions. The accepted parsers bind their
observed page roles and complete relevant note blocks, rejecting these clauses
at existing page ends, inside supported sections and on additional pages. Root
replayed the original Durable failures after the fixes; actual current and
January documents still pass. Housing's independent reviewer accepted the
corresponding fixes and source arithmetic.

The shared worker retains its fixed-source allowlist, 2 MB / 45-page /
400,000-character limits, single PDF admission slot and isolated process bounds.
The two adapters have separate healthy-snapshot caches. Full nested model
revalidation now occurs inside the error boundary, followed by exact family,
series and source checks and aware publication ≤ retrieval ≤ verification
clocks. Copied invalid values, invented survey boundaries or malformed clocks
return a normal unavailable response, rather than healthy data or an HTTP 500.
There is no alternate-source fallback for these Census PDFs.

The Calendar shows both families, revised comparisons, measurement units,
literal supporting text, distinct publication/retrieval clocks and a notice
that the publisher replaces its current PDF. Only matching live Census schedule
titles offer their family shortcut. Demo mode returns before any publisher
read and keeps the new families explicitly unavailable. Actual live screen
checks matched all seven readings and inspected both source excerpts and
Last-Modified metadata. The owned demo and live preview processes were refreshed
after their prior versions rejected the new family keys; both now return the
correct mode-specific API response. Questions remained zero.

**Search.** Pagination now belongs to the submitted search's normalized company
population. A changed company or watchlist membership chooses offset zero
before requesting or rendering results, while preserving submitted query,
form and Item filters and any separate unsent draft. A mere reorder or unrelated
active-company change does not reset the same search. Responses must match
query, company population, filters, offset and page size before their source
actions appear. Empty selection remains different from all companies.

Final checks: **4,079 backend tests passed**, one opt-in corpus-anchor skipped
and the integration directory excluded; **165 golden IDs**, compilation and
dependency checks passed. All **996 interface tests across 68 files**, generated
API types, TypeScript checks and production compilation passed. All **66 browser
workflows passed** in the final 52.4-second run. The first assembled browser run
passed 65 and exposed an inaccessible label lookup in the new Search test;
using the actual named combobox fixed that selector without weakening behavior
assertions. The focused rerun and clean complete rerun both passed. These browser
fixtures are isolated synthetic contracts; current real source parsing and live
display were separately verified. Wide and phone calendar views were inspected.
Earlier disposable-database and read-only corpus-anchor suites were not rerun.

Final local package `filings-analyst:census-housing-durable-qa-20260907`,
`sha256:411e2e95b13e71f1888a8ff66e033f02fe11d940bb7d8d42df07bca19af7b3b8`,
built in 9.944 seconds and passed its 7.381-second offline Linux/Python 3.12.10
proof. All **30 runtime/lock hashes** and **five final web assets** match the
workspace. The **12 actual PDF cases** comprise eleven accepted snapshots and
the correctly withheld special December Housing release. Prior three FOMC HTML
sources and 225 indexed Meta rows also pass, retaining 33 exact observations,
31 available and two unavailable. The run had no network, credentials or
database and used read-only mounts. It supersedes checkpoint 18's package proof;
it is not a deployment.

Evidence: `/tmp/housing-source-20260907-audit.md`,
`/tmp/durable-source-20260907-audit.md`,
`/tmp/census-final-live-api-20260907.json`,
`/tmp/census-housing-durable-backend-tests-20260907.log`,
`/tmp/census-search-ui-complete-20260907.log`,
`/tmp/census-search-browser-final-20260907.log`,
`/tmp/census-search-web-build-20260907.log`,
`/tmp/census-readings-wide-20260907.png`,
`/tmp/census-readings-phone-20260907.png` and
`/tmp/census-housing-durable-linux-qa-20260907/RESULT.md`.
Temporary artifacts may be removed by the operating system; source-shaped
fixtures and regression tests are committed.

**Next concrete parity correction at checkpoint 19: the Metrics peer population.**
This proposal is superseded by checkpoint 20: twenty is a request batch size,
not a total watchlist capacity. The saved
prototype computes its ratio medians across all other eligible watched
companies. The current `CompanyMetrics.tsx`, route and `metrics_view` truncate
that population to four. A picker for four companies would not close this gap.
The reviewed next implementation should evaluate all watched peers up to an
explicit 20-peer capacity, visibly count omitted or unassessed companies above
that capacity, and retain per-metric eligibility, original source bundles and
the 45-day fiscal-period rule. Deduplicate verified issuer identities so share
classes cannot overweight the median. Missing sources and invalid denominators
must never become zero-valued observations.

Before increasing the population, split a reusable statement snapshot from
Financials' unused disclosure reads and eager trailing-column presentation.
`FinancialValueBuilder` already calculates required trailing values; an offline
comparison preserved values and source bundles across 54 cases without the
eager presentation work. Reuse snapshots briefly with runtime identity in the
key and fresh builders; bound global loading, queued work and request deadlines
instead of multiplying a per-request executor. Keep normal Financials disclosure
behavior intact. Regressions should prove a fifth eligible peer changes the
median, valid zero survives, duplicate issuers do not count twice, quarterly/TTM
and Q4 evidence stay identical, and overlapping requests respect shared limits.
No Metrics implementation was changed during checkpoint 19.

PPI, Michigan sentiment and ISM Manufacturing/Services published readings remain
open; prior ordinary PPI/ISM source failures are not authorization to bypass
publisher access controls. Broader live filing coverage and other issuers'
narrative metrics also remain partial. Demo :8532, live :8533 and the recovered
prototype :8590 remain available. No broader corpus recovery, reembedding, paid
generation, new provider purchase, database mutation, notification or production
deployment ran in this stage. Preserve pre-existing `docs/handoff-full/` and
`tmp/` drafts. Continue the full-workspace goal; this checkpoint is not completion.

### Twentieth continuation checkpoint — September 7, 2026

The active full-workspace goal continues. The local `.env` LULU retry remains
completed: one filing, one document and 178 verified passages. Do not repeat
that paid pilot or extend its scope. This stage changes local metric comparisons
and uses only existing indexed statements, isolated demo data and read-only
source checks.

**Whole-watchlist comparisons.** The prototype median uses every other eligible
watched company. The previous four-peer truncation is removed. Twenty is now
only a request batch size; the frontend continues sequentially through the
entire watchlist. Each ratio median is recomputed from eligible raw member
values, never from batch medians. Verified issuer CIKs deduplicate share classes
across all batches and exclude aliases of the selected company. Zero remains a
valid observation when the metric permits it; missing inputs and invalid
positive-denominator requirements remain unavailable. Compatible periods retain
the existing 45-calendar-day fiscal-end rule.

The UI counts assessed companies against the complete peer population, labels
unfinished comparisons as partial, lists company and per-metric exclusions,
retries only unassessed companies, and supports reloading the whole comparison.
The first accepted company snapshot owns the primary figures while later
batches arrive. Later batches must preserve company, issuer, mode, comparison
end and metric definitions. Every member preserves its original full source
graph and separate read timestamp. Source clicks can open another company's
filing without changing the active company. Browser reads share cancellable
requests; StrictMode remounts and concurrent readers are explicitly covered.
Live evidence requires complete issuer-bound, conflict-free, acyclic source
graphs. Explicitly synthetic leaves retain their honest demo identity rather
than claiming a real SEC accession.

**Bounded shared statements.** `statement_snapshot` reuses the established
normalized Financials core while omitting unused disclosure queries and eager
TTM display columns. The normal Financials response retains both. Each caller
gets a fresh value builder and private graph. The shared loader uses three
workers, at most six pending jobs including readiness, a twelve-second total
source-wait deadline, and at most 64 snapshots reused for sixty seconds. A
request may load one selected company and twenty peers. Overlapping requests
reuse pending reads; timed-out work remains registered instead of spawning
replacement jobs. Mode and configured database identity isolate cached data.
Malformed identities and source changes withhold results; retryable admission
or timeout failures are distinguished from missing statements. The generated
API contract records positive CIKs, read times, reference ends, per-company
status and per-metric exclusions. Derived formula citations now retain their
verified issuer CIK throughout the graph.

**Actual filing acceptance.** Six real indexed companies—AAPL, MSFT, NVDA,
META, TSLA and LULU—were compared against captured pre-change Financials
responses. Core statement values, calculations, fiscal identities and exact
source leaves agree. The audit covers 228 latest points, 1,824 history points,
6,747 filed-leaf comparisons and 108 independently calculated medians with no
mismatches. Read-only live API responses additionally passed eighteen AAPL
quarterly/TTM median checks and the strict frontend graph validator. The fifth
requested peer, LULU, participates. Gross-margin medians for AAPL are
0.6385721704500824 quarterly and 0.6202561279404037 TTM, each with four eligible
issuers; META is excluded by the current directly tagged gross-profit rule.
This proves consistency with indexed sources, not completeness against a new
external corpus download or a controlled performance speedup.

Live visual acceptance also covered META with all five existing watched peers,
then NVIDIA gross margin → its formula → filed GrossProfit F34: 10-Q accession
0001045810-26-000075, April 27–July 26, 2026, filed August 26. The active company
remained META and the question counter stayed zero. Original user watchlists
were not changed.

**Saved implementation and checks.** Backend/types are committed as
`5c145bb`; frontend/source guards/phone acceptance as `8ab0dcd`. The complete
backend check passes 4,159 tests with one opt-in corpus-anchor skip, all 165
golden IDs, compilation and dependency validation. Its separate integration
phase skips ten database tests because TEST_DATABASE_URL is unset; this is not
a new disposable-database acceptance. All 1,045 interface tests across seventy
files, TypeScript and the production build pass. All 67 browser workflows pass.
The new 45-peer case proves 20/20/5 sequential reads, a cross-batch issuer
alias, valid zero, explicit partial coverage, retry of only the unresolved last
peer, retained first company figures and exact formula-to-source navigation.
It also checks 390px and 320px controls with table-local horizontal scrolling
and no page overflow. Both screenshots were inspected. A browser-discovered
demo-accession mismatch was fixed with the narrow synthetic-source exception;
the actual demo API response and all eighteen actual live median rows pass the
final frontend validator. The final demo preview was also visually verified.

The final local image `filings-analyst:metric-peer-qa-20260907` is
`sha256:d3dc8b5a6f2e35f4a7348a0489843c8516fef8f05a4c34330b9309d9ab1ec438`.
All 37 checked runtime/lock hashes and five final web assets match the workspace,
including `index-Du9cCgoq.js`. Linux/Python 3.12.10 replays all 108 actual median
and complete-source cases from six captured books with one read per company,
while preserving core Financials equality and source immutability. The same
network-disabled, read-only package passes twelve official PDF cases (eleven
accepted and one correctly withheld exceptional Housing release), three FOMC
HTML sources and 225 Meta passage rows yielding 33 observations, 31 available
and two unsupported. No credentials or database were supplied. This replaces
the earlier package proof and is not deployment.

Source evidence is in `/tmp/metric-peer-live-sources-20260907/RESULT.md`;
package evidence is `/tmp/metric-peer-linux-qa-20260907/RESULT.md`. The final
backend log is `/tmp/peer-population-backend-complete-20260907.log`; interface,
web and browser logs are `/tmp/metric-peer-ui-final-20260907.log`,
`/tmp/metric-peer-web-build-final-20260907.log` and
`/tmp/metric-peer-browser-final-20260907.log`. Phone screenshots are
`/tmp/metric-peer-browser-20260907/watchlist-390.png` and `watchlist-320.png`.
The source artifact manifest binds 23 captured inputs with SHA256
`d000f469c13672f245b5232d9ace9f92bc85c76e6bb39051f25ac63eed368ed7`.


**Accuracy correction identified here, completed in checkpoint 21 below.** Live inspection found a pre-existing
shared-definition gap: META Overview correctly derives gross margin from filed
revenue minus cost of revenue, while Metrics requires a directly tagged
GrossProfit value. The exact cached Q2 filing supplies USD60.801B revenue and
USD11.330B cost for April 1–June 30, 2026; the resulting ratio is
0.8136543806845282. The complete compatible TTM inputs are USD228.248B revenue
and USD41.660B cost. Add an explicitly derived gross-profit resolver to the
shared value builder, preserving both filed leaves, separate subtraction and
division nodes, issuer/unit/period compatibility and existing Q4/TTM rules.
Never forge a filed GrossProfit tag or overwrite original statement cells.
Recheck affected metrics, medians and source paths after that distinct change.
Evidence: `/tmp/meta-gross-margin-audit-20260907/DIAGNOSIS.md`.

Michigan published sentiment is another feasible next increment, with a source
precision requirement. Ordinary public homepage and linked PDFs verify August
final sentiment 51.7, July 55.2, August 2025 58.2 and printed changes. The annual
calendar lists an August 28 final date, but the accessible current snapshot has
no publication clock. Its September 11, 10am notice applies only to the next
preliminary release. The official news page returned 403 to an ordinary backend
read, which was preserved without bypass. Support honest index units and
publication-date/clock precision before using this snapshot; do not invent an
August clock or preliminary value. Exact source audit:
`/tmp/michigan-source-20260907/AUDIT.md`. PPI and ISM published readings, wider
filing coverage and other issuers' narrative metrics remain partial.

No broader recovery, embedding, generated answer, paid provider purchase,
database mutation, notification or production deployment ran in this stage.
Demo :8532 and live :8533 serve the current build; the recovered prototype is
still :8590. Preserve pre-existing `docs/handoff-full/` and `tmp/` drafts. This
checkpoint records progress, not completion of the full app.

### Twenty-first continuation checkpoint — September 7, 2026

The full-workspace goal remains active. The authorized `.env` credential retry
is already complete: one LULU filing, one document and 178 verified searchable
passages. A different inherited process key had caused the original failure.
Do not repeat that paid pilot. This stage changed local calculations and UI
explanations using existing source data, with no further paid calls or writes
to the filing corpus.

**Gross-margin consistency.** `991e0fc` adds an explicitly sourced gross-profit
resolver shared by Metrics, Grid and Financials TTM. It prefers a valid
GrossProfit source, including a compatible cumulative-quarter derivation. Only
genuine absence permits revenue minus cost; a present invalid source or a
withholding reason cannot be silently replaced. Exact issuer, concept, USD unit,
quarter dates, accession, document identity and complete source graphs are
required. Revenue must be positive for the ratio. Original statement cells and
citations are not overwritten: subtraction and division are separate private
calculation nodes. Four consecutive quarters resolve independently before the
TTM subtotal/revenue sums, preserving mixed filed and calculated quarters rather
than averaging percentages or replacing a valid filed subtotal.

The Grid uses the same resolver, but a present contradictory old presentation
calculation still causes withholding. Duplicate roots, conflicting issuer/span
values, dates, formulas and source identities cannot disappear during rebuilding.
Malformed accession/document URLs and mixed source geometry are covered by the
new source regressions.

**Economic scope matters.** Source review accepted the current-quarter pairs for
AMZN, GOOGL, META and NFLX. Ford's total revenue includes Ford Credit while its
cost-of-sales line excludes separately reported credit expenses. The old
Overview's arithmetic-only 18.36173213% therefore cannot support this comparable
gross-margin definition. Shared financing markers—net interest income,
noninterest expense and credit-loss provisions—block absent-subtotal fallback
for the selected period, including genuine zero and invalid-present markers.
This is a conservative exclusion, not universal proof that unmarked issuers
classify costs alike. A valid filed gross-profit subtotal still takes precedence.

Overview and its historical margin series now apply the same scope exclusion
and positive-revenue rule. A present period-mismatched gross subtotal does not
trigger substitution. Marker dates are matched to selected revenue dates before
observation limits; an independent review caught and fixed the case where newer
finance quarters otherwise concealed an older matching marker. The regression
uses real canonical-series selection. `ddafd5c` shows the supplied unavailable
reason in Overview, while valid values including zero hide stale reasons. The
generated API contract includes `metric_unavailable_reasons`.

**Actual-source acceptance.** Twelve captured books cover AAPL, MSFT, NVDA,
GOOGL, AMZN, META, TSLA, NFLX, F, MU, HOOD and LULU. Six existing gross-profit
results remain unchanged; four issuers gain calculated margins; Ford and HOOD
remain unavailable with financing-scope explanations (HOOD also lacks matching
cost). All 48 independent quarter/TTM gross-profit and margin outcomes agree.
Across 3,648 metric/history points, exactly 49 additional historical gross
margins become available, with no unrelated metric-value changes. The original
24 source responses remain hash-bound. Five exact primary statements were
reviewed against their printed columns, scales and Inline XBRL contexts, with
Ford's expense scope recorded separately. Durable conclusions and exact source
links are in [GROSS-MARGIN-SOURCE-AUDIT-2026-09-07.md](GROSS-MARGIN-SOURCE-AUDIT-2026-09-07.md).

The final running API passes 52 bounded GET checks: runtime, twelve Financials,
twelve Overview, 24 quarterly/TTM metric requests with all other eleven peers,
and three Grid batches of 5/5/2. Its 232 verified source graphs include 1,692
filed-leaf occurrences; original statements, source leaves and old calculations
remain unchanged. The strict frontend validator accepts all 216 median rows
from the 24 actual metric responses. Live UI inspection confirms META at
81.365438% quarterly and 81.747923% TTM. Its source path opens margin → derived
USD49.471B gross profit → cost F21, 10-Q accession 0001628280-26-050705,
April 1–June 30, 2026. Financials' TTM formula agrees while its original missing
GrossProfit cells remain unavailable. Ford Overview visibly explains the
withheld margin. Navigation used no model questions and did not change the
watchlist. UI tests also exercise nested Metrics, peer, Grid and mixed-TTM
Financials source navigation with retained context.

**Checks and package.** Final `make check` passes 4,258 backend tests with one
opt-in corpus-anchor skip, all 165 golden IDs, compilation and dependency checks.
The separate ten integration tests skip because TEST_DATABASE_URL is unset;
this is not new disposable-database acceptance. All 1,051 interface tests across
71 files, TypeScript, the production web build and 67 browser workflows pass.
The last observation-window fix is backend-only; its real-source regression,
full backend suite, live API acceptance and final packaged replay were rerun.
The tested five web assets remain unchanged, including `index-CG8ZsDsH.js`.

Final image `filings-analyst:gross-margin-qa-20260907` is
`sha256:45bab5a1ba8859714849bd03c8922502a62de1a7b94c2f07e40c14a7c66ecbfa`.
All 40 checked runtime/lock hashes and five assets match the workspace. On
Linux/Python 3.12.10, the read-only, network-disabled package replays twelve books,
24 margins, 24 gross-profit subtotals, 24 independent peer medians, twelve Grid
and twelve Financials TTM margins, and twelve Overview series checks, retaining
232 graphs/1,692 leaf occurrences with exactly twelve shared snapshot loads.
It also retains the twelve official PDF cases (eleven accepted, one exceptional
Housing release withheld), three FOMC HTML sources and 225 indexed Meta rows
yielding 33 observations, 31 available and two unsupported. The new full-pipeline
import required an existing hash-verified cl100k_base tokenizer cache mounted
read-only; its first missing-cache failure is archived. This fixture supplies
no credentials or database and does not prove cold offline model startup.

Evidence: `/tmp/gross-margin-live-20260907/current-api/`,
`/tmp/gross-margin-primary-sources-20260907/RESULT.md`,
`/tmp/meta-gross-profit-stage21-20260907/RESULT.md`, and
`/tmp/gross-margin-linux-qa-20260907/RESULT.md`. Final backend log:
`/tmp/gross-margin-backend-final-window-20260907.log`; UI/build/browser logs:
`/tmp/gross-margin-ui-final-20260907.log`,
`/tmp/gross-margin-web-build-20260907.log`, and
`/tmp/gross-margin-browser-final-20260907.log`.

The next feasible source increment remains Michigan sentiment with honest
publication-date/clock precision, as scoped in checkpoint 20. PPI/ISM readings,
wider corpus coverage and other issuer narrative metrics remain partial.
Demo :8532 and live :8533 serve the current build; prototype :8590 is preserved.
No broader recovery, reembedding, generated acceptance answer, paid provider
purchase, database mutation, notification or deployment ran. Preserve the
pre-existing untracked `docs/handoff-full/` and `tmp/`. This checkpoint is
progress toward the full app, not completion.

### Twenty-second continuation checkpoint — September 7, 2026

The full-workspace goal remains active. The user's `.env` credential retry was
already completed successfully in checkpoint 12: one LULU filing and 178
searchable passages. Its old authentication failure came from an inherited
process key overriding the file key. The saved successful result was checked
again; this stage did not repeat that paid operation.

**Michigan published readings.** `8ef3f64` adds the fixed official homepage
adapter and explicit publication precision. `d6ee7ad` adds the Calendar →
Economic → Published readings → Michigan sentiment view and a shortcut from
the independently sourced Michigan schedule. Three cards distinguish index
points from the source's printed monthly and annual percentage changes.
Earlier comparisons are from the same current snapshot and may contain later
revisions; they are not claimed to be original unrevised vintages.

The actual source heading is Final Results for August 2026. Consumer Sentiment
is 51.7, Current Economic Conditions 51.9, and Consumer Expectations 51.5 index
points. All six prior-month/year levels and six printed percentage changes
agree with independent source observations. One-decimal values reconcile within
their rounding intervals, without substituting extra-precision calculations.
The 7,135-byte homepage has SHA-256
`56709bb32bf123a076e21766942a6b7c7c9c7ddcb43d1c792a2c491a4c0432c4`.
The exact values, official supporting URLs, response hashes and interpretation
limits are in [MICHIGAN-SENTIMENT-SOURCE-AUDIT-2026-09-07.md](MICHIGAN-SENTIMENT-SOURCE-AUDIT-2026-09-07.md).

**Publication precision is source evidence.** This mutable homepage states no
current publication date or clock. Both fields remain null with
`publication_precision=unknown`, `publication_basis=official_page_snapshot`,
`vintage=page_snapshot`, a required source hash and an aware retrieval timestamp.
The September 11 next-release notice and HTTP Last-Modified are separate facts;
neither is borrowed to date August results. The reference month is August 2026,
with no invented August 1–31 observation interval. The shared contract also
supports an actual date-only source without inventing midnight, while existing
families continue to require aware publication timestamps. Impossible dates,
inconsistent precision fields and future publication are rejected. The UI never
turns null into an epoch date or shifts a date-only label through a time zone.

The official table PDF corroborates sentiment's current and comparison levels;
the method PDF supports a 1966 base period without the more specific unstated
“1966 Q1 = 100” designation. Release-history dates are scheduled dates, not
proof of an actual publication instant. The public archive was still on July;
no August document IDs were guessed. The current news article returned 403 and
was not bypassed or used as evidence. Supplemental sources support the audit;
production reads only the fixed homepage.

The reader bounds HTML to 128,000 bytes, strict UTF-8, 3/8-second connect/read
timeouts and an 8-second elapsed check between chunks. Parsing bounds 2,000
elements and requires the complete supported page/table structure, explicit
month/year ownership, adjacent prior month, matching year-ago month and three
unique series. Unknown or conflicting source qualifications, withdrawn/hidden
content, spanned/duplicate tables, changed units, impossible comparisons and
unsupported layouts yield unavailable readings. Independent review reproduced
six outer-source and four natural in-commentary qualification cases; all are
now rejected. Healthy snapshots cache for fifteen minutes, failures for one.
No alternate source, historical series, inflation-expectations reading or
preliminary-to-final change is inferred.

**Live and browser acceptance.** The refreshed live :8533 API returned a healthy
non-synthetic snapshot at 22:14:21 UTC. Root and the independent reviewer both
compared all three levels, six priors, six percentages, stage, month, source hash,
null publication and null measurement boundaries against the saved observations.
The real calendar view displays these exact values and opens the supporting
table text and source retrieval details. The active company remains META and
the question counter remains 0/40. The screen serves `index-DgBtvjU5.js` and
has no page overflow at the inspected 898-pixel viewport.

The new isolated browser workflow uses explicitly fictional survey figures to
check index/percentage labels, unknown publication, date-only preliminary
display, family switching and retained release selection. Its 390/320-pixel
screenshots were visually inspected, with no horizontal page overflow or model
requests. Real publisher extraction is verified separately from these fixtures.
One initial unrelated Settings browser check exposed a test precondition race:
the browser's runtime query had not mounted the last demo-only Reset control
before Shift+Tab. Two deterministic offline real-hook probes reproduced the
correct early focus wrap. `56b9b48` waits for Reset visibility/readiness and
retains every focus assertion; no production focus code, sleeps or retries were
added. All 68 browser workflows then passed.

**Final checks and package.** `make check` passes 4,417 backend tests with one
opt-in corpus-anchor skip, 165 golden IDs, compilation and dependency checks.
The ten separate integration tests skip because TEST_DATABASE_URL is unset;
this stage does not claim new disposable-database acceptance. All 1,082 interface
tests across 72 files, TypeScript, generated API types and the production web
build pass. After trimming two blank lines' trailing whitespace in the test
fixture, its 118 focused parser/service tests passed again; original actual
source bytes and the frozen runtime/build were unchanged.

Final local image `filings-analyst:michigan-qa-20260907` is
`sha256:ddb5cc30297e089818b873d9bc4a6a45a1856cd4f0c3ba03c7c94551c3b3e5d2`.
All 41 checked runtime/lock hashes and five built web assets match the workspace.
Linux/Python 3.12.10 replays the exact Michigan source and comparisons with a
read-only root, network disabled, no credentials and no database. Retained
coverage also passes: twelve PDF cases (eleven accepted and the exceptional
combined-month Housing release withheld), three FOMC HTML sources, 225 indexed
Meta rows yielding 33 observations (31 available, two unsupported), and twelve
statement books with 24 margins, 24 gross-profit results, 24 independent peer
medians, twelve Grid, twelve Financials TTM and twelve Overview checks. The
232 source graphs retain 1,692 filed-leaf occurrences and exactly one shared
snapshot load per company. The existing hash-verified tokenizer fixture is
mounted read-only; this does not prove cold offline model startup.

Evidence: `/tmp/michigan-sentiment-stage22-20260907/` contains the source audit,
observations and final live API response/result/independent validation;
`/tmp/michigan-linux-qa-20260907/RESULT.md` and `validation.json` record the
package checks. Final logs are `/tmp/michigan-backend-full-20260907.log`,
`/tmp/michigan-ui-full-20260907.log`, `/tmp/michigan-web-build-20260907.log`,
`/tmp/michigan-browser-final-20260907.log` and
`/tmp/michigan-fixture-final-20260907.log`. The original browser failure and
deterministic diagnosis remain in `/tmp/michigan-browser-full-20260907.log`
and `/tmp/settings-focus-race-20260907/`.

The next source increment can evaluate PPI published readings. ISM source
access, broader corpus coverage and other issuer narrative metrics remain
partial. Demo :8532 and live :8533 run the final source/build; prototype :8590
is preserved. No broader recovery, reembedding, generated answer, paid provider
purchase, database mutation, notification or deployment ran. Preserve the
pre-existing untracked `docs/handoff-full/` and `tmp/`. This checkpoint records
progress toward the full app, not completion.


### Twenty-third continuation checkpoint — September 7, 2026

The full-workspace goal remains active. Stage 23 adds official published PPI
readings to Calendar → Economic → Published readings, with a schedule shortcut.
Backend and interface commits: `9955107` and `ee7ab37`. No deployment or paid ingestion ran.

**Source access and identity.** Ordinary public access to the fixed BLS PDF
returned HTTP 200 at 22:23:18 UTC. Its earlier HTTP 403 at 18:23:06 UTC remains
preserved in `prior-blocker.json`; the HTML summary still returned 403 and was
not bypassed. The current PDF is 1,730,434 bytes, 34 pages, with SHA-256
`34041c776cd8d463f38e31a2a40640615069b4202833cb2f010f62e4a8c5a70e`.
The explicit embargo is August 13, 2026 at 08:30 Eastern / 12:30 UTC. Its
reference month is July 2026, with no invented daily observation boundaries.
HTTP Last-Modified and the September 10 next-release notice remain separate.

| Exact series | Monthly change, SA | Annual change, NSA | June monthly prior, SA |
|---|---:|---:|---:|
| Final demand, FD4 | 0.0% | 4.7% | −0.1% |
| Final demand less foods, energy, and trade services, FD49116 | 0.4% | 4.7% | 0.1% |

Table 1's unadjusted annual column and adjusted monthly columns are bound to
their own dates and labels. FD49104, less foods and energy alone, is a different
basket and never substitutes for FD49116. The narrative, repeated FD4 Table 2
row and Table 3 adjusted index levels corroborate compatible printed changes.
Rounding intervals preserve the printed zero despite unequal underlying levels.
Annual priors, original unrevised priors and revision amounts are not inferred.
Current/prior preliminary flags, four-month respondent revisions, five-year
seasonal revisions and the printed foods definition remain in source details.

**Observed rollover source.** The directly linked January archive returned 200:
`https://www.bls.gov/news.release/archives/ppi_02272026.pdf`, 1,791,380 bytes,
38 pages, SHA-256
`6e3cad5ab151a3768af7f73d3a1b6eb93e5eb3bca62705556ad94fa8dbf0fb82`.
Its February 27 embargo is 13:30 UTC. January readings are 0.5%/2.9% for final
demand and 0.3%/3.4% for the exact exclusion; December 2025 monthly priors are
0.4%/0.3%. The separate former/recalculated seasonal Tables E/F use another
vintage and do not supply those priors. This is an offline regression, not
production archive coverage or an older-source fallback.

Production fetches only the fixed current PDF. The existing isolated reader
retains its shared admission slot, 2 MB/45-page/400,000-character bounds,
18-second wall and eight-second CPU deadlines, and supported memory limits.
Healthy snapshots cache fifteen minutes; unavailable results one minute.
Conflicting or qualified source text, unsupported table geometry, duplicate
codes, invalid clocks and malformed nested output withhold the snapshot.
Known component ordering and printed consecutive counts are checked against
their signed source rows; changed unsupported clauses still require review.
No feed, HTML, archive or consensus substitution is supplied. Demo stays offline.

**Validation.** Independent source review accepted all reproduced qualification,
unpunctuated-table and duplicate-row cases. The focused parser/service/schema
suites pass **154 tests**. Both actual saved PDFs pass isolated extraction and
parsing in about 0.9 seconds each. Root reports **1,091 interface tests across
73 files**, generated types, production build and **69 browser workflows** pass.
`make check` passes 4,580 backend tests, one opt-in corpus-anchor skip,
165 golden IDs, compilation and dependency checks. Ten separate integration
tests skip because TEST_DATABASE_URL is unset; no new database acceptance is claimed.

The refreshed live API returned HTTP 200 at 22:56:31 UTC. Root and the independent
reviewer matched four readings, two priors, source hash, publication time,
reference month, adjustment bases and null bounds to prior source observations.
The actual live screen serves `index-CyIrTh7E.js`, displays concise revision notes,
opens the source excerpt/hash and retains META with Questions 0/40. Root inspected
the live 898-pixel screen and isolated 390/320-pixel screenshots without page
horizontal overflow; the browser fixture numbers are explicitly fictional.

Final local image `filings-analyst:ppi-qa-20260907` is
`sha256:3b988be567e3a8a2d610375fc516df022a0ec0600e7c8e4660e5ee30605467ec`.
All 44 checked runtime/lock paths and five built assets match the frozen workspace.
The offline Linux/Python 3.12.10 replay passes fourteen PDF cases (thirteen
accepted and one exceptional Housing release withheld), three FOMC HTML sources,
Meta's 225 rows yielding 33 observations (31 available, two unsupported), Michigan's
three readings/six priors/six changes, and the twelve-company financial replay.
The latter retains 24 gross-profit values, 24 margins, 24 peer medians, twelve
Grid/Financials TTM/Overview checks, 232 graphs, 1,692 filed-leaf occurrences and
one source load per company. Network is disabled, sources/root are read-only,
and no credentials or database are supplied. The hash-verified tokenizer fixture
supports pipeline import; this does not prove cold offline model startup.
Package results: `/tmp/ppi-linux-qa-20260907/RESULT.md` and `validation.json`.
Final logs in the source evidence folder are `backend-full.log`, `ui-full.log`,
`web-build.log` and `browser-full.log`; live records are `live-api.json`,
`live-api-result.json` and `live-api-independent-validation.json`.

Evidence is under `/tmp/ppi-stage23-20260907/`: `AUDIT.md`, source manifests,
`independent-observations.json`, `independent-focused.log`,
`owned-parser-worker-proof.json`, and both `*-final-parser-output.json` files.
Original failures and source bytes remain preserved beside the passing proofs.

The next earnings company-paging worktree is prepared at
`/tmp/filings-earnings-pages-20260907` and undergoing independent review; it is
not part of this frozen PPI snapshot. ISM access, wider source/corpus coverage
and other remaining prototype work are still partial. Preserve pre-existing
untracked `docs/handoff-full/` and `tmp/`. This checkpoint is not goal completion.


### Twenty-fourth continuation checkpoint — September 7, 2026

The full-workspace goal remains active. Stage 24 removes the earnings calendar's
twenty-company presentation limit by paging through the complete eligible pool.
Twenty remains the maximum companies in one request; this is not whole-market coverage.
The original worktree `/tmp/filings-earnings-pages-20260907`, branch
`codex/earnings-calendar-pages`, contains API commit `fe9e39d` and interface commit
`25725e3`. They are integrated as `907b828` and `cb8be9b`, following the frozen
PPI commits `9955107`, `ee7ab37` and documentation checkpoint `ff2c4c5`.

Watchlist scope retains every deduplicated saved ticker. Tracked scope combines
that watchlist with the existing eleven starter companies. Previous/next and
page selection expose the complete pool in groups of at most twenty, with an
explicit range, total and company list. Saved watchlist membership is unchanged.
Upcoming schedules, reported-release history and the Navigator's mixed preview
share the selected company page. Company paging remains separate from week navigation.

An empty watchlist requests `include_earnings=false` and retains economic schedules.
The API skips Yahoo estimates, indexed SEC confirmations and company-IR confirmations;
demo does not construct earnings fixtures, and empty reported history makes no request.
Default API behavior remains compatible; explicit lists over twenty still return 422.

Session anchors are separated by scope and runtime. Source requests retain abort,
mode and selected-company guards; obsolete results cannot populate another page.
Reported-source navigation preserves the exact filing, document and block without
changing the active company or consuming a question. An earnings-preview jump
intentionally selects its company while retaining the calendar scope/page and event.

Independent review reproduced an inactive-anchor defect: after visiting Watchlist
page three, switching to Tracked, then removing and re-adding its anchor ticker,
returning to Watchlist restored a stale page. Cleanup now checks every saved scope
and runtime group on watchlist changes, while preserving eligible tracked anchors.
The original reproduction and **93 focused interface tests across four files pass**.
The isolated package route case passed in the final Linux image.

The first assembled browser run exposed a production regression: in demo mode,
a failed schedule hid independently available reported exhibits. The main-branch
fix restores that history while its own query still validates runtime and scope;
healthy demo schedules retain their illustrative cards. New live/demo mounted
regressions target the exact last-page companies and pass independently (two cases).
Final assembled reruns remain pending.

**Final acceptance.** `make check` passes 4,584 backend tests with one opt-in
corpus-anchor skip, 165 golden IDs, compilation and dependency checks. Ten
separate integration tests skip because TEST_DATABASE_URL is unset. All 1,105
interface tests across 74 files, TypeScript, generated types and production build
pass. All 70 browser workflows pass after the outage fix.

The new browser contract reaches forty-five fictional companies in 20/20/5 pages,
opens company 45's exact reported accession/document/chunk and returns to the
same reported page without changing the active company or consuming a question.
It retains the watchlist, checks empty economic-only selection and produces
390/320-pixel screenshots; root visually inspected both without page overflow.
Shared tracked-only preview navigation is separately covered by the focused UI
tests. These fixtures do not establish availability for forty-five real issuers.

The final local image `filings-analyst:earnings-pages-qa-20260907` is
`sha256:12c763dd5d521a3c1128cf11dda6d38f45d21aff2045d0f179deaf4a6be74694`.
All 46 checked runtime/lock paths, five assets and six build inputs match the
workspace; the primary script is `index-DUZAcJNA.js`. Linux/Python 3.12.10 passes
the new isolated calendar route checks and all retained source/financial replays:
fourteen PDF cases (thirteen accepted, one exceptional Housing release withheld),
three FOMC HTML sources, both PPI dates, Michigan's 3/6/6 values, Meta's 225 rows
and 33 observations (31 available, two unsupported), and twelve statement books.
The financial replay retains 232 graphs and 1,692 filed-leaf occurrences with
one snapshot load per company. The package uses network-disabled/read-only
execution, no credentials or database, and the existing hash-verified tokenizer
fixture. Provisional pre-fix outputs remain in `before-outage-fix/`.

Actual local API checks at 23:07:45 UTC preserve exact demo MU/F selection, 21
demo economic events for an empty watchlist, and 72 live economic events from
12 feeds with no earnings. Live coverage remains explicitly degraded; it is not
claimed as a fully available schedule. Lists over twenty still return HTTP 422.
The live reported view returns eighteen indexed exhibits for AAPL, HOOD, MSFT,
NVDA and TSLA. Root opened NVIDIA's August 26 source, accession
`0001045810-26-000073`, document 31 `q2fy27pr.htm`, selected chunk 107543 and
focused block `document-31-0-985f78aa3f4d`. Returning to Calendar retains Reported,
the same five companies, active META and Questions 0/40. The 898-pixel live screen
has no page overflow and serves the final script. Demo :8532 and live :8533 run
the final source/build; the prototype :8590 remains available.

Evidence: `/tmp/earnings-pages-stage24-20260907/` contains phone images, original
outage context, actual API records and `live-ui-result.json`.
`/tmp/earnings-pages-linux-qa-20260907/RESULT.md` and `validation.json` record the
final package. Full logs are `/tmp/earnings-pages-backend-full-20260907.log`,
`/tmp/earnings-pages-ui-final-20260907.log`,
`/tmp/earnings-pages-build-final-20260907.log` and
`/tmp/earnings-pages-browser-final-20260907.log`. The initial browser failure,
new failing reproduction and passing focused fix remain in the matching
`browser-full`, `outage-reproduction` and `outage-fix` logs. The original isolated
worktree remains available but predates the main-only outage fix; use main for
the next build. Preserve its untracked `web/node_modules` symlink.

No new source adapter, paid provider, model call, ingestion, database mutation or
deployment is introduced by this slice. Wider source/corpus coverage and remaining
prototype work stay partial. Preserve historical checkpoints, including the PPI
image's original scope, and pre-existing `docs/handoff-full/` and `tmp/`.


### Twenty-fifth continuation checkpoint — September 7, 2026

**Source-notice usability is implemented and verified locally; Robinhood KPI
extraction is still undergoing independent review at this checkpoint.** This
continues the full prototype goal rather than declaring the full build complete.

Commit `6e68e6f` replaces the repeated calendar policy with one compact source
status and a native Sources and coverage disclosure. Demo/synthetic status and
live degraded/unavailable warnings remain visible before opening it. The full
provider policy, exact coverage window, per-feed status, timestamps and safe
source links remain accessible. The independent review caught an overly specific
announcement link label; the final component retains neutral Original source
because these links also include provider calendars and SEC search pages.

The document reader now displays source integrity or indexed-passage limits in
one short line, with the complete explanation in Coverage and reading details.
Only identical coverage/message strings are deduplicated; different warnings
remain. Synthetic documents retain an explicit warning. Reported earnings shows
one visible filing-wide question-scope explanation, associated through accessible
descriptions with every exhibit action group. Exact exhibit reading and filing
question scope are unchanged.

Validation: 1,108 UI tests across 74 files, TypeScript/build checks, and all 71
browser scenarios passed. The new phone scenario opens/closes source details with
Enter/Space and retains demo status and zero question use. Existing reported
history outage, source reading, comparisons and calendar paging scenarios pass.
The original focused run found an existing broad text selector matching both the
new summary and hidden detail; it now asserts the exact always-visible limitation.
Final assets are `index-COwuXmgY.js` and `index-DU91WkNG.css`. Logs:
`/tmp/source-notices-ui-full-20260907.log`,
`/tmp/source-notices-build-20260907.log`, and
`/tmp/source-notices-browser-full-20260907.log`.

Root also checked the actual live app on :8533. Calendar coverage is explicitly
degraded, 13/15 sources available. Eighteen reported exhibits have one visible
scope note and eighteen correctly described action groups. NVIDIA's exact August
26 exhibit `q2fy27pr.htm`, accession `0001045810-26-000073`, opens with verified
cached-source integrity and one copy of its normalization explanation. Expanding
and closing that detail preserves the source. Returning to Calendar retains
Reported, active META and Questions 0/40; page width and viewport are both 898px.
`/tmp/source-notices-stage25-20260907/validation.json` records these checks.

The original LULU credential retry remains successful, as recorded in
`INGESTION-RECOVERY-result-LULU-retry-2026-09-07.json`: one document, 178 passages,
one embedding dispatch, unrelated filings/facts unchanged. This continuation
read that result; it did not repeat the paid run or expose credentials.

Pending integration: branch `codex/hood-operating-metrics` in
`/tmp/filings-hood-metrics-20260907` contains a bounded cached-DOM and indexed-text
adapter for Funded Customers, Total Platform Assets, Net Deposits and Robinhood
Gold Subscribers. Do not claim it is integrated until the review, actual bounded
SQL selection, full backend checks and packaged replay below are complete.
Independent source expectations and the475-chunk capture are in
`/tmp/hood-metrics-source-20260907/`. Package scripts are prepared but not executed
under `/tmp/source-notices-hood-linux-qa-20260907/`; their readiness guard remains
closed until review acceptance. The Stage24 package remains the last verified
image and does not contain the new Stage25 interface.

Remaining feature audit: `/tmp/prototype-gap-stage25-20260907.md` identifies
Microsoft source-bound Cloud/Azure/RPO narrative metrics and a Meta narrative
history view. Microsoft source audit is in progress; no new parser is implied.
ISM-authored current releases and a durable public listing are readable, but the
publisher's explicit content-use notice requires a separate source/product
decision before enabling a reusable connector. Its future-date calendar still
redirects to SSO. No ISM connector, paid provider, deployment or corpus recovery
was enabled. Preserve pre-existing `docs/handoff-full/` and `tmp/`.

### Twenty-sixth continuation checkpoint — September 7, 2026

**Implemented and verified locally: reviewed Robinhood KPIs and Meta narrative history.** The expanded
client-value goal remains active; this slice completes identified public-company
source and workflow gaps rather than declaring the full program complete.

Client outcome: individual investors, analysts and advisors can inspect the four
Robinhood operating measures in their exact reported table, and compare Meta's
already-extracted observations across filing versions without repeatedly changing
the selected filing. The expected benefit is less manual source assembly while
preserving the definitions, original periods and limitations behind each value.
No timed efficiency or independent client-usefulness score is established here.

Acceptance for this slice: preserve Robinhood's current/prior amounts and printed
changes, mixed stock/flow bases and native units; reject changed definitions or
conflicting source identity; preserve definition and limitation evidence through
source navigation and export. For Meta, keep monthly averages, quarterly YoY and
annual YoY in separate history groups, retain repeated source versions and
unverified readings, disclose the eight-period display bound, and export every
selected source record. Desktop/phone source visits must return to history without
using a generated-answer request. Integration requires focused regression checks,
the full offline backend/UI suites, built-app browser checks, actual bounded
read-only source selection, and the prepared local Linux source replay. Those
checks passed as recorded below. No deployment is claimed by this checkpoint.

Commit `1e5a4a6` integrates the reviewed Robinhood adapter from `295e34a`. Its four
measures retain the June 2026 filing's exact DOM column ownership, matching
indexed passages, explicit scales and printed prior/current changes. It does not
infer USD from a dollar symbol or map Total Platform Assets back to the older
Assets Under Custody definition. Source review found and fixed a changed Gold
definition still being treated as an instant count, conflicting Ending Funded
Customers rows being ignored, and insufficient cached-document DEI validation.
Normalization requires the four full definitions independently reviewed in this
filing. Changed definitions leave the affected printed row readable with an
unavailable normalized value and unknown stock/flow basis. Other supported rows
remain useful; unsupported layouts retain the existing generic source fallback.

Every value/change citation retains its definition and the issuer's measurement
limitations. Its explicit navigation chunk remains `112748` so the richer source
bundle cannot redirect the Reader to an earlier definition passage. Instant
citations say As of June 30; the printed table's three-month column headings stay
intact, and the row cells identify period-end stocks separately from Net Deposits.
The bounded selector gives the verified summary priority within the existing four
tables per filing and 48-table response cap. Actual source selection took 44 ms;
the cold local parser took about 5 seconds in this run. This is one developer
machine observation, not an institutional load or latency guarantee.

Commit `19e3324` adds Meta's source-version history inside Compare filing versions.
Monthly-average DAP, quarterly YoY and annual YoY occupy separate groups, each
limited to its latest eight exact reported period labels. Repeated observations
retain their filing versions; unfamiliar periods remain explicit outside the
tables. The original filing views and clearly labelled full-history CSV retain
older records. No missing quarter, cross-version growth or discontinuation is
inferred. Independent review found no actionable correctness issue in this view.

Verification evidence:

- 4,648 offline backend tests passed, with one opt-in corpus-anchor audit skipped.
  1,124 UI tests across 75 files passed, as did TypeScript and the production build.
  All 71 built-app browser scenarios passed. Compilation, 165 golden IDs and
  dependency consistency also passed. Logs are `/tmp/goal-stage26-backend-20260907.log`,
  `/tmp/goal-stage26-ui-20260907.log`, `/tmp/goal-stage26-build-20260907.log` and
  `/tmp/goal-stage26-browser-20260907.log`. Disposable-database integration and a
  paid answer benchmark were not rerun; this slice adds no database writes.
- Actual bounded SQL, cache parsing and assembled API acceptance passed in
  `/tmp/goal-stage26-live-hood-20260907/live-validation.json`. The source is HOOD
  CIK 1783879, accession `0001783879-26-000114`, document 656. All eight current/prior
  amounts, native units, dates, mixed bases, printed 7/32/NM/39 changes and 17
  citations agree with the independent source contract. Full 475-chunk and actual
  19-candidate fixture replays are also retained under `/tmp/hood-review-20260907/`.
- Root inspected the actual live UI: the four reviewed Robinhood rows are selected
  first; Gold source inspection retains definitions/limitations and opens document
  656 at chunk 112748 with HTTP 200. Returning to the table shows the printed
  changes and explicit NM limitation. Meta history reports 33 retained records,
  with three older DAP periods outside the displayed groups; its 2025 annual ad observation opens the
  exact `0001628280-26-003942` source and returning restores history. Questions
  remain 0/40. Phone and wide browser fixture screenshots are
  `/tmp/narrative-history-phone-20260907.png` and
  `/tmp/narrative-history-wide-20260907.png`.
- Production CSV helpers were replayed over the saved actual live responses.
  `/tmp/goal-stage26-live-hood-20260907/export-validation.json` verifies all eight
  Robinhood cells, complete definitions and 17 unchanged source records, plus all
  33 Meta observations and their full original citations: 31 available and two
  unverified. Three older DAP periods omitted from the visible history remain in
  the full export. The first temporary vite-node attempt could not resolve an
  external script; the successful serializer replay used the installed bundler
  without changing application sources.
- The prepared Stage25 Linux package runner was completed against this final
  checkpoint. Image `filings-analyst:source-notices-hood-qa-20260907`, ID
  `sha256:b2f6874e6a251e41244d342950b6b931379bdc712faa9a9e9d8beb42e1c6022a`,
  passes all 20 replay entries, including the fourteen PDF cases, Meta, FOMC,
  Michigan, financial comparisons, empty calendar company scope and Robinhood.
  Its 47 checked source/lock files and all five built assets match the workspace.
  Replay ran with network disabled and read-only inputs/root. Results and final
  hashes are in `/tmp/source-notices-hood-linux-qa-20260907/`; final application
  asset is `index-7TPAYVlY.js`, stylesheet `index-DU91WkNG.css`.

Root executed the previously reviewed Microsoft capture, without source fetches,
ingestion or model calls. `/tmp/msft-narrative-source-20260907/indexed-original-chunks.json`
contains 39 original rows from 19 bounded candidates in the two exact audited
documents; SHA-256 `06a94fdf61ccac22d5a7b13d8d71556dd63e986d8d81b0d2f8eaac2a2cc51ad5`.
Independent mapping of quote/period/unit/definition ownership passed and is saved
in `/tmp/msft-narrative-source-20260907/INDEXED-ACCEPTANCE.md` and
`indexed-acceptance-contract.json`. Five supported observations map to exact
indexed owners; dated commercial RPO is in chunk `102507`, offsets `[870,1068)`.
The exhibit's undated RPO stays separate. Raw annual USD contexts remain raw-source
proof and must not become invented indexed citation spans.

Next bounded source work: implement Microsoft Cloud revenue, Azure and other
cloud services reported growth, and dated commercial RPO using that reviewed
contract. Extend the explicitly Meta-only narrative schema deliberately for
quarterly/annual revenue, quarterly/annual reported YoY, and instant backlog;
preserve exact source, period, unit and definition owners. The Microsoft parser
is not implemented at this checkpoint. Broader source recovery, supported
monitoring, professional collaboration, measured client outcomes and competitive
evaluation remain open under the standing mandate. The full goal remains active.

The separate local validation server on `127.0.0.1:8534` serves this integrated
checkpoint; the pre-existing `:8533` process was not restarted. No provider
purchase, new ingestion, model call, external notification or deployment ran.
Pre-existing `docs/handoff-full/` and `tmp/` remain untouched by product commits.

### Twenty-seventh continuation checkpoint — September 7, 2026

**Implemented and verified locally; not deployed.** This continuation read the
new user goal attachment and continued the standing mandate. The client outcome
is to inspect Microsoft's reported Cloud revenue, Azure growth and commercial
backlog without confusing quarters, fiscal years, units, or observation dates,
then preserve the supporting context through history, source inspection, pins,
copying and exports. The parallel workflow audit also reproduced and repaired
period/source metadata loss in existing research memos.

Implementation commits are `e38b259` (Microsoft source extraction and validation),
`742832c` (research memo preservation), and `5a06a4f` (connected interface).

- `disclosure_msft.py` and `disclosure_msft_source.py` inspect bounded existing
  indexed passages and integrity-checked cached originals. The query allows at
  most 18 selected annual/earnings versions, one unique primary or EX-99 owner,
  32 matching passages plus neighbors, 20,000 characters per passage and 12 MB
  per cached original. No source fetch or ingestion is added.
- The response deliberately extends narrative observations with explicit
  quarterly/annual revenue and instant-balance bases, source-owned period ends,
  currency, scale, printed resolution and separately cited period/unit/definition
  owners. Meta's new optional fields remain null or empty; its source meaning is
  unchanged. Printed tokens bind to normalized values and their resolution.
- Indexed offsets retain original chunk content and hashes. Original inline
  unit/context/value metadata retains cached-document offsets and its own hash,
  element ID and filing identity; it never impersonates an indexed passage.
  Duplicate/conflicting raw identities, dimensions, dates, source clauses and
  qualification changes withhold normalization. Definitions belong to their
  contemporaneous annual document even when supporting a release observation.
- History separates revenue, reported growth and dated balances. Its exported
  source rows carry each supporting source's own filing identity. New CSV fields
  are appended after existing columns. The evidence pane opens context references
  independently, copies them with their original attribution, and retains the
  complete reference graph in saved pins. Raw metadata has an inspectable extract
  and original-source link without a false indexed-reader location.
- Research memos now retain period labels, starts/ends/bases, source versions,
  filing/snapshot dates, document/chunk identities, offsets/hashes, native printed
  resolution, distinct selected/full texts, and nested source inputs. Missing
  dates remain unknown. Successful note-save times and unsaved/conflict/unconfirmed
  states survive export. Existing safe text/link handling remains covered.

**Actual source acceptance.** A fresh route execution used one repeatable-read,
read-only database transaction, with a five-second statement timeout and rollback.
It read 118 original rows across the 17 currently selected versions and returned
8 narrative observations: 6 available and 2 unavailable. Independent inspection
of the original source bytes establishes the following bounded result:

| Observation | Original period | Result |
|---|---|---|
| Microsoft Cloud revenue | Quarter ended June 30, 2026 | $59.3 billion; USD resolution 100 million |
| Azure and other cloud services revenue growth | Quarter ended June 30, 2026 | 43% reported YoY; one percentage-point resolution |
| Microsoft Cloud revenue | Fiscal year 2026 | $214.4 billion; USD resolution 100 million |
| Azure and other cloud services revenue growth | Fiscal year 2026 | 41% reported YoY; one percentage-point resolution |
| Commercial remaining performance obligation | As of June 30, 2026 | $678 billion; USD resolution 1 billion |
| Exhibit commercial backlog headline | Observation date not established | Printed $678 billion remains readable; normalized amount unavailable |
| Microsoft Cloud revenue | Fiscal year 2025 | $168.9 billion with its own identical reviewed definition and USD context |
| Microsoft Cloud revenue | Fiscal year 2024 | Printed $137.4 billion retained; normalization unavailable because the contemporaneous definition differs |

The FY2024 version is not overwritten by a later $137.7 billion comparative.
That preservation does not establish a complete historical series or unchanged
business scope. Cloud revenue, Intelligent Cloud segment revenue, Azure growth,
commercial backlog and total-company backlog remain distinct measures.

The refreshed actual API response, query rows, and validation are in
`/tmp/goal-stage27-live-msft-20260907/`. Production CSV, copy, pin and memo helpers
were replayed over all eight observations: 55 source records remain unchanged,
all eight complete saved graphs survive, and CSV rows preserve their individual
source owners. `serializer-validation.json` records the checks. The independent
report and original-byte/replay hashes are in
`/tmp/msft-stage27-acceptance/ACCEPTANCE.md` and
`final-acceptance-manifest.json`. All 49 independent adversarial probes pass:
26 parser, five raw-source ambiguity, seven response-model and eleven UI cases.
Exact current-source fixtures are checked in, including losslessly compressed
original annual/release HTML; browser interface fixtures are explicitly synthetic.

**Verification.** The final backend suite passes 4,697 tests, with one optional
corpus-anchor check skipped. All 1,183 UI tests and all 72 browser scenarios pass;
51 targeted history/UI tests also pass after the final clarification of the
unverified-history copy. Build/types, compilation, 165 golden IDs and dependency
consistency pass. No new database integration-write acceptance is claimed.
Browser scenarios cover wide/phone selection, period groups, source navigation,
save/reload/reopen, raw source distinction, full-history CSV and memo export with
zero answer calls. Screenshots are
`/tmp/microsoft-disclosures-{wide,raw-phone,history-phone}-20260907.png`.
The actual local interface separately verified all current figures, the undated
exhibit limitation, annual definition navigation into the original document,
and FY2025/FY2024 history treatment. Questions remained 0/40.

The final local image `filings-analyst:source-notices-msft-qa-20260907`, ID
`sha256:d6880c1eed9e4fb5a205c43044e1bf9f17ffec06e3f07d86eb8717151a4fa62d`,
passes 22 offline package replay entries, preserving the prior 20 cases and adding
both the fixed six-observation Microsoft replay and the eight-observation selected
history replay. All 49 checked source/lock files and all five built assets match
the workspace. Inputs/root are read-only and networking is disabled. The final
runtime replay took 31.558 seconds; artifacts are in
`/tmp/source-notices-msft-linux-qa-20260907/`. Final app asset is
`index-C5-fMD70.js`; stylesheet is `index-DU91WkNG.css`. A temporary package
expectation was updated to require null/empty new Meta fields while preserving
exact equality of all pre-existing source values and citations.

**Next planned work.** The bounded audit in
`/tmp/goal-stage27-next-workflow-audit.md` ranks a versioned, searchable personal
investigation record as the next substantial workflow: two investigations for
one company, complete linked evidence/answer snapshots, separate supporting and
opposing user classifications, immutable dated updates, and cross-company search.
Acceptance should prove that V1 remains inspectable after V2, missing/conflicting
storage stays visible, and exports preserve the exact selected version. This is
prospective work, not implemented history or professional collaboration.
Continue remaining source/calendar coverage, durable investigations, monitoring,
permissions/review, representative-client outcomes and dated competitive evaluation
under the full mandate. No superiority or complete-goal claim is established.

Local validation server `127.0.0.1:8535` serves the current API/build (owned process
2727; execution session 33568). Earlier `:8533` and `:8534` servers were not
restarted. The browser handoff is on Microsoft history. No provider purchase,
new ingestion, paid model call, external notification or deployment ran.
Pre-existing `docs/handoff-full/` and `tmp/` remain outside product commits.

### Twenty-eighth continuation checkpoint — September 7, 2026

**Implemented and verified locally; not deployed.** The client outcome is to keep
several company research questions, their evolving conclusions, supporting and
opposing evidence, assumptions and follow-up questions as a searchable personal
record. A client can revisit the exact earlier update and its original sources
after changing the conclusion or removing the source from the saved library.
The full standing goal remains active; this milestone is personal investigation
continuity, not completed professional collaboration or comparative superiority.

Implementation commits are `4b09f4c` (snapshot persistence), `bde5f2a` (exact-record
search and export), and `10ac2a6` (connected investigation interface).

- Company notes now support several separately named investigations. The draft
  records a research question, personal conclusion, assumptions, open questions,
  reconsideration conditions and complete copies of saved pins/answers. Supporting,
  opposing and context classifications are explicitly personal judgment. Attached
  reports, mixed-company sources, synthetic flags and missing-source limitations
  retain their original identities and content.
- Drafts autosave in browser storage; explicit Save update preserves an immutable
  dated version and its parent updates. Sources are embedded rather than looked
  up by current library ID. The saved version is read-only, and revising it starts
  a separate draft. Source inspection retains the investigation selection, so
  returning from the evidence pane recovers the selected work.
- Separate UUID update keys and editor-owned draft keys preserve concurrent work.
  Simultaneous saves can form separate current updates; none wins by timestamp.
  The author reviews each current update and explicitly records a combined update
  while deciding its text and attachments. Ancestry combination never silently
  merges content. Failed saves retain both the original pending update and later
  draft edits; retries preserve the pending update's ID and creation time.
- Readback determines saved, unsaved or unconfirmed status. Missing, changed,
  unreadable, oversized and unknown-schema records remain visible as limitations;
  original stored bytes are left untouched. Retained readable local work remains
  inspectable/exportable. Reserved object-key identities are rejected, record-size
  limits apply to the complete serialized envelope, and a 5,000-version history
  probe confirms ancestry checking does not depend on recursive stack depth.
- Navigator search covers all companies' draft/update questions, conclusions,
  assumptions, saved answers, report tables and source text. An older saved update
  opens that exact version. A draft result first opens the matched original for
  read-only inspection/export; explicitly continuing can resume an existing editor
  copy with later edits, with an explanation. Private search terms and investigation
  content are not sent to the filing-search or answer endpoints.
- Investigation Markdown exports retain the exact selected record, source graph,
  personal classifications, unknown values, period/unit/precision metadata and
  current save status. Dynamic text fences keep embedded Markdown/HTML literal.
  The company memo's scope remains its note, pins and saved answers; investigation
  draft/version exports are separate and that scope is stated in the interface.
  Field limits are visible and the phone view fits without horizontal overflow.

**Independent acceptance.** The documented manual baseline is the previous
company note plus separate source/answer library and manually retained memo files;
no user timing comparison was performed. The independent acceptance suite passes
32 tests covering original Microsoft source graphs, source-library deletion after
V1/V2, original company identities, zeros, unavailable/conflicting citations,
mixed source modes, judgment labels, concurrent saves, idempotent recovery,
unknown/malformed storage, version ancestry, exact old-version search/export and
report-only search terms. Independent review exposed reserved-key record loss,
repeated restored-draft duplication and search substitution of a later edited
draft. Each was fixed and covered before acceptance. Root separately corrected
the external-draft overwrite boundary and reviewed the resulting persistence path.

**Actual source evidence.** Production pin, investigation persistence, search
and export helpers replayed all eight observations and 55 source records from the
previous checkpoint's captured actual Microsoft response. V1 retains every
original graph after V2 and a store reload; its export retains unavailable values,
source owners, hashes and printed resolution. Artifacts are under
`/tmp/investigations-stage28-acceptance/`: `verify-actual-sources.ts`,
`actual-source-validation.json`, `microsoft-investigation-v1.md` and
`microsoft-investigation-v1.json`. This replay uses isolated in-memory Storage and
the existing actual response; it is not a fresh source fetch or database write.
The validation records input/export SHA-256 hashes.

Root also used the actual local interface to create a question, navigate to
Microsoft's quarter-ended-June-30-2026 Cloud disclosure, attach its full source
graph, save V1, revise V2, remove the V2 attachment and original library pin, search
V1, reopen its original period/unit/definition sources and recover V1 after reload.
The final draft-search inspection behavior was separately inspected in the actual
preview. Questions remained 0/40. The retained QA investigation is explicitly named
`QA · Microsoft Cloud scope`; its conclusions are acceptance text, not client work.

**Final verification.** All 1,262 UI tests pass across 82 files, including 79 new
investigation tests; the final production build/types pass. All 75 browser scenarios
pass with a fresh isolated demo server, including the prior 72 scenarios and three
new investigation journeys. The new journeys verify two investigations for each
of two companies, old-version search after source deletion/reload, phone export,
original raw/indexed source reopening, unconfirmed-version export, and exact-draft
inspection before explicitly continuing a later copy. They assert zero answer
calls and no private research/search text in outgoing requests. Their retained
source-text fixtures are explicitly synthetic. Screenshot:
`/tmp/investigations-stage28-saved-phone-20260907.png`.

Final logs are `/tmp/goal-stage28-ui-tests-final.log`,
`/tmp/goal-stage28-investigation-browser.log` and
`/tmp/goal-stage28-browser-final.log`. Independent findings, limits and hashes are
in `/tmp/investigations-stage28-acceptance/ACCEPTANCE.md` and
`acceptance-manifest.json`. Final app asset is `index-B6MasE0X.js`; stylesheet is
`index-D-uK9aif.css`. This slice changes the frontend only. The backend/source
extraction checks and Linux image recorded in checkpoint 27 were not rerun or
represented as a new package; the current built app was verified through its
local FastAPI static-serving path.

**Limits and next planned work.** This is browser-local personal research.
Account sync, server backup/import restoration, team permissions, authenticated
authorship, reviewer handoffs and persistent background monitoring remain open.
No representative-client study, 100-task/20-issuer benchmark, 50% efficiency result,
institutional-readiness claim or dated competitive advantage is established.
The next bounded audit recommends connecting published economic release vintages
to investigations as explicit economic-context snapshots, preserving original
units, revisions, release timing and source ownership without relabeling them as
SEC filing evidence. The plan is in `/tmp/goal-stage28-next-workflow-audit.md`;
it is prospective work. Preserve both calendars and all prior source workflows.

Local validation server `127.0.0.1:8535` continues to serve the current built app
and unchanged API. Earlier local servers were not restarted. No provider purchase,
new ingestion, paid model call, external notification or deployment ran.
Pre-existing `docs/handoff-full/` and `tmp/` remain outside product commits.

### Twenty-ninth continuation checkpoint — September 7, 2026

**Implemented and verified locally; not deployed.** The client outcome is to
preserve the published economic context that informed a company investigation,
then reopen the exact earlier view after later releases and conclusions change.
An analyst can retain distinct producer-price vintages; an advisor can retain
survey and employment observations without confusing their populations, units or
publication clocks. The baseline required manually copying release cards into
notes and separately retaining their source context. No client timing improvement
has been measured. The full standing goal remains active.

Implementation commit is `9860286`; independent acceptance tests are `fba4632`.

- Published economic readings now offer an explicit attachment action. The client
  chooses the company, named investigation and exact working draft or saved update,
  or creates a named investigation with its research question. The complete release
  is attached as Context and the selected draft opens. Save update preserves it as
  a dated immutable version. Supporting/opposing labels remain personal judgment.
- An economic attachment copies one exact release and its response provenance.
  It preserves readings, native units, basis, seasonal adjustment, prior-period
  and prior-estimate values, revisions, range endpoints, source excerpts, URLs,
  supplied hashes, coverage notes and synthetic flags. Publication timestamp,
  date-only or unknown publication, retrieval/check times, policy decision and
  effective date remain distinct. Saving does not calculate new economic changes.
- Source identity remains economic publisher context under the chosen research
  company. It does not become a SEC citation or verified filing answer. Saved
  inspection reads the embedded release; later queries cannot substitute a newer
  vintage. Capture-time latest/availability flags do not claim current freshness.
  Mutable publisher links and the absence of a complete original-document archive
  are explicit limitations.
- Local cross-company search and exact-draft/update exports include the original
  readings, source text, coverage and limitations. Markdown retains readable
  financial meaning and the complete original JSON record. Existing company memo,
  filing pin and saved-answer workflows remain available.
- Schema 2 admits economic attachments. Original schema-1 pin/answer records stay
  readable and their stored bytes are unchanged by hydration. New explicit edits
  and updates use schema 2 under the stable key namespace. Unknown schemas remain
  untouched and visibly unavailable. Invalid, inconsistent or oversized snapshots
  are rejected without shortening existing research.
- Final review corrected two attachment boundaries: a rejected aggregate size
  must not leave an empty new investigation, and a destination whose question or
  content changed after display must be reviewed before attaching. Both repairs
  have focused regressions. Complete source rendering is shared with the calendar
  so saved and currently displayed readings preserve the same interpretation.

**Independent acceptance and actual sources.** All 65 independent economic
investigation checks pass. They cover all eleven supported families, immutable
V1/V2 behavior after source replacement/reload, unknown clocks, original source
ownership, financial bases, revisions, malformed/oversized records, unknown schemas
and failed-save recovery. Shared automated fixtures are explicitly synthetic;
their retained API/parser/test origins and hashes are recorded. An additional
four-case replay executes the prior checkpoint's schema-1 store alongside the new
store: old clients preserve unreadable new records, concurrent UUID writes retain
both histories, new clients require review of competing updates, and unknown
future schemas remain untouched. This replay uses isolated in-memory Storage;
artifacts are in `/tmp/economic-investigations-stage29-schema-compatibility/`.

The root actual-source replay preserves seven economic snapshots and sixteen
readings from six previously captured API responses alongside the eight actual
Microsoft filing snapshots retained in checkpoint 28. It starts with the original
schema-1 investigation, creates a schema-2 update, saves a later changed view and
reloads the store. Original schema-1 bytes, complete publisher payloads and exact
historical search/export remain intact. This is preservation evidence using prior
captures, not a new source fetch, source coverage assessment or database write.
Artifacts in `/tmp/economic-investigations-stage29-acceptance/` include
`verify-actual-sources.ts`, `captured-actual-responses.json`,
`actual-source-validation.json`, `economic-context-investigation-v2.md` and its
JSON record. The independent agent checked the input and exported-file hashes.

**Final verification.** All 1,404 UI tests pass across 86 files, including 142
additional checks. Production types/build pass. Both new browser journeys pass:
an analyst preserves January and July PPI separately, searches the original
Microsoft update from another company on a phone after current data is cleared,
and exports that exact snapshot; an advisor retains Michigan's unknown publication
clock alongside employment's revised job counts and unemployment rate. The tests
confirm that reopening retained economic research makes no publisher/economic
query or answer request and sends no private question text. The retained phone
screenshot is `/tmp/economic-investigations-stage29-ppi-phone-20260907.png`;
root and independent visual inspection found readable values with no overflow.

The complete browser run exited successfully across 77 scenarios: 75 passed on
their first attempt and two existing metrics/report-reuse scenarios passed on
retry after five-second waits. Both new journeys passed on their first attempt.
A subsequent run of all four scenarios in the two affected files, repeated five
times each with retries disabled, passed all 20 checks without code or timeout
changes. Bounded review identified no concrete product defect; the cause remains
unestablished. Original failure logs remain, but the subsequent Playwright run
cleared the original failure artifacts. Preserve first-attempt traces and request
timings if it recurs; do not describe this as a clean 77-first-attempt pass.

Logs are `/tmp/goal-stage29-ui-tests-final.log`,
`/tmp/goal-stage29-economic-browser.log`, `/tmp/goal-stage29-browser-final.log`,
`/tmp/goal-stage29-browser-timing-check.log` and
`/tmp/goal-stage29-build-final.log`. Independent acceptance, baseline and file
hashes are in `/tmp/economic-investigations-stage29-acceptance/ACCEPTANCE.md`
and `acceptance-manifest.json`. Final app asset is `index-CKXySkXQ.js`;
stylesheet is `index-BPM27Rq6.css`. This is a frontend slice. Checkpoint 27's
backend checks and Linux package were not rerun or presented as a new package;
the current build was verified through local FastAPI static serving.

**Limits and next planned work.** Research remains personal and browser-local.
Account sync, complete source-document archives, restore/import, team permissions,
authenticated authorship, reviewer handoffs and persistent background monitoring
remain open. No representative-client usefulness study, 100-task/20-issuer
benchmark, 50% efficiency result or dated competitive advantage is established.
The next bounded audit recommends portable backup and reviewed local restoration
of whole selected investigations, including all available history, drafts and
embedded sources. Current single-record Markdown exports do not contain complete
ancestry, so importing a later update alone cannot establish a recovered working
investigation. The proposed acceptance is recover, inspect and continue after
browser loss without overwriting existing or concurrent work. The audit is
`/tmp/goal-stage29-next-workflow-audit.md`; this remains prospective work. Preserve
both calendars, all prototype capabilities and the remaining full-goal scope.

Local preview `127.0.0.1:8535` continues to serve the current build and unchanged
API; older local servers were not restarted. No provider purchase, ingestion,
paid model call, external notification or deployment ran. Pre-existing
`docs/handoff-full/` and `tmp/` remain outside product commits.

### Thirtieth continuation checkpoint — September 7, 2026

**Implemented and verified locally; not deployed.** The client outcome is to
recover selected investigation histories after browser loss, inspect the original
sources and continue the work without reconstructing earlier research. This serves
analysts, advisors, family offices and individual investors preserving personal
research. Previously, a Markdown export preserved one record and parent IDs;
there was no restore workflow or portable complete-history file. The new workflow
removes that reconstruction from the tested recovery journeys. No representative
client timing or measured efficiency improvement is established. The full standing
goal remains active; this continuation made verified implementation progress.

Core implementation is `7c7a643`, interface and interaction checks are `921b45e`,
and independent acceptance/browser tests are `f062ebb`. The transfer and storage
contract is recorded in the September 7 portable-recovery decision in
`DECISIONS-v1.2.md`.

- The investigation index now offers Back up or restore investigations, including
  when browser research is empty. Clients deliberately select whole investigations,
  prepare a dated snapshot, inspect its records and download it. Every available
  draft, saved update and embedded filing, answer/report or economic snapshot in
  that selection is retained, with original IDs, dates, ancestry and capture-time
  persistence status. Unselected research is excluded. The prepared file stays
  fixed when live work changes; clients must prepare again to include later edits.
- Local file selection and restore preview perform no storage writes. The preview
  identifies selected records, source classes, dates, duplicates, conflicts,
  concurrent histories and missing parents. A separate action restores that exact
  reviewed selection. Relevant destination changes require another review. A
  preview copied from another store or altered after preparation cannot authorize
  restoration.
- Restoration appends previously absent records in one immutable UUID batch. It
  does not write another editor's draft/update key. Exact duplicates add nothing;
  a complete readback is required before confirmation. Failed storage, quota,
  silent no-op writes and acknowledgement loss have explicit recovery paths.
  Concurrent different content remains in its original stored payloads; the
  ambiguous identity is unavailable or unconfirmed rather than chosen arbitrarily.
  No rollback deletes concurrent research. Older app builds preserve these batch
  bytes but require an updated app to index them.
- Strict validation rejects unsupported schemas, duplicate record IDs or decoded
  JSON keys, lost metadata, changed source fields and oversized files without
  shortening research. Limits are 25,000,000 UTF-8 bytes and 10,000 records, with
  existing per-record bounds retained. Imported source text stays literal;
  import does not verify an author, financial claim or present source availability.
- A genuine older Markdown export can recover its exact one-record block. Missing
  ancestry remains explicit and inspectable until compatible parents are recovered;
  contradictory known ancestry is rejected. Original drafts and updates remain
  unchanged when a client explicitly resumes an editor-owned draft, saves a later
  update and backs up the accumulated history again.

**Independent acceptance and actual evidence.** All 61 independent recovery checks
pass. They cover complete pin graphs, saved answers/reports, all eleven economic
families, selected branches/drafts, same-company and cross-company separation,
exact old search/export, missing-parent recovery, separate concurrent histories,
legacy fences, byte/count limits and storage failures/races. Review exposed and
repaired three concrete risks: silently accepted duplicate JSON keys, discarded
array metadata, and a same-ID unreadable native update arriving during restoration
of a draft that could otherwise produce a false success message. The final checks
reject the first two and preserve both payloads without confirming the conflicting
identity in the third. No acceptance finding remains open for this slice.

The final-core replay uses the original checkpoint-28 schema-1 Microsoft record
and checkpoint-29 schema-2 economic-context update. It preserves eight actual
filing snapshots and seven economic snapshots with sixteen readings from prior
captures. Six records across three investigations recover into empty isolated
Storage; original V1/V2 contents, source metadata, parent links, exact historical
search/export and input-file hashes remain unchanged. Explicit continuation yields
an eight-record backup that restores again into a third isolated store. An
independent artifact audit verifies the refreshed hashes and every original
record in the later backup. This uses prior captured sources, not fresh source
coverage or a real client's cleared browser.

The additional synthetic 5,000-version probe preserves 1,991,877 backup bytes
through prepare, preview, restore and reload. It measured 308.1 ms in Node 22.22.0
with in-memory Storage. This bounded process result is neither browser latency,
client task timing nor institutional durability evidence.

**Final verification.** All 1,507 UI tests pass across 89 files, including 103 new
checks. Production types/build pass. All 79 browser scenarios pass on their first
attempt in the final full run. The two new journeys recover a selected complete
history after isolated browser storage loss, inspect and export original source
records, continue and reopen the later update on a phone, and separately recover
a genuine single-record Markdown export followed by its missing parent. Repeated
imports add no duplicate records. The journeys assert no hidden answer requests
or private research text sent in requests.

The earlier targeted browser run failed two raw-string comparisons because
existing pin normalization changed object key order. Independent decoding proved
every original record field equal; the assertions now extract the exact exported
JSON independently and compare all fields strictly. This acceptance correction
did not alter product behavior. Its original logs and traces remain separate
from the corrected targeted and final full-run artifacts. The final phone capture,
`/tmp/investigations-stage30-recovered-phone-20260907.png`, was inspected for readable
content, wrapping controls and absence of overflow at 390 pixels.

Evidence is in `/tmp/investigations-stage30-acceptance/`, including
`BASELINE-AND-ACCEPTANCE.md`, `ACCEPTANCE.md`, `acceptance-manifest.json`,
`independent-artifact-audit.json`, `actual-recovery-validation.json`,
`selected-investigations-backup.json`, `continued-investigations-backup.json` and
`recovered-original-economic-view.md`. Final logs are
`/tmp/goal-stage30-ui-tests-final.log`, `/tmp/goal-stage30-build-final.log`,
`/tmp/goal-stage30-browser-final.log` and `/tmp/goal-stage30-actual-recovery.log`.
Final assets are `index-DKLuN3Ct.js` and `index-DpN1gY7y.css`. This is a frontend
slice; earlier backend/package checks were not rerun or called a new package.

**Limits and next planned work.** Backups contain private personal research and
copied source snapshots. Separate company notes, unattached saved libraries,
alerts, account state and complete publisher-document archives are outside this
format. Server backup, account synchronization, authenticated authorship, team
permissions, reviewer handoffs and persistent monitoring remain open. The
representative-client usefulness study, 100-task/20-issuer benchmark, 50% efficiency
target and dated competitive comparison remain unachieved.

The next bounded workflow is preparation through publication review for both
earnings and economic calendars: retain the event as understood before publication,
preserve individually identified research questions, deliberately associate later
evidence and record what each question resolves or leaves open in a later update.
Ticker, release family or nearby date alone must not verify an event-publication
match. The full proposed acceptance and comparison with source archival and corpus
coverage work is `/tmp/goal-stage30-next-workflow-audit.md`. Define the compatible
event/question record contract before implementation. This recommendation remains
prospective; preserve both calendars, the complete prototype and all remaining
source, collaboration, monitoring and evaluation goals.

Local preview `127.0.0.1:8535` remains available with the current build. No provider
purchase, ingestion, paid model call, external notification or deployment ran.
Pre-existing `docs/handoff-full/` and `tmp/` remain outside product commits.

### Thirty-first continuation checkpoint — September 8, 2026

**Outcome and status.** The bounded personal research cycle for both calendars is
implemented and verified locally. Clients can retain an original schedule, prepare
individually identified questions, select prior evidence, explicitly associate a
publication and record what each question resolves or leaves open. Earlier views
remain inspectable through local search, exact export and complete recovery. This
is a frontend workflow using existing source contracts, not new source coverage,
automatic event matching, background monitoring or deployment. The continuing
goal remains active; completing this slice does not complete the product mandate.

The previous goal work made verified progress through checkpoint 30 recovery;
the intervening user request also produced the committed fifteen-item completion
checklist (`4382e19`). The user now requires an interactive checklist with dated
work and evidence per item and deliberate movement to independent work when an
issue stops producing new evidence. The progress record and generated checklist
carry those requirements; `AGENTS.md` preserves the ongoing update policy.

**Client task and implementation.** Before this slice, calendar bookmarks retained
IDs and clients had to reconstruct the schedule, questions and publication review
in free text. The new explicit destination picker selects a company, investigation,
exact draft or saved update, and preparation. Earnings stay with their issuer;
economic research companies stay separate from their publishers. A complete
prospective record is validated before creation or resumption, so rejected source
content does not leave an empty investigation. A changed destination must be
reviewed again before the source is added.

The original event and non-event response provenance are retained intact. A later
schedule observation has its own captured source, date and client explanation.
Missing rows cannot imply cancellation or overwrite an earlier expected window.
Questions retain identity, expectations, prior evidence, later review evidence,
publication references, assessment and unresolved work. Addressed questions require
question text, review text and a retained source link; partial assessments also
require an unresolved item. These assessments are personal judgment. Every link
must resolve within its own record; referenced attachments cannot disappear
without revising the question. Notes remain editable separately from fixed source
identities and selection timestamps. Earlier immutable updates stay unchanged.

Reported earnings snapshots preserve issuer, accession, document, passage,
original excerpt, fiscal wording, release/filing date distinctions and complete
response provenance. Economic publications retain their existing complete returned
snapshot, including units, revision distinctions and unknown publication clocks.
Every event-publication relationship is a labelled client association. Same issuer,
family or nearby date does not prove correspondence. Wrong issuer or known wrong
family is rejected; unsupported families can keep questions and separately
selected research without inventing a match. FOMC minutes do not become decisions.

Conditional schema 3 is used exactly when calendar preparations are present.
Schemas 1 and 2 retain their prior bytes and semantics, and ordinary new research
without the property remains schema 2. Search, immutable update inspection,
concurrent-head review, backup preview and recovery all expose retained calendar
content. Limits are twelve preparations, forty questions per preparation, thirty-two
publications and twenty-four schedule observations, with visible text limits and
the existing whole-record and transfer bounds. Capture validates the complete JSON
tree before reading fields; duplicate decoded keys in native records are treated
as ambiguous without deleting stored bytes.

**Verification.** All **1,660 interface tests across 93 files** pass, including
153 new tests: seventy source-boundary checks, fifteen core checks, seventeen UI
checks and fifty-one independent acceptance checks. The production build and
types pass. All **83 browser scenarios pass on their first attempts in the final
full run** (1.3 minutes). Four new journeys cover confirmed earnings, estimated
earnings with a later schedule observation, producer prices and Michigan sentiment.
Each retains two questions and prior evidence, associates and reviews a publication,
removes current source rows/library entries, exports exact original and later
versions, backs up/restores isolated browser storage and continues the research.
The earnings journey opens the original retained accession/document/passage; the
economic journeys preserve the complete selected vintage. Private preparation text
does not enter requests and no hidden question is sent.

The first targeted run failed all four journeys and their configured retries on
two test-display assumptions after their source/recovery comparisons passed:
structured financial facts display a value/unit table rather than their optional
prose snippet, and an expanded calendar publication directly displays its economic
snapshot without a generic attachment's additional summary. Correcting those
assertions changed no product behavior or full-source equality checks. The separate
corrected targeted run passed all four first attempts in 17.8 seconds. Original
failure logs/traces are retained, distinct from corrected and final run artifacts.

The final-core offline replay retains original captured MSFT and AAPL earnings
exhibits and PPI, Michigan and employment publications through five investigations,
ten immutable updates and five drafts. All fifteen records restore unchanged;
original event/question identities, source fields, exact search/export and input
hashes survive. Thirty-two grouped checks pass, plus an independent thirty-two
grouped artifact audit across twenty-six files. A separate source-boundary replay
accepts all eighteen original indexed earnings records and twenty-five original
demo schedule rows. Synthetic preparation scenarios remain labelled; actual
publications can predate their illustrative schedules. This proves preservation,
not historical advance preparation or verified event matching.

Root inspected desktop and 390-pixel phone captures for readable publication
identity, date basis and economic readings. Phone document-width overflow checks
pass. Existing local preview `127.0.0.1:8535` serves the exact current index and
referenced asset bytes. Current assets are `index-D8GnUhb-.js` and
`index-LAPZkV3E.css`; no API/source query was needed for that static verification.

**Evidence and commits.** Acceptance artifacts are in
`/tmp/calendar-preparation-stage31-acceptance/`, including the predefined baseline,
`ACCEPTANCE.md`, `acceptance-manifest.json`, `independent-artifact-audit.json`,
`actual-publications-report.json`, original/recovered complete backups and ten
versioned Markdown/JSON export pairs. Input captures remain unchanged at
`/tmp/earnings-pages-stage24-20260907/reported-live.json`,
`/tmp/earnings-pages-stage24-20260907/demo-selected.json` and
`/tmp/economic-investigations-stage29-acceptance/captured-actual-responses.json`.
Final logs are `/tmp/goal-stage31-ui-tests-final.log`,
`/tmp/goal-stage31-build-final-transcript.txt` (captured UI-agent build session
81079, exit 0), `/tmp/goal-stage31-browser-final.log`,
`/tmp/goal-stage31-actual-publications-final.log` and
`/tmp/goal-stage31-preview-validation.json`. Browser artifacts use
`/tmp/calendar-preparation-stage31-full-browser`; the earlier targeted and corrected
targeted folders remain separate. Screenshots are
`/tmp/calendar-preparation-stage31-recovered-desktop-20260908.png` and
`/tmp/calendar-preparation-stage31-recovered-phone-20260908.png`.

Product/test commits are `fcbd47b` (original calendar/publication snapshots),
`3e2a043` (preparation, review and persistence), `8ce91c0` (connected interface) and
`68bf90b` (independent continuity acceptance). No backend/package checks were rerun
or represented as a new package. No ingestion, paid model/provider action, external
notification, database mutation or deployment ran. Pre-existing untracked
`docs/handoff-full/` and `tmp/` remain outside commits.

**Next work and remaining limits.** Next is complete original economic publication
preservation and reopening, including portable recovery. Current snapshots contain
returned readings/excerpts, not complete mutable publisher-document archives. The
read-only recommendation and alternatives are documented in
`/tmp/goal-stage31-next-workflow-audit.md`. Define source retention, safe rendering
and a bounded portable-asset contract before implementing this next workflow;
do not silently enlarge localStorage or substitute current content for an earlier
source. In parallel, an independently assigned source/task inventory is preparing
the company and historical benchmark coverage matrix. Its findings require their
own inspected evidence before being claimed as completed coverage.

The full prototype, remaining company/source/history gaps, reusable professional
deliverables, permissions and review, persistent monitoring and organizational
work remain within scope. Real-client studies, the 100-task/20-issuer benchmark,
90% correct-and-useful target in every audience, 50% efficiency target and dated
competitive comparison remain unachieved. No broad superiority claim is supported.

### Thirty-second continuation checkpoint — September 8, 2026

**Outcome and status.** The original economic source reader/archive/API foundation
is implemented and verified locally. Exact publication bytes can survive a mutable
publisher URL, process restart, simultaneous writers and an interrupted archive
write. Readings retain separate primary and comparison source identities. This is
the backend foundation for checklist item 2; browser-local original saving, source
viewing and portable-original recovery remain unfinished. The full goal is active.

The preceding link-only response verified the checklist server and answered the
user but made no product implementation progress. This continuation resumed the
next safe work without a blocker: source retention, independent acceptance and the
durable progress/benchmark records. Checkpoint 31 has also been moved after 30 to
restore chronological order without dropping its original evidence.

**Visible progress and independent work.** The interactive checklist now has one
authoritative status/activity source in `docs/goal-progress.json`, a generated
Markdown checklist, an inline view and the user's linked browser page. It preserves
all fifteen requirements, separate verified milestones, full dated activity,
evidence, next actions and dependencies. Whole-item completion requires its full
acceptance evidence. `AGENTS.md` records the user's requirement to update this
board and, after two attempts without new evidence, record the obstacle and next
experiment while advancing independent work. The local browser page is
`http://127.0.0.1:8536/filings-analyst-checklist.html`; it requires refresh for the
latest recorded state and is not a deployed public site.

Independent board QA passed all fifteen items, native pointer/keyboard expansion,
disabled evidence-based checks and all thirty stubbed inline follow-up controls.
320/360/736-pixel light/dark layouts fit without overflow. Two findings were fixed:
padded evidence paths caused two pixels of narrow-screen overflow, and follow-up
prompts omitted the selected item's current status. The standalone page omits
Codex-only controls. No actual follow-up messages or external requests were sent
by the QA harness. Root inspected the corrected narrow screenshot. Evidence is in
`/tmp/goal-progress-stage32-qa/`; the renderer's consistency check also passes.
After the final status updates, root repeated the six layouts and thirty stubbed
controls successfully in `/tmp/goal-progress-stage32-final-qa/` and inspected its
320-pixel capture. The board shows one complete item and fourteen verified
milestones; the broader original-source item remains open.

The independently assembled benchmark inventory is committed in
`docs/research-benchmark/BASELINE-INVENTORY-2026-09-08.{md,json}`. Root verified all
69 referenced file hashes. Existing golden data has 165 records across twelve
declared ticker labels and no audience labels; it is not the required client
benchmark. Sparse period observations and dated, differing result populations do
not establish a current acceptance score. The prospective matrix has 100 distinct
planned tasks across twenty nominated issuers: thirty individual, forty
institutional and thirty advisor tasks. Exact legal issuer identities, complete
source packs, answerability, independent usefulness grades and matched timing are
still unfilled. This advances the inventory/planning milestones in items 3 and 13,
without closing either requirement or rewriting old benchmark outcomes.

**Source implementation.** Six shared official PDF sources, DOL claims, BEA HTML,
Michigan HTML, FOMC statements and CPI/employment feeds retain exact response-body
bytes and original content-type metadata. Legacy text-only documents keep absent
bytes. Real PDF workers return canonical bounded base64; parent validation checks
source identity, body/hash/input equality, type, clocks and bounds. No existing
financial parser/calculation body changed. Structured hashes that were previously
absent remain absent, and decoded-text fingerprints retain their original meaning.

`original_sources` describes required URL/role/reading dependency paths and a
retained/partial/unavailable set of immutable captures. Each capture binds the
displayed release to its original bytes and inert extracted view. FOMC's prior
comparison keeps its separate statement URL, body and clock; the selection calendar
is not an archived publication. A feed original is the complete feed, not its
linked full release. No preservation failure permits a different source fallback
or discards already verified financial readings.

The separate local SQLite archive verifies canonical manifests, deduplicated
bodies/views and complete capture identities on read. Writer transactions check
the 250,000,000-byte payload and 5,000-capture limits before inserting all objects.
No automatic eviction or new source fetch occurs. These limits exclude physical
database overhead. Existing reader bounds remain unchanged. Healthy reads use a
read-only connection; a specific SQLite hot-journal error permits one bounded
existing-file rollback recovery before reading the same immutable identity.

The API's exact-ID source endpoints serve verified metadata/inert views and exact
attachment downloads. Missing or corrupted data stays unavailable, never replaced
by a mutable URL response. HTML downloads use an inert response policy and
`nosniff`; extracted text does not claim original visual layout. OpenAPI types
were regenerated, including the binary download response, and TypeScript checking
passes. No browser product interface or portable-backup format changed here.

**Verification and repaired findings.** The final economic regression command
`CACHE_DIR=/tmp/goal-stage32-economic-verified-cache .venv/bin/python -m pytest -q tests/api/test_economic*.py`
passed **1,606 tests in 11.45 seconds**. The reader subset passed 194 checks,
including twenty-two independent cases; the archive unit file passed ninety-four;
retention service/API acceptance passed sixty-three; independent archive acceptance
passed eight. These are overlapping subsets of the final economic suite, not
additional aggregate totals. Tests use isolated source archives, supplied bytes
and local transport substitutes. They establish neither financial-database recovery
nor deployment. Full backend, product browser, production build and package/Docker
checks were not rerun or represented as new evidence for this backend-only slice.

Three material issues were corrected before acceptance. First, a downloaded PDF
worker response could erase a content type its downloader required; the parent now
distinguishes offline absence from missing download metadata. Second, the initial
retention guard rejected valid older parser outputs whose structured hash is absent;
it now preserves the absent field while independently verifying the original body.
Third, an abruptly killed SQLite writer left a hot rollback journal that read-only
reopening could not recover. The new recovery path passes a real child-process
exit test with spilled, uncommitted pages and reads the earlier committed capture
as its first subsequent operation. Four spawned process writers also respect one
shared two-capture limit and preserve deduplicated content. Altered source/view
identities, ambiguous JSON, quotas, missing files and unsafe downloads are covered.

The initial broad economic run passed 1,528 before the final integration cases.
A later run containing the new crash regression failed that one case with 1,605
passing; its output is retained separately. The final correction passed all 1,606.
Independent reader/recovery reports retain their earlier failures and corrected
results. Generated PPI fixture typography could not reproduce its exact footnote;
the successful PPI worker/parser/archive check instead used its original retained
PDF in the actual-body replay, without weakening the source parser.

**Actual retained-source replay.** All thirteen cases passed with fourteen releases
and forty readings across all eleven supported families. Seven original PDFs ran
through the real bounded offline workers; full retained Michigan/BEA/FOMC HTML and
both feeds used their original bytes. Fourteen distinct bodies/views and fifteen
capture manifests use 6,272,318 retained payload bytes. A fresh process reopened
and downloaded all fifteen captures exactly through the actual archive/API code.
All financial fields matched before/after outside `original_sources`; all fifteen
input files and thirty-two source-module hashes remained unchanged. Root independently
rechecked those forty-seven file hashes. No HTTP request occurred.

Metadata is dated honestly: original response metadata was reused only when its
receipt matched body hash, size and URL. A `checked_at` clock was not relabelled as
completed retrieval. All three retained FOMC HTML hashes differ from the later
service-response hashes, so only its URL labels were reused; its clocks/headers
were not borrowed. These are retained-input replay observations, not new live
coverage or historical event preparation. The final run is
`/tmp/source-preservation-stage32-replay/run-20260908T045814224663Z/`, with readable
`REPORT.md`, detailed `latest-report.json`, original/new financial snapshots,
expected manifests/views, source hashes, the isolated SQLite archive and exact
downloads. The earlier run before crash recovery remains preserved.

**Commits, evidence and next work.** Commits are `88614d9` (reader bytes),
`e482edc` (interactive progress), `1f803a0` (benchmark inventory), `1791027`
(immutable archive) and `a495a00` (source references/API integration). Logs are
`/tmp/goal-stage32-economic-regression.log`, `economic-final.log` and
`economic-verified.log` under the same `/tmp/goal-stage32-` prefix, plus
`/tmp/goal-stage32-api-types.log`. Independent reader/archive evidence is in
`/tmp/source-preservation-stage32-acceptance/`; actual-body evidence is in
`/tmp/source-preservation-stage32-replay/`. The source and workflow decisions are
preserved in `docs/SOURCE-PRESERVATION-CONTRACT.md`,
`docs/SOURCE-PRESERVATION-WORKFLOW.md` and the September 8 decisions entry.

Next, validate original-source references in browser snapshots, save exact bodies
and views in IndexedDB, and connect explicit save/read/retry actions to both
investigation attachments and calendar publications. Recheck the whole selected
destination after every asynchronous copy. Then extend portable recovery with
deduplicated verified assets within the existing 25 MB transfer limit. Do not put
expanded binary backups into the existing localStorage restore batch; use verified
assets first, bound receipts, metadata restoration and complete readback across
the two stores. Original browser/portable acceptance remains unchecked. Continue
the exact issuer/source-period matrix independently; full prototype, professional
deliverables, permissioned review, persistent monitoring, client studies and all
benchmark/efficiency/competitive gates remain open. No deployment, paid provider,
external communication or original financial-database mutation occurred.
Pre-existing `docs/handoff-full/` and `tmp/` remain outside commits.

### Thirty-third continuation checkpoint — September 8, 2026

**Client outcome and status.** An analyst or advisor can now explicitly save the
exact original economic source files while attaching a release or associating a
publication with a calendar preparation. Saved research can reopen inert source
text and download exact original bytes after a browser reload with archive API
requests blocked. Primary and separately sourced comparison inputs remain distinct.
This is verified local browser behavior, not complete portable recovery, deployment,
institutional durability or acceptance of the full original-source workflow.

The preceding link-only response verified the checklist URL and answered the user
but made no product progress. This continuation re-read the objective, inspected
the clean authoritative worktree and advanced the available browser work. There
was no genuine blocker. The full goal and all fifteen checklist requirements are
preserved; one whole item and fifteen narrower milestones are now checked.

**Source identity and storage.** `economicSourceModels.ts` adds strict optional
reference validation, complete reading/comparison dependency closure, exact release
ownership and primary-source provenance. Retrieval comparisons preserve microseconds
and equivalent timezone offsets. Canonical JSON agrees with the Python archive,
including literal Unicode and code-point key order. Synchronous record validation
establishes structure and relationships; asynchronous file operations verify the
manifest, exact body and inert-view digests. Original file identity remains separate
from decoded parser fingerprints and publisher authenticity.

`economicSourceAssets.ts` keeps bodies, views and capture manifests in separate
IndexedDB stores. Reads are local only. Explicit saving requests only exact
same-origin capture-ID endpoints, with bounded decoded responses, duplicate-key
rejection, no redirects, no private research payload and no publisher fallback.
The service validates complete sets before one add-only transaction, checks
concurrent objects and the capture count inside that transaction, and verifies
readback. It preserves corrupted objects for recovery rather than overwriting them.
Limits are 128 distinct capture IDs and 25,000,000 unique payload bytes per
operation, 5,000 retained captures, and the actual browser byte quota. Request
arrays also have a 5,000-entry bound before deduplication. There is no eviction or
claim of a separate fixed total-byte ledger. Open/storage confirmation waits are
bounded to five seconds and each exact-source request to fifteen seconds.

**Research flow and a repaired defect.** Both save forms preflight the complete
prospective record and preserve entered text. They freeze source and destination
context, copy exact originals, then re-read the whole investigation/history/save
state before creating or resuming research. Failure offers a retry of the original
snapshot or an explicit keep-readings choice. Independent testing reproduced a
race in that latter choice: a sibling draft acquired a saved update during a
failed copy, but the unchanged target alone passed validation. Both actions now
also compare the complete displayed destination signature at click time, so this
fallback requires review before any new draft or source association. The failure
log retains the original two failures; corrected tests confirm no unintended
attachment, clone or navigation.

`EconomicOriginalSources` is reused by ordinary attachments, calendar publications,
saved versions and recovered records. Mounting research performs no original-file
request. An explicit read checks local files; a missing file offers exact archived
retrieval. Literal extracted pages/text cannot execute HTML or load embedded remote
content. Original downloads use an octet-stream blob and fixed safe filename.
Publisher links are separately labelled current sources. The interface distinguishes
archive references, local verified files and the research record's save status.
Root inspected desktop Michigan and 360-pixel FOMC comparison screenshots.

**Exports and remaining recovery gap.** Existing version-1 backups and Markdown
do not carry the separate original files. Reference-bearing selections now require
explicit research-only preparation/download controls and retain that warning in
the backup. Restore previews derive missing-file disclosure from actual content,
even when an imported warning is absent. Both direct attachments and calendar
publications contribute to this check. Existing snapshot bytes and legacy-only
export behavior remain intact. A failed source-copy attempt retains its exact
snapshot in the mounted form; durable interrupted-operation receipts, source
bundles and two-store recovery are still unfinished.

**Verification.** Root ran the complete UI suite: **1,788 tests across 98 files
passed** in 15.02 seconds (`/tmp/goal-stage33-ui-final.log`). The final production
build passed with 925 modules (`/tmp/goal-stage33-build-verified.log`), producing
`index-DlTOrJVw.js` and unchanged `index-LAPZkV3E.css`; the existing bundle-size
advisory remains. Root then ran the complete browser suite with two workers and
no retries: **109 passed** in 54.9 seconds
(`/tmp/goal-stage33-browser-final.log`). These are process measurements, not
client-efficiency or usefulness evidence. The earlier 1,764-test run and intermediate
builds are not additional independent acceptance counts.

The passing totals include 64 independent model cases, 21 save-action cases,
nine backup-disclosure cases, 19 viewer cases and 15 source-parser cases. Independent
model/action/backup evidence, golden-generation details and static persistence
review are in `/tmp/source-manifest-stage33-acceptance/`. Six Python-produced
golden assets include five explicitly generated documents and the complete
previously retained 7,135-byte Michigan HTML, with its original microsecond clock.
Generated documents are not evidence for actual financial values.

Real IndexedDB acceptance adds 24 browser cases: six golden originals across
reload/API outage, different original bodies at the same URL, distinct observations
sharing bytes, concurrent tabs, full-set quota abort, lost acknowledgement and
retry, failed readback, corruption, missing objects, ownership, UTF-8/decoded-stream
limits, unsupported/blocked storage and bounded requests. These cases are included
in the final 109-test run. `/tmp/economic-source-assets-stage33/REPORT.md` records
the independent 23-plus-one focused runs and explicitly labels their retained logs
as transcript-derived; root's full-suite log is raw redirected output. An initial
test-collection JSON-import error was a harness issue, corrected before browser
execution.

Two assembled browser journeys cover desktop Michigan and 360-pixel FOMC. They
save sources, download byte-identical originals, save an immutable update, reload
with publication responses removed and archive requests blocked, and reopen/download
locally without source API or private question requests. Final network checks allow
only local application requests and the application's existing Google Fonts domains;
all other external requests fail. The initial final assertion mistakenly rejected
the existing fonts after the source journey had passed; the corrected check retains
all source/privacy assertions. Focused reports and immutable screenshots are in
`/tmp/goal-stage33-original-viewer/focused-index-DlTOrJVw/`, with the report one level
above. The final full suite also repeats these journeys. This is injected archive
unavailability, not a physical API-process shutdown or portable-browser restoration.

Root additionally replayed all 15 actual checkpoint-32 original assets through
the browser models using Node WebCrypto. All 16 retained release records (14
distinct release IDs; the FOMC pair occurs separately and in its service response)
passed source-graph and snapshot validation across all eleven supported families.
All other release fields remain unchanged. The 42 reading occurrences include two
repeated FOMC observations and are not distinct benchmark tasks. Constructed test
provenance is explicitly synthetic. Evidence and source hashes are in
`/tmp/source-browser-stage33-all-family/`; this checks data/identity compatibility,
not browser storage. The first exploratory runner misread the FOMC response as one
release; the saved runner traverses its actual release array without a product change.

**Commits and next work.** Product commits are `22482e9` (source references),
`6bcda6b` (browser storage) and `7c18294` (save/view flows and honest research-only
exports). No dependency, backend financial/parser, paid provider, deployment,
external communication or original financial-database change was made. Earlier
backend evidence remains checkpoint 32; it was not rerun or claimed as a new result.

Continue item 2 with bounded portable original-file bundles and durable operation
receipts. Freeze the selected complete source graph, verify all assets during
preview, retain the 25 MB encoded transfer and existing record limits, and preserve
both FOMC dependencies. Store verified assets before the metadata restore batch;
never put binary payloads into its localStorage envelope. Bind attempts and asset
receipts, revalidate the selected restore plan, and read back both stores before
claiming complete recovery. Exercise interruption/retry, duplicate/conflicting
imports, quota, missing originals and actual API shutdown with portable recovery.
Keep existing legacy and explicitly incomplete research-only recovery useful.

The browser-originals milestone is checked; portable-originals and complete
original-workflow acceptance remain unchecked. Keep the issuer/source-period
matrix and benchmark preparation moving alongside dependent work. Full prototype,
professional deliverables, permissioned review, persistent monitoring, representative
client studies, 100-task/20-issuer audience benchmarks, efficiency and dated
competitive evidence remain open. Pre-existing `docs/handoff-full/` and `tmp/`
remain outside commits. The goal remains active.

The checklist state is recorded at `2026-09-08T05:41:50Z`. Root regenerated the
Markdown, inline and linked browser views and passed their consistency check.
`/tmp/goal-progress-stage33-qa/` records six 320/360/736-pixel light/dark layouts
and all thirty stubbed follow-up controls, with zero findings, source requests or
storage use. Root inspected the final 320-pixel screenshot. The board displays
one of fifteen whole items complete and fifteen verified milestones; it requires
refresh and is available locally at `http://127.0.0.1:8536/filings-analyst-checklist.html`.

## Checkpoint 34 — September 8, 2026: portable originals and reviewed recovery

**Client outcome and status.** Selected personal research and every referenced
economic original can now travel together in one bounded recovery file. A fresh
browser verifies the complete file, previews the exact selected research and
originals, persists a recovery intent, retains the originals, restores the research
and reads both parts back before acknowledging success. This slice is implemented
and verified locally. It has not been deployed. The broader goal remains active.
The earlier checklist-link reply made no product progress; this implementation
checkpoint is substantive progress, with no current blocker or repeated dead end.

**Portable contract.** Version 2 retains the existing research envelope plus
capture, body and extracted-view tables. The complete UTF-8 encoded file, including
base64, is bounded to 25 MB; existing record limits remain. Shared payloads are
encoded once, with at most 5,000 unique captures, bodies and views. Strict parsing
checks the full direct/calendar source closure, both FOMC dependencies, canonical
base64, ownership, media type, byte counts and cryptographic hashes before review.
Missing, extra, duplicate, conflicting or altered assets fail visibly. Older
excerpt-only research remains useful through an explicit research-only backup;
its missing-original disclosure is derived even when imported warnings are absent.
Integrity verifies consistency, not the author's identity or financial truth.

Offline imports validate the entire selected asset set and commit it in one
append-only IndexedDB transaction. Existing corruption is not overwritten. Binary
payloads remain outside research localStorage. A separate bounded receipt database
retains immutable selected metadata, its digest and its source-set digest; the
only acknowledgement transition is pending to complete. Receipt listing reads
bounded headers, while explicit review validates the full saved intent. At most
256 receipts are retained without eviction. Restore batches bind the attempt and
digests, preserve existing records and concurrent-review guards, and contain only
new research records. Reload requires a fresh review; neither a stored binding
nor a historical completed receipt proves that the files remain available now.

The coordinator writes intent, imports verified originals, revalidates the review,
restores research, reads the originals back, checks the resulting research and
then acknowledges completion. Failed metadata persistence leaves reusable files
and the pending intent. Repeated acknowledgements preserve the original completion
clock. A matching uploaded file can supply missing originals during explicit
recovery; stale or mismatched selections are rejected. Preview reads use detached
verified bytes without source API requests or storage writes. Retained text is
inert; original files are separate downloads.

**Verification.** The final complete interface suite passed **1,949 tests across
103 files** in 20.31 seconds (`/tmp/goal-stage34-ui-final.log`). The complete browser
suite passed **143 scenarios, no retries**, in approximately 1.2 minutes
(`/tmp/goal-stage34-browser-verified.log`). The production build passed with 928
modules, producing `index-CFHZtkAp.js` and unchanged `index-LAPZkV3E.css`
(`/tmp/goal-stage34-build-final.log`); the existing bundle-size advisory remains.
The final TypeScript check passed (`/tmp/goal-stage34-types-verified.log`). These
measurements are not client-efficiency evidence. No dependencies or backend
financial/source parsers changed; checkpoint 32's backend evidence was not rerun
or counted as a new result.

The final totals include 51 independently authored portable-format cases, 34
independent coordinator cases and 74 focused UI boundary checks. The coordinator
cases use real research persistence and cryptography with explicitly mocked
receipt/asset I/O; real IndexedDB is separately exercised by 35 asset cases and
19 receipt cases. Four assembled recovery journeys cover file preview without
writes, fresh-browser restore, metadata-quota interruption followed by reload and
receipt review, altered-file refusal, and two generated vintages of one URL with
distinct exact downloads. Generated vintages establish identity continuity, not
actual economic-revision correctness. Reports are in
`/tmp/source-portable-stage34-acceptance/`,
`/tmp/source-recovery-stage34-acceptance/`, and the consolidated
`/tmp/goal-stage34-source-recovery-evidence/REPORT.md`.

The first broad browser run had 139 passes and three timeouts: older economic
fixtures still selected the previous generic backup label. They now explicitly
exercise research-only backup and assert missing-original disclosure; their exact
record/source checks remain. All 143 passed after that correction. Earlier new
probes corrected test-only viewer selectors. The actual-shutdown replay preserves
two harness failures: an app preference key mistaken for research, and an omitted
mobile pane switch. These failures were not erased or represented as product fixes.

**Actual API shutdown.** `/tmp/goal-stage34-api-shutdown/REPORT.md` and its evidence
files retain an actual downloaded **8,424,779-byte** backup, owned-process health
and exit records, hashes, screenshots and original downloads. The owned API child
exited at `2026-09-08T06:29:50.747Z`; a static-only server on the same port returned
404 for API health. A fresh browser restored the unchanged downloaded file through
the normal interface and reopened it after reload. All three research records,
14 unique releases, 40 readings, 15 capture owners and 14 original bodies across
all eleven supported economic families matched. Every capture, body hash and full
extracted view was checked; all 31 input files stayed unchanged.

The publication records and original bytes came from retained checkpoint-32
sources; research/provenance envelopes are constructed acceptance fixtures.
There were no fresh publisher checks. Actual interface reads/downloads covered
the employment PDF, Michigan HTML, CPI feed and both FOMC roles. No source archive
or publisher requests, private test-question transport or page errors occurred;
existing Google Fonts requests were blocked and separately disclosed. The ordinary
**Inspect recovered update** path also worked with the API absent through
Evidence → Notes & pins on desktop and a 360px phone. Its desktop reading width
was 323px. Root inspected that view and the separately rendered original PDF,
whose original layout, tables and footnotes remain available by download. This
does not establish a spacious desktop reader: transfer previews in Navigator
remain cramped. All test-owned processes stopped; port 8558 was released. The
ordinary local application preview on 8535 was not restarted or redeployed.

**Commits.** `9e50e68` adds verified offline original import; `b9711b0` adds the
complete portable format; `3c8a436` adds bound durable restore receipts and
coordination; `2b74a21` connects complete backups, reviewed recovery and previews;
`5a01639` retains the all-family shutdown harness. Existing source data,
pre-existing untracked `docs/handoff-full/` and `tmp/`, provider access, spending,
external communication and deployment were left outside this slice.

**Independent full-scope progress.** [The prototype capability matrix](PROTOTYPE-CAPABILITY-MATRIX.md)
reconciles 27 workflows with implementation, dated evidence, limits and next
actions. Both calendars, all eleven company KPI families, professional gaps and
unimplemented native spreadsheet export remain visible. Item 5 stays open.
The next independent source task is an HPE investigation connecting a financial
change to exact MD&A, annual risk context and a dated saved explanation. The dated
ingestion record identifies 10-Q `0001645590-26-000080` (period ended July 31,
2026; filed September 3, 2026) and 10-K `0001645590-25-000130` (period ended
October 31, 2025; filed December 18, 2025), CIK 1645590, with facts/cached originals
but missing indexed prose. Revalidate current identities, hashes and availability,
freeze eight-quarter/three-annual slots and a source-checkable rubric, and refresh
a bounded read-only ingestion preview. The old manifest grants no execution or
new-spend authorization; one issuer cannot close the 20-issuer benchmark.

**Next acceptance.** Portable-originals is checked. Item 2 and its complete-workflow
milestone stay open because initial attachment/calendar-publication save hooks
still lose their in-memory attempt context on unmount. Implement durable initial
save recovery next, and improve cramped desktop transfer inspection. Keep the
independent HPE/source population and benchmark preparation moving. No full-goal,
professional collaboration, reviewed-deliverable, closed-app monitoring,
organizational, representative-client, 100-task/20-issuer/three-audience, 90%
correct-and-useful, 50% effort-reduction or competitive gate is claimed complete.

The checklist records `2026-09-08T06:50:01Z`, **one of fifteen whole items complete
and sixteen verified milestones**. Markdown, inline and linked views are generated
from the same progress record; refresh is required. The user-facing link was
verified HTTP 200 and opened in the app:
`http://127.0.0.1:8536/filings-analyst-checklist.html`.

`/tmp/goal-progress-stage34-qa/REPORT.md` records six 320/360/736px light/dark
layouts, all thirty stubbed inline follow-up controls and zero findings. Source
requests, browser storage and page errors remained absent. Root inspected the
final 320px screenshot; consistency checks passed. The consolidated evidence
directory also retains `evidence-manifest.json` with hashes of twelve final
reports/logs and the capability matrix. UI interactions do not alter acceptance
status, and the host stub does not establish actual follow-up delivery.

## Checkpoint 35 — September 8, 2026: exact initial-source recovery and HPE readiness

**Client outcome.** An interrupted initial economic attachment or calendar
publication association retains the exact private question, selected starting
record, proposed research and source identities after reload. The Navigator's
Interrupted source saves controls expose explicit discovery, complete review and
recovery against current research. The result is one complete separate draft;
existing drafts/updates stay intact. A damaged original cannot hide a valid
proposal or remove its deliberately incomplete readings-only recovery path.
Expanded reading provides a usable source/calendar inspection surface on desktop
and phone, with exact original downloads and source meaning retained.

**Implementation.** `dcfb426` adds expanded inspection; `4629525` commits the
strict save-intent model, separate IndexedDB journal, current-store review and
both initial-save integrations; `d6db6bd` connects normal discovery/review/recovery.
The journal is bounded to 256 attempts, 12,000,000 UTF-8 encoded bytes per complete
proposal and five-second storage operations, subject to browser quota, without
automatic eviction. Full original binaries stay in their existing separate asset
stores. A durable proposal is written/read back before file work. Failed journal
writes retain an explicit readings-only fallback without claiming a durable save.

Every declared available original is checked again after metadata saving. Final
metadata confirmation is read-only: result deletion/change cannot trigger another
write, even after the view closes. Completion modes retain full/partial/readings-
only meanings and historical completion clocks. Missing and unreadable originals
remain distinct; recovery never overwrites corrupted assets or substitutes a
current publisher response. No private question is sent to a source endpoint.

**Verification and review.** All **2,043 interface tests in 107 files**, **169
browser cases without retries**, TypeScript and the production build pass. Build:
934 modules, `index-3m3POogV.js`. The existing bundle-size advisory remains.

- Independent initial-save acceptance: 58 cases, real schemas/store/cryptography
  with explicitly simulated journal/asset I/O. Material review findings repaired
  post-metadata source loss, mutable execution options, skipped ancestry checks,
  unreadable originals hiding valid research, and final confirmation that could
  recreate a deleted result. No result is accepted solely because a receipt says
  it completed earlier.
- Real IndexedDB journal: 17 browser cases covering reopening, concurrency,
  corruption, quota, acknowledgement failure, bounds and timeout.
- Normal initial-source UI: five interruption/reload journeys at 360/1440px for
  new attachments and an existing calendar preparation. Exact candidate/release
  equality, unchanged starting bytes, one result, full valid source views and
  downloaded hashes, repeated recovery without duplicates/new completion clock,
  and no private request content are asserted. Corruption remains unchanged
  while useful readings save explicitly. Retained Michigan and generated FOMC
  originals are injected; synthetic response envelopes are disclosed. This is
  not another physical API shutdown or current publisher check.
- Expanded source reading: four phone/desktop light/dark browser cases and three
  focused focus/interaction tests. Recovery-pane controls: twelve focused tests.
  Root inspected phone FOMC/corrupt-source recovery and desktop Michigan views.
- Existing real publication/API-shutdown evidence remains checkpoint 34's distinct
  proof. Independent stage35 audit reverified 125 artifact/graph/byte conditions,
  including its 8,424,779-byte portable file. This is an artifact recheck, not a
  newly repeated shutdown.

The first normal-UI run needed a test-only injected workspace-mode label and a
wait for asynchronous text-page rendering. A full UI run captured an acceptance
assertion before its refusal-category update; the final population is fully green.
The first full browser run passed 168/169. Its old calendar test mistook delayed
public-ticker usage telemetry for a research write; `1fb9f10` now checks and mocks
only the exact ticker payload and deterministically waits for it. All unexpected
writes still fail. The focused correction and subsequent full 169-case run pass.
No product calendar behavior was changed to satisfy that test.

Authoritative evidence:
`/tmp/goal-stage35-source-save-evidence/REPORT.md` and `evidence-manifest.json`;
`/tmp/goal-stage35-initial-source-journey/REPORT.md`;
`/tmp/source-save-stage35-acceptance/REVIEW.md` and
`ITEM-2-COMPLETION-AUDIT.md`;
`/tmp/goal-stage35-ui-final-verified.log`;
`/tmp/goal-stage35-browser-final-verified.log`;
`/tmp/goal-stage35-build-verified.log`.

**Independent HPE/source progress.** `7ee322c` freezes the source pack and an
institutional subtask/rubric before execution. HPE resolves to CIK1645590, distinct
from HPQ/CIK47217. Twelve cached periodic filings and eight quarterly/three annual
slots are recorded. The complete current-quarter explanation needs Q3
`0001645590-26-000080`, FY2025 annual `0001645590-25-000130`, and Q2
`0001645590-26-000055` for incorporated cybersecurity risk and the six-month
cash-flow input. Six direct quarterly observations plus two derived Q4s are not
eight directly observed quarters. Full definition comparability and original
quarterly earnings exhibits remain unassessed. Local HPE corpus: 23,212 facts,
zero documents/passages; no search match is not an absence-of-disclosure finding.

The annual parser mislabelled an 8,313-character contents/preamble span as Item16.
`dbdc635` selects its actual heading plus None disclosure; explicit page references
identify contents entries, and substantive short disclosures remain inspectable.
The normalized original text is unchanged. All 33 nondefective existing sections
retain exact hashes and offsets; all twelve filing body/sidecar pairs remain
unchanged. All 174 focused parser/chunk/ingestion/document/search/disclosure cases
pass, including 17 new regressions. Root independently replayed all preserved
sections. A separately observed submissions-sidecar retrieval-clock update with
unchanged body is disclosed without rewriting the frozen initial source pack.

The refreshed SELECT-only three-source preview is **1,142 passages/362,739 tokens**,
explicitly `execution_authorized:false`. No ingestion, retry reset, embedding,
generation, provider access, purchase, source refresh, external communication or
deployment occurred. Review actual HPE provider/access/budget authority before
execution; the prior LULU recovery scope does not authorize HPE. Meanwhile, the
other nominated issuers' exact source and historical-slot work can progress.

**Acceptance and next work.** The item-2 audit maps source preservation requirements
to their specific source, schema, archive, browser, portable, privacy and assembled
workflow evidence. Broader benchmark/client, deployment and institutional
requirements remain separate. Checklist item 2 is locally verified; the full
prototype and product goal remain open. Continue the HPE financial-change → exact
filing/search → supported explanation → saved investigation/export journey after
its authorized corpus recovery, including the missing-Q2 partial-source case.
Preserve all 27 prototype rows, both calendars, company KPI families, native
spreadsheet output, professional collaboration/review/deliverables, persistent
monitoring and organizational scope. No 100-task/20-issuer/three-audience,
90%-usefulness, 50%-effort-reduction, representative-client or competitive gate is
claimed passed.

This continuation is **progress**: it finalizes two product workflows, repairs a
source-location defect, freezes actual source/task dependencies, verifies the
assembled behavior and records conventional commits. The intervening checklist-
link reply was a status response, not product progress. There is no genuine
all-work blocker or no-evidence retry loop. Leave the unbudgeted full goal active.
Pre-existing untracked `docs/handoff-full/` and `tmp/` remain outside commits.

The final checklist snapshot is **2026-09-08T07:45:27Z**, with **two of fifteen whole items
complete and nineteen verified milestones**. The source, Markdown, inline and
linked pages agree. Six 320/360/736px light/dark layouts and thirty stubbed inline
follow-ups pass with no overflow, storage/API calls or page errors; root inspected
the narrow screenshot. `/tmp/goal-progress-stage35-qa/REPORT.md` retains scope and
limits. The local checklist link returns HTTP200:
`http://127.0.0.1:8536/filings-analyst-checklist.html`. Refresh to see the recorded
state; the page does not refresh itself.

## Checkpoint 36 — exact historical recovery and twenty-issuer readiness

September 8, 2026. Final checklist snapshot **08:10:54 UTC**. The standing,
unbudgeted full-product goal remains active. The intervening checklist-link reply
was a status response, not product progress. This continuation revalidated the
worktree and advanced authorized code, source evidence and evaluation preparation;
there is no all-work blocker or repeated no-evidence loop.

**Implemented and verified locally.** `c651994` adds explicit
`--allow-historical` to the one-filing recovery operator. HPE's Q2 risk/cash-flow
dependency is an exact older original that the previous latest-only selector
could not admit. The default remains latest-only. Every fresh plan binds its
selection policy and literal current latest-registration status, with the same
choice applied during locked pre-claim revalidation. Changed company/filing
snapshots, source hashes, parser/settings, existing documents/passages, retry
history and allowances still refuse the attempt. No executor ledger or storage
semantics were weakened. Earlier preview IDs need regeneration.

The integrated operator/planner/executor/budget suite passes **118 cases**,
including **39 independent historical-selection cases**. Synthetic sources,
in-memory SQL and fake embeddings prove the bounded selection/refusal/reservation
behavior; they do not prove real corpus recovery. Evidence:
`/tmp/goal-stage36-root-recovery-tests.log` and
`/tmp/goal-stage36-recovery-acceptance/REVIEW.md`.

**Concrete HPE scope, still unexecuted.** The committed preparation artifacts
`docs/research-benchmark/HPE-RECOVERY-PREPARED-2026-09-08.{md,json}` preserve the
actual SELECT-only snapshot, exact source/payload hashes and three fresh previews:
Q3 `0001645590-26-000080`, Q2 `0001645590-26-000055`, and annual
`0001645590-25-000130`. They require **1,142 passages / 362,739 tokens**. At the
recorded official USD0.02/million embedding input rate, the calculated reservation
is **USD0.00725478**, within separate ceilings **0.002 + 0.002 + 0.004 = USD0.008**.
No allowance transfers between filings, retries or generation.

HPE still has 23,212 facts and zero documents/passages. Its recovery ledger
exists, with no entries for these three sources; no migration is needed. All
twelve frozen filing body/sidecar pairs remain unchanged. Offline SDK batching
using fake responses and blocked sockets yields one request per original, with
at most 419 tokens per input and 192,989 tokens / 623 inputs per request.
Independent actual-source reconstruction passes **111 checks**, including literal
CIK/form/fiscal identity, every payload/plan hash and Decimal cost arithmetic.
Evidence: `/tmp/goal-stage36-hpe-preparation/verification.json` and
`/tmp/goal-stage36-recovery-acceptance/HPE-PREPARATION-REVIEW.md`.

A non-generating model-list GET at 07:56:47 UTC accepted the local `.env`
credential and listed the selected embedding model. No secret/account identity
was retained. This does **not** establish funds or actual account rate limits;
those remain unverified. A separate 08:12:32 UTC construction of the actual app
embedding factory with a fake credential confirms its effective SDK endpoint is
`https://api.openai.com/v1/` and retries are zero, with no request:
`/tmp/goal-stage36-hpe-preparation/effective-routing.json`.

The exact HPE recovery document was shown and an asynchronous approval question
was submitted for these three one-attempt originals / USD0.008 total, explicitly
disclosing unknown credit/account capacity and stopping on rejection. **No reply
or HPE execution has occurred at this checkpoint.** Prior LULU authority is not
transferable. Do not infer approval from the selected default answer or elapsed
time. If approved, execute/verify Q3 first and regenerate/review each subsequent
manifest: the first successful index changes company-level coverage, making the
prebuilt Q2/annual previews stale by design. Preserve exact source/payload hashes
and allowances; any unexpected change or failure stops the sequence. Recovery
does not authorize query embeddings, generated answers or broader ingestion.

**Twenty-issuer coverage is inventoried, not accepted as complete.**
`docs/research-benchmark/ISSUER-COVERAGE-2026-09-08.{md,json}` freezes the
07:51:55 UTC read-only repeatable-read snapshot for all twenty nominated issuers.
Fourteen have any indexed prose, twelve have both latest registered original
annual and quarterly text indexed. HPE/LOW/HD/JNJ/JPM/XOM have none. Revenue
quarter slots are **116 filed, 38 annual-derived and six missing**; annual slots
are **57 filed and three missing**. Complete derivation inputs remain attached.
All 174 selected registered periodic originals are cached; nine proxy fact-source
originals are absent from the local registered/indexed source corpus. Cached
submissions identify them, so numeric error is not inferred from inability to
reopen their exact original locally.

Agent validation and root's independent 08:10 UTC replay confirm all **214**
available filing/submissions/companyfacts body and metadata pairs, nine absent
originals, twenty identity resolutions, all 160/60 slots and four-metric leaf
dependency closure. Root artifact hash:
`b7584da5494aaf2784a88a4365c88cb48d7209a7aa768aa09085ce3c14c6a151`.
Evidence: `/tmp/goal-stage36-issuer-coverage/REPORT.md`, `validation.json`, and
`root-verification.json`. No grade or literal metric correctness acceptance
follows from this source inventory.

Keep the concrete gaps visible: Ford's normalized facts end before its indexed
quarter; XOM's current source contains predecessor and successor registrants and
requires financial-context/history adjudication; nine proxies cannot reopen;
MU/LULU/DHI have incomplete selected prose history. Six issuers lack normalized
operating-income history, XOM has additional missing series/history, and two AMZN
annual operating-cash-flow cells are unavailable in this selected normalized
output. Missing normalized values do not establish absent issuer disclosure.

**Ford fix and next source case are underway, not yet verified.** A separate
read-only service audit finds Ford's displayed Q1 dates/values correct but its
Financials/metrics/headline views do not explicitly explain the newer indexed Q2
filing. Root's single public SEC companyfacts GET at 08:05:12 UTC returns HTTP200
and exactly the cached SHA
`db9621054cffb365bcb65cde1f53e4161fb26ac56ebf8a95b9066b3d2375203e`:
24,139 observations, none from Q2, maximum end March31. A simple current-source
refresh would not repair that observed gap. No application cache/DB content was
changed. Durable observation:
`docs/research-benchmark/FORD-STRUCTURED-SOURCE-2026-09-08.json`; preceding service
diagnosis: `/tmp/goal-stage36-ford-readiness/REPORT.md`.

Carver is implementing an additive read-only coverage snapshot and notices across
Financials, metrics, headlines and supported evidence/export paths. James owns
independent coverage/preservation acceptance. Their work is not included in the
historical-operator commit or claimed accepted here. Preserve all existing
amounts, periods and source IDs; do not infer June values, full line coverage,
publisher freshness or ownership from partial evidence. Hilbert is preparing
the next independent Gold.com institutional source pack/rubric from indexed
originals; contemporaneous A-Mark/Gold.com names, unavailable operating-income
history and full eight-quarter/three-annual scope must survive. Those incoming
files are not completed benchmark results. Recheck live agents and their current
files before continuing; do not overwrite active work.

**Visible progress.** `docs/goal-progress.json` now records **two of fifteen whole
items complete and twenty-two verified milestones**, with the HPE approval
dependency and independent Ford/Gold.com work explicit. Six phone/desktop theme
checks and thirty stubbed inline follow-ups pass; all row expansion, recorded
checks, status/scope/timestamp payloads and no-storage/no-API boundaries hold.
Root inspected the narrow light screenshot. Evidence:
`/tmp/goal-progress-stage36-qa/REPORT.md`. The generated Markdown, inline and
linked page agree; the local link remains
`http://127.0.0.1:8536/filings-analyst-checklist.html` and needs manual refresh.

All 27 prototype rows, both calendars, individual and professional investigations,
deliverables, review/permissions, monitoring and organizational scope remain.
No 100-task/20-issuer/three-audience usefulness, 50%-effort reduction, representative
client, competitive or deployment gate has passed. Pre-existing untracked
`docs/handoff-full/` and `tmp/` remain outside commits. No paid provider call,
corpus mutation, external communication or deployment occurred in this slice.

## Checkpoint 37 — financial coverage verified; earnings meaning next

September 8, 2026. Checklist snapshot **08:47:15 UTC**. The unbudgeted standing
goal remains active. Concrete product, source and evaluation preparation advanced;
there is no all-work blocker. The checklist-link question was answered with the
working local link and the latest dated view was rendered again.

**Implemented and verified locally.** Commit `8313043` adds dated comparison of
each observed financial scope with the latest locally indexed exact original
10-K/10-Q. Ford's normalized March 31 statements are explicitly distinguished
from its indexed June 30 original. Financials, Company Metrics, the headline,
evidence, pins, saved answers and exports retain that observation. Original
values, periods and evidence IDs are unchanged. Unknown dates remain unassessed;
no observed gap does not establish complete lines or publisher freshness. The
existing read connection owns the comparison. Independent review repaired the
readable-answer export omission and null-headline-date admission defect.

Root captured five actual Ford adapters at **08:30:42 UTC**, with one loopback,
repeatable-read, SELECT-only transaction and prohibited outgoing requests. Their
old fields match earlier presentations after removing new coverage and the
metric snapshot clock; 24 retained source files were unchanged during capture.
Two exact Reader responses were also captured. Four normal built-interface
journeys at **1440/360 pixels, light/dark** pass through headline/metrics, all
three statements, exact newer-original opening, CSV download, Save source,
investigation save/export, reload and saved-source reopening. Runtime/company/
series wrappers are explicit local harness bindings; this is retained-source
browser verification, not live database HTTP or actual-client acceptance.

Root parsed **672 downloaded CSV rows: 424 available and 248 unavailable**. Every
value, unit, period, source ID, coverage object and source graph matches the
retained response. Pin and investigation attachments retain the exact graph;
readable memo coverage survives. No private research text, question generation,
ingestion or provider request left the browser. Root inspected phone Financials
and desktop saved-investigation screenshots. Portable browser restore was not
repeated; independent cases cover changed coverage observations, V1/V2, selected
backup, fresh restore and reload. Stable evidence IDs do not prevent separate
pin snapshots, and older records remain exact.

Final gates: **182 focused backend**, **40 independent API**, **26 independent
frontend**, **1,581 retained-artifact assertions** (1,542 citation observations),
**2,078 full frontend tests / 109 files**, successful 937-module production build,
and **169 existing browser cases with zero retries/failures/skips**. TypeScript
and diff checks pass. The existing large-bundle advisory remains. Full regression
is demo/fixture scope, distinct from the actual retained Ford journeys. Initial
capture/browser runner corrections and failure logs are retained; no acceptance
population was reduced. Complete scope, corrections, hashes and evidence links:
`docs/research-benchmark/FORD-COVERAGE-VERIFICATION-2026-09-08.md`.

**Gold.com source preparation verified, client task unexecuted.** Frozen
`docs/research-benchmark/GOLD-SOURCE-PACK-2026-09-08.{md,json}` and
`GOLD-CLIENT-TASK-2026-09-08.md` preserve CIK 1591588, the contemporaneous A-Mark
annual name, Q3/Q2/annual dependencies and the full 8-quarter/3-annual task. JSON
SHA remains `8efca1ea5b1697269c26653754462a4708d204ce077b72540bfa56b2b510a599`.
Independent preparation passes **279 checks**: nine original hashes, three core
identities, 36 inline observations, 14 literal anchors and 21 Decimal nodes.
Parent earnings 59.487m differ from consolidated 64.037m. Current quarterly CFO
153.030m minus 152.795m = 0.235m and prior 85.381m minus (-17.458m) = 102.839m
retain exact durations and sources. No bounded preparation defect was found;
historical comparability and eleven unavailable operating-income cells remain.
Review: `/tmp/goal-stage37-gold-independent/REVIEW.md`.

Hilbert's actual adapter diagnostic at **08:32:29.952534 UTC** used 35 SELECT
queries, zero HTTP/provider calls and unchanged source bytes. Six current/prior
and 33 populated historical values/graphs match the pack. Actual frontend
formatting was evaluated in memory. **No Gold.com browser, generated answer or
usefulness grade ran.** Report and proposed source-only browser journey:
`/tmp/goal-stage37-gold-product-audit/REPORT.md` and `browser-diagnosis.md` there.

**Next priority: earnings meaning.** Separate original-source inspection found
Ford compares current consolidated ProfitLoss 2,551m with prior parent
NetIncomeLoss 471m, although prior consolidated earnings are 473m. The mixed
comparison is 441.613588%; a consolidated arithmetic reference is 439.323467%.
Gold.com's consolidated CFO/parent-earnings cash ratio lacks a scope qualifier;
its loss-to-profit headline is generic, and Financials rounds its positive
small ratio to 0.00×. These are open affected-workflow gates, not fixed by coverage.
Exact sources, roots, current behavior and acceptance needs are durable in
`docs/research-benchmark/EARNINGS-MEANING-DEFECTS-2026-09-08.md`.

Read current financial decisions and trace selector/formula consumers before
repair. Carry source-supported scope through comparisons and clear presentations;
do not globally swap net-income concepts, invent common-stockholder earnings or
discard useful facts. Verify the exact Ford/Gold.com observations and normal
desktop/phone versioned-investigation/export journey after repair. Keep the full
historical task and broader correctness requirements open.

**HPE approval remains pending.** No answer to the existing asynchronous request
has arrived: exact Q3/Q2/annual originals, one attempt each, separate ceilings
USD0.002/0.002/0.004 and USD0.008 total. Model access was checked in checkpoint36;
credit/rate limits remain unverified. No HPE paid call or corpus mutation ran.
Elapsed time, a preselected choice and goal continuation are not approval. If
approval arrives, preserve the prepared exact scope and regenerate subsequent
plans after each successful filing changes indexed state. Failure/uncertainty/
quota stops the sequence. Do not repeat the question while independent work can
advance. Full preparation and execution boundaries remain in checkpoint36.

**Visible progress and cleanup.** Checklist **2/15 whole items and 24 verified
milestones**; only bounded Ford coverage and Gold.com preparation milestones
were added. All fifteen requirements and prior milestones remain unchanged.
Six 320/360/736 light/dark checks and 30 stubbed inline follow-ups pass: native
expansion, no overflow, correct selected scope/status/date, unchanged completion,
no storage/API calls. Root inspected the 320-light screenshot. Evidence:
`/tmp/goal-progress-stage37-qa/REPORT.md`. Markdown, inline and standalone views
agree. `http://127.0.0.1:8536/filings-analyst-checklist.html` remains HTTP200 and
requires refresh. Owned temporary test servers 8531/8559 stopped; checklist8536
and preexisting preview8535 were preserved. All three agents finished and froze
their work; no product edits remain active.

All 27 prototype rows, both calendars, investigation/deliverable continuity,
professional review/permissions, monitoring and approved organizational scope
remain. No 100-task/20-issuer/three-audience usefulness, 50%-effort reduction,
actual-client, competitive superiority or deployment gate passed. Preexisting
untracked `docs/handoff-full/` and `tmp/` remain outside commits. No external
communication, paid provider call or deployment occurred in this slice.

## Checkpoint 38 — September 8, 2026, 10:02 UTC — earnings meaning and retained source versions

**The bounded Ford/Gold.com earnings workflow is verified locally.** Backend
commit `bc36098` preserves original earnings attribution and compatible financial
calculations. Interface commit `e76f1d6` retains that meaning in research views,
saved investigation versions and exports. The client can inspect the exact
current/prior amounts, original documents and complete calculation inputs.
The full correctness and client-usefulness requirements remain open.

Ford's headline now compares consolidated USD2,551m with available consolidated
USD473m, displaying 439.3%. Current selection and separately selected historical
parent observations remain intact. Q4 FY2025 is repaired from mixed negative
USD11.045bn to consolidated negative USD11.054bn. Two affected QoQ roots recompute;
sixteen other mixed roots are withheld, including the affected TTM earnings.
Gold.com's parent USD59.487m and consolidated USD64.037m stay separate. Its
headline identifies a loss-to-profit transition. Quarterly CFO remains
USD153.030m minus USD152.795m = USD235,000; the qualified cash ratio displays
0.00395044× and preserves the exact native value. Scope follows source concepts;
no ownership adjustment, EPS numerator or numerical accounting bridge is inferred.

**Evidence and verification.** Actual adapters were captured at 09:41:37.693068
UTC through 75 queries in one local read-only, repeatable-read transaction, with
outgoing HTTP blocked and 46 retained source files unchanged during capture.
Independent inspection binds all fifteen responses and preserves the complete
Ford/GOLD statement populations, original leaf identities, and all eleven GOLD
operating-income restrictions. Earlier capture clock differences are documented.

Eight final actual-source journeys pass across desktop/phone and light/dark:
headline evidence, exact prior original, Metrics, Financials, CSV, saved source,
investigation V1/V2, both exports, reload and reopening V1. All 1,344 CSV rows
(808 populated, 536 unavailable; 64 earnings rows) match native values, periods,
units, source identities and complete graphs. Both versions retain the exact
pin and explanation. Private test judgment remains absent from request bodies.
This does not execute the full GOLD institutional research question.

Verification includes 754 assembled backend cases; later 97 allocator cases;
independent 52 API and 46 interface cases; 2,141 full interface tests in 111 files;
TypeScript and the 941-module production build; and all 169 existing browser
scenarios with zero retries/skips. These overlapping scopes are not summed.
Final comparison-width CSS has eight actual-source journey passes; its JavaScript
bytes match the full-regression build. The existing large-bundle advisory remains.

A final API admission review then repaired coherent wrong-unit and wrong-metric
graphs: 129 focused cases pass, and both unchanged capture-03 overviews revalidate
with external I/O blocked. This later validator delta is explicitly separate
from the earlier capture's code hashes; it did not refetch sources or change UI
fields. Full results, corrections, retained harness failures and exact local
evidence paths are in
[the verification record](research-benchmark/EARNINGS-MEANING-VERIFICATION-2026-09-08.md).
The original diagnostic observations are retained as dated history.

**Next independent slice: peer attribution.** Actual Ford/GOLD replay still
admits different earnings definitions into net-margin and cash-conversion peer
medians under the same-definition description. Define compatible membership
with explicit exclusions or separate groups, retain original observations, and
carry qualification through peer outputs and answers. Do not silently substitute
concepts. The audit is `/tmp/goal-stage38-peer-attribution-audit/REVIEW.md`.
Its separate sparse-ID collision was repaired in this slice: 1,133 original
amounts and 946 derived roots now retain company ownership with zero duplicate
IDs. That repair does not accept the mixed-scope medians. Move to this bounded
issue rather than reopening completed presentation checks.

**Progress, approvals and cleanup.** The checklist snapshot at 09:50:13 UTC
shows **2/15 whole items and 25 verified milestones**. All fifteen completion
requirements and the prior twenty-four milestones are preserved. Twelve
standalone/inline width-and-theme checks and thirty stubbed follow-ups pass;
details and evidence remain readable, and follow-ups do not mutate completion.
The user-facing link was reconfirmed HTTP200 and opening it in the task was
requested: `http://127.0.0.1:8536/filings-analyst-checklist.html`. Refresh an already
open view to see the dated record. The owned temporary API on 8531 stopped
cleanly; checklist8536 and preexisting preview8535 remain available. All three
agents completed and froze their bounded work. Preexisting untracked
`docs/handoff-full/` and `tmp/` remain outside commits.

HPE's existing exact Q3/Q2/annual recovery approval is still unanswered: one
attempt each, USD0.002/0.002/0.004 ceilings and USD0.008 total. No HPE paid call
or ingestion occurred. Preserve checkpoint36's execution restrictions and
regenerate subsequent plans after each approved successful filing. Do not treat
elapsed time or a preselected choice as consent.

All 27 prototype rows, both calendars, source/workflow completion, investigations,
deliverables, professional review/permissions, monitoring and approved
organizational capabilities remain in scope. The complete GOLD historical
question, independent usefulness grade and manual baseline remain unexecuted.
No 100-task/20-issuer/three-audience, 50%-effort reduction, actual-client,
competitive superiority or deployment gate passed. No external communication,
paid provider call or deployment occurred. This is progress on the active goal,
not completion or an overall blocker.


## Checkpoint 39 — September 8, 2026, 10:59 UTC — peer earnings and reusable comparison records

**Compatible peer attribution and complete grouped-report retention are verified
locally.** Backend `18dbfff` binds earnings-sensitive medians to the selected
company's complete original source graph. Interface `d794f73` preserves excluded
observations, precise values, the grouped comparison, every original citation and
both saved investigation versions. The client can inspect an excluded company
without losing its figures or implying an unsupported pooled result. The broader
financial correctness and usefulness gates remain open.

The actual F/GOLD medians keep consolidated and parent-attributable earnings
separate. Missing selected TTM/ROE inputs remain unassessed. Four retained API
routes preserve twelve sensitive rows with appropriate qualifications, eight
intact excluded observations and all 64 unrelated rows. Research retains sole
useful observations and complete comparison notes. Numeric incompatible earnings
questions have a source-only answer path; existing source/value verification
still applies. Matching earnings attribution does not establish economic or
all-period business comparability.

**Connected evidence.** Unchanged stage38 capture03 is replayed with outgoing I/O
blocked, preserving 1,133 original/normalized records and 946 derived amounts with
unique same-company source links. This is not a new database/publisher capture.
The source-only answer is assembled from real peer composition and passes the
production verifier, finish and API schema: six comparison rows, 37 citations and
no omitted comparison notes. The retained 8Q/3-required-annual source binding does
not execute the live peer route's five-annual fetch or the full GOLD client task.

Eight final actual-source journeys pass for both issuers at desktop/phone widths
and in light/dark modes. They inspect quarterly/TTM exclusions, open and save a
cash source, save the actual grouped report, create V1/V2, export both, reload,
and reopen the saved source. Every original citation field, all sixteen versions
and all sixteen readable memos retain their native amounts, units, company,
period, sources and input graphs. Earlier V1 stays byte-identical after V2.
Private test judgments remain absent from request bodies. The answer stream is a
local retained-source binding; no model or provider call is claimed.

Actual integration repaired grouped-ticker save rejection, absent headline-title
validation, invented grouped source ownership and derived-summary conflicts.
Detached metric Evidence, saved peer tables and exports now keep cash multiples:
GOLD is 0.00395044× with its exact native value available. Visual review then found
GOLD free-cash-flow margin displayed as negative zero. The shared ratio formatter
now retains small nonzero percentages, displaying −0.0289931% while preserving
−0.00028993126957531205. Ordinary percentages and true zero remain unchanged.
Root inspected final desktop/phone source and saved-investigation views. Dense
financial tables still use horizontal navigation; usability acceptance remains
separate.

**Final checks and artifacts.** The assembled backend passes 607 cases; independent
peer acceptance passes 60 cases and 3,473 source assertions. Final interface
regression passes 2,194 cases in 113 files, TypeScript, build, and all 169 existing
browser scenarios with zero retries/skips/failures. Source hashes match the final
commits. These overlapping scopes are not summed. Earlier 2,169/2,185 runs and
builds remain dated history; journey05's eight passes precede the visual numerical
fix and journey06 verifies it. Full corrections, retained harness failures,
source boundaries and hashes are in
[the peer verification record](research-benchmark/PEER-EARNINGS-VERIFICATION-2026-09-08.md).
Root's final artifact binding is `/tmp/goal-stage39-peer-product/final-verification.json`;
final interface evidence is `/tmp/goal-stage39-regression/summary-peer-percent.json`.
All five served files match the final build. The main JS SHA256 is
`ae35341e33e7ce80282d191df19d24cc2ad0aa4ddc786d471e02d1fa9312e133`.

**Next independent work.** Repair the separately audited analytical period defect:
107 TTM starts use only the last quarter, 92 direct sums list inputs opposite to
chronological formulas, and five quarterly ROE roots inherit shortened starts.
Five annual controls align. Preserve original observations, calculated amounts,
fiscal labels and complete graphs while deriving the actual consecutive window;
address the separate legacy embedded-unit consumer boundary. The 66 additional
TTM-dependent roots are a review inventory, not 66 proven defects. Acceptance and
source witnesses are in
[the period audit](research-benchmark/PEER-TTM-PERIOD-DEFECT-2026-09-08.md).
Then complete the frozen Gold.com institutional task and advance reusable
client-specific outputs; do not reopen settled display checks without new
findings. The full 27-row prototype, both calendars, source gaps, professional
permissions, persistent monitoring, 100-task/20-issuer/three-audience benchmark,
manual-effort baseline, real clients and competitive evidence remain in scope.

**Progress and cleanup.** The checklist snapshot is `2026-09-08T10:58:53Z`:
**2/15 whole items and 26 verified milestones**, preserving all prior requirements
and milestones. Items 5, 7, 8 and 11 also record their connected workflow evidence.
All twelve inline/standalone width-and-theme checks pass at 320/360/736 pixels,
with all details readable and thirty stubbed follow-ups preserving completion.
Exact requirements, prior milestones, source/rendered state and timestamps agree;
no real messages, storage or network mutations ran. Evidence is retained in
`/tmp/goal-progress-stage39-qa/results.json`; the same folder's `REPORT.md`
documents two harness-only corrections. Root inspected the final phone view. The owned
8531 test server stopped after final artifact verification; agent 8559 is released.
Checklist 8536 and preexisting preview 8535 remain running. HPE's existing exact-cap
approval remains unanswered; no ingestion, new provider spend, external message,
deployment or competitor access occurred. Preexisting untracked
`docs/handoff-full/` and `tmp/` remain outside commits. The full goal stays active.

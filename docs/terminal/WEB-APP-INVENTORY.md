# Web app inventory for the v3 terminal port

Written 2026-10-15 for Session 2, Phase 3. Read-only inventory of `web/` in the worktree (`build/session-2`, based on `origin/codex/full-workspace`). All paths are relative to the worktree root. "Implemented" means the code exists; "verified" means a command was run in this session (only the vitest run below). Nothing here was changed, built or deployed. Playwright was not run.

Scope reminder (AGENTS.md): the earnings calendar and the economic calendar must survive the port. Both live in one workbench tab (section 4, `calendar`).

## 0. Headlines

- Stack: React 19, Vite 6, TypeScript strict, zustand 5, TanStack Query 5, recharts 2, vitest 3, Playwright 1.63 (`web/package.json`). No UI kit, no CSS framework, no router in use.
- `react-router-dom ^7.1.0` is declared in `web/package.json` but has zero imports in `web/src`, `web/tests` or `web/e2e`. There are no client routes. The only URL state is `?ticker=&range=&metric=` (`web/src/lib/urlState.ts`). The FastAPI app has a history fallback (`api/main.py:134-155`), so path routes would be served if added.
- The shell is one fixed three-pane grid (navigator / workbench / evidence) plus a 48 px header, an optional ingest toolbar and a 30 px status bar. Navigation is split across two stores (`workTab` in `state/store.ts`, `etab`/`mobile`/`evidence` in `state/chat.ts`).
- 40 server routes exist; the web calls 36. Unused by any rendered UI: `GET /api/health/live`, `/api/health/ready`, `/api/filings/recent`, `/api/market/{ticker}/history` (section 3.4).
- Vitest (verified, scratch copy, see 5.1): 116 files, 2266 tests, 0 failed. Playwright: 45 spec files, 138 `test(` declarations, not run.

## 1. App shell

### 1.1 Layout (`web/src/App.tsx`, 265 lines)

| Region | Lines | Element and class | Notes |
|---|---|---|---|
| Root | 152 | `div.app.app-with-ingest` | CSS grid, `height:100vh` (`theme/global.css:40`); rows `48px auto 1fr 30px` with the ingest toolbar (`features/console/ingest.css:3`) |
| Command bar | 153-175 | `header.cmdbar` | brand SVG (uses `var(--accent)`), `<SymbolSearch/>`, mode pill, key chip, theme/density/evidence/settings/help icon buttons |
| Ingest toolbar | 177 | `<IngestControl ticker/>` | `features/console/IngestControl.tsx`; own row, plus a `.drawer.ingest-drawer` dialog |
| Panes | 179 | `main.panes` + modifiers `evidence-closed`, `evidence-expanded`, `mobile-nav|work|evid` | grid `248px 1fr 400px` (`global.css:54`); 220/340 at <=1180 px (`:180`) |
| Navigator | 180 | `<Navigator calendarPreview alertPreview/>` | `nav.pane.nav`, `features/console/Navigator.tsx` |
| Workbench | 181-217 | `section.pane.work` | `div.tabs` > `div.tablist[role=tablist]` + `.right` actions; `div.wtab-panel[role=tabpanel]` |
| Evidence pane | 218-244 | `aside.pane.evid` | `div.etabs` (tablist + expand "⤢" + Hide) and `div.etab-panel[role=tabpanel]` |
| Status bar | 247-253 | `footer.status` | context ticker, runtime label, `Questions N / limit`, disclaimer |
| Phone pane bar | 255-259 | `nav.mobiletabs[aria-label=Panes]` | Navigator / Workbench / Evidence, `aria-pressed`; hidden above 960 px (`global.css:193`) |
| Overlays | 261-262 | `<SettingsDrawer/>`, `<HelpOverlay/>` | both modal, both use `useDialogFocus` |

Tab sets (the ids and labels are test contracts):

| Set | Source | Members, in order (hotkey 1-9 follows this order) |
|---|---|---|
| Workbench `WORK_TABS` | `App.tsx:55-62`; type `WorkTab` at `state/store.ts:14` | ask, search, document, report, financials, calendar, changes, chart, grid |
| Evidence `EVIDENCE_TABS` | `App.tsx:45-50`; type `EvidenceTab` at `state/chat.ts:47` | company (Console), evidence (cited passage), research ("Notes & pins"), document ("Reader") |
| Mobile `MOBILE_PANES` | `App.tsx:39-43`; type `MobilePane` at `state/chat.ts:48` | nav, work, evid |

Panel/tab ids: `wtab-<tab>`, `wtab-panel-<tab>`, `etab-<tab>`, `etab-panel-<tab>` (`App.tsx:51-54`). Tablists use roving tabindex and `navigateTablist` (`lib/tabs.ts:4-16`: ArrowLeft/Right, Home, End).

Reader placement (`App.tsx:80-102`): the exact filing Reader mounts once, either as workbench tab `document` or as evidence tab `document`. `moveReader` restores the previous workbench tab (`previousWorkbench` ref) and refocuses `.reader-placement button`. Mobile evidence uses `setMobile("evid")`.

Runtime wiring in `App`: `useRuntime()` (60 s poll) feeds the mode pill (`App.tsx:143-149`: "Demo data · synthetic" / "Live · XBRL" / "Live · unavailable" / "Connecting…"), `chat.configure({requireUserKey, questionLimit, filingScopeSupported})` and `settings.setWebDefault` (`:114-118`), and `useAlertMonitoring(is_synthetic)` (`:67`, polls saved alert rules every 120 s, `features/alerts/monitor.ts:46-60`).

### 1.2 Routing

None. `web/src/main.tsx:14-27`: `applyUrlState()` then `bindUrlState()` run before render; `<StrictMode><QueryClientProvider><App/></…>`. QueryClient defaults: `retry: 1`, `refetchOnWindowFocus: false`. CSS is imported in order `tokens.css`, `global.css`, `report.css`; feature CSS files are imported by their components.

### 1.3 Hotkeys (`web/src/lib/hotkeys.ts`)

One `keydown` listener on `window` (`bindHotkeys`, `:68-74`), wired in `App.tsx:121-141`. `handleHotkey` (`:24-66`) returns false when the event is already handled, when a dialog is open (`hasActiveDialog()`), or when Meta/Ctrl/Alt is held. Typing targets (`INPUT|TEXTAREA|SELECT|contenteditable`) only react to Escape (which also blurs).

| Key | Action | Defined |
|---|---|---|
| `1`-`9` (no Shift) | open workbench tab by index, set mobile pane to work | `hotkeys.ts:33-36`, `App.tsx:130-133` |
| `?` | toggle help overlay | `hotkeys.ts:38` |
| `[` / `]` | step the open evidence collection | `:41-46`, `chat.ts:415` (`stepEvidence`) |
| `e` | show/hide evidence pane (`toggleEvidencePane`, phone aware, `lib/panes.ts:6-16`) | `:47` |
| `Shift+N` | new conversation | `:51-54` |
| `t` / `d` | toggle theme / density | `:55-62` |
| `Esc` | close settings and help, blur input | `:27-31`, `App.tsx:134-138` |
| `/`, `Cmd/Ctrl+K` | focus command bar (not in hotkeys.ts) | `features/symbols/SymbolSearch.tsx:35-52` |

`[` and `]` are also handled inside `EvidencePane` (`onKeyDown`, which stops propagation). Backtick is not bound (the v3 brief lists it).

### 1.4 Command bar and symbol search (`web/src/features/symbols/`)

- `SymbolSearch.tsx` (167 lines): ARIA combobox (`role=combobox`, `aria-controls` listbox, `aria-activedescendant`), placeholder "Company, question, or > command", `⌘K` hint chip.
- Three modes from the same input: company (ranked by `rank.ts` `rankSymbols`/`topIsConfident`; rows show `indexed`/`not indexed`, a Watch button), question (text with a space or ending `?` offers an "Ask" row that calls `chat.ask(question, {ticker})`, which spends one question), command (`>` prefix; `commands.ts` `matchingCommands`).
- `commands.ts:24-46` defines 24 commands: Open Ask/Search/Document/Report/Financials/Calendar/Changes/Chart/Grid ("Verified Grid"), New conversation, Open earnings calendar (`showCalendar("earnings")`), Open economic calendar, Open historical segments & KPIs (`openCompanySection("disclosures")`), Read Item 1 / 1A / 7 / 8 (`openDocument` 10-K item), Open company notes & saved sources (sets etab `research`), Toggle theme, Toggle density, Show or hide evidence pane, Open settings, Show keyboard shortcuts, Print conversation. Print is offered only when `canPrintConversation()`.
- Navigation commands never create an answer or spend a question (tested in `web/tests/commands.test.tsx`).
- Data: `useSymbols` (`GET /api/symbols`, enabled on focus) and `useIngested` (`GET /api/companies/ingested`).
- `Navigator.tsx:28` focuses the search with `document.querySelector('input[role="combobox"]')`.

### 1.5 Settings drawer and help overlay (`web/src/features/settings/`)

| File | Role |
|---|---|
| `SettingsDrawer.tsx` | `aside.drawer[role=dialog][aria-modal][aria-label=Settings]`; sections: OpenAI API key (`KeyPanel`), Web background switch + source tiers (all/press/official), Appearance (radiogroups "Theme": dark / "Light paper" / Follow system; "Density": comfortable / "Compact density"), Export, demo reset (`DemoReset`), `PreferenceStorageNotice` |
| `KeyPanel.tsx` | `validateKey` -> `POST /api/keys/validate`; key kept in memory, optionally `sessionStorage` |
| `HelpOverlay.tsx` | `.overlay > .card[role=dialog][aria-label="Keyboard shortcuts"]`; 10 rows (static `ROWS`, `HelpOverlay.tsx:7-18`) |
| `useDialogFocus.ts` (114 lines) | module-level dialog stack; moves focus in, wraps Tab, marks every sibling along the ancestor chain `inert` (`updateInertBackground`), restores the opener; `hasActiveDialog()` gates hotkeys and Cmd+K |

### 1.6 Theme and density

- Theme values: `"dark" | "light" | "system"` (`state/store.ts:11`). `resolvedTheme()` (`:116-120`) maps system via `matchMedia("(prefers-color-scheme: light)")`.
- `theme/useAppearance.ts:4-20`: writes `document.documentElement.dataset.density` and `dataset.theme`; only "Follow system" subscribes to OS changes. `index.html` ships `data-theme="dark"` to avoid a flash.
- Density values: `"comfortable" | "compact"` (two levels; v3 wants S/M/L). `global.css:13` `:root[data-density="compact"] { --fs:12px; --pad:8px; --row:28px; --radius:6px }`; defaults at `:5-11` (13px / 12px / 34px / 8px).
- Colours are CSS custom properties on `:root[data-theme=dark|light]` (section 6). Toggle controls: header icons (`App.tsx:169-170`, hidden under 600 px), Settings radios, hotkeys `t`/`d`, commands.
- Persistence: `fa-web-v1` in localStorage (section 2).

## 2. State

### 2.1 Stores

All are zustand. "Persisted" means localStorage unless stated.

| Store (file) | Holds | Persistence |
|---|---|---|
| `useAppStore` (`state/store.ts`) | `ticker` (default AAPL), `watchlist` (AAPL MSFT NVDA HOOD TSLA), `theme`, `density`, `range`, `metric`; transient `evidenceOpen`, `evidenceExpanded`, `settingsOpen`, `helpOpen`, `workTab` | `fa-web-v1`, only the six preference fields (`partialize` `:104-111`) via `preferenceStorage` |
| `useChatStore` (`state/chat.ts`, 439 lines) | `conversationId`, `messages` (user + assistant with `result`, `background`, ratings), `streaming`, `questionsAsked/Limit`, `requireUserKey`, `filingScopeSupported`, held question + notices, `evidence {answerId,n}`, `evidenceFocusPending`, `etab`, `mobile`; module-level `activeStream` AbortController | memory only |
| `useEvidenceStore` (`state/evidence.ts`) | standalone `EvidenceBundle` (financial cells, disclosures, saved sources open evidence without an answer) | memory only |
| `useSettingsStore` (`state/settings.ts`) | `apiKey`, `rememberKey`, `keyStatus`, `webEnabled`, `webDefault`, `webTiers` | `fa-settings-v1` (`webEnabled`, `webTiers` only); key only in `sessionStorage["fa-key"]` when "remember for this tab" is on (`:36-51`) |
| `usePreferencePersistence` (`lib/preferenceStorage.ts:8`) | per-key warnings + `retry` for unwritable/unreadable storage | memory |
| `useResearchStore` (`features/research/store.ts:365`, factory `createResearchStore` `:174`) | company notes, pins, saved answers, conflicts, unsaved/unconfirmed flags | `fa-research-note-v2:<ticker>`, `fa-research-pin-v2:<id>`, `fa-research-answer-v1:<id>`, legacy `fa-research-v1`; `storage` event listener (`:366`) |
| `useInvestigationStore` (`features/research/investigationStore.ts`, factory `:146`) | investigation drafts and versions | `fa-investigation-draft-v1:`, `fa-investigation-update-v1:`; `storage` listener `:550` |
| `useInvestigationNavigation` (`research/investigationNavigation.ts`) | selected investigation/draft/version | memory |
| Economic source stores (`research/economicSourceAssets.ts`, `economicSourceRestoreReceipts.ts`, `economicSourceSaveJournal.ts`) | archived release bytes, restore receipts, save intents | IndexedDB `fa-economic-source-assets-v1`, `fa-economic-source-restore-receipts-v1`, `fa-economic-source-save-intents-v1` |
| `useAlertStore` (`features/alerts/store.ts:94`) | alert rules, baselines, notices | `fa-alert-rule-v1:<id>`; `storage` listener `:211` |
| `useSavedEvents` (`features/calendar/savedEvents.ts`) | saved calendar event ids | zustand persist `fa-calendar-saved-v1` |
| headline bookmarks (`features/activity/bookmarks.ts`) | bookmarked headlines | `fa-headline-bookmark-v1:<key>`; `storage` listener `:80` |
| `useCalendarView` (`calendar/viewState.ts`) | kind earnings/economic, economicView schedule/published, scope, highOnly, savedOnly, period upcoming/reported, selectedWeek, focusEventId, company anchors | memory |
| `useFinancialView` (`financials/state.ts`) | statement kind (income/balance/cash flow/disclosures), period kind, scale | memory |
| `useChartSettings` (`charts/state.ts`) | range, interval, adjustment, style, indicators, crosshair, log, peer, marker types, insider overlay | memory |
| `useChangesView` (`changes/state.ts`) | showUnchanged, text | memory |
| `useDocumentStore`, `useDocumentFindStore`, `useSearchStore` (`documents/state.ts`) | the single open `DocumentTarget`; reader find state; search text/scope(company|watchlist|all)/form/item/offset | memory |
| `useCompanyView` (`console/state.ts`) | company section overview/metrics/ownership/disclosures/activity | memory |
| `useCompanyMetricsState` (`company-metrics/state.ts`) | metrics/valuation/performance view, quarterly/ttm | memory |
| `useDisclosureNavigation` (`company-disclosures/state.ts:72`) | disclosure table choice and navigation | memory |
| `useEconomicReleaseState` (`economic-releases/state.ts`) | release family + selected release per family | memory |
| `useGridSelection` (`grid/state.ts`) | selected grid tickers | memory |
| `useIngestReview` (`console/ingestReview.ts`) | ingestion review target (comment: no paid-operation authority is persisted) | memory |

Persistence adapter (`lib/preferenceStorage.ts:20-93`): non-throwing, writes only changed fields, merges with the stored record so another tab's unrelated changes survive, validates against a field allowlist (`preferenceFields` `:95-98`). An unknown key in a saved record is treated as unreadable and left untouched (`parse` `:29-36`).

### 2.2 URL state (`web/src/lib/urlState.ts`)

- Read once at load (`applyUrlState`, `:73-80`), allowlisted: `ticker` (regex `^[A-Za-z0-9.\-]{1,12}$`, upper-cased), `range` (`RANGE_KEYS`: 1D 5D 1M 6M YTD 1Y 5Y Max), `metric` (revenue, net_income, eps, gross_margin). Anything else is dropped without echo; the last repeated value wins.
- Written back with `history.replaceState` (no history entries) on every change of those three (`bindUrlState` `:85-95`); path and hash are preserved. Questions and keys can never reach the address bar. Covered by `web/tests/url-state.test.ts` (12 tests).
- The URL is the only deep-link mechanism. Workbench tab, evidence tab, document target and calendar view are not in the URL.

## 3. API layer

### 3.1 Files

| File | Role |
|---|---|
| `api/client.ts` (75) | `api<T>(path, init)` JSON fetch; error envelope -> `ApiError(status, code, message, service)` (`:23-40`); `CSRF_HEADERS = {"X-Requested-With":"filings-analyst"}` (`:44`); `postJson` adds same-origin cookies + CSRF header (`:48-55`); `paths` map (`:57-75`) |
| `api/queries.ts` (73) | TanStack hooks via `useModeQuery` (`:25-43`): query key includes runtime mode/is_synthetic/availability; rejects a response whose `is_synthetic` differs from the runtime; hides stale data on error |
| `features/documents/queries.ts:9-25` | `useWorkspaceQuery<T>(path, enabled)`: same guard, `staleTime 60 s`, `retry:false`; used by most feature hooks |
| `api/answers.ts` (618) | answer types, `askStream`, `rateAnswer`, `rateBackground`, `validateKey`, `recordConsoleView`, ingest stream |
| `api/stream.ts` (120) | `SseParser` (`:13-73`) and `postStream` (`:81-120`): SSE over `fetch` POST (EventSource cannot send a body); one-shot, no reconnect; a non-2xx response is turned into one synthetic `error` event |
| `api/models.ts` (184) | hand-written narrow shapes (`RuntimeOut`, `CompanyOut`, `OverviewOut`, `QuoteOut`, `StatsOut`, `FilingsOut`, `RANGE_KEYS`, `METRIC_LABELS`) |
| `api/types.ts` (5742) | generated by `npm run types` (`openapi-typescript ../web/openapi.json`); CI regenerates from `python -m api.openapi` and fails on drift (`.github/workflows/ci.yml`) |

Sessions are cookie based (`credentials: "same-origin"`); there is no login endpoint. The visitor's OpenAI key rides only as the `X-OpenAI-Key` header on `POST /api/answers` and `POST /api/companies/{t}/ingest` (`answers.ts:503-505`).

### 3.2 Every endpoint the web app calls

| Method + path | Caller (hook or function) | Returns / use |
|---|---|---|
| GET `/api/runtime` | `useRuntime` (`queries.ts:21`) | mode, label, availability, `is_synthetic`, `require_user_key`, `question_limit`, `can_ingest`, `ingestion_policy`, `web_enrich_default`, `filing_scope_supported`; polled every 60 s |
| GET `/api/symbols` | `useSymbols` | `[ticker, name][]` EDGAR directory (24 h stale) |
| GET `/api/companies/ingested` | `useIngested` | `string[]` indexed tickers |
| GET `/api/companies/{t}` | `useCompany` | name, CIK, coverage, ingested/indexed, can_ingest |
| GET `/api/companies/{t}/overview` | `useOverview` | latest headline XBRL figures, YoY, provenance, statement coverage |
| GET `/api/companies/{t}/metrics/{metric}` | `useMetricSeries` | trend series for revenue/net_income/eps/gross_margin |
| GET `/api/companies/{t}/filings` | `useFilings`; `alerts/sources.ts:19` | recent filings list |
| GET `/api/market/{t}/quote` | `useQuote` (60 s poll) | price, change, currency, observed_at |
| GET `/api/market/{t}/stats` | `useStats` | statistics rows, ranges, volume context, profile, earnings estimate |
| GET `/api/market/{t}/bars?range&interval&adjustment` | `useCharts` (`charts/useCharts.ts`) | OHLCV bars, markers, indicators input; also the peer comparison |
| GET `/api/watchlist?tickers=` | `useWatchlist` (`watchlist/useWatchlist.ts:30`) | per-row names + dated quotes; deferred until sibling market queries settle |
| GET `/api/watchlist/feed?tickers=` | `useWatchlistFeed` | registered-filings feed for the watchlist |
| GET `/api/calendar?tickers=` or `?include_earnings=false` | `useCalendar` (`calendar/useCalendar.ts:33`, 60 s poll) | earnings events + economic events + `as_of`, availability |
| GET `/api/calendar/economic/releases?family=` | `useEconomicReleases` | published agency readings (gdp, personal_income, cpi, ppi, ...) |
| GET `/api/calendar/economic/sources/{capture_id}` | `fetchAsset` (`research/economicSourceAssets.ts:274`) | retained source capture + view JSON |
| GET `/api/calendar/economic/sources/{capture_id}/original` | same, `:283` | exact archived original bytes (integrity verified client side) |
| GET `/api/calendar/economic/mentions?topic&tickers` | `EconomicFilingMentions.tsx:27` | filing mentions of an economic topic |
| GET `/api/calendar/earnings/reported?tickers=` | `useReportedEarnings` | reported-earnings history from indexed exhibits |
| GET `/api/documents/{t}/latest` or `/{accession}` `?offset&limit&form&item&document_id&chunk_id` | `useDocument`, `documentPath` (`documents/queries.ts:27-34`) | filing text window for the Reader |
| GET `/api/documents/{t}/{accession}/find?document_id&item&q&match` | `useDocumentFind` | in-document find |
| GET `/api/search?q&tickers&form&item&offset&limit` | `useFilingSearch`; `alerts/sources.ts:46` | ranked passage hits |
| GET `/api/companies/{t}/financials` | `useFinancials` | statements (income, balance, cash flow) with citations |
| GET `/api/companies/{t}/changes[?accession=]` | `useChanges`; `CalendarRiskContext.tsx:47`; `alerts/sources.ts:33` | risk-heading comparison between two 10-Ks |
| GET `/api/grid?tickers=` | `useGrid` | Verified Grid cells with evidence bundles |
| GET `/api/companies/{t}/activity/{news|events|insiders}` | `useActivity`; `InsiderChart`; `alerts/sources.ts:54` | headlines, events, Form 4 transactions |
| GET `/api/companies/{t}/metrics?mode=&peers=` | `useMetricComparison` (`company-metrics/useMetricComparison.ts:81`, batched `queryClient.fetchQuery`) | filed-metric rows with peers |
| GET `/api/companies/{t}/valuation-performance` | `useValuationPerformance` | valuation + performance rows |
| GET `/api/companies/{t}/ownership` | `useOwnership` | filed ownership + capital returns |
| GET `/api/companies/{t}/disclosures` | `company-disclosures/queries.ts:5` | segments and KPIs history |
| POST `/api/answers` (SSE) | `askStream` -> `chat.ask` | answer stream (3.3) |
| POST `/api/answers/{query_id}/rating` | `rateAnswer` (`chat/Feedback.tsx`) | `{saved}`; body `{value, reason?, comment?}` |
| POST `/api/answers/{query_id}/background-rating` | `rateBackground` | `{saved}` for the web-background card |
| POST `/api/keys/validate` | `validateKey` (`settings/KeyPanel.tsx`) | `{ok, masked, message}` |
| POST `/api/console/view` | `recordConsoleView` (`console/useConsoleView.ts`) | telemetry on live runtimes only; debounced 1 s, once per minute per symbol |
| POST `/api/companies/{t}/ingest` (SSE) | `ingestStream` (`console/useIngest.ts`) | paid ingestion; body `{policy_id}`; needs the user key |

### 3.3 Answer streaming, citations and evidence

Request (`AnswerRequest`, `api/answers.ts:14-22`): `question`, `conversation_id`, `context_ticker`, `enrich`, `web_tiers`, `charge`, optional `filing_scope`. Contract: `docs/CONTRACT-answers-v1.md` section 2.

SSE events (`ANSWER_EVENTS`, `answers.ts:487`; reducer `reduceEvent`, `state/chat.ts:81-99`):

| Event | Payload | Effect |
|---|---|---|
| `status` | `{label, node, draft}` | status line label and step (`stages.ts`) |
| `progress` | `{words}` | "writing" pulse; never the draft text |
| `answer` | partial `AnswerResult` | verified answer renders now; no `query_id` yet |
| `background` | `{enrichment}` | web-background card fills in (zero or more) |
| `done` | final `AnswerResult` | pending false; `query_id`, counters |
| `error` | `{route, error_code, message, status?}` | error card; 409 / `api_key_required` / `backend_unavailable` hold the question instead (`isReadinessRefusal` `:76`) |

`chat.ask` (`state/chat.ts:227`) guards: empty text, already streaming, filing-scope unsupported, missing key, soft question limit; then appends the user + pending assistant message and consumes `askStream`. Exact-filing questions verify the returned `filing_scope` before accepting `answer`/`done`. `newConversation`/`reset` abort `activeStream`. The store is global, so streams survive unmounting any component.

Citations: `[n]`, `[F1]`, `[D2]` markers render as `CitationChip` buttons (`features/chat/CitationChip.tsx`); click calls `chat.openEvidence(answerId, n)` (`state/chat.ts:398`) which validates the citation (`lib/report.ts:357 evidenceCitation`), opens the evidence pane, selects etab `evidence`, requests focus, and on phones selects mobile pane `evid`. `[W3]` web markers scroll to the web source card instead. `EvidencePane` (`features/evidence/EvidencePane.tsx`) shows the passage/cell/formula, binding line, supporting-source context, and actions: source link, "Read document" (`openDocument(documentTargetForCitation(...))`), Copy citation, Save source (`createResearchPin` -> research store), and a facts table for reports. Non-answer sources (financial cells, disclosures, saved pins) use `openStandaloneEvidence` (`evidence/open.ts`) with an `EvidenceBundle`.

### 3.4 Server routes the web app does not call

Cross-check: `grep -rnE "@router\.(get|post|put|delete|patch)" api/` lists 40 routes; `web/src/api/types.ts` lists the same 40 paths.

| Route | Router | Status in web |
|---|---|---|
| GET `/api/health/live` | `api/routes/health.py:12` | not called by the app; used by Playwright `webServer.url` |
| GET `/api/health/ready` | `health.py:18` | not called |
| GET `/api/filings/recent` | `routes/filings.py:12` | client wrapper `useFeed`/`paths.feed` exists in `queries.ts:63` but no component uses it (the navigator feed uses `/api/watchlist/feed`) |
| GET `/api/market/{ticker}/history` | `routes/market.py:39` | wrapper `useHistory` exists (`queries.ts:69`), unused; the chart uses `/bars` |
| `GET /{path:path}` SPA fallback and `/assets` mount | `api/main.py:131-155` | serves `web/dist`; `/api/*` unknown paths return a JSON 404 |

No route the web calls is missing on the server. There are no PUT/PATCH/DELETE routes.

## 4. Feature map (one row per `web/src/features/` directory)

Hosts: **WB** = workbench tab, **EV** = evidence-pane tab, **NAV** = navigator rail, **BAR** = header/toolbar. Line counts are file totals for the directory.

| Directory | User can do | Main components | Endpoints | Hosted in |
|---|---|---|---|---|
| `activity` (233) | read company news, events and Form 4 insider transactions; bookmark headlines | `CompanyActivity.tsx`, `bookmarks.ts`, `useActivity.ts` | `/companies/{t}/activity/{kind}` | EV `company` > section "News & activity" (`Console.tsx:62`); insiders also feed the Chart tab |
| `alerts` (445) | save rules (new filing, risk-heading change, keyword, insider sale/purchase), see notices, open the source | `AlertsPane.tsx` (`AlertPreview` + `AlertsPane`), `monitor.ts`, `sources.ts`, `store.ts` | filings, changes, search, activity/insiders | NAV preview (`App.tsx:180`) and EV `research` (`ResearchPane.tsx` last block); monitor mounted in `App.tsx:67` |
| `calendar` (971) | **earnings calendar** (upcoming/reported, per-company pager, announcement details, risk-heading context) and **economic calendar** (schedule/published view, importance filter, saved events, ICS download (`calendar/export.ts`), filing mentions); research actions that save snapshots | `CalendarTab.tsx` (272), `CalendarPreview.tsx`, `CalendarCompanyPager.tsx`, `CalendarRiskContext.tsx`, `CalendarContextDetails.tsx`, `AnnouncementDetails.tsx`, `CalendarSourceStatus.tsx`, `CalendarDownload.tsx`, `useCalendar.ts` | `/calendar`, `/companies/{t}/changes` | WB `calendar`; NAV preview; commands "Open earnings/economic calendar" |
| `reported-earnings` (110) | inspect reported earnings per selected company, ask about a release | `ReportedEarningsHistory.tsx` | `/calendar/earnings/reported` | inside WB `calendar` (earnings, period reported; `CalendarTab.tsx:245`) |
| `economic-releases` (262) | pick a release family (GDP, income and PCE, CPI, PPI, ...), read published readings, attach to research | `EconomicReleaseHistory.tsx`, `EconomicReleaseDetail.tsx`, `useEconomicReleases.ts`, `state.ts` | `/calendar/economic/releases` (+ source assets) | inside WB `calendar` (economic, published view) |
| `economic-mentions` (56) | see which watchlist filings mention an economic topic | `EconomicFilingMentions.tsx` | `/calendar/economic/mentions` | inside WB `calendar` (`CalendarTab.tsx:146`) |
| `changes` (189) | compare risk-factor headings across 10-Ks, filter unchanged, open passages, ask about a change | `ChangesTab.tsx`, `useChanges.ts`, `questions.ts` | `/companies/{t}/changes` | WB `changes`; also `documents/ReaderComparison.tsx` |
| `charts` (561) | price chart: candles/line, ranges, intervals, adjustment, indicators, peer comparison, filing markers, insider overlay, crosshair, fullscreen | `ChartsTab.tsx` (`ChartWorkspace`), `PriceChart.tsx` (hand-built SVG), `InsiderChart.tsx`, `indicators.ts`, `state.ts` | `/market/{t}/bars`, `/activity/insiders` | WB `chart`; compact variant inside EV `company` > Overview via `MarketOverview` |
| `chat` (1204) | ask, stream, retry, switch ticker, rate, save answer, print/PDF, follow-ups, source cards | `MessageList.tsx` (+`Hero`), `Composer.tsx` ("Ask a question" textbox, Enter sends), `AnswerCard.tsx`, `AnswerBody.tsx`, `CitationChip.tsx`, `SourcesList.tsx`, `SourceCard.tsx`, `Feedback.tsx`, `NextActions.tsx`, `StatusLine.tsx`, `PrintSources.tsx`, `print.ts` | `POST /answers` (+ rating routes) | WB `ask`; also driven by the command bar and by Report, Calendar, Filings buttons |
| `webcard` (385) | read the optional web background under an answer, rate it | `WebCard.tsx`, `units.ts` | `POST /answers/{id}/background-rating` | inside `AnswerCard` |
| `report` (461) | structured report in an answer: facts table, headline table, peer table, extracted tables, charts, notes | `ReportCard.tsx`, `FactsTable.tsx`, `HeadlineTable.tsx`, `PeerTable.tsx`, `ExtractedTables.tsx`, `ReportCharts.tsx` (recharts) | none (renders answer payload) | inside `AnswerCard`; facts table also in EV `evidence` |
| `report-tab` (126) | run a canned report blueprint (income, balance, cash flow, analytical review, peer, what changed) | `ReportTab.tsx` | `POST /answers` via `chat.ask` | WB `report` (runs, then returns to `ask`) |
| `evidence` (583) | inspect the cited passage, cell or formula; step with `[`/`]`; copy; save source; open the document | `EvidencePane.tsx`, `copy.ts`, `open.ts` | none (documents via Read document) | EV `evidence` |
| `documents` (796) | read a filing (Item jump, find in document, compare with prior 10-K, text selection to question/note), full-text search with company/watchlist/all scope | `DocumentTab.tsx`, `ReaderSurface.tsx`, `ReaderFind.tsx`, `ReaderComparison.tsx`, `PassageActions.tsx`, `FilingQuestions.tsx`, `SearchTab.tsx`, `state.ts` | `/documents/*`, `/search` | WB `document` or EV `document` (one at a time); WB `search` |
| `financials` (688) | statements (income, balance, cash flow), quarter/year/TTM views, scale, cell -> evidence, export; "disclosures" mode hosts segments and KPIs | `FinancialsTab.tsx`, `StatementCoverageNotice.tsx`, `earningsMeaning.ts`, `export.ts`, `state.ts` | `/companies/{t}/financials`, `/disclosures` | WB `financials` |
| `company-disclosures` (1048) | historical segments and KPIs, narrative metrics/history, comparison, export | `CompanyDisclosures.tsx`, `DisclosureComparison.tsx`, `NarrativeHistory.tsx`, `NarrativeMetrics.tsx` | `/companies/{t}/disclosures` | EV `company` > "Segments & KPIs"; WB `financials` (disclosures kind) |
| `company-metrics` (592) | filed metrics, valuation, performance, quarterly vs TTM, peer comparison, history sparkline | `CompanyMetrics.tsx`, `useMetricComparison.ts`, `comparison.ts` | `/companies/{t}/metrics`, `/valuation-performance` | EV `company` > Metrics |
| `ownership` (174) | filed ownership and capital returns, disclosed holders | `CompanyOwnership.tsx`, `DisclosedHolders.tsx` | `/companies/{t}/ownership` | EV `company` > Ownership |
| `grid` (193) | Verified Grid: side-by-side figures for chosen companies with per-cell evidence | `GridTab.tsx`, `GridCompanyPicker.tsx`, `export.ts` | `/grid` | WB `grid` |
| `console` (1130) | company header + indexed status, quote/stats/chart, headline XBRL cards, metric trend, recent filings, ingestion review and run | `Console.tsx`, `Navigator.tsx`, `MarketOverview.tsx` (**quotes and market data**), `MetricCards.tsx`, `TrendChart.tsx`, `FilingsPanel.tsx`, `IngestControl.tsx`, `IngestButton.tsx`, `useIngest.ts` | company, overview, metrics/{metric}, filings, quote, stats, console/view, ingest | EV `company` (Console); NAV (Navigator); BAR ingest toolbar (`App.tsx:177`) |
| `watchlist` (182) | add/remove companies, per-row dated quotes, registered-filings feed | `WatchlistRows.tsx`, `WatchlistFeed.tsx`, `useWatchlist.ts` | `/watchlist`, `/watchlist/feed` | NAV (`Navigator.tsx:32, 59`) |
| `research` (6790) | per-company notes, pinned evidence, saved answers, investigations with drafts/versions/export/transfer, calendar preparation, archived economic sources with backup/restore | `ResearchPane.tsx`, `InvestigationsSection.tsx`, `InvestigationIndex.tsx`, `SavedPinIndex.tsx`, `SavedAnswerCard.tsx`, `CalendarResearchAction.tsx`, `EconomicAttachAction.tsx`, `store.ts`, `investigationStore.ts`, `economicSource*.ts` (51 files) | only the two economic-source GETs | EV `research` ("Notes & pins"); NAV (`SavedPinIndex`, `InvestigationIndex`) |
| `settings` (411) | API key, web background, theme, density, export, demo reset, shortcuts help | `SettingsDrawer.tsx`, `HelpOverlay.tsx`, `KeyPanel.tsx`, `DemoReset.tsx`, `PreferenceStorageNotice.tsx`, `useDialogFocus.ts` | `/keys/validate` | BAR overlays |
| `symbols` (267) | find companies, run `>` commands, ask a typed question | `SymbolSearch.tsx`, `commands.ts`, `rank.ts` | `/symbols`, `/companies/ingested` | BAR command bar |

Cross-cutting cells the brief named:
- **Filings list**: top 5 recent filings in `Navigator.tsx:38-55` (Read / Ask-about-this-filing buttons) and the fuller list in `console/FilingsPanel.tsx`; both from `/companies/{t}/filings`.
- **Search**: WB `search` (`documents/SearchTab.tsx`), scope `company|watchlist|all` (`documents/state.ts:68-71`).
- **Reader**: `openDocument(target)` (`documents/state.ts:62-66`) sets the single `DocumentTarget`, sets `workTab="document"` and mobile pane `work`.
- **Pins and investigations** are browser-local only; no server routes exist for them.

## 5. Tests

### 5.1 Vitest (unit and component)

- Config: `web/vite.config.ts:19` `test: { environment: "jsdom", globals: true, setupFiles: ["./tests/setup.ts"], include: ["tests/**/*.test.ts", "tests/**/*.test.tsx"] }`. `web/tests/setup.ts` is one line: `import "@testing-library/jest-dom/vitest"`.
- Style: React Testing Library; stores driven directly through `useXStore.setState` / `getState()`; network faked with `vi.mock("../src/api/queries")` (16 files) or a stubbed global `fetch` (13 files). Tests import `../../tests/fixtures/answer_rendering.json` and `symbol_ranking.json` from the repo-root `tests/` folder (11 files depend on them).
- Commands: `cd web && npm test` (= `vitest run`), `npm run lint` (= `tsc --noEmit`), `npm run build` (= `tsc -b && vite build`). CI (`.github/workflows/ci.yml:60-80`) runs `npm ci`, lint, test, build with Node 22.
- Count: 116 test files in `web/tests/`.
- Shell-level tests that must be kept or ported: `app.test.tsx` (6 tests: Hide/New conversation outside tablists, etab panel naming, mobile `aria-pressed`, tablist arrow/Home/End, shortcut suppression under a modal), `commands.test.tsx`, `navigator.test.tsx`, `dialogs.test.tsx` (8), `appearance.test.tsx` (4), `url-state.test.ts` (12), `settings.test.ts`, `preference-storage.test.tsx`, `report-tab.test.tsx` (renders `App`).

**Run in this session** (`/tmp/s2-web-vitest.log`). The worktree has no `web/node_modules`, so the run used a scratch copy of `web/` plus the repo-root `tests/fixtures/` with `node_modules` symlinked to the main checkout (`web/package.json` is byte-identical there). The worktree itself was not touched. A first run without the fixtures failed 11 files with "Failed to resolve import ../../tests/fixtures/…"; that was an artefact of the copy, not a defect.

```text
 Test Files  116 passed (116)
      Tests  2266 passed (2266)
   Duration  23.16s
```

Not run: `npm run lint`, `npm run build`, Playwright.

### 5.2 Playwright (end to end)

- Config `web/playwright.config.ts`: `testDir: "e2e"`, `workers: 2`, `timeout: 30 s`, `retries: 1` in CI, reporters list + html (`playwright-report/`). Two projects: `chromium` (Desktop Chrome, ignores `mobile.spec.ts`) and `mobile` (Pixel 5, only `mobile.spec.ts`).
- It serves the real built SPA from the real FastAPI app in demo mode. `webServer` starts `"$PYTHON" -m uvicorn api.main:app --host 127.0.0.1 --port 8531` from the repo root with `APP_MODE=demo WEB_ENRICH=0 ALLOW_PUBLIC_INGEST=0 WATCHER_ENABLED=0` (synthetic fixtures, no database, no keys), waits on `/api/health/live`, and reuses an existing server locally. The config throws if `web/dist/index.html` is missing.
- Exact commands: `cd web && npm ci && npm run build && PYTHON=/abs/path/to/.venv/bin/python npm run e2e` (a relative `PYTHON` is tried against cwd, then the repo root). First time: `npm run e2e:install`. In this worktree `web/node_modules` and `web/dist` do not exist, so `npm ci` and a build are prerequisites; check `df -h` first (about 7 GB free).
- Mocking: most specs hit the demo API unmocked; 15 specs use `page.route` for specific payloads (alerts, calendar preparation, ingestion, economic sources, narrative disclosures, search scope, ...). Three "harness" pages (`/economicSourceAssets-harness`, etc.) are used by the economic-source specs.
- `web/e2e/helpers.ts`: role/text locators only ("so a class rename in web/src does not break a spec"): `composer(page)` = textbox "Ask a question"; `counter` = contentinfo text `Questions N / M`; `answerCards` = `article[data-answer]`; `trustStrip` = `.trust`; `evidenceTab` = tab `/^Evidence/` in tablist "Evidence pane"; `evidencePane` = region "Evidence"; `ask()` waits for a single `role=status` reading "Done" per answer; `lastFrame()` parses SSE text.
- Count: 45 spec files, 138 `test(` declarations (static grep; the `for (const width of [390, 320])` loop in `mobile-header.spec.ts` doubles its one test). Largest groups: economic-source journey/recovery/assets/restore (about 10 files), calendar (4), research/investigations (6), mobile (3).

### 5.3 Accessibility and small-screen checks that exist

| Check | Where | What it asserts |
|---|---|---|
| Automated axe scan | none | `axe` is not a dependency and not referenced |
| Keyboard behaviour | `e2e/keyboard-accessibility.spec.ts` (5 tests) | arrow/Home/End tab navigation in displayed order; Settings traps focus, suppresses background shortcuts, restores the opener; Follow-system theme reacts to OS changes while an explicit theme does not; fullscreen chart uses the shared modal trap; phone Settings keeps focus inside |
| Shortcut/typing guards | `e2e/keys.spec.ts` (1), `web/tests/app.test.tsx`, `dialogs.test.tsx` | key rejection, tablist semantics, modal inert background, Escape closes only the top dialog |
| Semantics | whole e2e suite | role/name locators double as an accessibility-name contract; 8 specs use `getByRole("tablist", …)`, 17 use the `Panes` navigation |
| 390 px phone | `e2e/mobile.spec.ts` (2 tests, Pixel 5 project) | the bottom pane bar switches Navigator / Workbench / Evidence; evidence Hide and the header toggle return to the selected workbench |
| 390 / 320 px header | `e2e/mobile-header.spec.ts` (1 test run at two widths) | search >=130 px wide and >=44 px tall; three action buttons >=44 px and inside the viewport; menu inside the viewport; settings and help round trip; no horizontal overflow (`documentElement.scrollWidth <= width`); zero `/api/answers` requests |
| No horizontal overflow at 390 px | `calendar.spec.ts`, `calendar-company-pages.spec.ts`, `calendar-preparation.spec.ts`, `census-readings.spec.ts`, `documents.spec.ts`, `company-ingestion.spec.ts` | `scrollWidth <= 390` and >=44 px targets in places (`calendar.spec.ts:55`) |

## 6. Design tokens

### 6.1 Definition

`web/src/theme/tokens.css` (83 lines) is generated: header "Generated by scripts/export_theme.py from fa/present/theme.PALETTES. Do not edit by hand." (`scripts/export_theme.py`, `fa/present/theme.py:8`). The Streamlit consumer is retired, and no test or CI step checks that `tokens.css` matches `PALETTES` (searched `tests/`, `Makefile`, `.github`). Two blocks: `:root, :root[data-theme="dark"]` (lines 2-42) and `:root[data-theme="light"]` (43-83). Same 39 names in both:

| Group | Tokens (dark value) |
|---|---|
| Surfaces | `--page-bg` (two radial gradients over `#0A0F1C`), `--bg #0A0F1C`, `--side-bg #0B1120`, `--raised #121A2B`, `--input-bg`, `--card rgba(255,255,255,.032)`, `--panel-soft`, `--hover` |
| Lines | `--border rgba(255,255,255,.09)`, `--border-soft`, `--grid` |
| Text | `--text #E6EDF7`, `--strong #FFF`, `--muted #A7B3C7`, `--faint #9AA8BE` |
| Accent | `--accent #2DD4BF`, `--accent-dim`, `--chip-bg`, `--chip-bg-hover`, `--chip-border`, `--mark` |
| Semantic | `--up #34D399`, `--down #F87171`, `--amber`, `--amber-dim`, `--user-bg`, `--user-border`, `--shadow` (`none` in dark) |
| Form types | `--form-10k #F59E0B`, `--form-10q #60A5FA`, `--form-8k #34D399` |
| Answer routes | `--route-numeric`, `-narrative`, `-comparison`, `-recent`, `-analysis`, `-refusal`, `-out-of-scope`, `-changes` |

Non-colour tokens live in `global.css:5-13`: `--fs`, `--pad`, `--row`, `--radius`, `color-scheme`. `--header-height` is set only under 600 px (`global.css:197`) and read by drawers and grid rows.

### 6.2 Consumption

- Components use plain class names and `var(--token)` in 21 feature CSS files plus `global.css` (163 `var(--` uses) and `report.css` (50). Most-used: `--muted` 179, `--border` 151, `--accent` 103, `--strong` 57, `--text` 52, `--raised` 41, `--faint` 39, `--panel-soft` 21, `--border-soft` 19, `--chip-border` 14.
- Inline SVG and recharts take tokens as strings: `App.tsx:157-159` (`fill="var(--accent)"`), `TrendChart.tsx` (`var(--faint)`), `ReportCharts.tsx`. A retoken therefore changes them with no code edit.
- Form pills, route badges and pills derive tints with `color-mix(in srgb, var(--form-10k) 45%, transparent)` (`global.css:47-51, 105-107`).
- Hard-coded colours outside `tokens.css`: 24 occurrences in 3 files only: `features/charts/PriceChart.tsx:9` (indicator palette `sma20`, `sma50`, ...), `features/charts/charts.css` (lines 19, 33, 45-54, 73: some with `var(--x, #fallback)`), `theme/global.css` (overlay backdrop `rgba(0,0,0,.5)` at 338; print overrides at 350+).
- Fonts are literal strings, 39 occurrences of "IBM Plex" in CSS/TSX (body `font` at `global.css:21`, `.mono`, pills, chips, kbd); loaded from Google Fonts in `web/index.html` (IBM Plex Sans, IBM Plex Mono, Source Serif 4). There is no font token, so a Geist swap is a 39-site edit unless a `--font-ui` / `--font-mono` pair is added first.
- Latent defects found while counting (not fixed): `var(--text-muted)` is used 4 times with no definition or fallback (`calendar/calendar-context.css:1`, `economic-mentions/economic-mentions.css:3`, `reported-earnings/reported-earnings.css:5-6`), so those paragraphs fall back to inherited colour; `var(--mono, monospace)` is used 6 times and `--mono` is never defined, so those fall through to generic monospace.
- Radius, spacing and font-size values are mostly literal px in feature CSS; only `--pad`, `--row`, `--radius`, `--fs` are tokenised, and `--fs` is read only once (the body font shorthand).

## 7. Risks for the port

Ordered by how likely they are to cost time. Each is a fact about the current code; mitigation is a suggestion.

1. **Fixed three-pane grid owns the page.** `.app` is a `100vh` grid with fixed 48 px / 30 px rows, and `body { overflow:hidden }` (`global.css:17-24, 40`); `.panes` is a 248 / 1fr / 400 px grid with `evidence-closed` and `evidence-expanded` modifiers (`:54-60, 439-443`). `.drawer` is `position:fixed; top:48px; bottom:30px` (`:323`) and `.toast` sits at `bottom:44px` (`:345`), both assuming those bar heights. A window manager needs its own canvas element; the drawer, toast and ingest toolbar rows must be re-anchored.
2. **Navigation state is split and called from 22 files.** `workTab` is in `useAppStore`; `etab`, `mobile`, `evidence` are in `useChatStore`. There are 27 `setWorkTab`/`showWorkbench`, 13 `setEtab`, 27 `setMobile` and 27 evidence-open call sites (e.g. `openDocument` at `documents/state.ts:62-66`, `openEvidence` at `chat.ts:398`, `commands.ts`, `lib/panes.ts`, `ReportTab`, `FilingQuestions`, `pinNavigation.ts`, `CalendarPreview`, `ChartsTab`). Replacing panes with windows without a facade that keeps these signatures would touch every feature. Unit tests assert on these stores directly (`commands.test.tsx`, `app.test.tsx`).
3. **One global `ticker`.** 42 source files import `useAppStore`; `ticker` is read as a single value and written into the URL. Link groups need a per-group ticker; the simplest compatible seam is a `useActiveTicker()` selector that resolves the focused window's group, with `useAppStore.ticker` kept as the default group so existing hooks and tests keep working.
4. **Module-singleton view stores** (list in 2.1: document target, search, calendar view, chart settings, financial view, changes view, grid selection, company view, metrics state, disclosure navigation, release state, investigation navigation, ingest review). Two windows of the same kind would share and fight over state. The code already enforces "only one copy of the exact Reader mounts" (`ReaderSurface.tsx`, `App.tsx:80-102`), which shows single-instance was an intentional assumption.
5. **Fixed DOM ids and global lookups.** Ids `evidence`, `console`, `report`, `facts`, `research-alerts`, `metric-cards`, `report-tab`, `evidence-badge`, `calendar-<id>`, `company-section-*`, `company-content-*`, `wtab-*`, `etab-*` would duplicate with multiple instances. Global lookups: `Navigator.tsx:28` (`input[role="combobox"]`), `App.tsx:100-101`, `CalendarTab.tsx:71,197`, `AlertsPane.tsx:19`, `CitationChip.tsx:15` (`getElementById`). Roles and accessible names are test contracts: 17 e2e specs reference the `Panes` navigation, 8 reference tablists "Workbench" / "Evidence pane", and `composer()` (textbox "Ask a question") is used by 7 specs under Playwright strict mode, so a second composer in an AI dock would make those locators ambiguous. `helpers.ask()` also expects exactly one "Done" live region per answer.
6. **Viewport media queries, no container queries.** 36 `@media` rules in 21 CSS files (18 at `max-width:960px`) and no `@container`. JS uses the same breakpoint: `isMobileViewport()` (`chat.ts:141`, `innerWidth <= 960`) and `toggleEvidencePane` (`lib/panes.ts:8`). A narrow window on a wide screen will keep its desktop layout: e.g. `financials.css:20-22` (125 px columns, 200 px sticky first column), `charts.css:111` (`min-width:580px` SVG at <=700 px viewport), 44 px touch targets that only apply at <=960 px. Plan: container queries per window, or a window-width class set from a `ResizeObserver` (none exists today).
7. **Scroll and height model.** Content assumes a height-bounded flex column parent with `min-height:0`: `.wtab-panel` (`:428`), `.view` (`:120`), `.epane` (`:153`), `.etab-panel` (`:152`). `MessageList.tsx:50` sets `scrollTop` on `.view`; the composer pins to the bottom of `.wtab-panel`. `.tabs` is sticky (`:222`). Recharts charts use fixed pixel heights (`TrendChart.tsx:39` 180, `ReportCharts.tsx:36` 200) and `PriceChart` is a fixed-viewBox SVG with `min-height:240px` (`charts.css:40`), so they need a non-zero-height, width-aware parent.
8. **Full-viewport overlays and z-index.** `position:fixed; inset:0` is used for the fullscreen chart (`charts.css:73`, z 150) and the research reading view (`research-reading-view.css:1`, z 160); other layers: `.menu` 40, `.drawer` 50, `.overlay` 60. A window with `transform`, `filter` or `backdrop-filter` becomes the containing block for fixed descendants, so frosted or dragged windows will clip these; portal them (the reading view already uses `createPortal` to `document.body`, `ResearchReadingView.tsx:21`).
9. **Modal and hotkey model is global.** `useDialogFocus` marks every sibling along the dialog's ancestor chain `inert` up to `body` and `hasActiveDialog()` silences all hotkeys and Cmd+K. A modal opened inside a window will inert sibling windows (acceptable) but a non-modal AI dock must not use it. Bare-key shortcuts (`1`-`9`, `e`, `t`, `d`, `?`, `[`, `]`, `Shift+N`) are on `window`; any new window-manager shortcut must avoid them or be gated on focus. The help overlay rows are static (`HelpOverlay.tsx:7-18`) and must be updated with any new keys; the e2e suite presses `t` and `d`.
10. **Persistence rules reject unknown fields.** `fa-web-v1` is validated by `preferenceFields`, which allows only the six listed keys (`state/store.ts:55-62`); extra fields in a saved record are treated as unreadable and left untouched, and a state with extra fields fails `valid()` in `setItem`, producing the "unreadable" warning instead of saving (`preferenceStorage.ts:77-79`). New layout/pages/link-group persistence needs its own `preferenceStorage` key (new `fa-…-v1` name plus rules), not extra fields on `fa-web-v1`. Cross-tab `storage` listeners exist for research, investigations, alerts and bookmarks; layout would need its own conflict policy.
11. **Density and theme vocabulary differ from v3.** The app has two density levels and three theme values; v3 has S/M/L density. `Density` (`store.ts:12`), its validator (`:59`), `SettingsDrawer` radios and e2e labels ("Compact density", "Light paper") would change together. The dark palette is teal-accent on navy (`#0A0F1C`, `#2DD4BF`); the v3 brief calls for graphite and an indigo accent, so every token value changes, but names can stay.
12. **`tokens.css` is generated from Python.** Editing it by hand is forbidden by its header and a regeneration would overwrite it. Decide up front: update `fa/present/theme.PALETTES` and regenerate, or retire the generator and make `tokens.css` the source.
13. **Print path is shell-specific.** `@media print` (`global.css:350-380`) hides `.cmdbar, .nav, .evid, .status, .composer, .tabs, .drawer, .overlay, .toast` and forces `html, body, #root, .app, .panes, .pane.work, .wtab-panel, .view, .convo` to `height:auto`. Print/PDF of a conversation (`chat/print.ts`, `PrintSources.tsx`) breaks if the shell DOM changes without carrying this block over.
14. **No router, so pages are not addressable.** If v3 "pages" should be linkable, `urlState.ts` (strict three-key allowlist, tested to echo nothing else) must be extended deliberately, and the server fallback (`api/main.py:134`) already serves `index.html` for unknown non-API paths.
15. **Environment.** The worktree has no `web/node_modules` and no `web/dist`; Playwright cannot start without a build. Disk is tight (about 7 GB free), so share one `node_modules` rather than installing per worker.

### Features that are cheap to host in a window

State that is already global and component-independent, so these can be mounted anywhere without refactor: the chat store and `ask()` (callable from any component, as `SymbolSearch` does), the evidence store and `openEvidence`, the research/alert/investigation stores, all `useWorkspaceQuery` hooks (cache keyed by path, so duplicate windows share fetches), the SSE parser, and the SettingsDrawer/HelpOverlay (self-contained dialogs).

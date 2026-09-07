# Handoff: replace the Streamlit shell with React over FastAPI

Status: plan, awaiting confirmation of the decisions in section 10
Date: September 6, 2026
Scope: `app.py` and the `ui/` package are replaced by an HTTP API (`api/`) and a
single-page React application (`web/`). Nothing under `fa/` changes behavior.

## 0. Summary

- The product is `fa/` (ingestion, facts, retrieval, the LangGraph pipeline, the
  verifier, statements, analytics, the eval harness). The Streamlit layer is
  4,240 lines across `app.py`, `ui/*.py`, one custom component and one static
  HTML shim; 193 test functions in 19 files import from `ui`.
- Replacement: a FastAPI service that wraps `fa.pipeline` and the pure
  presentation logic lifted out of `ui/`, plus a Vite + React + TypeScript app
  served by that same FastAPI process from the same Fly machine. One origin,
  one deploy, no CORS.
- Order: API first, at parity with `ui/data.py`; then the React app screen by
  screen against the API in `APP_MODE=demo` (no keys, no database); then one
  blue-green cutover; then delete the Streamlit shell.
- Effort: about 8 to 11 working days for one person; 5 to 6 calendar days with
  a second engineer on the React side from day two.

## 1. The mandate

Why Streamlit has to go, in the words of what it costs today:

- Every click re-executes `app.py`. The company snapshot had to be rendered only
  while open because a collapsed expander still ran quotes, facts and charts on
  every interaction (`app.py`, `company_snapshot`).
- Per-session server memory: the UI process idles near 450 MB with LangChain,
  pandas and Altair loaded and grows with each open session; the app machine
  went to 2 GB for headroom (fly.toml comment).
- No real HTTP surface: no accounts, no billing, no API, no MCP server, no PDF
  export, no Excel add-in can hang off `st.session_state`.
- Custom behavior lives in iframes talking the raw component protocol
  (`ui/symsearch_component/index.html`, `ui/static/keyboard.html`); browser
  automation could not submit the chat input, so there is no end-to-end test.
- One Streamlit process per machine; the answer runtime's semaphore and pool
  are per process anyway, but the shell adds its own session bookkeeping.

What the rebuild must not change:

- The trust boundary: `demo` shows labeled synthetic fixtures, `live` never
  substitutes them, `auto` decides once and labels the result.
- The answer contract from `fa.pipeline.answer` (`_public_result`) and the
  order of its callbacks: the verified answer is shown before the web
  background, drafts are never shown before verification.
- Quota semantics: bring-your-own-key users carry quota with the key, operator
  funded traffic is isolated per browser session, refusals refund.
- Every safety rule in `ui/safety.py`: HTTPS only, allowlisted hosts for
  filing and market links, escaped upstream text.

Non-goals for this handoff: authentication and billing (next handoff; the
session layer below leaves the seam), the Excel add-in, public SEO pages, a
visual redesign. The existing palette and copy port as they are.

## 2. What exists today, and where each piece goes

| Streamlit piece | Lines | What it does | Destination |
|---|---:|---|---|
| `app.py` | 240 | Page composition; session state (`messages`, `awaiting_answer`, `session_id`, `questions_asked`, `pending_question`, `pending_free`, `held_question`, `setup_notice`, `rate_limited`, `snapshot_open`, `company_ticker`, `range_pick`, `metric_pick`, `ui_light`, `web_enrichment`, `web_tiers_choice`, `user_openai_api_key`); the answer loop with `on_event`, `on_token`, `on_answer`, `on_background` | React state (`web/src/state`) and the answer stream endpoint |
| `ui/data.py` | 542 | Trust modes (`AppMode`, `RuntimeStatus`, `QueryReadiness`, `FilingsResult`, `DataUnavailable`); EDGAR directory and universe; symbol file; company name and CIK; ingested, overview, metric series, coverage, filings, recent feed; examples and placeholder copy; ratings, console views; ingest gate; web setting; `answer()` wrapper with demo scoping. Uses `st.cache_data` TTLs and `st.session_state` | `api/runtime.py` (modes, readiness) and `api/services/*` with `cachetools.TTLCache`; session bits become the cookie session and client settings |
| `ui/components.py` | 1,230 | Sidebar, symbol search (custom component), page header, market overview (Altair), metric cards, trend chart, company strip, ingestion, filings panel, hero, chips, web card, follow-ups, next actions, footer, citation identity and same-filing markers, source cards, analyst report, answer card and rating form | React components under `web/src/features`; the data-shaping helpers (`_citation_identity`, `_same_filing_markers`, `_route_badge` labels) move to `fa/present/` and ship in the API's `presentation` block |
| `ui/report.py` | 276 | `format_value`, headline, sources, peer and extracted tables, Altair report charts | The API already returns the structured `report`; `format_value` ports to TypeScript; charts render with Recharts from `report.series` |
| `ui/webcard.py` | 96 | Parses `enrichment.text` into dated, labeled, tier-badged bullets and a who-is line | Parsing moves to `fa/present/webcard.py` and the API returns `enrichment.units[]`; React renders structure, not HTML |
| `ui/answer_notes.py` | 140 | Trust line, withheld summary and items, plain reasons, source meta | `fa/present/answer_notes.py`, returned in `presentation` so the copy stays in tested Python |
| `ui/safety.py` | 103 | `safe_https_url`, `external_link`, `is_https_deep_link` | `fa/present/safety.py`; applied server side to every URL in a response (`url` is safe or null, plus `is_deep_link`) |
| `ui/search.py` + `symsearch_component/index.html` | 69 + 292 | Symbol ranking with a JavaScript mirror pinned by `tests/test_symbol_component.py` | `web/src/features/symbols/rank.ts` ported from the mirror; parity kept by a shared fixture `tests/fixtures/symbol_ranking.json` read by pytest and Vitest |
| `ui/market_data.py` | 199 | yfinance quote, history per range, statistics and profile; TTL caches; `demo_quote` | `api/services/market.py`, same TTLs, threadpool, single-flight lock |
| `ui/edgar_live.py` | 67 | EDGAR ticker directory (24 h) and per-company submissions (30 min) | `api/services/edgar.py` |
| `ui/chat_state.py` | 92 | Pure transitions: queue, hold, limit, refund, stage labels, writing pulse | TypeScript store `web/src/features/chat/state.ts`; stage labels ride on the API's `status` events; the server stays authoritative for quota |
| `ui/api_key.py` | 100 | Key in `st.session_state`, masked display, validation against `GET /v1/models` | Key in React memory (optional per-tab `sessionStorage`), sent per request as a header; `POST /api/keys/validate` |
| `ui/theme.py` | 583 | Two palettes (`PALETTES`) and one structural stylesheet | `scripts/export_theme.py` writes `web/src/theme/tokens.css` from `PALETTES`; component CSS becomes CSS modules |
| `ui/demo_data.py` | 445 | Synthetic companies, series, filings, answers, analysis report fixture; no Streamlit import | Moves to `fa/demo_data.py` unchanged |
| `ui/static/keyboard.html` | 6 | "/" focuses the search box through the iframe | `useHotkeys` hook |
| `.streamlit/config.toml`, Dockerfile `CMD`, fly.toml `[processes]`, `.claude/launch.json`, `Makefile run`, CI `compileall` list | | Streamlit runtime plumbing | Replaced in Phase 4 |
| `eval/grade_app.py` | | Blind judge-grading tool | Stays on Streamlit as a development tool; `streamlit` and `altair` move to a dev requirements file |
| `scripts/demo_ui.py` | | Demo launcher on port 8521 | `make demo` runs the API in `APP_MODE=demo` plus the Vite dev server |

Session semantics that must survive:

- `session_id` is a `uuid4` hex in Streamlit state; the graph thread id is
  `privacy.stable_session_identifier(session_id)`. "New conversation"
  regenerates it (`chat_state.reset_conversation`).
- Quota identity (`pipeline._usage_identity`): bring-your-own-key traffic is
  keyed by the SHA-256 of the key, so quota follows the key across a refresh;
  operator-funded traffic is keyed by the hashed session id. The database row
  is `session_usage` (`sql/005_answer_runtime_limits.sql`); the server reserves
  a question before any model call and refunds on failure and on
  `out_of_scope`.
- The shell also keeps a client-side counter (`questions_asked`, cap
  `SESSION_QUESTION_LIMIT`, default 40) with refunds for
  `chat_state.REFUNDABLE_ROUTES`. That logic ports to TypeScript for instant
  feedback; the server answer `quota_exceeded` remains the truth.

Callbacks today (`fa/pipeline.py`, `answer`): `on_event(label)` per graph
node; `on_token(delta)` for generate-node tokens, which the shell converts to
a word-count pulse and never shows as text; `on_answer(partial)` when the
`finish` node completes; `on_background(card)` as web bullets complete. The
final return adds `enrichment`, `cost_usd`, `query_id`, `rule_events`.

## 3. Target architecture

```
Browser (React SPA, served as static files)
   │  JSON over HTTPS, same origin; one streamed POST per question
   ▼
FastAPI (api/, one uvicorn worker per Fly machine)
   ├─ routes/            thin handlers, pydantic schemas
   ├─ services/          console, facts, filings, market, answers, feedback, ingest
   ├─ runtime.py         demo | live | auto trust modes (from ui/data.py)
   ├─ session.py         cookie session, hashed identity, conversation ids
   └─ streaming.py       thread-to-async bridge, SSE framing
        │
        ▼
fa.pipeline (LangGraph graph, verifier, statements)  ──▶  Postgres + pgvector
fa.edgar_client (EDGAR JSON)   yfinance (display only)
watcher process group: unchanged
```

Repository layout after the rebuild:

```
api/
  main.py            app factory; lifespan warms the db pool and runtime status; mounts web/dist
  settings.py        API-only settings: cookie name and lifetime, cache TTLs, thread limits
  runtime.py         AppMode, RuntimeStatus, QueryReadiness, resolve_runtime_status
  session.py         fa_session cookie, stable identity, conversation ids
  streaming.py       queue bridge for pipeline callbacks, event framing, keepalives
  schemas.py         AnswerResult, Citation, Report, Enrichment, Presentation, Company, Quote ...
  deps.py            backend accessor (tests override it, as tests set ui.data._backend today)
  services/          console.py facts.py filings.py market.py answers.py feedback.py ingest.py edgar.py
  routes/            health.py runtime.py symbols.py companies.py market.py filings.py
                     answers.py feedback.py keys.py ingest.py
fa/present/          pure presentation logic moved out of ui/: answer_notes.py, webcard.py,
                     safety.py, citations.py (identity, same-filing markers), badges.py
fa/demo_data.py      moved from ui/demo_data.py
web/
  package.json vite.config.ts tsconfig.json index.html
  src/main.tsx  src/app/App.tsx  src/app/routes.tsx
  src/api/client.ts  src/api/types.ts (generated from OpenAPI)  src/api/stream.ts
  src/state/session.ts  src/state/chat.ts  src/state/settings.ts
  src/features/symbols/   SymbolSearch.tsx rank.ts
  src/features/console/   CompanyHeader.tsx MarketOverview.tsx MetricCards.tsx TrendChart.tsx
                          FilingsPanel.tsx IngestButton.tsx RecentFeed.tsx
  src/features/chat/      Composer.tsx MessageList.tsx StatusPulse.tsx AnswerCard.tsx AnswerBody.tsx
                          SourceCard.tsx WithheldNote.tsx NextActions.tsx SuggestionChips.tsx
                          ReportCard.tsx (HeadlineTable, ReportCharts, FactsTable, PeerTable,
                          ExtractedTables) WebCard.tsx Feedback.tsx
  src/features/settings/  KeyPanel.tsx WebSettings.tsx ThemeToggle.tsx
  src/theme/tokens.css (generated)  src/theme/global.css
  src/lib/format.ts  src/lib/urlState.ts  src/lib/hotkeys.ts
  tests/ (Vitest)  e2e/ (Playwright)
```

Stack:

- Front end: Vite, React 19, TypeScript strict. React Router for URL state
  (`?ticker=`, `?range=`, `?metric=`, allowlisted exactly as
  `_query_choice` does today). TanStack Query for GET data with `staleTime`
  mirroring the current `st.cache_data` TTLs. Zustand for session, chat and
  settings. Recharts for the price chart, the metric trend and the report
  charts. CSS modules over the generated tokens; no utility framework, so the
  existing identity carries over.
- Back end: FastAPI on uvicorn. `starlette 1.6.0`, `uvicorn 0.52.4` and
  `httpx` are already in `requirements.lock` as transitive dependencies; add
  exact pins for `fastapi` and `cachetools` to `requirements.txt` and
  regenerate the lock. `sse-starlette` is optional; the framing is twenty lines.
- Types: `openapi-typescript` generates `web/src/api/types.ts` from
  `/api/openapi.json`; `make types` regenerates and CI fails when it drifts.
- Process model: one uvicorn worker per machine. The LangGraph checkpoint
  pool, the answer semaphore (`ANSWER_MAX_CONCURRENCY`, default 8) and the
  TTL caches are per process; scale by adding machines, as today. Raise the
  anyio thread limiter to about 32 so answers, market reads and EDGAR reads
  never wait on each other.
- Lazy backend import stays: `fa.pipeline` loads on first use, so the health
  check passes seconds after boot and a console-only page never pays for
  LangChain.

## 4. API contract, version 1

| Method and path | Purpose | Notes |
|---|---|---|
| `GET /api/health/live` | Liveness for Fly | Cheap; replaces `/_stcore/health` |
| `GET /api/health/ready` | `pipeline.readiness()` plus runtime status | Operator view |
| `GET /api/runtime` | `{mode, label, detail, is_synthetic, live_ready, require_user_key, question_limit, can_ingest, web_enrich_default}` | Cached 20 s |
| `GET /api/symbols` | `[[ticker, name], ...]` from the EDGAR directory | Daily TTL, ETag, `Cache-Control: max-age=86400`, gzip; about 10,000 rows |
| `GET /api/companies/ingested` | Ingested tickers | 60 s TTL |
| `GET /api/companies/{ticker}` | Name, CIK, ingested, coverage, indexed, example questions, placeholder, example note | Replaces `company_strip` reads and `example_questions` |
| `GET /api/companies/{ticker}/overview` | `pipeline.overview` with `source`, `is_synthetic`, `metric_provenance` | 300 s TTL |
| `GET /api/companies/{ticker}/metrics/{metric}` | `[{period, value}]` for `revenue`, `net_income`, `eps`, `gross_margin` | 300 s TTL |
| `GET /api/companies/{ticker}/filings` | `FilingsResult` from EDGAR submissions | 120 s TTL; URLs pass `safe_https_url` |
| `GET /api/filings/recent?ticker=` | The what's-new feed with freshness state | 60 s TTL |
| `GET /api/market/{ticker}/quote` `/history?range=1D` `/stats` | Display-only market context | 120 s, 1 h daily, 30 min stats; `Cache-Control: max-age=60` |
| `POST /api/keys/validate` | Proxy `GET https://api.openai.com/v1/models` and return `{ok, masked, message}` | Rate limited 5 per minute per session; the key is never stored |
| `POST /api/answers` | Ask a question; response is `text/event-stream` | Body `{question, conversation_id, context_ticker, enrich, web_tiers}`; header `X-OpenAI-Key` optional |
| `POST /api/answers/{query_id}/rating` | `{value: 1 | -1, reason?, comment?}` | Reasons from `fa.feedback.NEGATIVE_FEEDBACK_REASONS`; comment at most 1,000 characters |
| `POST /api/answers/{query_id}/background-rating` | `{value}` | `record_background_rating` |
| `POST /api/console/view` | `{ticker}` attention signal for the watcher | Debounced client side |
| `POST /api/companies/{ticker}/ingest` | Public ingestion when `ALLOW_PUBLIC_INGEST=1`; streams progress | Header `X-OpenAI-Key` required under `REQUIRE_USER_KEY` |

Streaming protocol for `POST /api/answers`:

```
event: status      data: {"label": "Reading the filings", "node": "retrieve", "draft": 1}
event: progress    data: {"words": 75}
event: answer      data: {AnswerResult, grounded answer at the finish node; no enrichment, cost or query_id yet}
event: background  data: {"enrichment": {"text": "...", "sources": [...], "streaming": true}}
event: done        data: {AnswerResult, final: enrichment, query_id, cost_usd, presentation}
event: error       data: {"route": "service_error", "error_code": "...", "message": "..."}
: keepalive                               every 15 seconds while the pipeline runs
```

- `progress` carries a word count only. Draft text is never sent before
  verification; that rule is today's `on_token` behavior and it stays.
- The handler runs `pipeline.answer` in a worker thread
  (`anyio.to_thread.run_sync`); each callback puts an event on an
  `asyncio.Queue` through `loop.call_soon_threadsafe`; the response generator
  drains the queue until the sentinel. A client disconnect stops emission but
  lets the pipeline finish, because the question is already reserved, billed
  and logged; the UI can offer "load last answer" later from the query log.
- Browsers cannot send a POST body with `EventSource`, so the client reads the
  stream with `fetch` and a `ReadableStream` parser (`web/src/api/stream.ts`).
  Reconnection is not needed for a one-shot generation.

`AnswerResult` is `_public_result` plus `query_id`, `cost_usd`, `is_synthetic`
and `presentation`. `rule_events` and `context_blocks` never leave the server;
`usage` ships as totals only.

`presentation` keeps the words in tested Python and lets the client render
structure:

```
presentation: {
  trust_line, badge: {label, tone},            # answer_notes.trust_line, badges.route_badge
  withheld_summary, withheld_items: [{sentence, reason}],
  citations: [{n, company, ticker, form, filed, period, section, accession,
               same_as, is_deep_link, fact_line, show_passage}],
  enrichment_units: [{date, label, body, markers, tier}], who_is, legend_tiers
}
```

Session and quota:

- Middleware issues an `fa_session` cookie (random 128-bit id; `HttpOnly`,
  `Secure`, `SameSite=Lax`, 30 days). The client generates a `conversation_id`
  per conversation. The graph thread id is
  `stable_session_identifier(f"{session}:{conversation_id}")`, so "New
  conversation" keeps the quota and starts a fresh checkpoint, exactly as
  `reset_conversation` promises today.
- `pipeline.answer` receives `session_id=f"{session}:{conversation_id}"`; its
  `_usage_identity` logic is unchanged.
- CSRF: every POST must carry `X-Requested-With: filings-analyst`; the browser
  cannot send a custom header cross-site without a preflight, and the cookie
  is `SameSite=Lax`.
- The auth seam: `api/session.py` exposes
  `current_identity(request) -> Identity(session_id, user_id=None, plan="free")`.
  Accounts later replace the provider; routes and quotas do not change.

Bring your own key:

- The key lives in React memory; a "remember for this tab" switch writes it to
  `sessionStorage` (cleared when the tab closes). It is sent per request as
  `X-OpenAI-Key` over HTTPS, used for that request only, and the access-log
  formatter redacts the header. A test asserts that captured logs never
  contain `sk-`.
- `POST /api/keys/validate` reproduces `api_key.validate` (accept only a 200
  from OpenAI; 401 and 403 reject; network errors do not save).

Demo mode:

- `APP_MODE=demo` makes every service answer from `fa/demo_data.py` and the
  answer endpoint stream `status`, `answer`, `done` with a synthetic result and
  the "Synthetic demo fixture" banner. No database, no keys. This is the basis
  for the Playwright suite in CI.

Caching:

- `cachetools.TTLCache` per process with today's TTLs: runtime 20 s, directory
  24 h, ingested 60 s, overview and series 300 s, filings 120 s, EDGAR
  submissions 30 min, quotes and intraday 120 s, daily history 1 h, statistics
  30 min. A per-key lock makes concurrent misses fetch once (yfinance and
  EDGAR are the stampede risks).

## 5. The React application

Layout: a left rail (brand and mode pill, key panel, web background toggle
and source tiers, theme toggle, the what's-new feed) and a main column
(symbol search, the conversation, the company snapshot, the composer). Mobile
moves the rail into a drawer and keeps the reopen control touch sized, as the
theme tests require today.

Behaviors to carry over, each backed by an existing test that becomes a Vitest
or Playwright case:

- Symbol search is a real combobox (`role="combobox"`, listbox,
  `aria-activedescendant`), ranks on every keystroke with the ported scorer,
  jumps on Enter only when the top match is confident, and answers "/" and
  Cmd/Ctrl+K.
- URL state accepts only allowlisted `ticker`, `range` and `metric` values.
- The snapshot is open on an empty conversation, closes when the first answer
  arrives, and toggles. It shows the company header (name, ticker, ingested
  or synthetic or unavailable pill, CIK, coverage span), the market overview
  (price hero, after hours, range tabs, Recharts area chart with previous-close
  baseline, statistics grid, About), metric cards with per-metric provenance,
  the trend chart with the honest span caption, the filings panel, and the
  ingest call to action when the deployment allows it.
- The composer holds a question typed before setup is complete and offers
  "Ask now" once a key exists; the quota notice and the setup banner sit next
  to the input they gate.
- The status line narrates stages (`Reading the filings`, drafting, `Verifier
  flagged an issue · redrafting`, `Answer ready · searching the web for
  background`, `Done`) with a word-count pulse; the answer card appears on the
  `answer` event; the web card streams on `background` events; `done` swaps in
  the final result and enables rating.
- Answer body: a tokenizer turns `[1]`, `[F1]`, `[D2]`, `[W3]` into chips that
  scroll to and open the matching source card (bare `[F]` targets the first F
  card), highlights money and percent figures, renders hyphen bullets as a
  list (blank lines inside a run keep the list) and prose as paragraphs. No
  HTML strings are injected anywhere.
- Answer card: trust line and tone, ticker chips, "press release · pre-XBRL"
  chip for tier 2, route-colored edge, withheld disclosure with plain reasons
  and the corrected-citation note, next-action buttons (switch console and
  re-ask without charge, retry without charge, ask instead, ingest, pending
  filing caption), sources collapsed by default with "N passages from M
  filings", compact "Same filing as [n]" cards, source cards with the meta
  line, filing details disclosure, fact line for structured facts, the full
  passage disclosure, and "Open cited passage" only for sec.gov deep links.
- Report card: headline table (latest against the year-ago quarter, change
  arrows, marker chips, "derived" tags), one Recharts line chart per statement
  section with the US$ billions note, the narrative, data notes, the facts
  table whose rows carry the anchors the chips link to, the peer table and
  extracted tables (at most three tables, fourteen rows), and the compact
  follow-up variant without headline table and charts.
- Web card: the "Background from the web · not from filings" label with the
  tier legend, dated labeled bullets with per-bullet badges, the who-is line,
  sources with badges, "People also ask" with filings questions as chips and
  web questions as search links, thumbs with the usefulness caption, and the
  empty-card notes (operator budget, no credible sources).
- Feedback: Helpful and Not helpful, the bounded reason list, the 1,000
  character comment, disabled states, and the save-failure message.
- Theme: both palettes from the generated tokens; reduced motion; visible
  focus; safe-area padding.

## 6. Build order

| Phase | Days | Build | Exit criterion |
|---|---:|---|---|
| 0. Decisions and scaffold | 0.5 | Confirm section 10. Create `api/` and `web/` skeletons, `make api`, `make web`, `make demo`, launch configs (`filings-analyst-api` on 8530, Vite on 5173 proxying `/api`), CI job for `web` | `GET /api/health/live` and a blank React page both run locally |
| 1. Read side and trust modes | 1.5 to 2 | Move `ui/data.py` logic into `api/runtime.py` and `api/services/*` with TTL caches; symbols, companies, overview, metrics, filings, feed, market; demo mode; `fa/demo_data.py`; OpenAPI to TypeScript types | `tests/test_ui_runtime_contract.py` and `tests/test_console_scope.py` pass against the API modules; the console renders from mocked components in Storybook or a scratch page |
| 2. Answer stream and writes | 1.5 to 2 | `streaming.py` bridge; `POST /api/answers`; cookie sessions; `X-OpenAI-Key`; key validation; ratings; console views; ingest; `fa/present/*` and the `presentation` block | Event order test (answer before background), disconnect test, quota and refund tests, header redaction test, demo stream test |
| 3. React app | 3 to 4 | Tokens and shell; symbol search; console snapshot; chat and the answer card family; settings; URL state; hotkeys; accessibility; Vitest suites; Playwright in demo mode | Section 5 parity list checked off; Lighthouse accessibility at or above 90 |
| 4. Packaging and docs | 1 | Multi-stage Dockerfile (node build, python runtime, `web/dist` copied); fly.toml (`app` process on uvicorn, `internal_port` 8080, health path); compose `app` profile; Makefile; launch.json; CI (`npm ci`, lint, Vitest, build, Playwright); move `streamlit` and `altair` to dev requirements; delete `app.py`, `ui/components.py`, `ui/theme.py`, the component, `.streamlit/`; update README, DEPLOY, DECISIONS-v1.2, SHIPPED, PRODUCTION | Image builds; `make check` green with no `streamlit` import outside `eval/grade_app.py` |
| 5. Cutover | 0.5 | Blue-green deploy; smoke: a three-turn HOOD conversation and an Apple statement report over HTTP with a bring-your-own key; record idle RSS; remove the old launch configs | Production serves the React app; the smoke passes; health checks green for a day |

Total: 8 to 11 working days for one person. With two people, Phase 3 starts
on day two against Phase 1 endpoints and mocked answers (MSW), and the whole
plan lands in about a week.

## 7. Testing and parity

- Python: `tests/api/` with `TestClient` and `api.deps.backend` overridden the
  way tests set `ui.data._backend` today; the ported runtime-contract and
  console-scope tests; stream tests for event order, keepalives and
  disconnects; `fa/present` tests moved from `test_answer_notes.py`,
  `test_report_ui.py` and `test_answer_rendering.py` for the parts that stay
  in Python; safety tests unchanged.
- TypeScript: Vitest with Testing Library for the tokenizer, source cards,
  report tables, web card, chat state and symbol ranking. Two fixture files
  are shared with pytest so both sides prove the same cases:
  `tests/fixtures/symbol_ranking.json` and `tests/fixtures/answer_rendering.json`.
- End to end: Playwright against the `APP_MODE=demo` API serving the built
  SPA (no keys, no database), in CI on Chromium: ask a question, see the
  answer card, expand sources, rate; symbol search by keyboard; mobile drawer.
  Lives in `web/e2e/` with `web/playwright.config.ts`, which starts uvicorn on
  :8531 from the repo root and serves `web/dist`. Locally:
  `cd web && npm run e2e:install` once, then
  `cd web && npm run build && PYTHON=.venv/bin/python npm run e2e` (or
  `make e2e`); `PYTHON` names the interpreter with the locked requirements.
  The CI `e2e` job runs the same on Chromium and uploads the Playwright report
  on failure. Demo answers carry no `query_id`, so rating is asserted absent.
- Manual gates before cutover: a live answer with a bring-your-own key on
  Fly; an Apple statement-analysis report showing headline table and charts;
  a three-turn HOOD conversation; log capture with no `sk-`.
- Retirement: of the 193 UI test functions, those that assert Streamlit
  mechanics (`AppTest`, `st.session_state` keys, iframe protocol) are retired
  with a one-line note each in `docs/SHIPPED.md`; everything about words,
  numbers, links and order is ported.

## 8. Deployment changes

- Dockerfile becomes multi-stage: `node:22-alpine` runs `npm ci && npm run
  build` in `web/`; the `python:3.12-slim` stage copies `api/`, `fa/`, `sql/`,
  `web/dist`; `CMD uvicorn api.main:app --host 0.0.0.0 --port 8080 --workers 1`.
  `.dockerignore` gains `web/node_modules` and keeps `web/dist` out of the
  context (it is built in the image).
- fly.toml: `[processes] app = "uvicorn api.main:app ..."`, `internal_port =
  8080`, health check `GET /api/health/live`; blue-green stays; memory starts
  at 2 GB and is lowered after measuring idle RSS (expect 350 to 450 MB with
  the pipeline loaded).
- compose: the `app` profile maps `127.0.0.1:8517:8080`.
- Makefile: `api`, `web`, `demo`, `build-web`, `types`; `check` compiles `api`
  instead of `app.py ui`.
- CI: a `web` job (Node 22, `npm ci`, lint, Vitest, `npm run build`,
  Playwright in demo mode) alongside the Python job.
- Streaming through Fly's proxy: send a `: keepalive` comment every 15 seconds
  and set `X-Accel-Buffering: no`; a report can run 75 seconds.

## 9. Risks and mitigations

| Risk | Mitigation |
|---|---|
| Threads and ContextVars: `BYOK_KEY`, `ENRICH_*` are set inside `pipeline.answer`, which now runs in a worker thread | They are set and reset within that thread's call, so nothing leaks; a test runs two answers concurrently with different keys and asserts isolation |
| Thread starvation: eight concurrent answers plus market and EDGAR reads on the default 40-thread limiter | Raise the limiter to 32 for blocking work and keep `ANSWER_MAX_CONCURRENCY` at 8; the semaphore returns `service_busy` as today |
| A closed tab cannot cancel a running answer | Accept it: the question is reserved and billed already; stop emitting, finish, log. Add "load last answer" from the query log later |
| yfinance and EDGAR stampedes when a popular ticker's cache expires | Per-key single-flight locks around the TTL caches |
| Losing tested behavior in the port | Shared fixture files for ranking and rendering; the parity list in section 5 is the checklist; retired tests are named in SHIPPED |
| `[F#]` chips must open the collapsed sources and scroll to a row; React re-renders fight the browser's hash behavior | Handle it explicitly: on chip click, open the `details`, then `scrollIntoView`; do not rely on fragment navigation |
| The 10,000-row symbol list on every visit | Load lazily on first focus; gzip (about 80 KB); ETag and a day of cache |
| Demo fixtures drift from live shapes | `schemas.py` validates demo responses too; a test asserts demo answers validate as `AnswerResult` |
| Scope creep into accounts and billing | Out of scope here; the `Identity` seam is the only concession |
| Memory regression from importing the pipeline in the API process | Keep the lazy import; measure RSS in Phase 5 before lowering the machine size |

## 10. Decisions to confirm before the build

| Decision | Recommended | Alternative | Why the recommendation |
|---|---|---|---|
| Front-end framework and hosting | Vite + React SPA served by FastAPI on the same Fly machine | Next.js on Vercel with the API on Fly | One deploy, one origin, cookies and streaming without cross-site rules; a solo founder's operations budget. Public SEO pages later can be server-rendered by FastAPI templates or a static build |
| Charts | Recharts from the structured series the API already returns | `react-vega` rendering Altair's Vega-Lite specs from the API | Smaller bundle, native React, and the Altair embedded-renderer gotchas (`mark_area` collapsing) disappear |
| Streaming transport | Server-sent events over a streamed `POST`, read with `fetch` | WebSocket | One direction is enough; no cancel semantics are needed; proxies and CDNs handle it |
| Client data layer | TanStack Query for reads, Zustand for session and chat state | Redux Toolkit | Less ceremony; the TTL story maps onto `staleTime` |
| Where presentation copy lives | Python (`fa/present`), shipped in `presentation` | Port the copy to TypeScript | Keeps the 1,020-test coverage of words and reasons; one place to change copy |
| The Streamlit shell after cutover | Delete it | Keep both indefinitely | Two front ends drift immediately; the grading tool stays on Streamlit as a dev dependency |

## 11. Definition of done

- Every row of the section 5 parity list is checked off with a Vitest or
  Playwright case, or is named as retired in SHIPPED.
- No `import streamlit` outside `eval/grade_app.py`; `streamlit` and `altair`
  are not in the runtime requirements or the image.
- `tests/api/` and the ported Python tests pass; `web` CI job green; Playwright
  demo suite green.
- The live smoke passes on Fly: three-turn HOOD conversation, Apple statement
  report with headline table and charts, a refusal with next actions, a rating
  saved, no `sk-` in captured logs.
- Time to first `status` event under 300 ms; the `answer` event precedes any
  `background` event in every stream test.
- Idle RSS, image size and machine memory recorded in `docs/PRODUCTION.md`;
  README, DEPLOY, DECISIONS-v1.2 and SHIPPED updated.

## 12. Suggested opening prompt for the build session

"Read docs/HANDOFF-react-fastapi.md. I confirm the decisions in section 10 as
recommended (or: change decision X to Y). Build Phase 0 and Phase 1 in small
conventional commits, gate every commit on pytest's exit code, and stop for
review when `tests/test_ui_runtime_contract.py` passes against `api/runtime.py`."

## 13. Build log

- **2026-09-06, Phase 0 and 1 landed** (commits 7edf498, e0cf09e, 06c84e7). `fa/demo_data.py` and `fa/present/safety.py` moved out of the Streamlit package (shims remain). `api/` serves runtime, symbols, companies, filings and market context with TTL caches and the trust modes from section 3; 24 API tests run under TestClient in demo mode. `web/` is the Vite React app with the command bar, navigator and company console reading those endpoints; symbol ranking parity with `ui/search.py` is pinned by `tests/fixtures/symbol_ranking.json` in both pytest and Vitest. Dev loop: `make demo-api` (or the `filings-analyst-api-demo` launch config) plus `make web`.
- **Next: Phase 2**, the answer stream (section 6 SSE protocol), the Ask composer and the evidence pane. Generated OpenAPI types live in `web/src/api/types.ts` (`make types`); a CI drift check for them is still to do.
- **2026-09-07, Phase 2 landed** (commits c26893d..1e053d7; contract in `docs/CONTRACT-answers-v1.md`). `api/streaming.py` bridges pipeline callbacks to server-sent events with keepalives; `api/session.py` mints the `fa_session` cookie, gates writes with `X-Requested-With: filings-analyst` and keeps the per-session quota; `api/redaction.py` masks keys at the log record factory; `api/sse.py` runs the pipeline on a detached worker so a disconnect never cancels a billed question. Routes: `POST /api/answers` (status, progress, answer, background, done, error frames), ratings, background ratings, `POST /api/keys/validate` (rate limited), `POST /api/console/view`, `POST /api/companies/{ticker}/ingest` (stream). The presentation words moved to `fa/present` (`presentation.build`), with `tests/fixtures/answer_rendering.json` asserted by both pytest and Vitest. The React workspace asks questions: composer with held questions and the quota notice, status line with the redraft label and word pulse, the answer card family, citation chips that open the evidence pane at the cited span, the report card (headline table, Recharts per statement, facts table, peer and extracted tables), the web card, feedback, settings (key in memory or for the tab, web background, tiers, appearance) and hotkeys. Verified in the browser in demo mode.
- **Still open after Phase 2:** URL state (`?ticker=`), the Search and Report tabs, the Playwright demo suite, `POST /api/console/view` wiring from the console, `citations_repaired` forwarding in `fa/pipeline._public_result`, a `RequestValidationError` envelope, `REQUIRE_USER_KEY` parsing parity between `api/runtime.py` and `fa/config.py`, then Phase 4 packaging.
- **2026-09-07, Phase 3 landed** (commits 285906f..eb7e214). URL state for `ticker`, `range` and `metric` with the Streamlit allowlist; the console's ingest button over the ingest stream and the console-view signal; the Report tab with the six analysis blueprints; safe-area padding and 44px mobile targets; an axe audit (WCAG 2A/AA plus best practice) is clean on the hero, answer and evidence states after fixing nested watchlist controls, the missing level-one heading, a disallowed role and a contrast miss; the Playwright demo suite (`make e2e`, `web/e2e/`) and its `e2e` CI job; the API parses `REQUIRE_USER_KEY` like `fa.config`; demo refusals refund like live advice refusals. Lighthouse was not run; the axe pass stands in for the accessibility criterion until a Lighthouse run is recorded.
- **Deferred from Phase 3:** the Search tab (needs an EDGAR full-text endpoint), React Router (the URL module covers the three keys), and `citations_repaired` forwarding in `fa/pipeline` (another session holds that file). Next: Phase 4 packaging (Dockerfile builds `web/dist`, fly.toml on uvicorn, remove Streamlit and Altair from the runtime image, docs).
- **2026-09-07, Phase 4, removal half.** `app.py`, `ui/`, `.streamlit/` and `scripts/demo_ui.py` are deleted; `eval/grade_app.py` stays on Streamlit as a contributor tool. Of the UI test functions, the ones about words, numbers, links and order were ported (`tests/present/test_safety.py`, `tests/present/test_citations.py`, `tests/api/test_runtime_contract.py`, `tests/test_demo_data.py`, and in place in the peers, table-extraction, change-bridge, session-follow-up and review-frame modules; `tests/test_answer_rendering.py` is now `tests/test_followup_suggestions.py`); the ones about Streamlit mechanics are retired with a line each under "Retired with the Streamlit shell" in `docs/SHIPPED.md`. No `import streamlit` remains outside `eval/grade_app.py`. The packaging half (Dockerfile, fly.toml, compose, CI, README, requirements) lands separately.
- **2026-09-07, Phase 4, packaging half.** Multi-stage Dockerfile (Node 22 builds `web/dist`, Python 3.12 installs the hashed runtime lock, copies `fa`, `api`, `sql` and the build; uvicorn on 8080 with a 95 s graceful shutdown; health on `/api/health/live`); `fly.toml` runs uvicorn for the `app` process with `kill_timeout = 120` and the new `API_WORKER_LIMIT`, `PUBLIC_INGEST_MAX_CONCURRENT`, `API_DRAIN_TIMEOUT` env; `SESSION_SECRET` becomes a Fly secret; compose maps 8517 to 8080; `requirements.txt` drops Streamlit and Altair and pins uvicorn directly (it had only ever arrived through Streamlit), with `requirements-dev.txt` and its lock adding Streamlit for `eval/grade_app.py`; `make run` is uvicorn; the Streamlit launch configs are gone; CI compiles without the shell and gains an `image` job that builds the Dockerfile and boots it in demo mode. Measured locally on OrbStack: image 138 MB, container healthy 3 s after start, 174 MiB idle in demo mode before the pipeline loads, demo stream frames status, answer, done, no key strings in the container log. Linux idle RSS with the pipeline loaded is Phase 5's number.

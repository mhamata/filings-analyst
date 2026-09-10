# Filings Analyst

Filings Analyst answers questions over SEC EDGAR filings. Structured XBRL
facts support numeric answers, filing passages support narrative answers, and
every supported claim keeps the identity of the filing evidence behind it.
When the selected corpus cannot support an answer, the product says so.

The [updated product goal](docs/PRODUCT-GOAL.md) defines the broader direction:
investment research for hedge funds, financial advisors, asset managers,
research teams, family offices, and individual investors. It connects evidence
inspection, hypothesis testing, durable research, professional review workflows,
monitoring, and deliverables, while distinguishing future goals from the current
implementation.

The [standing build mandate](docs/BUILD-MANDATE.md) sets the client outcomes,
trust standards, and comparative evidence that guide continued development.

The corpus covers SEC-filed 10-K, 10-Q, and eligible 8-K material, including
indexable earnings-release exhibits. It does not contain earnings-call
transcripts or call Q&A. Explicit call/transcript questions are labeled
`CALL TRANSCRIPT NOT INCLUDED`; a query-scoped filing gap is labeled
`EVIDENCE NOT AVAILABLE` without claiming that the complete filing lacks the
requested disclosure.

The repository-root PDF is the original v1.0 product brief. The historical
[v1.1 addendum](docs/PRD-v1.1-addendum.md) records the framework-era design.
The current operating decisions are in
[v1.2 decisions](docs/DECISIONS-v1.2.md); v1.2 wins where the records differ.

The broader workspace build is tracked in the recovered
[full-workspace handoff](docs/HANDOFF-full-workspace.md). Its reference is the
[complete interactive prototype](docs/prototype/filings-analyst-web.html);
run `make prototype` and open `http://127.0.0.1:8590/filings-analyst-web.html`.
The prototype uses synthetic data throughout. The handoff's current feature
checklist distinguishes working local features from remaining live-source gaps
and optional integrations.

The React workspace includes sourced calendars, indexed filing search, an exact
document reader, quarterly/annual/trailing-year financial tables with source links and CSV
export, risk-heading comparisons for the latest or an explicitly selected annual filing, full
OHLCV charts and indicators, and a sourced cross-company comparison grid.
The Reader moves between the workbench and a side pane while keeping its exact
filing. Find searches the whole available selected Item, navigates matching
original blocks across pages and preserves searches when changing placement.
Later navigation cancels an older pending search jump.
Company panels include publisher-dated headlines, filing events, actual Form 4
transactions, filed key metrics, valuation inputs, dated ownership/capital-return
sources, historical segment/operating tables and matched-session SPY price-return
comparisons. Missing or incompatible inputs remain unavailable. Compact company
charts share their settings and sourced OHLCV with the full Chart workspace.
Quote details distinguish observation from retrieval time, show day/52-week
ranges, and compare session volume with twenty prior supplied trading sessions.
Provider-estimated earnings ranges remain separate from confirmed releases.
An optional insider overlay plots non-derivative purchases and sales by actual
transaction date, with exact Form 4 details and explicit partial coverage.
Watchlists show company names, delayed quote context and exact registered filing
updates, including measured ingestion freshness when its timestamps exist.
Live calendars use agency schedules, exact indexed company announcements and
a bounded official Micron announcement reader, alongside separately labelled
provider-estimated earnings dates. Changed or cancelled notices withhold stale
confirmations across sources; conference-call times never establish release
times. Economic schedules also read Michigan's next published sentiment notice
and supported ISM annual tables; publisher verification pages remain unavailable.
DOL's explicitly dated holiday exceptions are included; ordinary weekly release
dates are not inferred from its historical archive.
An uncertain release clock stays unverified, with an all-day calendar export.
Source status and missing coverage are visible. Economic →
Published readings shows bounded dated BEA GDP and Income/PCE releases, with
publication dates, measured periods and earlier estimates kept distinct. The
live CPI view uses BLS's latest official feed summary, with separate feed
publication timing, explicit seasonal-adjustment bases and no inferred measured
year or prior reading. It links both the feed and its announced full release.
Jobless claims reads the latest official DOL PDF: seasonally adjusted initial
claims and their four-week average, in claims, with exact week-ending dates.
Current readings, weekly changes, revised prior values and formerly published
prior values stay separate. The PDF's narrative and dated tables must agree.
The source link opens the publisher's current PDF and may later show a newer
release; this view is one latest snapshot, not a historical release archive.
The synthetic demo retains the prototype's September 6, 2026 reference date. Saving an event
stores a browser bookmark; an explicit calendar download includes a one-day
reminder for the user's calendar application. Saved source-alert rules check
while the app is open and record new observations after an initial quiet
baseline; closing the app stops those checks. Email and Slack are not connected.
Research notes, complete evidence snapshots, memo/CSV exports, a command bar,
and conversation printing with source references are also implemented.
Notes distinguish confirmed save times, pending edits and unreadable storage.
Beneficial-holder summaries preserve printed share classes, qualifiers and
holder-specific dates, and open the exact original table row. They do not claim
a complete institutional-ownership census.
The offline demo covers all eleven prototype companies. Shared fictional books
populate income, balance-sheet and cash-flow statements, eight quarters, five
annual periods and all six Report blueprints, including analytical review,
two-company comparisons and exact annual risk-heading changes. Cash, equity, annual totals and
ownership cash returns reconcile across panels. Unsupported sample measures,
including Robinhood's gross margin, remain unavailable.
Company-specific demo revenue categories reconcile to those same statement totals;
operating metrics keep their own units, annual-only and discontinued examples.
Filing tables also open the historical disclosure workspace. Its comparison view
keeps up to four exact tables separate, aligns only observed dates and period
lengths, preserves printed values and opens each cell's original filing source.
Ambiguous columns remain available in the original table and CSV export.
The demo Settings reset first lists its affected data and preserves personal
notes, live research, credentials, pending questions and the question allowance.
Calendar reported history opens exact earnings exhibits independently of the
upcoming schedule. Quarter figures retain their complete calculation inputs;
economic-topic mentions and added risk-heading wording open exact filing sources.
Reader questions and briefs retain the exact selected filing accession through
retrieval and evidence verification, including retries; unsupported servers hold
the request instead of silently answering over newer filings.

Full prototype parity remains in progress. The September 7 corpus audit found
financial facts for 501 companies but indexed filing text for only 331;
historical provider-credit failures left gaps. A successful financial-fact
read does not establish complete narrative coverage. See the continuation log
in the full-workspace handoff for current validation and remaining work.

## What is built

- Explicit `demo`, `live`, and prerequisite-aware `auto` data modes. Live mode
  never substitutes synthetic data after a failure.
- Numeric answers from exact SEC facts and period-compatible comparison
  frames. “Last,” “latest,” and “most recent” quarter requests are constrained
  deterministically rather than left to model routing. Narrative answers cite
  exact filing blocks. The verifier binds company, metric subject, material
  modifiers, period/duration, unit, value, and source; it also binds plain
  counts to the correct table row and named-person attribution to one local
  cited source sentence. Missing, mismatched, or ambiguous claims fail closed.
- Statement analysis on request ("analyze Apple's income statement", "how
  strong is the balance sheet", "analyst report"): the income statement,
  balance sheet, and cash flow statement are built from XBRL facts over eight
  quarters and five fiscal years; growth, margins, cash flow, net cash, debt
  coverage, the equity roll-forward, leverage, streaks, and seasonality are
  computed deterministically; a findings layer ranks what the numbers show
  under the questions the request is answered by (can it cover its debt, is
  growth turning into profit, where does the cash go), and the report
  narrates those findings with management's own account woven in, citing
  every figure to a statement cell or a computed fact with its formula. A
  why-did-it-change question ("why did operating cash flow drop from $3.5
  billion to $720 million") gets a bridge instead of a report: the change
  decomposed into the statement's own lines as checked facts, plus what the
  filing covering that period says. Within a conversation, later answers
  hear what earlier ones said: they refer back instead of restating, the web
  card brings new items, and a follow-up report skips the headline table.
- Analyst expertise as checked procedures: an analytical review (tie-outs,
  earnings against cash, the working-capital cycle, balances against
  revenue, the Beneish screen, and what the auditor and management flagged,
  stated as a review and never an audit); returns on capital with the DuPont
  decomposition, debt against EBITDA and interest, reinvestment against
  returns to shareholders; two companies side by side on the same measures;
  what changed in the risk factors between two 10-Ks, quoted and cited; and
  segment or non-GAAP tables read verbatim from the filing's own text. The verifier recomputes each computed figure from its inputs and
  withholds any recommendation, valuation, or stock-prediction sentence; the
  report is descriptive only.
- Tier 2 press-release facts with exact, clause-bound source spans, extraction
  provenance, canonical metric units, terminal value predicates, crash-safe
  resumability, and duration-safe reconciliation against Tier 1 XBRL facts.
- Rate-safe SEC access with one shared limiter, bounded retry/backoff,
  integrity-checked atomic caching, ticker aliases, idempotent ingestion, and a
  durable operator-only watcher. Earnings-release discovery recognizes common
  SEC exhibit filename variants, and due retryable skipped 8-K rows remain
  discoverable from Postgres after they age out of the SEC polling lookback.
- A bounded answer runtime with pooled checkpoints, concurrency and queue
  limits, per-session quotas, pre-authorized operator spend ceilings, token/timing
  telemetry, and a corpus-versioned cache only for explicitly standalone
  public questions.
- Deterministic concurrent dense and lexical retrieval, optional reranking,
  safe source links, metric-level filing provenance, ticker-scope and distinct
  evidence/transcript/verification badges, keyboard-accessible search,
  responsive themes, reduced-motion support, and actionable negative feedback.
- A React workspace (`web/`) served by the FastAPI service (`api/`) from one
  origin. Each question is one streamed `POST /api/answers`: status events
  narrate the stages, the verified answer arrives as a single event, then the
  web background streams in beneath it; draft text never leaves the server.
  A bring-your-own OpenAI key stays in browser memory (or the tab's
  `sessionStorage` when remembered for the tab), travels with each request as
  the `X-OpenAI-Key` header, is used for that request only, and is never
  stored or logged.
- Hashed conversation identifiers, bounded query/checkpoint retention, exact
  dependency locking, additive checksummed migrations, local Compose, and CI
  against disposable pgvector Postgres.

Web background is on by default in the interface and off in every evaluation
run; the settings panel turns it off for faster, filings-only answers. When
enabled, it searches the open web and renders separately as short, dated,
labeled bullets, each carrying its own citation and a source-tier badge:
official (regulators, courts, the company's own site), press (established
news, analysis, and reference), community (Reddit, Hacker News, investor
forums, shown as opinion and never as a source of figures), or web. Lookalike
hosts and document mirrors are blocked. Bullets that state the company's own
financial results, predictions, or investment opinions are removed; figures
from regulators, courts, and third parties (fines, settlements, rule numbers,
dates) stay. The card streams in under the verified answer and ends with
"People also ask" follow-ups. A settings control narrows the tiers per session.
Delayed market quotes are display-only context and never enter the answer
pipeline. The product explains filings; it is not investment advice.

## Data modes

| Mode | Data shown | Failure behavior |
|---|---|---|
| `APP_MODE=demo` | Clearly labeled synthetic fixtures only | Remains synthetic and makes no live-data claim |
| `APP_MODE=live` | Postgres, SEC corpus, and configured model only | Reports setup or service unavailability; never falls back to demo |
| `APP_MODE=auto` | Live only when its prerequisites pass readiness | Otherwise starts a clearly labeled demo experience |

`ready_with_warnings` means the core serving corpus is usable, not that every
requested filing is indexed. Inspect pending, skipped, and failed filing
reasons before treating a company/form/period query as covered.

Public ingestion and the watcher are disabled by default. A browser user
cannot trigger corpus writes unless an operator deliberately opens that
boundary.

## Local setup

Prerequisites are Docker, Node 22, and Python 3.12, 3.13, or 3.14. Python
3.12 is the reference runtime used by the image and CI.

```bash
make bootstrap
cd web && npm ci && cd ..
make demo-api    # the API in APP_MODE=demo on http://localhost:8530
make web         # the React workspace on http://localhost:5173
```

`make bootstrap` creates `.venv`, installs the hashed `requirements-dev.lock`
(the runtime lock plus the contributor-only tools), copies the demo-safe
environment when `.env` is absent, starts localhost-only Postgres 16 with
pgvector, waits for it, and applies every migration. `make demo-api` serves
synthetic fixtures with no keys and no database; `make web` starts the Vite
dev server, which proxies `/api` to port 8530. Open `http://localhost:5173`.

Against the local Postgres, run `make api` instead of `make demo-api`. After
`make build-web`, the API also serves the built workspace itself at
`http://localhost:8530`, which is how the image runs in production.

The generated `.env` is demo-safe. Before live SEC access, set a real
`SEC_USER_AGENT` containing a monitored email, add an OpenAI key or use BYOK,
and set `APP_MODE=live`.

## Common commands

```bash
make up                          # start Postgres, wait, and migrate
make migrate                     # apply the immutable migration ledger
make health                      # readiness and corpus health as JSON
make api                         # FastAPI with reload on http://localhost:8530
make demo-api                    # the same API in APP_MODE=demo: no keys, no database
make web                         # Vite dev server on http://localhost:5173, proxying /api to 8530
make build-web                   # npm ci and a production build into web/dist
make types                       # regenerate web/src/api/types.ts from the OpenAPI document
make test                        # unit and opt-in DB integration tests
make check                       # tests, golden IDs, compilation of api/fa/eval/tests/scripts, dependency checks
make e2e                         # Playwright against the demo API (web/e2e; run `cd web && npm run e2e:install` once)
make ingest TICKER=AAPL LIMIT=4  # explicit bounded operator ingestion
make ingest-sp500                 # current S&P 500, five-year SEC backfill
make ingest-sp500 DRY_RUN=1       # resolve and validate membership only
make watch-once                  # one operator-only watcher pass
.venv/bin/python -m fa.operations freshness --json
.venv/bin/python -m fa.privacy cleanup
```

Freshness is measured from the SEC acceptance timestamp to completed ingestion:
8-K target 60 minutes; 10-Q/10-K target 24 hours. Privacy cleanup previews by
default; add `--apply` only after reviewing its JSON counts.

The integration suite refuses to write unless `TEST_DATABASE_URL` names a
database exactly `filings_analyst_test`. CI creates that disposable database,
applies the real migrations, and runs without SEC or paid model calls.

## Evaluation status

The checked-in automated sets contain 68 numeric, 30 narrative, 30
unanswerable, and 25 statement-analysis cases (twenty reports and five
advice-baited questions, graded deterministically by
`eval/analysis_grader.py`: route, sections, every figure bound to a cited
fact, cited values recomputed from the database, no advice language). The runner validates dataset identities, records
code/model/config/corpus provenance, supports deterministic quick subsets, and
writes collision-safe artifacts.

The 30 blind human grades are deliberately unfinished. Their existing files
were not changed by the end-to-end hardening branch. No paid release benchmark
and no external cloud deployment were performed on this branch. The legacy
`eval/results/benchmark.json` and percentages quoted in the class report are
historical development evidence, not v1.2 release claims.

## Dependencies and layout

- `requirements.txt` contains exact direct runtime and test pins.
- `requirements.lock` contains the complete hashed Python 3.12 runtime
  environment used by Docker and CI. Streamlit and Altair are no longer in it.
- `requirements-dev.txt` and `requirements-dev.lock` add `streamlit` for
  `eval/grade_app.py`, the judge-grading tool. `make bootstrap` installs the
  dev lock; the image never does.
- `web/package-lock.json` pins the Node 22 build of the workspace.
- `requirements-rerank.txt` adds the optional local reranker/embedding stack.
- `requirements-crew.txt` isolates the optional CrewAI experiment in Python
  3.11; it is not part of the production answer path.

```text
api/              FastAPI service: JSON API, the answer stream, sessions, and the built workspace
web/              React workspace (Vite, TypeScript), Vitest suites, Playwright suite
fa/               SEC access, ingestion, facts, retrieval, graph, operations, presentation copy
sql/              ordered additive Postgres migrations
eval/             golden sets, provenance-aware runner, human grading tool
tests/            offline behavior, API contract, and opt-in Postgres integration tests
scripts/          portable bootstrap and operator entry points
docs/             decisions, operations, privacy, release status, and history
```

## Documentation

- [Standing build mandate and client-value standards](docs/BUILD-MANDATE.md)
- [Product goal and staged research vision](docs/PRODUCT-GOAL.md)
- [Current decisions and architecture](docs/DECISIONS-v1.2.md)
- [Operating and deployment guide](docs/DEPLOY.md)
- [Production deployment record](docs/PRODUCTION.md)
- [Answer stream contract](docs/CONTRACT-answers-v1.md)
- [React over FastAPI handoff](docs/HANDOFF-react-fastapi.md)
- [Privacy and retention](docs/PRIVACY.md)
- [Current build status](docs/BUILD-STATUS.md)
- [Release handoff](docs/BUILD-HANDOFF.md)
- [Shipped implementation ledger](docs/SHIPPED.md)
- [Historical v1.1 addendum](docs/PRD-v1.1-addendum.md)
- [Course report and historical benchmark](docs/class-report.md)

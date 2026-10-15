// Shared fixtures for the S3.2 window tests (terminal-windows-a-*.test.tsx):
// a fetch stub that answers /api paths from a route table (data, failure or a
// request that never settles), a renderer that mounts one window inside its
// WindowScope, and small server-shaped payloads. The real query hooks run.
import { render } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { vi } from "vitest";

import { WindowScope, type WindowScopeValue } from "../src/terminal/WindowScope";
import { effectiveIssuer, defaultPrefs } from "../src/terminal/layout";
import { useTerminalStore } from "../src/terminal/store";
import type { FnCode, PageId } from "../src/terminal/catalog";

export const PENDING = Symbol("pending");
export interface Failure { fail: number; message: string }
export const fail = (status: number, message = "The source failed."): Failure => ({ fail: status, message });
type Reply = unknown | Failure | typeof PENDING;
export type Routes = Record<string, Reply | ((url: URL) => Reply)>;

const isFailure = (value: unknown): value is Failure => Boolean(value && typeof value === "object" && "fail" in value);
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

/** Answer fetches by exact pathname (query strings ignored); unknown paths 404. */
export function installApi(routes: Routes): { calls: string[] } {
  const calls: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
    const url = new URL(String(input), "http://localhost");
    calls.push(url.pathname + url.search);
    const entry = routes[url.pathname];
    if (entry === undefined) return json(404, { error: { code: "not_found", message: `No route for ${url.pathname}` } });
    const reply = typeof entry === "function" ? (entry as (url: URL) => Reply)(url) : entry;
    if (reply === PENDING) return new Promise<Response>(() => undefined);
    if (isFailure(reply)) return json(reply.fail, { error: { code: "mock_failure", message: reply.message } });
    return json(200, reply);
  }));
  return { calls };
}

export function scopeOf(overrides: Partial<WindowScopeValue> = {}): WindowScopeValue {
  return { uid: "w-test", fn: "DES", issuer: "AAPL", global: false, link: "red", pin: null, st: {}, setSt: vi.fn(), ...overrides };
}

export function renderWindow(node: ReactNode, scope: Partial<WindowScopeValue> = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const value = scopeOf(scope);
  const view = render(<QueryClientProvider client={client}><div className="term"><WindowScope value={value}>{node}</WindowScope></div></QueryClientProvider>);
  return { ...view, scope: value, client };
}

/** Reset the terminal store and return the scope of the first `fn` window on `page`. */
export function storeWindow(fn: FnCode, page: PageId): WindowScopeValue {
  useTerminalStore.setState({ ...defaultPrefs(), page, undo: [], history: [], toasts: [], helpOpen: false, flash: null });
  return liveScope(fn);
}

/** The scope of the current page's `fn` window as the store has it now. */
export function liveScope(fn: FnCode): WindowScopeValue {
  const state = useTerminalStore.getState();
  const win = state.pages[state.page].wins.find((entry) => entry.fn === fn);
  if (!win) throw new Error(`No ${fn} window on ${state.page}`);
  return scopeOf({ uid: win.uid, fn, issuer: effectiveIssuer(win, state.groups), link: win.link, pin: win.pin, st: win.st,
    global: fn === "CAL" || fn === "ECO" || fn === "QM", setSt: (patch) => useTerminalStore.getState().setWindowState(win.uid, patch) });
}

// ------------------------------------------------------------------ payloads

export const runtime = {
  mode: "live", requested_mode: "live", availability: "healthy", label: "Live", detail: "Local corpus", is_synthetic: false,
  live_ready: true, require_user_key: false, question_limit: 20, can_ingest: false, web_enrich_default: false, watcher_enabled: false,
  filing_scope_supported: true,
};

export const ACCESSION = "0000320193-26-000070";
export const OBSERVED = "2026-10-14T20:00:00Z";

export const company = (ticker = "AAPL", extra: Record<string, unknown> = {}) => ({
  ticker, name: ticker === "AAPL" ? "Apple Inc." : `${ticker} Corporation`, cik: 320193, ingested: true, indexed: true,
  coverage: { filings: 42, oldest: "2021-10-29", newest: "2026-08-01", years: 5 }, examples: [], placeholder: "", example_note: null,
  can_ingest: false, ingest_unavailable_reason: null, is_synthetic: false, error: null, ...extra,
});

export const quote = (ticker = "AAPL") => ({ ticker, price: 231.5, previous_close: 229, change: 2.5, change_pct: 1.09, currency: "USD", live: false, is_synthetic: false, observed_at: OBSERVED, retrieved_at: OBSERVED });

export const stats = (ticker = "AAPL") => ({
  ticker, rows: [], after_hours: null, as_of: OBSERVED, exchange: "NASDAQ", profile: { sector: "Technology", industry: "Consumer Electronics" },
  is_synthetic: false, retrieved_at: OBSERVED, ranges: [{ label: "52-week range", low: 164.08, high: 260.1, value: 231.5, currency: "USD" }], earnings_estimate: null,
});

export const calendarOut = (earnings: unknown[] = [], economic: unknown[] = []) => ({
  earnings, economic, source: "Official schedules", availability: "healthy", is_synthetic: false, message: "Dates from issuer announcements.", as_of: "2026-10-15", timezone: "America/New_York",
});

export const earningsEvent = (ticker: string, date: string, status = "confirmed", extra: Record<string, unknown> = {}) => ({
  id: `${ticker}-${date}`, ticker, company: `${ticker} Inc.`, date, time: status === "reported" ? "Reported" : "After close", fiscal_period: "FY2026 Q4",
  context_period: null, status, revenue_b: null, revenue_yoy: null, eps: null, growth_streak: null, new_risks: null, expected_filings: null,
  source_url: null, source_name: "Company investor relations", retrieved_at: "2026-10-14T12:00:00Z", ...extra,
});

export const valuation = (ticker = "AAPL") => ({
  ticker, market: { price: 231.5, market_cap: 3.45e12, currency: "USD", observed_at: OBSERVED, retrieved_at: OBSERVED, source: "Market data provider", message: "Delayed quote" },
  valuations: [
    { key: "pe", label: "P/E", value: 35.18, display: "multiple", formula: "Observed share price ÷ directly filed matching annual diluted EPS",
      inputs: [{ label: "Observed share price", value: 231.5, unit: "USD", source_kind: "market", observed_at: OBSERVED },
        { label: "Filed annual diluted EPS", value: 6.58, unit: "USD", source_kind: "filed", evidence_id: "F7", period_start: "2024-09-29", period_end: "2025-09-27" }] },
    { key: "ev_ebitda", label: "EV / EBITDA", value: null, display: "multiple", formula: "(Market capitalization + debt − cash and securities) ÷ TTM EBITDA", inputs: [], reason: "A required input is missing." },
  ],
  performance: [], benchmark: "SPY", performance_source: "Market data provider", performance_note: "", filing_bundle: { id: "b", title: "", rows: [] },
  is_synthetic: false, availability: "healthy", message: "",
});

export const overview = (ticker = "AAPL", extra: Record<string, unknown> = {}) => ({
  ticker, name: "Apple Inc.", source: "SEC XBRL", is_synthetic: false, period: "FY2026 Q3", filed_date: "2026-08-01",
  revenue_b: 94.04, revenue_yoy: 0.096, net_income_b: 23.43, net_income_yoy: 0.093, eps: 1.57, eps_yoy: 0.12, gross_margin: 0.466, gross_margin_pp: 0.4,
  metric_provenance: { revenue: { form: "10-Q", filed_date: "2026-08-01", accession: ACCESSION } }, ...extra,
});

export const series = (ticker: string, metric: string) => ({ ticker, metric, points: [{ period: "Q1", value: 80 }, { period: "Q2", value: 90 }, { period: "Q3", value: 94 }], source: "SEC XBRL", is_synthetic: false });

/** Every route DES reads for one issuer. */
export const desRoutes = (ticker = "AAPL"): Routes => ({
  "/api/runtime": runtime,
  [`/api/companies/${ticker}`]: company(ticker),
  [`/api/market/${ticker}/quote`]: quote(ticker),
  [`/api/market/${ticker}/stats`]: stats(ticker),
  "/api/calendar": calendarOut([earningsEvent(ticker, "2026-10-29")]),
  [`/api/companies/${ticker}/valuation-performance`]: valuation(ticker),
  [`/api/companies/${ticker}/overview`]: overview(ticker),
  ...Object.fromEntries(["revenue", "net_income", "eps", "gross_margin"].map((metric) => [`/api/companies/${ticker}/metrics/${metric}`, series(ticker, metric)])),
});

const fact = (value: number, start: string | null, end: string, extra: Record<string, unknown> = {}) => ({
  concept: "Revenues", value, start, end, form: "10-Q", filed: "2026-08-01", accession: ACCESSION, primary_doc: null, unit: "USD", frame: null,
  evidence_id: `F-${end}`, derived: false, derived_from: null, derivation_sources: [], formula: null, inputs: [], source_url: null, ...extra,
});

export const financials = (ticker = "AAPL") => ({
  ticker, company: "Apple Inc.", cik: 320193, source: "SEC XBRL company facts", is_synthetic: false, availability: "healthy", message: "",
  statements: [{
    statement: "income", label: "Income statement", cik: 320193, year_end_month: 9, flags: {},
    periods: [
      { key: "q2", kind: "quarter", start: "2025-12-28", end: "2026-03-28", label: "Q2 FY2026" },
      { key: "q3", kind: "quarter", start: "2026-03-29", end: "2026-06-27", label: "Q3 FY2026" },
      { key: "fy25", kind: "annual", start: "2024-09-29", end: "2025-09-27", label: "FY2025" },
    ],
    lines: [
      { key: "revenue", label: "Revenue", unit: "USD", kind: "duration", flow: "flow", tagged: true,
        cells: { q2: fact(95.36e9, "2025-12-28", "2026-03-28"), q3: fact(94.04e9, "2026-03-29", "2026-06-27"), fy25: fact(391.04e9, "2024-09-29", "2025-09-27", { form: "10-K" }) } },
      { key: "gross_profit", label: "Gross profit", unit: "USD", kind: "duration", flow: "flow", tagged: false,
        cells: { q2: null, q3: fact(43.88e9, "2026-03-29", "2026-06-27", { concept: null, evidence_id: "D-gp-q3", derived: true, formula: "Revenue − cost of revenue", inputs: ["F-2026-06-27", "F-cost-q3"] }), fy25: null },
        missing_reasons: { q2: "Cost of revenue was not filed for this quarter." } },
    ],
  }],
  calculations: [], citations: [{ n: "F-2026-06-27", ticker, accession: ACCESSION, form: "10-Q", header: "Revenue Q3" }],
  disclosed_tables: [], notes: ["Annual columns are separate filed observations, never sums of quarters.", "Gross profit is derived where it is not tagged."],
});

export const chart = (ticker = "AAPL", range = "1M", interval = "1d") => ({
  ticker, range, interval, adjustment: "splits", adjustment_note: "Split-adjusted.", currency: "USD", exchange_timezone: "America/New_York",
  bars: Array.from({ length: 6 }, (_, index) => ({ timestamp: `2026-10-0${index + 1}T13:30:00Z`, session_date: `2026-10-0${index + 1}`, open: 220 + index, high: 224 + index, low: 218 + index, close: 222 + index, volume: 5e7 })),
  source: "Market data provider", source_url: null, as_of: "2026-10-06T13:30:00Z", retrieved_at: OBSERVED, availability: "healthy", is_synthetic: false, message: "",
  discarded_rows: 0, markers: [{ id: "m1", accession: ACCESSION, filing_date: "2026-10-03", form: "8-K", label: "E", title: "Earnings release", source_url: null, can_read: true }],
  marker_message: "Filed-event markers from SEC EDGAR.",
});

export const filingIdentity = (ticker = "AAPL", extra: Record<string, unknown> = {}) => ({
  ticker, company: ticker === "AAPL" ? "Apple Inc." : `${ticker} Corporation`, cik: 320193, accession: ACCESSION, form: "10-Q", filing_date: "2026-08-01",
  report_date: "2026-06-27", document_id: 11, filename: "q3.htm", doc_type: "10-Q", source_url: null, ...extra,
});

export const documentOut = (ticker = "AAPL", focusText = "services revenue grew") => ({
  filing: filingIdentity(ticker), documents: [{ id: 11, filename: "q3.htm", doc_type: "10-Q", source_url: null }],
  sections: [{ label: "PI-2", title: "Management's discussion", block_count: 2 }], selected_section: "PI-2",
  blocks: [{ id: "b1", kind: "heading", text: "Results of operations" }, { id: "b2", kind: "paragraph", text: `Net sales rose because ${focusText} in every region.`, chunk_ids: [501] }],
  coverage: { kind: "full_source", detail: "Complete filing text.", source_verified: true }, source: "SEC EDGAR", is_synthetic: false, availability: "healthy",
  message: "", offset: 0, limit: 100, total_blocks: 2, has_more: false, focus_anchor: "b2", focus_text: focusText,
});

export const filingsOut = (rows: unknown[], source = "SEC EDGAR · LIVE") => ({ filings: rows, source, availability: "healthy", is_synthetic: false, message: "" });

export const changesOut = (ticker = "AAPL") => ({
  ticker, form: "10-K", item: "1A", comparison_available: true, reason: "ready", source: "Indexed 10-K headings", is_synthetic: false, availability: "healthy",
  coverage: "indexed_headings", message: "Compares Item 1A headings.", method: "Headings matched by word overlap.",
  latest: filingIdentity(ticker, { accession: "0000320193-25-000079", form: "10-K", filing_date: "2025-10-31", report_date: "2025-09-27", document_id: 21 }),
  prior: filingIdentity(ticker, { accession: "0000320193-24-000123", form: "10-K", filing_date: "2024-11-01", report_date: "2024-09-28", document_id: 20 }),
  counts: { added: 1, removed: 0, reworded: 0, unchanged: 3, latest_headings: 4, prior_headings: 3 },
  rows: [{ id: "r1", status: "added", prior: null, similarity: null,
    latest: { text: "Tariffs and trade restrictions could reduce demand.", accession: "0000320193-25-000079", document_id: 21, chunk_id: 900, item: "1A", source_url: null } }],
});

export const feedOut = (ticker = "AAPL", indexed = true) => ({
  tickers: [ticker], source: "SEC EDGAR filing index", is_synthetic: false, availability: "healthy", checked_at: OBSERVED, message: "Registered filings.",
  filings: [{ ticker, tickers: [ticker], company: "Apple Inc.", cik: 320193, accession: ACCESSION, form: "10-Q", title: "Quarterly report", filing_date: "2026-08-01",
    report_date: "2026-06-27", status: "indexed", indexed, source_url: null, acceptance_datetime: null, ingested_at: null, freshness_state: "within_target", freshness: "Indexed 2 hours after acceptance" }],
  unknown_symbols: [], more_available: false, coverage_note: "Latest registered filings.",
});

export const activityOut = (ticker: string, kind: "news" | "events", items: unknown[]) => ({
  ticker, kind, news: kind === "news" ? items : [], events: kind === "events" ? items : [], transactions: [], source: kind === "news" ? "Company news sources" : "SEC 8-K filings",
  source_url: null, availability: "healthy", is_synthetic: false, message: "", checked_at: OBSERVED, coverage_note: "Official, press and community tiers are labelled.",
  more_available: false, filings_read: 8,
});

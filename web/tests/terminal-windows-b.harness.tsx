// Shared harness for the S3.3 window tests. Every window reads its data
// through the shared workspace query, so one path-routed stub covers them all:
// a test registers the state each API path should return (data, loading or
// error) and renders the window inside a WindowScope host with live `st`.
import { render, screen } from "@testing-library/react";
import { useState, type ComponentType } from "react";
import { vi } from "vitest";

import type { FnCode, GroupId } from "../src/terminal/catalog";
import type { WindowState } from "../src/terminal/layout";
import { WindowScope } from "../src/terminal/WindowScope";

export interface RouteState { data?: unknown; isLoading?: boolean; isError?: boolean; error?: Error }

const routes: [RegExp, RouteState][] = [];
export const requested: string[] = [];

/** The newest registration for a pattern wins. */
export function route(pattern: RegExp, state: RouteState): void {
  routes.unshift([pattern, state]);
}

export function resetRoutes(): void {
  routes.length = 0;
  requested.length = 0;
}

/** Every path not registered stays loading, so a test only sees what it set. */
export function loadingEverywhere(): void {
  route(/./, { isLoading: true });
}

export function resolve(path: string, enabled = true) {
  if (!enabled) return { data: undefined, isLoading: false, isError: false, error: null, refetch: vi.fn(), isFetching: false };
  requested.push(path);
  const state = routes.find(([pattern]) => pattern.test(path))?.[1] ?? {};
  return {
    data: state.isError || state.isLoading ? undefined : state.data,
    isLoading: Boolean(state.isLoading),
    isError: Boolean(state.isError),
    error: state.error ?? (state.isError ? new Error("The API is unavailable.") : null),
    refetch: vi.fn(),
    isFetching: false,
  };
}

/** The one error block on screen (a polite status region with class err). */
export function errorBox(): HTMLElement {
  const found = screen.getAllByRole("status").filter((element) => element.classList.contains("err"));
  if (found.length !== 1) throw new Error(`Expected one error block, found ${found.length}.`);
  return found[0];
}

export interface HostOptions { fn: FnCode; issuer?: string; st?: WindowState; link?: GroupId; pin?: string | null; uid?: string; global?: boolean }

export function renderWindow(Component: ComponentType, options: HostOptions) {
  function Host() {
    const [st, setState] = useState<WindowState>(options.st ?? {});
    return (
      <WindowScope value={{ uid: options.uid ?? "w-test", fn: options.fn, issuer: options.issuer ?? "AAPL", global: options.global ?? false,
        link: options.link ?? "red", pin: options.pin ?? null, st, setSt: (patch) => setState((previous) => ({ ...previous, ...patch })) }}>
        <div className="term"><Component /></div>
      </WindowScope>
    );
  }
  return render(<Host />);
}

// ---------------------------------------------------------------- fixtures (real shapes, illustrative values)

export function filing(form: string, accession: string, filed: string, options: { ticker?: string; report?: string | null; documentId?: number; docType?: string; filename?: string } = {}) {
  return { ticker: options.ticker ?? "AAPL", company: options.ticker === "MSFT" ? "Microsoft Corporation" : "Apple Inc.", cik: 320193, accession, form,
    filing_date: filed, report_date: options.report ?? null, document_id: options.documentId ?? 11, filename: options.filename ?? "aapl-doc.htm",
    doc_type: options.docType ?? "primary", source_url: null };
}

export const TEN_K = filing("10-K", "0000320193-25-000079", "2025-10-31", { report: "2025-09-27", documentId: 21 });
export const PRIOR_TEN_K = filing("10-K", "0000320193-24-000123", "2024-11-01", { report: "2024-09-28", documentId: 22 });
export const RELEASE_8K = filing("8-K", "0000320193-26-000067", "2026-07-30", { documentId: 501, docType: "ex99", filename: "a8-kex991q3.htm" });

export const businessDocument = {
  filing: TEN_K, documents: [], sections: [{ label: "1", title: "Business", block_count: 3 }], selected_section: "1",
  blocks: [
    { id: "b1", kind: "heading", text: "Item 1. Business" },
    { id: "b2", kind: "paragraph", text: "The Company designs, manufactures and markets smartphones, personal computers, tablets, wearables and accessories." },
    { id: "b3", kind: "paragraph", text: "The Company's fiscal year is the 52- or 53-week period that ends on the last Saturday of September." },
  ],
  coverage: {}, source: "SEC · INDEXED PASSAGES", is_synthetic: false, availability: "healthy", message: "Indexed passages only.",
  offset: 0, limit: 12, total_blocks: 3, has_more: false,
};

const bundle = (citations: Record<string, unknown>[]) => ({ id: "bundle-aapl", title: "AAPL sources", ticker: "AAPL", is_synthetic: false, citations });

export const disclosures = {
  ticker: "AAPL", company: "Apple Inc.", versions: [], coverage: "indexed_passages", source: "SEC · indexed passages", is_synthetic: false,
  availability: "healthy", message: "Tables extracted from indexed passages.", notes: [],
  narrative_metrics: [{ id: "n1", metric_key: "msft_cloud_revenue", label: "Installed base of active devices", filing: TEN_K, printed: "2.35 billion",
    value: 2.35e9, unit: null, period_label: "As of FY2025 Q4", period_basis: "instant", status: "available", reason: null, source_quote: "",
    evidence_id: "P7", bundle: bundle([{ n: "P7", form: "10-K", filed_date: "2025-10-31", accession: TEN_K.accession, ticker: "AAPL", chunk_id: 77 }]), notes: [] }],
  tables: [
    { id: "t-seg", title: "Net sales by reportable segment", category: "segments", filing: TEN_K, unit_text: "In millions",
      periods: [{ header: "2025", end: "2025-09-27", months: 12, kind: "duration", reason: null }, { header: "2024", end: "2024-09-28", months: 12, kind: "duration", reason: null }],
      context: "", layout_verified: true, raw_text: "", evidence_id: "P1",
      rows: [{ label: "Americas", definition: null, definition_evidence_id: null, cells: [
        { printed: "$ 178,353", value: 178353, unit: "USD", evidence_id: "P1", reason: null, share: { value: null, unit: "percent", evidence_id: null, reason: null }, growth: { value: null, unit: "percent", evidence_id: null, reason: null } },
        { printed: "$ 167,045", value: 167045, unit: "USD", evidence_id: "P1", reason: null, share: { value: null, unit: "percent", evidence_id: null, reason: null }, growth: { value: null, unit: "percent", evidence_id: null, reason: null } }] }],
      bundle: bundle([{ n: "P1", form: "10-K", filed_date: "2025-10-31", accession: TEN_K.accession, ticker: "AAPL", chunk_id: 70 }]), notes: [] },
    { id: "t-op", title: "Paid subscriptions", category: "operating_metrics", filing: TEN_K, unit_text: "In millions",
      periods: [{ header: "2025", end: "2025-09-27", months: 12, kind: "duration", reason: null }], context: "", layout_verified: false, raw_text: "", evidence_id: "P2",
      rows: [{ label: "Paid subscriptions", definition: null, definition_evidence_id: null, cells: [
        { printed: "1,100", value: 1100, unit: null, evidence_id: "P2", reason: null, share: { value: null, unit: "percent", evidence_id: null, reason: null }, growth: { value: null, unit: "percent", evidence_id: null, reason: null } }] }],
      bundle: bundle([{ n: "P2", form: "10-K", filed_date: "2025-10-31", accession: TEN_K.accession, ticker: "AAPL", chunk_id: 71 }]), notes: [] },
  ],
};

const heading = (text: string, chunk: number, accession = TEN_K.accession) => ({ text, accession, document_id: 21, chunk_id: chunk, item: "1A", source_url: null });
export const riskChanges = {
  ticker: "AAPL", form: "10-K", item: "1A", latest: TEN_K, prior: PRIOR_TEN_K, comparison_available: true, reason: "ready",
  counts: { added: 1, removed: 1, reworded: 1, unchanged: 2, latest_headings: 4, prior_headings: 4 },
  rows: [
    { id: "r1", status: "added", latest: heading("Tariffs and trade restrictions could reduce demand", 801), prior: null },
    { id: "r2", status: "reworded", latest: heading("Supply of components may be constrained", 802), prior: heading("Component supply may be constrained", 902, PRIOR_TEN_K.accession), similarity: 0.8 },
    { id: "r3", status: "removed", latest: null, prior: heading("Pandemic disruption to operations", 903, PRIOR_TEN_K.accession) },
    { id: "r4", status: "unchanged", latest: heading("Global economic conditions", 804), prior: heading("Global economic conditions", 904, PRIOR_TEN_K.accession), similarity: 1 },
  ],
  source: "SEC · indexed headings", is_synthetic: false, availability: "healthy", coverage: "indexed_headings", message: "", method: "Item 1A headings compared by normalized wording.",
};

const point = (value: number | null, label: string, start: string, end: string, id: string | null, unit = "USD") =>
  ({ value, unit, period_label: label, period_start: start, period_end: end, evidence_id: id, kind: value === null ? "missing" : "filed", reason: value === null ? "Not filed for this quarter." : null });
const QUARTERS: [string, string, string][] = [
  ["Q4 FY2024", "2024-06-30", "2024-09-28"], ["Q1 FY2025", "2024-09-29", "2024-12-28"], ["Q2 FY2025", "2024-12-29", "2025-03-29"], ["Q3 FY2025", "2025-03-30", "2025-06-28"],
  ["Q4 FY2025", "2025-06-29", "2025-09-27"], ["Q1 FY2026", "2025-09-28", "2025-12-27"], ["Q2 FY2026", "2025-12-28", "2026-03-28"], ["Q3 FY2026", "2026-03-29", "2026-06-27"],
];
const series = (values: (number | null)[], prefix: string, unit = "USD") => values.map((value, index) => point(value, QUARTERS[index][0], QUARTERS[index][1], QUARTERS[index][2], value === null ? null : `${prefix}${index}`, unit));

export function metricsOut(ticker = "AAPL", mode: "quarterly" | "ttm" = "quarterly", options: { epsYoy?: number; peers?: boolean } = {}) {
  const revenue = series([94.93e9, 124.3e9, 95.36e9, 94.04e9, 102.47e9, 143.8e9, 104.1e9, 99.6e9], "FR");
  const eps = series([0.97, 2.4, 1.65, 1.57, 1.85, 2.84, 1.9, 1.62], "FE", "USD/shares");
  const margin = series([0.462, 0.469, 0.471, 0.466, 0.472, 0.481, 0.476, null], "DG", "ratio");
  const row = (key: string, label: string, group: string, display: string, history: ReturnType<typeof series>, yoy: { value: number; unit: string; evidence_id: string }) => ({
    key, label, group, definition: `${label} as filed.`, display, latest: history.at(-1), prior: null, yoy: { ...yoy, reason: null }, history,
    median: options.peers ? { value: key === "fcf_margin" ? 0.21 : 0.3, count: 2, convention: "watchlist median", members: [], excluded: [], reason: null } : null,
  });
  return {
    ticker, company: ticker === "AAPL" ? "Apple Inc." : ticker, cik: 320193, snapshot_at: "2026-10-15T12:00:00Z", peer_reference_period_end: null, mode,
    rows: [
      row("revenue", "Revenue", "Growth and scale", "amount", revenue, { value: 0.0592, unit: "ratio", evidence_id: "DR" }),
      row("gross_margin", "Gross margin", "Profitability", "percent", margin, { value: 0.92, unit: "pp", evidence_id: "DGY" }),
      row("fcf_margin", "FCF margin", "Cash generation", "percent", series([0.2, 0.22, 0.25, 0.24, 0.23, 0.26, 0.25, 0.24], "DF", "ratio"), { value: 0.01, unit: "pp", evidence_id: "DFY" }),
      row("eps", "Diluted EPS", "Per share and capital return", "per_share", eps, { value: options.epsYoy ?? 0.0318, unit: "ratio", evidence_id: "DE" }),
    ],
    bundle: bundle([{ n: "FR7", form: "10-Q", filed_date: "2026-08-01", accession: "0000320193-26-000070", ticker, chunk_id: 1207 },
      { n: "FE7", form: "10-Q", filed_date: "2026-08-01", accession: "0000320193-26-000070", ticker, chunk_id: 1208 },
      { n: "DR", form: "10-Q", derived: true, formula: "FR7 / FR3 − 1", inputs: ["FR7", "FR3"], ticker },
      { n: "DE", form: "10-Q", derived: true, formula: "FE7 / FE3 − 1", inputs: ["FE7", "FE3"], ticker }]),
    peer_tickers: [], peer_statuses: [], source: "SEC XBRL · filed facts", is_synthetic: false, availability: "healthy", message: "Filed values only.", notes: [],
  };
}

const market = (label: string, value: number) => ({ label, value, unit: "USD", source_kind: "market", evidence_id: null, observed_at: "2026-10-14T20:00:00Z", source_url: "https://finance.yahoo.com/quote/AAPL" });
const filed = (label: string, value: number, end: string, id: string, start: string | null = null, kind = "filed") =>
  ({ label, value, unit: "USD", source_kind: kind, evidence_id: id, period_start: start, period_end: end });

export function valuationOut(ticker = "AAPL", pe: number | null = 34.8) {
  return {
    ticker,
    market: { price: 230.5, market_cap: 3.42e12, currency: "USD", observed_at: "2026-10-14T20:00:00Z", retrieved_at: "2026-10-14T20:05:00Z",
      source: "Yahoo Finance delayed quote summary", source_url: "https://finance.yahoo.com/quote/AAPL", message: "Delayed." },
    valuations: [
      { key: "pe", label: "P/E", display: "multiple", value: pe, formula: "Observed share price ÷ directly filed matching annual diluted EPS",
        inputs: [market("Observed share price", 230.5), { ...filed("Filed annual diluted EPS", 6.62, "2025-09-27", "FA1", "2024-09-29"), unit: "USD/shares" }],
        reason: pe === null ? "A required input is missing." : null },
      { key: "ev_ebitda", label: "EV / EBITDA", display: "multiple", value: 24.9, formula: "(Market capitalization + debt − cash and securities) ÷ TTM EBITDA",
        inputs: [market("Provider market capitalization", 3.42e12), filed("Period-end total debt", 101.7e9, "2026-06-27", "FD1"),
          filed("Period-end cash and securities", 133.3e9, "2026-06-27", "FC1"), filed("TTM EBITDA", 141.2e9, "2026-06-27", "DEB", "2025-06-29", "derived")], reason: null },
      { key: "fcf_yield", label: "FCF yield", display: "percent", value: 0.031, formula: "TTM free cash flow ÷ market capitalization",
        inputs: [filed("TTM free cash flow", 106e9, "2026-06-27", "DFC", "2025-06-29", "derived"), market("Provider market capitalization", 3.42e12)], reason: null },
    ],
    performance: [], benchmark: "SPY · S&P 500 ETF", performance_source: "Yahoo", performance_note: "",
    filing_bundle: bundle([{ n: "FD1", form: "10-Q", filed_date: "2026-08-01", accession: "0000320193-26-000070", ticker, chunk_id: 1301 },
      { n: "FC1", form: "10-Q", filed_date: "2026-08-01", accession: "0000320193-26-000070", ticker, chunk_id: 1302 },
      { n: "DEB", derived: true, formula: "TTM operating income + D&A", inputs: ["FD1"], ticker }]),
    is_synthetic: false, availability: "healthy", message: "Delayed market context is shown separately from filing evidence; observation and filing dates can differ.",
  };
}

export const ownershipOut = {
  ticker: "AAPL", company: "Apple Inc.", cik: 320193, source: "SEC filings · as printed", is_synthetic: false, availability: "healthy", message: "Printed values only.",
  checked_at: "2026-10-15T12:00:00Z", notes: [], holder_notes: [],
  metrics: [{ id: "dps_ttm", label: "Cash dividends per share · trailing four quarters", value: 1.02, display_value: null, unit: "USD/shares", period_label: "Q3 FY2026", period_end: "2026-06-27", evidence_id: "ODPS", reason: null }],
  disclosures: [{ id: "d1", title: "Security ownership of certain beneficial owners", form: "DEF 14A", accession: "0001308179-26-000010", filed: "2026-01-10",
    source_url: "https://www.sec.gov/Archives/edgar/data/320193/proxy.htm", source_fetched_at: "2026-10-15T12:00:00Z", as_of_text: "As of January 2, 2026",
    currency: null, rows: [], colspans: [], rowspans: [], header_cells: [], context: "", footnotes: "", can_read: true, limited: false }],
  citations: [{ n: "ODPS", form: "10-Q", filed_date: "2026-08-01", accession: "0000320193-26-000070", ticker: "AAPL", chunk_id: 1400 }],
  holders: [{ id: "h1", disclosure_id: "d1", row_index: 0, holder_name_as_printed: "The Vanguard Group, Inc.", share_class_as_printed: null, interest_label_as_printed: "",
    shares_as_printed: "1,415,932,804", ownership_as_printed: "9.5%", footnote_markers: [], observation_text: null }],
};

export function insidersOut(ticker = "AAPL", transactions = true) {
  return { ticker, kind: "insiders", news: [], events: [], source: "SEC Form 4", source_url: null, availability: "healthy", is_synthetic: false, message: "Form 4 rows.",
    checked_at: "2026-10-15T12:00:00Z", coverage_note: "Latest 40 Form 4 filings.", more_available: false, filings_read: 40,
    transactions: transactions ? [{ id: "f4-1", accession: "0001140361-26-000001", form: "4", filing_date: "2026-10-03", transaction_date: "2026-10-01",
      owners: [{ name: "Example Officer", cik: "1", roles: ["Officer"], officer_title: "CFO" }], security_type: "non_derivative", security_title: "Common Stock",
      code: "S", transaction_type: "Open market sale", shares: 38000, price: 226.1, value: 8591800, price_currency: "USD", acquired_disposed: "D", ownership: "D",
      shares_after: 100000, exercise_price: null, underlying_security: null, underlying_shares: null, footnotes: [],
      source_url: "https://www.sec.gov/Archives/edgar/data/320193/f4.xml", source_fetched_at: "2026-10-15T12:00:00Z", data_note: "" }] : [] };
}

export const statsOut = {
  ticker: "AAPL", rows: [{ label: "Beta (5Y monthly)", value: "1.21" }, { label: "Short interest / float · as of 2026-09-30", value: "0.71%" }],
  after_hours: null, as_of: null, exchange: "NASDAQ", profile: {}, is_synthetic: false, retrieved_at: "2026-10-14T21:00:00Z", source_url: "https://finance.yahoo.com/quote/AAPL",
};

export function reportedEvent(ticker: string, date: string, accession = RELEASE_8K.accession, extra: Record<string, unknown> = {}) {
  return { id: `reported-${ticker}-${accession}`, ticker, company: ticker === "AAPL" ? "Apple Inc." : ticker, title: `${ticker} reports quarterly results`, date,
    date_basis: "release_date", release_date: date, filing_date: date, fiscal_period: "third quarter fiscal 2026", release_time: null,
    source: { ...RELEASE_8K, ticker, accession, filing_date: date }, chunk_id: 9001, source_excerpt: "Apple today announced financial results.",
    date_note: "Release date is explicitly printed in the indexed exhibit; release time is not verified.", can_read: true, ...extra };
}

export function reportedOut(tickers: string[], events: ReturnType<typeof reportedEvent>[]) {
  return { tickers, events, source: "SEC · indexed earnings exhibits", is_synthetic: false, availability: "healthy", checked_at: "2026-10-15T12:00:00Z",
    coverage_note: "Latest 4 indexed Item 2.02 8-K filings per company within 400 days.", message: "Historical earnings sources only.", missing_tickers: [], more_available: false };
}

export function calendarEvent(ticker: string, date: string, extra: Record<string, unknown> = {}) {
  return { id: `earnings-${ticker}-${date}`, ticker, company: ticker === "AAPL" ? "Apple Inc." : ticker, date, time: "After close", fiscal_period: "Q4 FY2026",
    context_period: null, status: "confirmed", revenue_b: null, revenue_yoy: null, eps: null, growth_streak: null, new_risks: null, expected_filings: null,
    source_url: null, source_name: "Company announcement", retrieved_at: "2026-10-15T11:00:00Z", announcement: null, ...extra };
}

export function calendarOut(earnings: ReturnType<typeof calendarEvent>[]) {
  return { earnings, economic: [], source: "PUBLISHED SCHEDULES", availability: "healthy", is_synthetic: false, message: "Schedules.", as_of: "2026-10-15", timezone: "America/New_York" };
}

export function recentOut(rows: Record<string, unknown>[]) {
  return { filings: rows, source: "FILING DATABASE · LIVE", availability: "healthy", is_synthetic: false, message: "" };
}

export function searchHit(docType: string, chunk: number, snippet: string, extra: { ticker?: string; form?: string } = {}) {
  return { filing: filing(extra.form ?? "8-K", `0000320193-26-0000${chunk}`, "2026-07-30", { ticker: extra.ticker, documentId: 600 + chunk, docType, filename: docType === "ex99" ? "ex991.htm" : "8k.htm" }),
    section_label: "PR-1", section_title: "Outlook", chunk_id: chunk, anchor: `chunk-${chunk}`, snippet, score: 0.5 };
}

export function searchOut(results: ReturnType<typeof searchHit>[]) {
  return { results, query: "guidance", tickers: ["AAPL"], form: "8-K", item: null, offset: 0, limit: 50, has_more: false, source: "SEC · indexed passages",
    is_synthetic: false, availability: "healthy", message: "Full-text search of indexed passages." };
}

export function watchlistOut(tickers: string[]) {
  return { tickers, source: "Yahoo Finance delayed", is_synthetic: false, availability: "healthy", checked_at: "2026-10-15T12:00:00Z", message: "",
    rows: tickers.map((ticker, index) => ({ ticker, company: `${ticker} Corp`, cik: index + 1, quote: { availability: "available", price: 100 + index * 50,
      previous_close: 99 + index * 50, change: 1, change_pct: index === 1 ? -0.5 : 1.01, currency: "USD", observed_at: "2026-10-15T15:00:00Z",
      retrieved_at: "2026-10-15T15:01:00Z", source_url: null, message: "Delayed quote." } })) };
}

export function barsOut(ticker: string, closes: [string, number][]) {
  return { ticker, range: "5Y", interval: "1d", adjustment: "splits", adjustment_note: "", currency: "USD", exchange_timezone: "America/New_York", source: "Yahoo",
    source_url: null, as_of: null, retrieved_at: "2026-10-15T12:00:00Z", availability: "healthy", is_synthetic: false, message: "", discarded_rows: 0, markers: [], marker_message: "",
    bars: closes.map(([date, close]) => ({ timestamp: `${date}T13:30:00Z`, session_date: date, open: close, high: close, low: close, close, volume: 1 })) };
}

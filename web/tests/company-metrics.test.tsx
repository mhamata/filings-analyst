import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { CompanyMetricsOut, MetricPoint, ValuationPerformanceOut } from "../src/features/company-metrics/models";

const queries = vi.hoisted(() => ({ rows: vi.fn(), market: vi.fn() }));
vi.mock("../src/features/company-metrics/queries", () => ({ useCompanyMetricRows: queries.rows, useValuationPerformance: queries.market }));
vi.mock("../src/features/company-metrics/useMetricComparison", () => ({ useMetricComparison: (ticker: string, mode: string, watchlist: string[], enabled: boolean) => {
  const peers = [...new Set(watchlist.filter((symbol) => symbol !== ticker))];
  return { peers, assessed: peers.length, unassessed: 0, isFetching: false, restart: vi.fn(), ...queries.rows(ticker, mode, watchlist, enabled) };
} }));
import { CompanyMetrics } from "../src/features/company-metrics/CompanyMetrics";
import { metricReadTime, metricValue, sparkPaths } from "../src/features/company-metrics/models";
import { useCompanyMetricsState } from "../src/features/company-metrics/state";
import { useAppStore } from "../src/state/store";
import { useChatStore } from "../src/state/chat";
import { useEvidenceStore } from "../src/state/evidence";

const point: MetricPoint = { value: 0, unit: "USD", evidence_id: "F1", period_label: "Q3 2026", period_start: "2026-03-29", period_end: "2026-06-27", kind: "filed" };
const data: CompanyMetricsOut = {
  ticker: "AAPL", company: "Apple", cik: 320193, snapshot_at: "2026-09-07T12:00:00Z", peer_reference_period_end: "2026-06-27",
  peer_statuses: [{ ticker: "MSFT", cik: 789019, status: "available", reason: null, snapshot_at: "2026-09-07T12:00:00Z" }],
  mode: "quarterly", peer_tickers: ["MSFT"], source: "SEC · FILED FACTS", is_synthetic: false,
  availability: "degraded", message: "Missing inputs stay unavailable.", notes: ["TTM does not add per-share facts."],
  bundle: { id: "metrics-aapl-1", ticker: "AAPL", title: "AAPL filed metrics", is_synthetic: false, citations: [{ n: "F1", ticker: "AAPL", value: 0, unit: "USD", accession: "filed-exact-2026", period_end: "2026-06-27" }] },
  rows: [{ key: "revenue", label: "Revenue", group: "Growth and scale", definition: "Revenue for the exact filed period.", display: "amount", latest: point,
    prior: { ...point, value: 10, evidence_id: "F2", period_end: "2025-06-28" }, yoy: { value: -1, unit: "ratio", evidence_id: "D1" }, history: [{ ...point, period_end: "2025-06-28" }, point] },
  { key: "gross_margin", label: "Gross margin", group: "Profitability", definition: "Gross profit divided by revenue.", display: "percent", latest: { ...point, value: null, evidence_id: null, reason: "Gross profit is not available for this period." }, yoy: { unit: "pp", reason: "No comparison period." }, history: [],
    median: { value: 0.5, count: 1, excluded: [], convention: "Other watchlist peers within 45 days.", members: [{ ticker: "MSFT", cik: 789019, snapshot_at: "2026-09-07T12:00:00Z", value: 0.5, period_end: "2026-06-30", evidence_id: "P1", bundle: { id: "peer-msft-1", ticker: "MSFT", title: "MSFT margin", is_synthetic: false, citations: [{ n: "P1", ticker: "MSFT", value: 0.5, unit: "ratio" }] } }] } }],
};
const market: ValuationPerformanceOut = {
  ticker: "AAPL", is_synthetic: false, availability: "degraded", message: "Delayed market context is separate from filing evidence.",
  market: { price: 200, market_cap: 3000123456789, currency: "USD", observed_at: "2026-09-04T20:00:00Z", retrieved_at: "2026-09-07T12:00:00Z", source: "Yahoo Finance", source_url: "https://finance.yahoo.com/quote/AAPL/", message: "Provider market capitalization has no separate timestamp." },
  valuations: [{ key: "ps", label: "Price / sales", value: 3, display: "multiple", formula: "Market capitalization ÷ TTM revenue", inputs: [
    { label: "Provider market capitalization", value: 3000123456789, unit: "USD", source_kind: "market", observed_at: "2026-09-04T20:00:00Z" },
    { label: "TTM revenue", value: 1e12, unit: "USD", source_kind: "derived", evidence_id: "F1", period_start: "2025-06-29", period_end: "2026-06-27" }] }],
  performance: [{ label: "1 month", company_return: 0.05, benchmark_return: 0.02, relative_pp: 3, start_date: "2026-08-04", end_date: "2026-09-04", company_start: 100, company_end: 105, benchmark_start: 200, benchmark_end: 204 }, { label: "5 years", reason: "Available sessions do not cover this window." }],
  benchmark: "SPY · S&P 500 ETF", performance_source: "Yahoo Finance", performance_as_of: "2026-09-04T20:00:00Z", performance_source_url: "https://finance.yahoo.com/quote/AAPL/history/", benchmark_source_url: "https://finance.yahoo.com/quote/SPY/history/", performance_note: "Split-adjusted price returns exclude dividends; not total returns.", filing_bundle: data.bundle,
};
const ready = <T,>(value: T) => ({ data: value, isLoading: false, isError: false, error: null, refetch: vi.fn() });

beforeEach(() => {
  useAppStore.setState({ ticker: "AAPL", watchlist: ["AAPL", "MSFT"] });
  useCompanyMetricsState.setState({ view: "metrics", mode: "quarterly" });
  useChatStore.getState().reset(); useEvidenceStore.setState({ bundle: null });
  queries.rows.mockReturnValue(ready(data)); queries.market.mockReturnValue(ready(market));
});
afterEach(cleanup);

describe("company metrics", () => {
  it("shows exact zero with its fiscal dates and explains missing values", () => {
    render(<CompanyMetrics ticker="AAPL" />);
    expect(screen.getAllByRole("button", { name: "Open AAPL Revenue Q3 2026 source" })[0]).toHaveTextContent("$0");
    expect(screen.getByText("Gross profit is not available for this period.")).toBeVisible();
    expect(screen.getAllByText("2026-03-29 to 2026-06-27")[0]).toBeVisible();
  });
  it("opens the original company source without spending a question", () => {
    render(<CompanyMetrics ticker="AAPL" />);
    fireEvent.click(screen.getAllByRole("button", { name: "Open AAPL Revenue Q3 2026 source" })[0]);
    expect([useEvidenceStore.getState().bundle?.ticker, useChatStore.getState().questionsAsked]).toEqual(["AAPL", 0]);
  });
  it("changes period mode while suppressing cached figures from the old mode", () => {
    render(<CompanyMetrics ticker="AAPL" />); fireEvent.click(screen.getByRole("button", { name: "TTM" }));
    expect(queries.rows).toHaveBeenLastCalledWith("AAPL", "ttm", ["AAPL", "MSFT"], true);
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });
  it("shows the selected peer's source identity and date", () => {
    render(<CompanyMetrics ticker="AAPL" />);
    fireEvent.click(screen.getByText("50%"));
    fireEvent.click(screen.getByRole("button", { name: "Open MSFT Gross margin peer source" }));
    expect(useEvidenceStore.getState().bundle?.ticker).toBe("MSFT");
  });
  it("requests every other watchlist company without retaining the former four-peer cap", () => {
    useAppStore.setState({ watchlist: ["AAPL", "MSFT", "NVDA", "TSLA", "HOOD", "AMZN"] });
    render(<CompanyMetrics ticker="AAPL" />);
    expect(queries.rows).toHaveBeenLastCalledWith("AAPL", "quarterly", ["AAPL", "MSFT", "NVDA", "TSLA", "HOOD", "AMZN"], true);
    expect(screen.getByText(/All watchlist peers have been assessed/)).toBeVisible();
  });
  it("shows partial coverage and readable source clocks, then explicitly retries unassessed peers", () => {
    const partial = structuredClone(data), refetch = vi.fn();
    partial.peer_statuses = [
      ...partial.peer_statuses,
      { ticker: "GOOG", cik: 1652044, status: "duplicate", reason: "Same issuer as GOOGL.", snapshot_at: partial.snapshot_at },
      { ticker: "WAIT", cik: null, status: "unassessed", reason: "Reader busy.", snapshot_at: null },
      { ticker: "NONE", cik: null, status: "unavailable", reason: "No filed statements.", snapshot_at: null },
    ];
    useAppStore.setState({ watchlist: ["AAPL", "MSFT", "GOOG", "WAIT", "NONE"] });
    queries.rows.mockReturnValue({ ...ready(partial), assessed: 3, unassessed: 1, refetch });
    render(<CompanyMetrics ticker="AAPL" />);
    expect(screen.getByRole("status")).toHaveTextContent("3 of 4 other watched companies assessed. Comparison is partial.");
    expect(screen.getByRole("columnheader", { name: /Watchlist median/ })).toHaveTextContent("Partial · peers remain unassessed");
    fireEvent.click(screen.getByText("Inspect comparison coverage"));
    expect(screen.getByText(/Company figures read Sep 7, 2026, 8:00:00 AM EDT/)).toBeVisible();
    for (const label of ["Statements available", "Statements unavailable", "Same company", "Not yet assessed"]) expect(screen.getByText(new RegExp(`: ${label}`))).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Retry unassessed peers" }));
    expect(refetch).toHaveBeenCalledOnce();
  });

  it("keeps pending comparison values visible while describing progress without request implementation terms", () => {
    queries.rows.mockReturnValue({ ...ready(data), assessed: 0, unassessed: 1, isFetching: true });
    render(<CompanyMetrics ticker="AAPL" />);
    expect(screen.getByRole("status")).toHaveTextContent("Reading more companies");
    expect(screen.getByRole("table")).toBeVisible();
    expect(screen.getByRole("button", { name: "Retry unassessed peers" })).toBeDisabled();
  });
  it("does not display another company's cached source values", () => {
    render(<CompanyMetrics ticker="MSFT" />);
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });
  it("hides cached metrics when the live refresh fails", () => {
    queries.rows.mockReturnValue({ ...ready(data), isError: true, error: new Error("Filing source unavailable") });
    render(<CompanyMetrics ticker="AAPL" />);
    expect(screen.getByRole("alert")).toHaveTextContent("Filing source unavailable");
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });
});

describe("market context", () => {
  it("keeps quote observation time and retrieval time distinct", () => {
    useCompanyMetricsState.setState({ view: "valuation" }); render(<CompanyMetrics ticker="AAPL" />);
    expect(screen.getByText("Quote observed: 2026-09-04T20:00:00Z")).toBeVisible();
    expect(screen.getByText("Retrieved: 2026-09-07T12:00:00Z")).toBeVisible();
  });
  it("opens only the filed input in the filing evidence pane", () => {
    useCompanyMetricsState.setState({ view: "valuation" }); render(<CompanyMetrics ticker="AAPL" />);
    fireEvent.click(screen.getByText("Market capitalization ÷ TTM revenue"));
    fireEvent.click(screen.getByRole("button", { name: "Open TTM revenue filing source" }));
    expect(useEvidenceStore.getState().bundle).toEqual(data.bundle);
    expect(screen.queryByRole("button", { name: /market capitalization.*filing source/ })).not.toBeInTheDocument();
  });
  it("labels the ETF benchmark and leaves insufficient return history unavailable", () => {
    useCompanyMetricsState.setState({ view: "performance" }); render(<CompanyMetrics ticker="AAPL" />);
    expect(screen.getByText(/SPY · S&P 500 ETF/)).toBeVisible();
    expect(screen.getByText("Available sessions do not cover this window.")).toBeVisible();
    expect(screen.getByText(/Split-adjusted price returns exclude dividends/)).toBeVisible();
  });
  it("does not render unsafe external source links", () => {
    useCompanyMetricsState.setState({ view: "valuation" }); queries.market.mockReturnValue(ready({ ...market, market: { ...market.market, source_url: "javascript:alert(1)" } }));
    render(<CompanyMetrics ticker="AAPL" />);
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });
});

describe("metric presentation", () => {
  it("labels a read time in its actual Eastern timezone instead of presenting it as a filing period", () => {
    expect([metricReadTime("2026-01-07T00:30:00Z"), metricReadTime(null)]).toEqual(["Jan 6, 2026, 7:30:00 PM EST", "time unavailable"]);
  });
  it("preserves genuine zero instead of treating it as missing", () => {
    expect([metricValue(0, "percent"), metricValue(null, "percent"), metricValue(-1, "multiple")]).toEqual(["0%", "Unavailable", "-1×"]);
  });
  it("breaks the trend across missing quarters", () => {
    expect(sparkPaths([{ ...point, value: 1 }, { ...point, value: 2 }, { ...point, value: null }, { ...point, value: 3 }])).toHaveLength(2);
  });
  it("does not draw a trend from a single observed value", () => {
    expect(sparkPaths([point, { ...point, value: null }])).toEqual([]);
  });
});

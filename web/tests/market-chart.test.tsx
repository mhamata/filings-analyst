import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { ChartOut } from "../src/features/charts/models";
import type { QuoteOut, StatsOut } from "../src/api/models";

const feeds = vi.hoisted(() => ({ quote: vi.fn(), stats: vi.fn(), chart: vi.fn() }));
vi.mock("../src/api/queries", () => ({ useQuote: feeds.quote, useStats: feeds.stats }));
vi.mock("../src/features/charts/useCharts", () => ({ useCharts: feeds.chart }));
import { MarketOverview } from "../src/features/console/MarketOverview";
import { ChartsTab } from "../src/features/charts/ChartsTab";
import { DEFAULT_CHART_SETTINGS, useChartSettings } from "../src/features/charts/state";
import { useAppStore } from "../src/state/store";

const quote: QuoteOut = { ticker: "AAPL", price: 101.5, previous_close: 100, change: 1.5, change_pct: 1.5, currency: "USD", live: true, is_synthetic: false };
const stats: StatsOut = { ticker: "AAPL", rows: [{ label: "Day range", value: "99–104" }], after_hours: { price: 102, change_pct: .49 }, as_of: "Sep 4, 2026", exchange: "NASDAQ", profile: { summary: "Company description", website: "https://example.com" }, is_synthetic: false };
const chart: ChartOut = {
  ticker: "AAPL", range: "6M", interval: "1d", adjustment: "splits", adjustment_note: "Stock-split adjustment; volume unchanged.",
  bars: [{ timestamp: "2026-09-03T13:30:00Z", session_date: "2026-09-03", open: 100, high: 106, low: 99, close: 104, volume: 1000 },
    { timestamp: "2026-09-04T13:30:00Z", session_date: "2026-09-04", open: 104, high: 110, low: 103, close: 108, volume: 2000 }],
  currency: "USD", exchange_timezone: "America/New_York", source: "Yahoo Finance", source_url: "https://finance.yahoo.com/quote/AAPL/history/", as_of: "2026-09-04T13:30:00Z", retrieved_at: "2026-09-07T12:00:00Z",
  availability: "healthy", is_synthetic: false, message: "The latest bar may be incomplete.", discarded_rows: 0, markers: [], marker_message: "Registered SEC filings only.",
};
const ready = <T,>(data: T) => ({ data, isLoading: false, isError: false, error: null, refetch: vi.fn() });

beforeEach(() => {
  useChartSettings.setState(DEFAULT_CHART_SETTINGS); useAppStore.setState({ ticker: "AAPL", workTab: "ask" });
  feeds.quote.mockReturnValue(ready(quote)); feeds.stats.mockReturnValue(ready(stats));
  feeds.chart.mockImplementation((ticker, range, interval, adjustment) => ready({ ...chart, ticker, range, interval, adjustment, currency: ticker === "MSFT" ? "CAD" : "USD" }));
});
afterEach(cleanup);

it("replaces the company sparkline with sourced OHLC bars and a visible compact plot", () => {
  render(<MarketOverview ticker="AAPL" name="Apple" />);
  expect(screen.getByRole("group", { name: /AAPL price chart/ })).toBeVisible();
  expect(document.querySelector(".chart-compact-source")).toHaveTextContent("Split-adjusted prices · last bar 2026-09-04");
  expect(screen.getByText("open", { selector: "dt" }).nextElementSibling).toHaveTextContent("104");
  expect(screen.getByText("Chart controls · candles · Daily").parentElement).not.toHaveAttribute("open");
});

it("opens the full chart without resetting range display or indicator settings", () => {
  const compact = render(<MarketOverview ticker="AAPL" name="Apple" />);
  fireEvent.click(screen.getByRole("button", { name: "1Y" }));
  fireEvent.click(screen.getByText("Chart controls · candles · Daily"));
  fireEvent.change(screen.getByRole("combobox", { name: "Display" }), { target: { value: "area" } });
  fireEvent.click(screen.getByText("Indicators (1)"));
  fireEvent.click(screen.getByRole("checkbox", { name: "SMA 20" }));
  fireEvent.click(screen.getByRole("button", { name: "Open full chart" }));
  expect(useAppStore.getState().workTab).toBe("chart");
  compact.unmount(); render(<ChartsTab />);
  expect(screen.getByRole("button", { name: "1Y" })).toHaveAttribute("aria-pressed", "true");
  expect(screen.getByRole("combobox", { name: "Display" })).toHaveValue("area");
  expect(screen.getByRole("checkbox", { name: "SMA 20" })).toBeChecked();
});

it("updates comparison controls in both mounted chart views", () => {
  render(<><MarketOverview ticker="AAPL" name="Apple" /><ChartsTab /></>);
  const full = within(screen.getByRole("region", { name: "Chart workspace" }));
  fireEvent.change(full.getByRole("textbox", { name: "Comparison ticker" }), { target: { value: "MSFT" } });
  fireEvent.click(full.getByRole("button", { name: "Apply comparison" }));
  const compact = within(screen.getByRole("region", { name: "AAPL compact chart" }));
  fireEvent.click(compact.getByText("Compare & filed events · comparing MSFT"));
  expect(compact.getByRole("textbox", { name: "Comparison ticker" })).toHaveValue("MSFT");
  expect(compact.getByText(/AAPL \(USD\) and MSFT \(CAD\)/)).toBeVisible();
});

it("keeps keyboard OHLC inspection in the compact view", () => {
  render(<MarketOverview ticker="AAPL" name="Apple" />);
  fireEvent.keyDown(screen.getByRole("group", { name: /AAPL price chart/ }), { key: "Home" });
  expect(screen.getByText("Inspecting bar").nextElementSibling).toHaveTextContent("Sep 3, 2026");
  expect(screen.getByText("open", { selector: "dt" }).nextElementSibling).toHaveTextContent("100");
});

it("renders the actual quote currency without converting provider pence into pounds", () => {
  feeds.quote.mockReturnValue(ready({ ...quote, price: 120.5, currency: "GBp" }));
  render(<MarketOverview ticker="AAPL" name="Apple" />);
  fireEvent.click(screen.getByText("Quote timing & after-hours context"));
  expect(screen.getByText("120.50 GBp")).toBeVisible();
  expect(screen.getByText(/After hours 102.00 GBp/)).toBeVisible();
});

it("keeps quote percentage points and price-history returns separate", () => {
  render(<MarketOverview ticker="AAPL" name="Apple" />);
  expect(screen.getByText("+1.50 (+1.50%)")).toBeVisible();
});

it("does not lose valid price bars when the independent quote feed fails", () => {
  feeds.quote.mockReturnValue({ ...ready(quote), isError: true });
  render(<MarketOverview ticker="AAPL" name="Apple" />);
  expect(screen.queryByText("101.50 USD")).not.toBeInTheDocument();
  expect(screen.getByRole("group", { name: /AAPL price chart/ })).toBeVisible();
});

it("does not lose the quote when the OHLC source fails", () => {
  feeds.chart.mockReturnValue({ ...ready(chart), isError: true, error: new Error("History source unavailable") });
  render(<MarketOverview ticker="AAPL" name="Apple" />);
  expect(screen.getByText("101.50 USD")).toBeVisible();
  expect(screen.queryByRole("group", { name: /AAPL price chart/ })).not.toBeInTheDocument();
});

it("suppresses stale market statistics after a refresh error", () => {
  feeds.stats.mockReturnValue({ ...ready(stats), isError: true });
  render(<MarketOverview ticker="AAPL" name="Apple" />);
  expect(screen.queryByText("Day range")).not.toBeInTheDocument();
  expect(screen.queryByText(/After hours/)).not.toBeInTheDocument();
});

it("does not display another ticker's cached quote", () => {
  render(<MarketOverview ticker="MSFT" name="Microsoft" />);
  expect(screen.queryByText("101.50 USD")).not.toBeInTheDocument();
});

it("does not round genuine sub-cent OHLC values to zero", () => {
  feeds.chart.mockReturnValue(ready({ ...chart, bars: [{ ...chart.bars[0], open: .00001234, high: .00002, low: .00001, close: .000015 }] }));
  render(<MarketOverview ticker="AAPL" name="Apple" />);
  expect(screen.getByText("open", { selector: "dt" }).nextElementSibling).toHaveTextContent("0.00001234");
});

it("places the compact graph before detailed OHLC and advanced controls", () => {
  render(<MarketOverview ticker="AAPL" name="Apple" />);
  const plot = screen.getByRole("group", { name: /AAPL price chart/ });
  const readout = document.querySelector(".chart-readout")!;
  const controls = screen.getByText("Chart controls · candles · Daily");
  expect([plot.compareDocumentPosition(readout), plot.compareDocumentPosition(controls)]).toEqual([Node.DOCUMENT_POSITION_FOLLOWING, Node.DOCUMENT_POSITION_FOLLOWING]);
});

it("distinguishes quote observation time from retrieval and market statistics", () => {
  feeds.quote.mockReturnValue(ready({ ...quote, observed_at: "2026-09-04T20:00:00Z", retrieved_at: "2026-09-07T12:00:00Z" }));
  render(<MarketOverview ticker="AAPL" name="Apple" />);
  fireEvent.click(screen.getByText("Quote timing & after-hours context"));
  expect(screen.getByText(/Quote observed: 2026-09-04T20:00:00Z/)).toHaveTextContent("Quote retrieved: 2026-09-07T12:00:00Z");
});

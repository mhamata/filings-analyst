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
  feeds.stats.mockReturnValue(ready({ ...stats, currency: "GBp" }));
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

const completeStats: StatsOut = {
  ...stats, currency: "USD", retrieved_at: "2026-09-07T12:00:00Z", quote_observed_at: "2026-09-04T19:30:00Z",
  source_url: "https://finance.yahoo.com/quote/AAPL/",
  ranges: [{ label: "Day range", low: 99, high: 104, value: 102.5, currency: "USD" }, { label: "52-week range", low: 75, high: 150, value: 102.5, currency: "USD" }],
  earnings_estimate: { date: "2026-11-01", date_end: "2026-11-03", note: "Provider estimate; issuer confirmation is unavailable." },
  volume_context: { average: 1_000_000, current: 500_000, relative: .5, session_date: "2026-09-04", from_date: "2026-08-06", to_date: "2026-09-03", sessions: 20, note: "Current volume may include a partial session; compared with 20 prior full sessions." },
};

it("shows supplied quote extras by default and keeps the statistics price separate from the headline", () => {
  feeds.stats.mockReturnValue(ready(completeStats));
  render(<MarketOverview ticker="AAPL" name="Apple" />);
  const range = within(screen.getByRole("group", { name: "Day range statistics range" }));
  expect(range.getByText("Statistics quote 102.5 USD")).toBeVisible();
  expect(screen.getByText("101.50 USD")).toBeVisible();
  expect(screen.getByText("Provider earnings estimate")).toBeVisible();
  expect(screen.getByText("2026-11-01 to 2026-11-03")).toBeVisible();
  expect(screen.getByText("500,000")).toBeVisible();
  expect(screen.getByText(completeStats.volume_context!.note)).toBeVisible();
});

it("uses the supplied statistics value to position the marker between exact range endpoints", () => {
  feeds.stats.mockReturnValue(ready({ ...completeStats, ranges: [{ label: "Day range", low: 1.0001, high: 1.0003, value: 1.0002, currency: "GBp" }] }));
  render(<MarketOverview ticker="AAPL" name="Apple" />);
  const range = screen.getByRole("group", { name: "Day range statistics range" });
  expect([within(range).getByText("Low 1.0001 GBp"), within(range).getByText("High 1.0003 GBp"), within(range).getByText("Statistics quote 1.0002 GBp")]).toHaveLength(3);
  expect(range.querySelector(".market-range-track span")).toHaveStyle({ left: "50%" });
});

it.each([{ value: 120, position: "100%", message: "above the reported high" }, { value: 80, position: "0%", message: "below the reported low" }])("clamps an outside range marker while disclosing the supplied value $value", ({ value, position, message }) => {
  feeds.stats.mockReturnValue(ready({ ...completeStats, ranges: [{ label: "Day range", low: 99, high: 104, value, currency: "USD" }] }));
  render(<MarketOverview ticker="AAPL" name="Apple" />);
  const range = screen.getByRole("group", { name: "Day range statistics range" });
  expect(range).toHaveTextContent(`Statistics quote is ${message}.`);
  expect(range.querySelector(".market-range-track span")).toHaveStyle({ left: position });
});

it("preserves equal range endpoints without inventing a midpoint", () => {
  feeds.stats.mockReturnValue(ready({ ...completeStats, ranges: [{ label: "Day range", low: 100, high: 100, value: 100, currency: "USD" }] }));
  render(<MarketOverview ticker="AAPL" name="Apple" />);
  const range = screen.getByRole("group", { name: "Day range statistics range" });
  expect(range).toHaveTextContent("Low 100 USDHigh 100 USDRange position unavailable");
  expect(range.querySelector(".market-range-track")).toBeNull();
});

it.each([{ low: 104, high: 99, value: 101 }, { low: 99, high: Infinity, value: 101 }, { low: 99, high: 104, value: NaN }])("withholds a marker for invalid supplied ranges $low / $high / $value", (range) => {
  feeds.stats.mockReturnValue(ready({ ...completeStats, ranges: [{ label: "Day range", ...range, currency: "USD" }] }));
  render(<MarketOverview ticker="AAPL" name="Apple" />);
  const group = screen.getByRole("group", { name: "Day range statistics range" });
  expect(group).toHaveTextContent("Range unavailable");
  expect(group.querySelector(".market-range-track")).toBeNull();
});

it("shows a complete prior-session volume average and its exact observation window", () => {
  feeds.stats.mockReturnValue(ready(completeStats));
  render(<MarketOverview ticker="AAPL" name="Apple" />);
  const volume = within(screen.getByRole("group", { name: "Volume context" }));
  expect(volume.getByText("1,000,000")).toBeVisible();
  expect(volume.getByText("0.5×")).toBeVisible();
  fireEvent.click(volume.getByText("Volume window"));
  expect(volume.getByText(/20 supplied prior sessions · 2026-08-06 to 2026-09-03/)).toBeVisible();
});

it.each([0, 19, 21])("withholds average and relative volume when there are $0 supplied prior sessions", (sessions) => {
  feeds.stats.mockReturnValue(ready({ ...completeStats, volume_context: { ...completeStats.volume_context!, sessions } }));
  render(<MarketOverview ticker="AAPL" name="Apple" />);
  const volume = within(screen.getByRole("group", { name: "Volume context" }));
  expect(volume.getAllByText("Unavailable")).toHaveLength(2);
  expect(volume.getByText("500,000")).toBeVisible();
});

it("preserves zero volume without deriving a ratio from a zero prior average", () => {
  feeds.stats.mockReturnValue(ready({ ...completeStats, volume_context: { ...completeStats.volume_context!, average: 0, current: 0, relative: 999 } }));
  render(<MarketOverview ticker="AAPL" name="Apple" />);
  const volume = within(screen.getByRole("group", { name: "Volume context" }));
  expect(volume.getAllByText("0")).toHaveLength(2);
  expect(volume.getByText("Unavailable")).toBeVisible();
});

it("does not invent zero volume when the current observation is missing", () => {
  feeds.stats.mockReturnValue(ready({ ...completeStats, volume_context: { ...completeStats.volume_context!, current: null, relative: 999 } }));
  render(<MarketOverview ticker="AAPL" name="Apple" />);
  expect(within(screen.getByRole("group", { name: "Volume context" })).getAllByText("Unavailable")).toHaveLength(2);
});

it("uses the after-hours statistics currency and observation even when the headline differs", () => {
  feeds.stats.mockReturnValue(ready({ ...completeStats, currency: "CAD", after_hours: { price: 102, change_pct: .49, observed_at: "2026-09-04T22:30:00Z" } }));
  render(<MarketOverview ticker="AAPL" name="Apple" />);
  fireEvent.click(screen.getByText("Quote timing & after-hours context"));
  expect(screen.getByText(/After hours 102.00 CAD/)).toHaveTextContent("After-hours observed: 2026-09-04T22:30:00Z");
});

it("does not borrow a currency from the headline when the statistics currency is unknown", () => {
  render(<MarketOverview ticker="AAPL" name="Apple" />);
  fireEvent.click(screen.getByText("Quote timing & after-hours context"));
  expect(screen.getByText(/After hours 102.00 currency unavailable/)).toBeVisible();
});

it("distinguishes statistics retrieval and quote observation without treating legacy as_of as a timestamp", () => {
  feeds.stats.mockReturnValue(ready({ ...completeStats, rows: [{ label: "Short interest (% float) · 2026-08-15", value: "2.5%" }] }));
  render(<MarketOverview ticker="AAPL" name="Apple" />);
  fireEvent.click(screen.getByText("Market statistics & sources"));
  expect(screen.getByText(/Statistics retrieved: 2026-09-07T12:00:00Z/)).toHaveTextContent("Statistics quote observed: 2026-09-04T19:30:00Z");
  expect(screen.getByText("Short interest (% float) · 2026-08-15")).toBeVisible();
  expect(screen.queryByText(/Provider statistics as of/)).not.toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Market statistics source ↗" })).toHaveAttribute("href", "https://finance.yahoo.com/quote/AAPL/");
});

it("rejects an unsafe statistics source link", () => {
  feeds.stats.mockReturnValue(ready({ ...completeStats, source_url: "javascript:alert(1)" }));
  render(<MarketOverview ticker="AAPL" name="Apple" />);
  fireEvent.click(screen.getByText("Market statistics & sources"));
  expect(screen.queryByRole("link", { name: "Market statistics source ↗" })).not.toBeInTheDocument();
});

it("labels synthetic quote extras even when the independent quote fails", () => {
  feeds.quote.mockReturnValue({ ...ready(quote), isError: true });
  feeds.stats.mockReturnValue(ready({ ...completeStats, is_synthetic: true }));
  render(<MarketOverview ticker="AAPL" name="Apple" />);
  expect(screen.getByText("Illustrative synthetic statistics · not market data")).toBeVisible();
});

it("withholds another company's quote extras while the selected company loads", () => {
  feeds.stats.mockReturnValue(ready(completeStats));
  render(<MarketOverview ticker="MSFT" name="Microsoft" />);
  expect(screen.queryByRole("region", { name: "Quote details" })).not.toBeInTheDocument();
});

it("withholds stale quote extras when their statistics refresh fails", () => {
  feeds.stats.mockReturnValue({ ...ready(completeStats), isError: true });
  render(<MarketOverview ticker="AAPL" name="Apple" />);
  expect(screen.queryByRole("region", { name: "Quote details" })).not.toBeInTheDocument();
});

it("does not round positive relative volume into a zero multiple", () => {
  feeds.stats.mockReturnValue(ready({ ...completeStats, volume_context: { ...completeStats.volume_context!, current: 1, relative: .000001 } }));
  render(<MarketOverview ticker="AAPL" name="Apple" />);
  expect(screen.getByText("0.000001×")).toBeVisible();
});

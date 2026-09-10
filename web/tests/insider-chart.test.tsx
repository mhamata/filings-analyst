import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { ActivityOut, InsiderTransaction } from "../src/features/activity/models";
import type { ChartOut } from "../src/features/charts/models";

const feed = vi.hoisted(() => ({ data: undefined as ActivityOut | undefined, isError: false, refetch: vi.fn() }));
vi.mock("../src/features/activity/useActivity", () => ({ useActivity: () => ({ ...feed, isLoading: false }) }));
import { InsiderChart } from "../src/features/charts/InsiderChart";
import { eventDate, insiderMarkers } from "../src/features/charts/insiderMarkers";

const chart: ChartOut = {
  ticker: "AAPL", range: "1M", interval: "1wk", adjustment: "splits", adjustment_note: "Split adjusted", source: "Yahoo", source_url: null,
  bars: [{ timestamp: "2026-08-31T13:30:00Z", session_date: "2026-08-31", open: 100, high: 110, low: 90, close: 105, volume: 10 }],
  currency: "USD", exchange_timezone: "America/New_York", as_of: "2026-08-31T13:30:00Z", retrieved_at: "2026-09-07T12:00:00Z", price_window_end: "2026-09-04",
  availability: "healthy", is_synthetic: false, message: "Delayed", discarded_rows: 0, markers: [], marker_message: "Registered filings",
};
const purchase: InsiderTransaction = {
  id: "filed-row-1", accession: "0000320193-26-000124", form: "4", filing_date: "2026-09-04", transaction_date: "2026-09-02",
  owners: [{ name: "Example Officer", cik: "123", roles: ["Officer"], officer_title: "CFO" }], security_type: "non_derivative", security_title: "Common stock",
  code: "P", transaction_type: "Purchase", shares: 100, price: 90, value: 9000, price_currency: null, acquired_disposed: "A", ownership: "D", shares_after: 1000,
  exercise_price: null, underlying_security: null, underlying_shares: null, footnotes: ["F1: Filed transaction terms."], source_url: "https://www.sec.gov/Archives/edgar/data/320193/form4.xml", source_fetched_at: "2026-09-07T12:00:00Z", data_note: "Currency not declared in Form 4 XML.",
};
function activity(transactions = [purchase]): ActivityOut {
  return { ticker: "AAPL", kind: "insiders", source: "SEC EDGAR", source_url: null, news: [], events: [], transactions, availability: "healthy", is_synthetic: false,
    message: "Partial coverage", checked_at: "2026-09-07T12:00:00Z", coverage_note: "Five most recent Form 4 filings only.", more_available: true, filings_read: 5 };
}
const props = { data: chart, style: "line" as const, indicators: [], crosshair: true, logarithmic: false, markers: [], onMarker: vi.fn() };
beforeEach(() => { feed.data = activity(); feed.isError = false; feed.refetch.mockClear(); props.onMarker.mockClear(); });
afterEach(cleanup);

it("plots the transaction date through the last daily observation of a weekly bar", () => {
  expect(insiderMarkers(chart, activity()).map(eventDate)).toEqual(["2026-09-02"]);
});
it("withholds trades after the final observed session even if the calendar week continues", () => {
  expect(insiderMarkers(chart, activity([{ ...purchase, transaction_date: "2026-09-05", filing_date: "2026-09-07" }]))).toEqual([]);
});
it.each([
  { code: "A" }, { security_type: "derivative" }, { acquired_disposed: "D" }, { transaction_date: null },
  { transaction_date: "2026-02-30" }, { source_url: "https://sec.gov.example.com/form4.xml" }, { source_url: "javascript:alert(1)" },
])("withholds a transaction with incompatible details %j", (change) => {
  expect(insiderMarkers(chart, activity([{ ...purchase, ...change } as InsiderTransaction]))).toEqual([]);
});
it("keeps a sale amendment separate without double-counting identical source rows", () => {
  const sale: InsiderTransaction = { ...purchase, id: "filed-row-2", form: "4/A", code: "S", acquired_disposed: "D" };
  expect(insiderMarkers(chart, activity([purchase, purchase, sale])).map((row) => row.label)).toEqual(["P", "S"]);
});
it.each([{ is_synthetic: true }, { ticker: "MSFT" }, { availability: "unavailable" as const }])("withholds a mismatched or unavailable activity source %j", (change) => {
  expect(insiderMarkers(chart, { ...activity(), ...change })).toEqual([]);
});
it("opens the exact filed purchase from the keyboard-accessible event list", () => {
  render(<InsiderChart {...props} />);
  fireEvent.click(screen.getByText("1 filing and transaction events in this price window"));
  fireEvent.click(screen.getByRole("button", { name: "Open purchase · 2026-09-02" }));
  expect(props.onMarker.mock.calls[0][0].transaction).toEqual(purchase);
});
it("keeps prices visible during an insider source outage without retaining old transactions", () => {
  feed.isError = true;
  render(<InsiderChart {...props} />);
  expect(screen.getByRole("group", { name: /AAPL price chart/ })).toBeInTheDocument();
  expect(screen.queryByText(/filing and transaction events/)).not.toBeInTheDocument();
});
it("shows partial coverage and can retry the independent insider source", () => {
  render(<InsiderChart {...props} />);
  expect(screen.getByText("Five most recent Form 4 filings only.")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Refresh insider transactions" }));
  expect(feed.refetch).toHaveBeenCalledOnce();
});

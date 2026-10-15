import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { ChartOut } from "../src/features/charts/models";

const source = vi.hoisted(() => ({ current: {} as { data?: ChartOut; isLoading: boolean; isError: boolean; error: Error | null; refetch: ReturnType<typeof vi.fn> } }));
vi.mock("../src/features/charts/useCharts", () => ({ useCharts: () => source.current }));
import { ChartsTab } from "../src/features/charts/ChartsTab";
import { DEFAULT_CHART_SETTINGS, useChartSettings } from "../src/features/charts/state";
import { useAppStore } from "../src/state/store";
import { useDocumentStore } from "../src/features/documents/state";

function chart(): ChartOut {
  return {
    ticker: "AAPL", range: "6M", interval: "1d", adjustment: "splits", adjustment_note: "Provider OHLC adjusted for stock splits; volume unchanged.",
    bars: [
      { timestamp: "2026-09-03T13:30:00Z", session_date: "2026-09-03", open: 100, high: 106, low: 99, close: 104, volume: 1000 },
      { timestamp: "2026-09-04T13:30:00Z", session_date: "2026-09-04", open: 104, high: 110, low: 103, close: 108, volume: 2000 },
    ], currency: "USD", exchange_timezone: "America/New_York", source: "Yahoo Finance · delayed market context", source_url: "https://finance.yahoo.com/quote/AAPL/history/",
    as_of: "2026-09-04T13:30:00Z", retrieved_at: "2026-09-07T12:00:00Z", availability: "healthy", is_synthetic: false,
    message: "The latest bar may still be incomplete.", discarded_rows: 0,
    markers: [{ id: "filing-1", accession: "0000320193-26-000123", filing_date: "2026-09-04", form: "10-Q", label: "Q", title: "Filed 10-Q", source_url: "https://www.sec.gov/Archives/edgar/data/320193/filing.htm", can_read: true }],
    marker_message: "Actual SEC filing dates; registered filings only.",
  };
}

beforeEach(() => {
  useAppStore.setState({ ticker: "AAPL" });
  useChartSettings.setState(DEFAULT_CHART_SETTINGS);
  source.current = { data: chart(), isLoading: false, isError: false, error: null, refetch: vi.fn() };
});
afterEach(cleanup);

it("shows source currency, adjustment and last-bar timing alongside prices", () => {
  render(<ChartsTab />);
  expect(screen.getByText("Split-adjusted prices")).toBeInTheDocument();
  fireEvent.click(screen.getByText("Source timing & adjustment details"));
  expect(screen.getByText("Provider OHLC adjusted for stock splits; volume unchanged.")).toBeVisible();
  expect(screen.getByText(/Last bar starts/)).toHaveTextContent("Source checked");
  expect(screen.getByRole("link", { name: "Price source ↗" })).toHaveAttribute("href", "https://finance.yahoo.com/quote/AAPL/history/");
});

it("retains all five display modes and changes the selected display", () => {
  render(<ChartsTab />);
  const display = screen.getByRole("combobox", { name: "Display" });
  fireEvent.change(display, { target: { value: "ohlc" } });
  expect(within(display).getAllByRole("option")).toHaveLength(5);
  expect(useChartSettings.getState().style).toBe("ohlc");
});

it("switches an intraday range to an allowed interval and explicit split-only adjustment", () => {
  useChartSettings.setState({ adjustment: "splits_and_dividends" });
  render(<ChartsTab />);
  fireEvent.click(screen.getByRole("button", { name: "1D" }));
  expect([useChartSettings.getState().range, useChartSettings.getState().interval, useChartSettings.getState().adjustment]).toEqual(["1D", "5m", "splits"]);
  expect(screen.getByRole("combobox", { name: "Price adjustment" })).toBeDisabled();
});

it("keeps daily VWAP unavailable because intraday volume is required", () => {
  render(<ChartsTab />);
  expect(screen.getByRole("checkbox", { name: "Session VWAP · intraday only" })).toBeDisabled();
});

it("inspects the previous OHLC bar with arrow keys", () => {
  render(<ChartsTab />);
  fireEvent.keyDown(screen.getByRole("group", { name: /AAPL price chart/ }), { key: "ArrowLeft" });
  expect(screen.getByText("Inspecting bar").nextElementSibling).toHaveTextContent("Sep 3, 2026");
  expect(screen.getByRole("slider", { name: "Inspect price bar" })).toHaveValue("0");
});

it("returns keyboard inspection to the latest bar with End", () => {
  render(<ChartsTab />);
  const plot = screen.getByRole("group", { name: /AAPL price chart/ });
  fireEvent.keyDown(plot, { key: "Home" });
  fireEvent.keyDown(plot, { key: "End" });
  expect(screen.getByText("Latest bar").nextElementSibling).toHaveTextContent("Sep 4, 2026");
});

it("shows unavailable indicator warm-up without invented zeroes", () => {
  render(<ChartsTab />);
  fireEvent.click(screen.getByRole("checkbox", { name: "RSI 14" }));
  expect(screen.getByText("RSI 14", { selector: "dt" }).nextElementSibling).toHaveTextContent("Unavailable · warm-up or missing input");
});

it("rejects an invalid or same-ticker comparison", () => {
  render(<ChartsTab />);
  fireEvent.change(screen.getByRole("textbox", { name: "Comparison ticker" }), { target: { value: "AAPL" } });
  fireEvent.click(screen.getByRole("button", { name: "Apply comparison" }));
  expect(screen.getByRole("alert")).toHaveTextContent("Choose a valid, different ticker");
});

it("normalizes a comparison ticker and can clear it", () => {
  render(<ChartsTab />);
  fireEvent.change(screen.getByRole("textbox", { name: "Comparison ticker" }), { target: { value: " msft " } });
  fireEvent.click(screen.getByRole("button", { name: "Apply comparison" }));
  expect(useChartSettings.getState().peer).toBe("MSFT");
  fireEvent.click(screen.getByRole("button", { name: "Clear comparison" }));
  expect(useChartSettings.getState().peer).toBe("");
});

it("opens an actual filing identity in the existing reader", () => {
  render(<ChartsTab />);
  fireEvent.click(screen.getByText("1 filed events in this price window"));
  fireEvent.click(screen.getByRole("button", { name: "Open 10-Q · 2026-09-04" }));
  fireEvent.click(screen.getByRole("button", { name: "Read filing in workspace" }));
  expect(useDocumentStore.getState().target).toEqual({ ticker: "AAPL", accession: "0000320193-26-000123", form: "10-Q" });
});

it("filters filed markers by form", () => {
  render(<ChartsTab />);
  fireEvent.click(screen.getByRole("checkbox", { name: "10-Q" }));
  expect(screen.queryByText("1 filed events in this price window")).not.toBeInTheDocument();
});

it("focuses fullscreen controls and returns focus when Escape closes fullscreen", () => {
  render(<ChartsTab />);
  const button = screen.getByRole("button", { name: "Fullscreen" });
  button.focus(); fireEvent.click(button);
  expect(screen.getByRole("dialog", { name: "Chart workspace" })).toBeInTheDocument();
  fireEvent.keyDown(document, { key: "Escape" });
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Fullscreen" })).toHaveFocus();
});

it("wraps fullscreen focus at the final visible summary while leaving chart arrows available", () => {
  render(<ChartsTab />);
  fireEvent.click(screen.getByRole("button", { name: "Fullscreen" }));
  const exit = screen.getByRole("button", { name: "Exit fullscreen" });
  fireEvent.keyDown(exit, { key: "Tab", shiftKey: true });
  const last = screen.getByText("How these chart indicators are calculated");
  expect(document.activeElement).toBe(last);
  fireEvent.keyDown(last, { key: "Tab" });
  expect(document.activeElement).toBe(exit);
  fireEvent.keyDown(screen.getByRole("group", { name: /AAPL price chart/ }), { key: "Home" });
  expect(screen.getByRole("slider", { name: "Inspect price bar" })).toHaveValue("0");
});

it("labels demo prices visibly", () => {
  source.current.data = { ...chart(), is_synthetic: true, source_url: null, markers: [] };
  render(<ChartsTab />);
  expect(screen.getByText("DEMO · SYNTHETIC OHLCV")).toBeInTheDocument();
});

it("hides stale bars after a request error", () => {
  source.current.isError = true; source.current.error = new Error("Workspace mode changed.");
  render(<ChartsTab />);
  expect(screen.queryByRole("group", { name: /AAPL price chart/ })).not.toBeInTheDocument();
  expect(screen.getByRole("alert")).toHaveTextContent("Workspace mode changed.");
});

it("does not display populated bars when their source is unavailable", () => {
  source.current.data!.availability = "unavailable";
  render(<ChartsTab />);
  expect(screen.getByRole("heading", { name: "Price history is unavailable" })).toBeInTheDocument();
  expect(screen.queryByText("Latest bar")).not.toBeInTheDocument();
});

it("shows source loading without stale cached prices", () => {
  source.current.isLoading = true;
  render(<ChartsTab />);
  expect(screen.getByRole("status")).toHaveTextContent("Loading price bars");
  expect(screen.queryByText("Latest bar")).not.toBeInTheDocument();
});

it("prints both bars' dates and closes beside the change vs the prior bar", () => {
  render(<ChartsTab />);
  expect(screen.getByText("Change vs prior bar").nextElementSibling).toHaveTextContent("+4 (3.85%) · close 104 on Sep 3, 2026 → close 108 on Sep 4, 2026");
  fireEvent.keyDown(screen.getByRole("group", { name: /AAPL price chart/ }), { key: "ArrowLeft" });
  expect(screen.getByText("Change vs prior bar").nextElementSibling).toHaveTextContent("Unavailable · no prior bar in this range");
});

it("draws provider volume bars without a browser-computed volume average", () => {
  render(<ChartsTab />);
  expect(screen.getByRole("checkbox", { name: "Volume" })).toBeChecked();
  expect(document.querySelectorAll(".chart-volume")).toHaveLength(2);
  expect(document.querySelector(".chart-volume-average")).toBeNull();
  expect(screen.queryByText(/Volume SMA 20/)).not.toBeInTheDocument();
});

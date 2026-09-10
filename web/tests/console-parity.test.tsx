// The last three parity pins carried over from the retired Streamlit tests:
// the market card names itself as separate context, the feed never leaves a
// row's freshness blank, and the symbol search is a real combobox.
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { QuoteOut, RuntimeOut, StatsOut } from "../src/api/models";

const runtime: RuntimeOut = {
  mode: "live", requested_mode: "live", availability: "healthy", label: "LIVE · XBRL", detail: "ready",
  is_synthetic: false, live_ready: true, require_user_key: false, question_limit: 40, can_ingest: false,
  web_enrich_default: true, watcher_enabled: false,
};
const quote: QuoteOut = { ticker: "HOOD", price: 101.5, previous_close: 100, change: 1.5, change_pct: 0.015, currency: "USD", live: true, is_synthetic: false };
const stats: StatsOut = { ticker: "HOOD", rows: [], after_hours: null, as_of: "Aug 5, 4:00 PM EDT", exchange: "NASDAQ", profile: {}, is_synthetic: false };
// The watchlist feed keeps measured freshness alongside exact filing identities.
const feed = {
  filings: [
    { form: "10-Q", ticker: "HOOD", tickers: ["HOOD"], company: "Robinhood Markets", accession: "quarter", title: "Quarterly report", filing_date: "2026-08-05", indexed: true, status: "ingested", freshness: "Indexed 2 hours after acceptance" },
    { form: "8-K", ticker: "HOOD", tickers: ["HOOD"], company: "Robinhood Markets", accession: "current", title: "Current report", filing_date: "2026-07-30", indexed: true, status: "ingested", freshness: "Freshness unmeasured" },
  ],
  tickers: ["HOOD"], unknown_symbols: [], source: "FILING DATABASE", availability: "healthy", is_synthetic: false, message: "", checked_at: "2026-09-07T12:00:00Z",
};
const ok = <T,>(data: T) => ({ data, isLoading: false, isError: false });

vi.mock("../src/features/charts/useCharts", () => ({ useCharts: () => ({ isLoading: true, isError: false }) }));
vi.mock("../src/features/watchlist/useWatchlist", () => ({
  useWatchlist: (symbols: string[]) => ({ selected: symbols, isLoading: false, isError: false, refetch: vi.fn() }),
  useWatchlistFeed: () => ({ ...ok(feed), refetch: vi.fn() }),
}));

vi.mock("../src/api/queries", () => ({
  useRuntime: () => ok(runtime),
  useQuote: () => ok(quote),
  useHistory: () => ok({ ticker: "HOOD", range: "1M", points: [], is_synthetic: false }),
  useStats: () => ok(stats),
  useCompany: () => ok({ ticker: "HOOD", name: "Robinhood Markets, Inc.", cik: 1783879, ingested: true, indexed: true, coverage: null, examples: [], placeholder: "", example_note: null, can_ingest: false, is_synthetic: false, error: null }),
  useFilings: () => ok({ filings: [], source: "SEC EDGAR", availability: "healthy", is_synthetic: false, message: "" }),
  useFeed: () => ok(feed),
  useIngested: () => ok(["HOOD", "AAPL"]),
  useSymbols: () => ok([["AAPL", "Apple Inc."], ["APP", "AppLovin Corp"], ["HOOD", "Robinhood Markets, Inc."]]),
  useOverview: () => ok(null),
  useMetricSeries: () => ok(null),
}));

import { MarketOverview } from "../src/features/console/MarketOverview";
import { FRESHNESS_UNMEASURED, Navigator } from "../src/features/console/Navigator";
import { SymbolSearch } from "../src/features/symbols/SymbolSearch";
import { useAppStore } from "../src/state/store";

beforeEach(() => {
  useAppStore.setState({ ticker: "HOOD", watchlist: ["HOOD"] });
});
afterEach(cleanup);

describe("market card", () => {
  it("names itself as separate context that never feeds an answer", () => {
    render(<MarketOverview ticker="HOOD" name="Robinhood Markets" />);
    const caption = screen.getByText(/Separate market context/);
    expect(caption.textContent).toContain("NASDAQ");
    expect(caption.textContent).toContain("delayed quote");
    expect(caption.textContent).toContain("not used in filing answers");
  });
});

describe("what's new feed", () => {
  it("labels a row without a measurement as unmeasured instead of leaving it blank", () => {
    render(<Navigator />);
    expect(screen.getByText("Indexed 2 hours after acceptance")).toBeInTheDocument();
    expect(screen.getByText(FRESHNESS_UNMEASURED)).toBeInTheDocument();
  });
});

describe("symbol search", () => {
  it("is a combobox whose listbox opens on typing and whose keyboard picks a company", () => {
    render(<SymbolSearch />);
    const box = screen.getByRole("combobox", { name: /search companies/i });
    expect(box).toHaveAttribute("aria-expanded", "false");
    fireEvent.focus(box);
    fireEvent.change(box, { target: { value: "app" } });
    expect(box).toHaveAttribute("aria-expanded", "true");
    const listbox = screen.getByRole("listbox", { name: /matching companies/i });
    const options = screen.getAllByRole("option");
    expect(options.length).toBeGreaterThanOrEqual(2);
    expect(options[0]).toHaveAttribute("aria-selected", "true");
    expect(box.getAttribute("aria-activedescendant")).toBe(options[0].id);
    expect(listbox).toBeInTheDocument();
    fireEvent.keyDown(box, { key: "ArrowDown" });
    expect(box.getAttribute("aria-activedescendant")).toBe(options[1].id);
    fireEvent.keyDown(box, { key: "Enter" });
    expect(useAppStore.getState().ticker).toBe(options[1].textContent?.startsWith("APP") ? "APP" : "AAPL");
  });
});

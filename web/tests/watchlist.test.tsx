import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { WatchlistFeedOut, WatchlistOut, WatchlistQuote } from "../src/features/watchlist/models";

const hooks = vi.hoisted(() => ({ rows: vi.fn(), feed: vi.fn(), symbols: vi.fn() }));
vi.mock("../src/features/watchlist/useWatchlist", () => ({ useWatchlist: hooks.rows, useWatchlistFeed: hooks.feed }));
vi.mock("../src/api/queries", () => ({ useSymbols: hooks.symbols }));
import { WatchlistRows } from "../src/features/watchlist/WatchlistRows";
import { WatchlistFeed } from "../src/features/watchlist/WatchlistFeed";
import { useDocumentStore } from "../src/features/documents/state";
import { useChatStore } from "../src/state/chat";

const quote: WatchlistQuote = { availability: "available", price: 100, previous_close: 100, change: 0, change_pct: 0, currency: "USD",
  observed_at: "2026-09-04T20:00:00Z", retrieved_at: "2026-09-07T12:00:00Z", source_url: "https://finance.yahoo.com/quote/EX/", message: "Delayed regular-session quote." };
const overview: WatchlistOut = { tickers: ["EX", "ALT"], rows: [{ ticker: "EX", company: "Example Corporation", cik: 123, quote },
  { ticker: "ALT", company: "Other Corporation", cik: 456, quote: { ...quote, availability: "unavailable", price: null, change_pct: null, message: "Source quote unavailable." } }],
  source: "SEC directory · delayed quotes", is_synthetic: false, availability: "degraded", checked_at: "2026-09-07T12:00:00Z", message: "Delayed price context." };
const feed: WatchlistFeedOut = { tickers: ["EX", "ALT"], source: "SEC EDGAR · registered filings", is_synthetic: false, availability: "healthy", checked_at: "2026-09-07T12:00:00Z", message: "Selected-company filings.", coverage_note: "Registration may be incomplete. SEC filing dates are not announcement dates.", unknown_symbols: [], more_available: false,
  filings: [{ ticker: "EX", tickers: ["EX", "EX.A"], company: "Example Corp", cik: 123, accession: "exact-current", form: "8-K", title: "Current report", filing_date: "2026-09-04", report_date: "2026-06-30", status: "ingested", indexed: true,
    source_url: "https://www.sec.gov/exact.htm", acceptance_datetime: "2026-09-04T12:00:00Z", ingested_at: "2026-09-04T12:25:00Z", freshness_state: "within_target", freshness: "Indexed 25m after SEC acceptance · met 1h target" },
    { ticker: "ALT", tickers: ["ALT"], company: "Other Corp", cik: 456, accession: "exact-failed", form: "10-Q", title: "Quarterly report", filing_date: "2025-08-01", report_date: "2025-06-30", status: "failed", indexed: false, source_url: null, acceptance_datetime: null, ingested_at: null, freshness_state: "unmeasured", freshness: "Freshness unmeasured" }] };
const ready = <T,>(data: T) => ({ data, selected: ["EX", "ALT"], isLoading: false, isError: false, isFetching: false, refetch: vi.fn() });
const actions = () => ({ onSelect: vi.fn(), onRemove: vi.fn() });

beforeEach(() => { hooks.rows.mockReturnValue(ready(overview)); hooks.feed.mockReturnValue(ready(feed)); hooks.symbols.mockReturnValue({ data: [["EX", "Example Corporation"], ["ALT", "Other Corporation"], ["T20", "Outside Scope Corporation"]] }); useDocumentStore.setState({ target: null }); useChatStore.getState().reset(); });
afterEach(cleanup);

describe("watchlist overview", () => {
  it("shows every company's directory name and zero change separately from unavailable", () => {
    render(<WatchlistRows symbols={["EX", "ALT"]} ticker="EX" {...actions()} />);
    expect(screen.getByRole("button", { name: "Show EX in the console" })).toHaveTextContent("Example");
    expect(screen.getByRole("button", { name: "Show EX in the console" })).toHaveTextContent("+0.00%");
    expect(screen.getByRole("button", { name: "Show ALT in the console" })).toHaveTextContent("Other");
    expect(screen.getByRole("button", { name: "Show ALT in the console" })).toHaveTextContent("Unavailable");
  });
  it("retains exact price units and distinguishes observation time from retrieval time", () => {
    render(<WatchlistRows symbols={["EX"]} ticker="EX" {...actions()} />);
    fireEvent.click(screen.getByText("Quote details for EX"));
    expect(screen.getByText("Price: 100 USD · Change: 0 USD (+0.00%)")).toBeVisible();
    expect(screen.getByText("Observed: 2026-09-04 20:00:00 UTC")).toBeVisible();
    expect(screen.getByText("Retrieved: 2026-09-07 12:00:00 UTC")).toBeVisible();
  });
  it("does not show a change when the supplied quote lacks observation time", () => {
    hooks.rows.mockReturnValue(ready({ ...overview, rows: [{ ...overview.rows[0], quote: { ...quote, observed_at: null } }] }));
    render(<WatchlistRows symbols={["EX"]} ticker="EX" {...actions()} />);
    expect(screen.getByRole("button", { name: "Show EX in the console" })).toHaveTextContent("Unavailable");
  });
  it("selects and removes companies with separate working controls", () => {
    const callbacks = actions(); render(<WatchlistRows symbols={["EX", "ALT"]} ticker="EX" {...callbacks} />);
    fireEvent.click(screen.getByRole("button", { name: "Show ALT in the console" }));
    fireEvent.click(screen.getByRole("button", { name: "Remove EX from the watchlist" }));
    expect([callbacks.onSelect.mock.calls, callbacks.onRemove.mock.calls]).toEqual([[["ALT"]], [["EX"]]]);
  });
  it("retains all saved rows and names beyond the explicit 20-company quote scope", () => {
    const symbols = Array.from({ length: 21 }, (_, index) => `T${index}`);
    hooks.rows.mockReturnValue({ ...ready({ ...overview, rows: [] }), selected: symbols.slice(0, 20) });
    render(<WatchlistRows symbols={symbols} ticker="T0" {...actions()} />);
    expect(screen.getAllByRole("button", { name: /Remove .* from the watchlist/ })).toHaveLength(21);
    expect(screen.getByRole("note")).toHaveTextContent("first 20 saved companies");
    expect(screen.getByRole("button", { name: "Show T20 in the console" })).toHaveTextContent("Outside Scope");
    fireEvent.click(screen.getByText("Quote details for T20"));
    expect(screen.getByText("This company is outside the current 20-company quote scope.")).toBeVisible();
  });
  it("hides cached prices after a failed refresh while retaining selection and retry", () => {
    const retry = vi.fn(); hooks.rows.mockReturnValue({ ...ready(overview), isError: true, refetch: retry });
    render(<WatchlistRows symbols={["EX"]} ticker="EX" {...actions()} />);
    expect(screen.queryByText("+0.00%")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retry watchlist quotes" }));
    expect(retry).toHaveBeenCalledOnce();
  });
  it("labels synthetic quotes and timestamps visibly", () => {
    hooks.rows.mockReturnValue(ready({ ...overview, is_synthetic: true }));
    render(<WatchlistRows symbols={["EX"]} ticker="EX" {...actions()} />);
    expect(screen.getByText("Synthetic demo quotes")).toBeVisible();
    fireEvent.click(screen.getByText("Quote details for EX"));
    expect(screen.getByText(/Synthetic price:/)).toBeVisible();
  });
  it("shows the empty saved list without quote refresh controls", () => {
    render(<WatchlistRows symbols={[]} ticker="EX" {...actions()} />);
    expect(screen.getByText("Search a company and choose Watch.")).toBeVisible();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});

describe("watchlist filing feed", () => {
  it("shows exact years and measured ingestion latency separately from indexing status", () => {
    render(<WatchlistFeed symbols={["EX", "ALT"]} />);
    expect(screen.getByText("2025-08-01")).toBeVisible();
    expect(screen.getByText("Indexed 25m after SEC acceptance · met 1h target")).toBeVisible();
    expect(screen.getByText("Freshness unmeasured")).toBeVisible();
    expect(screen.getByText(/Current report/)).toBeVisible();
    expect(screen.queryByText(/Earnings release/)).not.toBeInTheDocument();
  });
  it("opens the exact indexed accession without starting an answer", () => {
    render(<WatchlistFeed symbols={["EX", "ALT"]} />);
    fireEvent.click(screen.getByText("Indexed passages · Filing details"));
    fireEvent.click(screen.getByRole("button", { name: "Read EX 8-K filed 2026-09-04" }));
    expect([useDocumentStore.getState().target, useChatStore.getState().questionsAsked]).toEqual([{ ticker: "EX", accession: "exact-current" }, 0]);
  });
  it("keeps failed indexing visible without offering an unavailable reader action", () => {
    render(<WatchlistFeed symbols={["EX", "ALT"]} />);
    fireEvent.click(screen.getByText("Not indexed · Filing details"));
    expect(screen.getByText("Indexing status: failed")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Read ALT 10-Q filed 2025-08-01" })).not.toBeInTheDocument();
  });
  it("prints acceptance and ingestion times without substituting the filing report date", () => {
    render(<WatchlistFeed symbols={["EX"]} />);
    fireEvent.click(screen.getByText("Indexed passages · Filing details"));
    expect(screen.getByText("SEC accepted: 2026-09-04 12:00:00 UTC")).toBeVisible();
    expect(screen.getByText("Indexed at: 2026-09-04 12:25:00 UTC")).toBeVisible();
    expect(screen.getByText(/SEC filing date: 2026-09-04 · Filing report date: 2026-06-30/)).toBeVisible();
  });
  it("hides cached filings on transport failure and supports retry", () => {
    const retry = vi.fn(); hooks.feed.mockReturnValue({ ...ready(feed), isError: true, refetch: retry });
    render(<WatchlistFeed symbols={["EX"]} />);
    expect(screen.queryByText(/Current report/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Refresh watchlist filings" }));
    expect(retry).toHaveBeenCalledOnce();
  });
  it("withholds unavailable source records and preserves the explicit empty selection", () => {
    hooks.feed.mockReturnValue(ready({ ...feed, availability: "unavailable", message: "Database unavailable." }));
    const view = render(<WatchlistFeed symbols={["EX"]} />);
    expect(screen.queryByText(/Current report/)).not.toBeInTheDocument();
    view.rerender(<WatchlistFeed symbols={[]} />);
    expect(screen.getByText("Add a company to see your watchlist's registered filings.")).toBeVisible();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});

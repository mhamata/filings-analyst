import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { FilingSearchOut } from "../src/features/documents/models";

const search = vi.hoisted(() => vi.fn());
vi.mock("../src/features/documents/queries", () => ({ useFilingSearch: search }));
import { SearchTab } from "../src/features/documents/SearchTab";
import { searchScopeIdentity } from "../src/features/documents/searchScope";
import { useSearchStore } from "../src/features/documents/state";
import { useAppStore } from "../src/state/store";
import { useChatStore } from "../src/state/chat";

function response(query: string, tickers: string[] | null, form: string, item: string, offset: number): FilingSearchOut {
  const ticker = tickers?.[0] ?? "AAPL";
  return { query, tickers, form: form || null, item: item || null, offset, limit: 20, has_more: true,
    source: "Synthetic test passages", is_synthetic: true, availability: "healthy", message: "",
    results: [{ filing: { ticker, company: `${ticker} company`, cik: 1, accession: `demo-${ticker}-10-K-2025`,
      form: "10-K", filing_date: "2026-01-01", report_date: "2025-12-31", document_id: 1, filename: "source.htm", doc_type: "10-K", source_url: null },
      section_label: "1A", section_title: "Risk factors", chunk_id: 1, anchor: "chunk-1", snippet: `Tariffs source for ${ticker}.`, score: 1 }] };
}
const ready = (data: FilingSearchOut) => ({ data, isLoading: false, isError: false, refetch: vi.fn() });

beforeEach(() => {
  search.mockReset(); search.mockImplementation((...args: Parameters<typeof response>) => ready(response(...args)));
  useAppStore.setState({ ticker: "AAPL", watchlist: ["AAPL", "MSFT"], workTab: "search" });
  useSearchStore.setState({ text: "unsent draft", query: "tariffs", scope: "company", form: "10-K", item: "1A", offset: 40,
    scopeIdentity: searchScopeIdentity("company", ["AAPL"]) });
});
afterEach(cleanup);

describe("search page scope", () => {
  it("starts a changed company at its first page without changing submitted terms, filters or the draft", () => {
    const ask = vi.spyOn(useChatStore.getState(), "ask");
    render(<SearchTab />);
    act(() => useAppStore.getState().setTicker("MSFT"));
    expect(search.mock.calls.filter((call) => call[1]?.[0] === "MSFT").every((call) => call[4] === 0)).toBe(true);
    expect(useSearchStore.getState()).toMatchObject({ text: "unsent draft", query: "tariffs", form: "10-K", item: "1A", offset: 0 });
    expect(screen.getByRole("article")).toHaveTextContent("Tariffs source for MSFT.");
    expect(ask).not.toHaveBeenCalled(); ask.mockRestore();
  });

  it("restarts a changed watchlist membership while preserving the search filters", () => {
    useSearchStore.setState({ scope: "watchlist", scopeIdentity: searchScopeIdentity("watchlist", ["AAPL", "MSFT"]) });
    render(<SearchTab />);
    act(() => useAppStore.getState().unwatch("AAPL"));
    expect(search).toHaveBeenLastCalledWith("tariffs", ["MSFT"], "10-K", "1A", 0);
    expect(useSearchStore.getState()).toMatchObject({ scope: "watchlist", offset: 0, query: "tariffs", form: "10-K", item: "1A" });
  });

  it("keeps the same watchlist page when only its order or active company changes", () => {
    useSearchStore.setState({ scope: "watchlist", scopeIdentity: searchScopeIdentity("watchlist", ["AAPL", "MSFT"]) });
    render(<SearchTab />);
    act(() => useAppStore.setState({ ticker: "MSFT", watchlist: ["MSFT", "AAPL"] }));
    expect(search).toHaveBeenLastCalledWith("tariffs", ["MSFT", "AAPL"], "10-K", "1A", 40);
  });

  it("keeps an all-company page when the active company and watchlist change", () => {
    useSearchStore.setState({ scope: "all", scopeIdentity: searchScopeIdentity("all", null) });
    render(<SearchTab />);
    act(() => useAppStore.setState({ ticker: "MSFT", watchlist: [] }));
    expect(search).toHaveBeenLastCalledWith("tariffs", null, "10-K", "1A", 40);
  });

  it("preserves a source-visit page but restarts if its company changed while Search was unmounted", () => {
    const first = render(<SearchTab />); first.unmount();
    const second = render(<SearchTab />);
    expect(search).toHaveBeenLastCalledWith("tariffs", ["AAPL"], "10-K", "1A", 40);
    second.unmount(); useAppStore.getState().setTicker("MSFT"); render(<SearchTab />);
    expect(search).toHaveBeenLastCalledWith("tariffs", ["MSFT"], "10-K", "1A", 0);
  });

  it("keeps an emptied watchlist explicitly empty and restarts its page", () => {
    useSearchStore.setState({ scope: "watchlist", scopeIdentity: searchScopeIdentity("watchlist", ["AAPL", "MSFT"]) });
    render(<SearchTab />); act(() => useAppStore.setState({ watchlist: [] }));
    expect(search).toHaveBeenLastCalledWith("tariffs", [], "10-K", "1A", 0);
  });

  it.each([
    { query: "different" }, { tickers: ["MSFT"] }, { form: "10-Q" }, { item: "7" }, { offset: 0 }, { limit: 50 },
  ])("withholds stale results and source actions when response criteria differ: %j", (patch) => {
    search.mockReturnValue(ready({ ...response("tariffs", ["AAPL"], "10-K", "1A", 40), ...patch }));
    render(<SearchTab />);
    expect(screen.queryByRole("article")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Read passage in filing" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retry current search" }));
    expect(search.mock.results.at(-1)!.value.refetch).toHaveBeenCalledOnce();
  });
});

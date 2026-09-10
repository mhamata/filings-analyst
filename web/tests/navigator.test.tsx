// The watchlist rows hold two real buttons side by side, a pick and a
// remove, so no interactive control nests inside another and both are
// reachable from the keyboard.
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const filingQuery = vi.hoisted(() => ({ data: undefined as { filings: { form: string; accession: string; filed: string; date: string }[] } | undefined }));

vi.mock("../src/api/queries", () => {
  const idle = () => ({ data: undefined, isError: false, isLoading: false, dataUpdatedAt: 0 });
  return {
    useIngested: () => ({ data: ["AAPL"], isError: false, isLoading: false, dataUpdatedAt: 0 }),
    useCompany: () => ({ data: { name: "Apple Inc." }, isError: false, isLoading: false, dataUpdatedAt: 0 }),
    useFilings: () => filingQuery,
    useFeed: idle,
    useSymbols: () => ({ data: [["AAPL", "Apple Inc."], ["MSFT", "Microsoft Corporation"]] }),
  };
});

vi.mock("../src/features/watchlist/useWatchlist", () => ({
  useWatchlist: (symbols: string[]) => ({ selected: symbols, isLoading: false, isError: false, refetch: vi.fn() }),
  useWatchlistFeed: () => ({ isLoading: false, isError: false, refetch: vi.fn() }),
}));

import { Navigator } from "../src/features/console/Navigator";
import { useAppStore } from "../src/state/store";
import { useChatStore } from "../src/state/chat";
import { useDocumentStore } from "../src/features/documents/state";

beforeEach(() => {
  useAppStore.setState({ ticker: "AAPL", watchlist: ["AAPL", "MSFT"] });
  useChatStore.getState().reset();
  filingQuery.data = undefined;
});

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("Navigator watchlist", () => {
  it("opens the Business section of the selected company's annual filing", () => {
    render(<Navigator />);
    fireEvent.click(screen.getByRole("button", { name: "Business" }));
    expect(useDocumentStore.getState().target).toEqual({ ticker: "AAPL", form: "10-K", item: "1" });
  });

  it("briefs the exact selected filing through the normal scoped question path", () => {
    const ask = vi.spyOn(useChatStore.getState(), "ask").mockResolvedValue(undefined);
    useChatStore.setState({ filingScopeSupported: true });
    filingQuery.data = { filings: [{ form: "10-K", accession: "0000320193-25-000079", filed: "2025-10-31", date: "Oct 31, 2025" }] };
    render(<Navigator />);
    fireEvent.click(screen.getByRole("button", { name: "Brief AAPL 10-K filed 2025-10-31" }));
    expect(ask).toHaveBeenCalledWith(expect.stringContaining("using only the selected filing"), { ticker: "AAPL", filingScope: { ticker: "AAPL", accessions: ["0000320193-25-000079"] } });
  });

  it("picks a symbol with a real button and marks the console symbol as current", () => {
    render(<Navigator />);
    const apple = screen.getByRole("button", { name: "Show AAPL in the console" });
    const microsoft = screen.getByRole("button", { name: "Show MSFT in the console" });
    expect(apple.tagName).toBe("BUTTON");
    expect(apple).toHaveAttribute("aria-current", "true");
    expect(microsoft).not.toHaveAttribute("aria-current");
    expect(apple).toHaveTextContent("Apple");

    fireEvent.click(microsoft);
    expect(useAppStore.getState().ticker).toBe("MSFT");
    expect(screen.getByRole("button", { name: "Show MSFT in the console" })).toHaveAttribute("aria-current", "true");
  });

  it("removes a symbol with the sibling button without changing the console symbol", () => {
    render(<Navigator />);
    fireEvent.click(screen.getByRole("button", { name: "Remove MSFT from the watchlist" }));
    expect(useAppStore.getState().watchlist).toEqual(["AAPL"]);
    expect(useAppStore.getState().ticker).toBe("AAPL");
  });

  it("nests no interactive control inside another", () => {
    render(<Navigator />);
    expect(document.querySelectorAll("[role='button']")).toHaveLength(0);
    for (const button of screen.getAllByRole("button")) {
      expect(button.querySelector("button, a, [role='button'], [tabindex]")).toBeNull();
      expect(button.parentElement?.closest("button, a, [role='button']")).toBeNull();
    }
  });
});

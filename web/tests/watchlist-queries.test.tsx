import type { PropsWithChildren } from "react";
import { cleanup, renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

const source = vi.hoisted(() => ({ api: vi.fn(), runtime: { mode: "live", is_synthetic: false, availability: "healthy" } }));
vi.mock("../src/api/client", () => ({ api: source.api }));
vi.mock("../src/api/queries", () => ({ useRuntime: () => ({ data: source.runtime, isError: false, isLoading: false }) }));
import { useWatchlist, useWatchlistFeed } from "../src/features/watchlist/useWatchlist";

function wrapper({ children }: PropsWithChildren) {
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}
let client: QueryClient;
const result = (tickers: string[], synthetic = false) => ({ tickers, rows: tickers.map((ticker) => ({ ticker })), is_synthetic: synthetic });
beforeEach(() => { client = new QueryClient({ defaultOptions: { queries: { retry: false } } }); source.api.mockReset(); source.runtime = { mode: "live", is_synthetic: false, availability: "healthy" }; });
afterEach(() => { cleanup(); client.clear(); });

it("requests at most 20 selected symbols in saved order without expanding an empty list", async () => {
  source.api.mockImplementation(async (path: string) => result(new URL(path, "https://example.test").searchParams.get("tickers")!.split(",")));
  const symbols = Array.from({ length: 21 }, (_, index) => `T${index}`);
  const hook = renderHook(({ symbols }) => useWatchlist(symbols), { initialProps: { symbols }, wrapper });
  await waitFor(() => expect(hook.result.current.data?.tickers).toEqual(symbols.slice(0, 20)));
  const calls = source.api.mock.calls.length;
  hook.rerender({ symbols: [] });
  expect([hook.result.current.data, source.api.mock.calls.length]).toEqual([undefined, calls]);
});

it("rejects a returned company scope that differs from the selected watchlist", async () => {
  source.api.mockResolvedValue(result(["OTHER"]));
  const hook = renderHook(() => useWatchlist(["EX"]), { wrapper });
  await waitFor(() => expect(hook.result.current.isError).toBe(true));
  expect(hook.result.current.data).toBeUndefined();
});

it("hides old quotes immediately when the selected symbols change", async () => {
  source.api.mockImplementation(async (path: string) => path.includes("EX") ? result(["EX"]) : new Promise(() => undefined));
  const hook = renderHook(({ symbols }) => useWatchlist(symbols), { initialProps: { symbols: ["EX"] }, wrapper });
  await waitFor(() => expect(hook.result.current.data?.tickers).toEqual(["EX"]));
  hook.rerender({ symbols: ["ALT"] });
  expect(hook.result.current.data).toBeUndefined();
});

it("keeps demo cache entries out of a live watchlist after the mode changes", async () => {
  source.runtime = { mode: "demo", is_synthetic: true, availability: "healthy" };
  source.api.mockResolvedValue(result(["EX"], true));
  const hook = renderHook(() => useWatchlist(["EX"]), { wrapper });
  await waitFor(() => expect(hook.result.current.data?.is_synthetic).toBe(true));
  source.runtime = { mode: "live", is_synthetic: false, availability: "healthy" };
  hook.rerender();
  expect(hook.result.current.data).toBeUndefined();
  await waitFor(() => expect(hook.result.current.isError).toBe(true));
});

it.each([
  { filings: [{ ticker: "EX", tickers: ["EX", "OTHER"], accession: "a" }] },
  { filings: [{ ticker: "EX", tickers: ["EX"], accession: "a" }, { ticker: "EX", tickers: ["EX"], accession: "a" }] },
])("rejects unrequested issuer aliases or duplicate accessions in the filing feed", async ({ filings }) => {
  source.api.mockResolvedValue({ tickers: ["EX"], filings, unknown_symbols: [], is_synthetic: false });
  const hook = renderHook(() => useWatchlistFeed(["EX"]), { wrapper });
  await waitFor(() => expect(hook.result.current.isError).toBe(true));
  expect(hook.result.current.data).toBeUndefined();
});

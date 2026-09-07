import type { PropsWithChildren } from "react";
import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

const source = vi.hoisted(() => ({ api: vi.fn(), runtimeReady: true, runtimeError: false,
  runtime: { mode: "live", is_synthetic: false, availability: "healthy" } }));
vi.mock("../src/api/client", () => ({ api: source.api }));
vi.mock("../src/api/queries", () => ({ useRuntime: () => ({ data: source.runtimeReady ? source.runtime : undefined,
  isError: source.runtimeError, isLoading: !source.runtimeReady }) }));
import { useAppStore } from "../src/state/store";
import { useWatchlist, useWatchlistFeed } from "../src/features/watchlist/useWatchlist";

let client: QueryClient;
function wrapper({ children }: PropsWithChildren) {
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}
function deferred() {
  let resolve!: (value: unknown) => void;
  let reject!: (error: Error) => void;
  const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}
beforeEach(() => {
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  useAppStore.setState({ ticker: "AAPL" });
  source.runtime = { mode: "live", is_synthetic: false, availability: "healthy" };
  source.runtimeReady = true;
  source.runtimeError = false;
  source.api.mockReset();
  source.api.mockImplementation(async (path: string) => {
    const tickers = new URL(path, "https://example.test").searchParams.get("tickers")!.split(",");
    return { tickers, is_synthetic: false, ...(path.includes("/feed?")
      ? { filings: [], unknown_symbols: [] } : { rows: tickers.map((ticker) => ({ ticker })) }) };
  });
});
afterEach(() => { cleanup(); client.clear(); vi.restoreAllMocks(); });

it("lets the selected chart start before the initial watchlist quote batch", async () => {
  const market = deferred(), read = vi.fn(() => market.promise);
  const hook = renderHook(() => {
    const watchlist = useWatchlist(["AAPL", "MSFT"]);
    useQuery({ queryKey: ["workspace", "/api/market/AAPL/bars?range=6M"], queryFn: read });
    return watchlist;
  }, { wrapper });
  await waitFor(() => expect(read).toHaveBeenCalledOnce());
  expect(source.api).not.toHaveBeenCalled();
  expect(hook.result.current.isLoading).toBe(true);
  await act(async () => market.resolve({}));
  await waitFor(() => expect(hook.result.current.data?.tickers).toEqual(["AAPL", "MSFT"]));
  expect(source.api).toHaveBeenCalledOnce();
});

it("releases queued quotes when the selected market request fails", async () => {
  const market = deferred();
  const hook = renderHook(() => {
    const watchlist = useWatchlist(["AAPL"]);
    useQuery({ queryKey: ["quote", "AAPL"], queryFn: () => market.promise });
    return watchlist;
  }, { wrapper });
  expect(source.api).not.toHaveBeenCalled();
  await act(async () => market.reject(new Error("Quote source unavailable")));
  await waitFor(() => expect(hook.result.current.data?.tickers).toEqual(["AAPL"]));
});

it("does not delay the filing feed behind market work", async () => {
  const market = deferred();
  const hook = renderHook(() => {
    const feed = useWatchlistFeed(["AAPL"]);
    useQuery({ queryKey: ["stats", "AAPL"], queryFn: () => market.promise });
    return feed;
  }, { wrapper });
  await waitFor(() => expect(hook.result.current.data?.tickers).toEqual(["AAPL"]));
  expect(source.api.mock.calls[0][0]).toContain("/api/watchlist/feed?");
});

it("does not wait for an unrelated company's quote request", async () => {
  const market = deferred();
  const hook = renderHook(() => {
    const watchlist = useWatchlist(["AAPL"]);
    useQuery({ queryKey: ["quote", "UNRELATED"], queryFn: () => market.promise });
    return watchlist;
  }, { wrapper });
  await waitFor(() => expect(hook.result.current.data?.tickers).toEqual(["AAPL"]));
});

it("queues one explicit refresh while the selected statistics are fetching", async () => {
  const market = deferred();
  const read = vi.fn().mockResolvedValueOnce({}).mockImplementationOnce(() => market.promise);
  const hook = renderHook(() => {
    const watchlist = useWatchlist(["AAPL"]);
    useQuery({ queryKey: ["stats", "AAPL"], queryFn: read });
    return watchlist;
  }, { wrapper });
  await waitFor(() => expect(hook.result.current.data?.tickers).toEqual(["AAPL"]));
  await act(async () => { void client.invalidateQueries({ queryKey: ["stats", "AAPL"] }); });
  await waitFor(() => expect(read).toHaveBeenCalledTimes(2));
  act(() => { void hook.result.current.refetch(); });
  expect(source.api).toHaveBeenCalledOnce();
  await act(async () => market.resolve({}));
  await waitFor(() => expect(source.api).toHaveBeenCalledTimes(2));
  await waitFor(() => expect(hook.result.current.isFetching).toBe(false));
});

it("aborts an obsolete watchlist request and ignores its late rows", async () => {
  const previous = deferred();
  let oldSignal: AbortSignal | undefined;
  source.api.mockImplementation((path: string, options: { signal: AbortSignal }) => {
    if (path.endsWith("tickers=AAPL")) { oldSignal = options.signal; return previous.promise; }
    return Promise.resolve({ tickers: ["MSFT"], rows: [{ ticker: "MSFT" }], is_synthetic: false });
  });
  const hook = renderHook(({ symbols }) => useWatchlist(symbols), { initialProps: { symbols: ["AAPL"] }, wrapper });
  await waitFor(() => expect(oldSignal).toBeDefined());
  hook.rerender({ symbols: ["MSFT"] });
  await waitFor(() => expect(hook.result.current.data?.tickers).toEqual(["MSFT"]));
  expect(oldSignal?.aborted).toBe(true);
  await act(async () => previous.resolve({ tickers: ["AAPL"], rows: [{ ticker: "AAPL" }], is_synthetic: false }));
  expect(hook.result.current.data?.tickers).toEqual(["MSFT"]);
});

it("drops the prior mode's quote rows while a replacement source is pending", async () => {
  const replacement = deferred();
  source.api.mockResolvedValueOnce({ tickers: ["AAPL"], rows: [{ ticker: "AAPL" }], is_synthetic: false })
    .mockImplementationOnce(() => replacement.promise);
  const hook = renderHook(() => useWatchlist(["AAPL"]), { wrapper });
  await waitFor(() => expect(hook.result.current.data?.is_synthetic).toBe(false));
  source.runtime = { mode: "demo", is_synthetic: true, availability: "demo" };
  hook.rerender();
  await waitFor(() => expect(source.api).toHaveBeenCalledTimes(2));
  expect(hook.result.current.data).toBeUndefined();
  await act(async () => replacement.resolve({ tickers: ["AAPL"], rows: [{ ticker: "AAPL" }], is_synthetic: true }));
  await waitFor(() => expect(hook.result.current.data?.is_synthetic).toBe(true));
});

it("keeps the periodic quote timer stable while selected market readiness changes", async () => {
  const timer = vi.spyOn(globalThis, "setInterval");
  const market = deferred();
  const read = vi.fn().mockResolvedValueOnce({}).mockImplementationOnce(() => market.promise);
  const hook = renderHook(() => {
    const watchlist = useWatchlist(["AAPL"]);
    useQuery({ queryKey: ["stats", "AAPL"], queryFn: read });
    return watchlist;
  }, { wrapper });
  await waitFor(() => expect(hook.result.current.data?.tickers).toEqual(["AAPL"]));
  await act(async () => { void client.invalidateQueries({ queryKey: ["stats", "AAPL"] }); });
  await waitFor(() => expect(read).toHaveBeenCalledTimes(2));
  await act(async () => market.resolve({}));
  await waitFor(() => expect(hook.result.current.isFetching).toBe(false));
  expect(timer.mock.calls.filter((call) => call[1] === 120_000)).toHaveLength(1);
});

it.each([false, true])("does not let manual refresh bypass unresolved runtime mode (feed=%s)", async (feed) => {
  source.runtimeReady = false;
  const hook = renderHook(() => feed ? useWatchlistFeed(["AAPL"]) : useWatchlist(["AAPL"]), { wrapper });
  act(() => { void hook.result.current.refetch(); });
  expect(source.api).not.toHaveBeenCalled();
  source.runtimeReady = true;
  hook.rerender();
  await waitFor(() => expect(hook.result.current.data?.tickers).toEqual(["AAPL"]));
  expect(source.api).toHaveBeenCalledOnce();
});

it("queues a refresh through runtime failure until source mode can be validated again", async () => {
  source.runtimeError = true;
  const hook = renderHook(() => useWatchlist(["AAPL"]), { wrapper });
  act(() => { void hook.result.current.refetch(); });
  expect(source.api).not.toHaveBeenCalled();
  source.runtimeError = false;
  hook.rerender();
  await waitFor(() => expect(hook.result.current.data?.tickers).toEqual(["AAPL"]));
  expect(source.api).toHaveBeenCalledOnce();
});

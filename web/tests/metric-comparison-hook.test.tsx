import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { CompanyMetricsOut } from "../src/features/company-metrics/models";
import { metricBatch } from "./metric-comparison.fixture";

const mocks = vi.hoisted(() => ({ read: vi.fn(), runtime: { data: { mode: "demo", is_synthetic: true, availability: "healthy" }, isLoading: false, isError: false, error: null } }));
vi.mock("../src/api/client", async () => ({ ...await vi.importActual("../src/api/client"), api: mocks.read }));
vi.mock("../src/api/queries", () => ({ useRuntime: () => mocks.runtime }));
import { useMetricComparison } from "../src/features/company-metrics/useMetricComparison";

const symbols = (count: number) => Array.from({ length: count }, (_, index) => `P${index + 1}`);
const requested = (path: string) => new URL(path, "https://fixture.test").searchParams.get("peers")!.split(",").filter(Boolean);
function response(path: string) {
  const url = new URL(path, "https://fixture.test"), ticker = url.pathname.split("/")[3];
  return metricBatch(requested(path).map((ticker) => ({ ticker, cik: 100 + Number(ticker.slice(1)), value: Number(ticker.slice(1)) })), ticker, url.searchParams.get("mode") as "quarterly" | "ttm");
}
function wrapper() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  return ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}
function delayedReads() {
  const pending: Array<{ signal: AbortSignal; finish: () => void }> = [];
  mocks.read.mockImplementation((path: string, { signal }: { signal: AbortSignal }) => new Promise((resolve, reject) => {
    pending.push({ signal, finish: () => resolve(response(path)) });
    signal.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError")), { once: true });
  }));
  return pending;
}
beforeEach(() => { mocks.read.mockReset(); mocks.runtime.data = { mode: "demo", is_synthetic: true, availability: "healthy" }; });
afterEach(cleanup);

describe("sequential watchlist metric reads", () => {
  it("completes the initial StrictMode read after its first effect transport is cancelled", async () => {
    const pending = delayedReads();
    const { result } = renderHook(() => useMetricComparison("AAPL", "quarterly", ["P1"], true), { wrapper: wrapper(), reactStrictMode: true });
    await waitFor(() => expect(pending).toHaveLength(2));
    expect(pending[0].signal.aborted).toBe(true);
    await act(async () => pending[1].finish());
    await waitFor(() => expect(result.current.assessed).toBe(1));
    expect(result.current.isError).toBe(false);
  });

  it("starts a clean promise when leaving and immediately returning to the same comparison", async () => {
    const pending = delayedReads();
    const { result, rerender } = renderHook(({ enabled }) => useMetricComparison("AAPL", "quarterly", ["P1"], enabled), { initialProps: { enabled: true }, wrapper: wrapper() });
    await waitFor(() => expect(pending).toHaveLength(1));
    rerender({ enabled: false });
    rerender({ enabled: true });
    await waitFor(() => expect(pending).toHaveLength(2));
    expect(pending[0].signal.aborted).toBe(true);
    await act(async () => pending[1].finish());
    await waitFor(() => expect(result.current.data?.rows[0].median?.count).toBe(1));
    expect(result.current.isError).toBe(false);
  });

  it("keeps a shared in-flight request alive while another comparison reader still needs it", async () => {
    const pending = delayedReads();
    const { result, rerender } = renderHook(({ first }) => ({
      first: useMetricComparison("AAPL", "quarterly", ["P1"], first),
      second: useMetricComparison("AAPL", "quarterly", ["P1"], true),
    }), { initialProps: { first: true }, wrapper: wrapper() });
    await waitFor(() => expect(pending).toHaveLength(1));
    rerender({ first: false });
    expect(pending[0].signal.aborted).toBe(false);
    await act(async () => pending[0].finish());
    await waitFor(() => expect(result.current.second.assessed).toBe(1));
  });

  it("loads all 45 peers in three sequential requests and shows partial values while the next batch is pending", async () => {
    let finishSecond!: (data: CompanyMetricsOut) => void;
    mocks.read.mockImplementation((path: string) => requested(path)[0] === "P21" ? new Promise((resolve) => { finishSecond = resolve; }) : Promise.resolve(response(path)));
    const { result } = renderHook(() => useMetricComparison("AAPL", "quarterly", ["AAPL", ...symbols(45)], true), { wrapper: wrapper() });
    await waitFor(() => expect(mocks.read).toHaveBeenCalledTimes(2));
    expect(result.current.data?.rows[0].median).toMatchObject({ value: 10.5, count: 20 });
    expect([result.current.assessed, result.current.unassessed, result.current.isFetching]).toEqual([20, 25, true]);
    await act(async () => finishSecond(response(mocks.read.mock.calls[1][0])));
    await waitFor(() => expect(result.current.assessed).toBe(45));
    expect(mocks.read.mock.calls.map(([path]) => requested(path).length)).toEqual([20, 20, 5]);
    expect(result.current.data?.rows[0].median).toMatchObject({ value: 23, count: 45 });
  });

  it("retries only unassessed peers and retains assessed missing sources plus the first company snapshot", async () => {
    const first = metricBatch([{ ticker: "P1", cik: 101, value: 1 }, { ticker: "P2", cik: 102, status: "unassessed", reason: "Reader busy." }, { ticker: "P3", cik: 103, status: "unavailable", reason: "Missing source." }]);
    const retried = metricBatch([{ ticker: "P2", cik: 102, value: 3 }]);
    retried.snapshot_at = "2026-09-07T13:00:00Z"; retried.rows[0].latest.value = .8;
    mocks.read.mockResolvedValueOnce(first).mockResolvedValueOnce(retried);
    const { result } = renderHook(() => useMetricComparison("AAPL", "quarterly", ["AAPL", ...symbols(3)], true), { wrapper: wrapper() });
    await waitFor(() => expect(result.current.isFetching).toBe(false));
    expect(result.current.unassessed).toBe(1);
    act(() => result.current.refetch());
    await waitFor(() => expect(result.current.unassessed).toBe(0));
    expect(requested(mocks.read.mock.calls[1][0])).toEqual(["P2"]);
    expect(result.current.data).toMatchObject({ snapshot_at: first.snapshot_at, rows: [{ latest: { value: .5 }, median: { value: 2, count: 2 } }] });
  });

  it("aborts a changed company scope and ignores a late response from its old source", async () => {
    let finishOld!: (data: CompanyMetricsOut) => void;
    mocks.read.mockImplementation((path: string) => path.includes("/AAPL/") ? new Promise((resolve) => { finishOld = resolve; }) : Promise.resolve(response(path)));
    const { result, rerender } = renderHook(({ ticker }) => useMetricComparison(ticker, "quarterly", [ticker, "P2"], true), { initialProps: { ticker: "AAPL" }, wrapper: wrapper() });
    await waitFor(() => expect(mocks.read).toHaveBeenCalledTimes(1));
    const oldSignal = mocks.read.mock.calls[0][1].signal as AbortSignal;
    rerender({ ticker: "MSFT" });
    expect(result.current.data).toBeNull();
    await waitFor(() => expect(result.current.data?.ticker).toBe("MSFT"));
    expect(oldSignal.aborted).toBe(true);
    await act(async () => finishOld(response(mocks.read.mock.calls[0][0])));
    expect(result.current.data?.ticker).toBe("MSFT");
  });

  it("drops former watchlist members immediately and binds the replacement request to the new population", async () => {
    mocks.read.mockImplementation((path: string) => Promise.resolve(response(path)));
    const { result, rerender } = renderHook(({ peers }) => useMetricComparison("AAPL", "quarterly", peers, true), { initialProps: { peers: ["AAPL", "P1", "P2"] }, wrapper: wrapper() });
    await waitFor(() => expect(result.current.assessed).toBe(2));
    rerender({ peers: ["AAPL", "P3"] });
    expect(result.current.data).toBeNull();
    await waitFor(() => expect(result.current.assessed).toBe(1));
    expect(result.current.data?.rows[0].median!.members.map((peer) => peer.ticker)).toEqual(["P3"]);
  });

  it("withholds a later incompatible reference period and offers that batch for retry", async () => {
    mocks.read.mockImplementation((path: string) => {
      const data = response(path); if (requested(path)[0] === "P21") data.peer_reference_period_end = "2026-09-30";
      return Promise.resolve(data);
    });
    const { result } = renderHook(() => useMetricComparison("AAPL", "quarterly", symbols(21), true), { wrapper: wrapper() });
    await waitFor(() => expect(mocks.read).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(result.current.isFetching).toBe(false));
    expect(result.current.data?.rows[0].median).toMatchObject({ count: 20, value: 10.5 });
    expect(result.current.data?.peer_statuses.at(-1)).toMatchObject({ ticker: "P21", status: "unassessed", reason: expect.stringContaining("comparison period changed") });
  });

  it("keeps an empty watchlist empty while loading the company figures", async () => {
    mocks.read.mockImplementation((path: string) => Promise.resolve(response(path)));
    const { result } = renderHook(() => useMetricComparison("AAPL", "quarterly", [], true), { wrapper: wrapper() });
    await waitFor(() => expect(result.current.data).not.toBeNull());
    expect([requested(mocks.read.mock.calls[0][0]), result.current.data?.rows[0].median?.count]).toEqual([[], 0]);
  });

  it("does not fetch metrics while a different company panel is selected", () => {
    renderHook(() => useMetricComparison("AAPL", "quarterly", symbols(45), false), { wrapper: wrapper() });
    expect(mocks.read).not.toHaveBeenCalled();
  });
});

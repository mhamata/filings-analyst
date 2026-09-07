import { act, renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useCompany, useOverview } from "../src/api/queries";

const mockApi = vi.hoisted(() => vi.fn());
vi.mock("../src/api/client", async (importOriginal) => ({ ...await importOriginal<object>(), api: mockApi }));
const clients: QueryClient[] = [];
function setup() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  clients.push(client);
  client.setQueryData(["runtime"], { mode: "demo", is_synthetic: true });
  const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  return { client, wrapper };
}
beforeEach(() => { mockApi.mockReset(); });
afterEach(() => clients.splice(0).forEach((client) => client.clear()));

describe("workspace trust modes", () => {
  it("refreshes company coverage when the live backend recovers without a mode change", async () => {
    const { client, wrapper } = setup();
    client.setQueryData(["runtime"], { mode: "live", is_synthetic: false, availability: "unavailable" });
    mockApi.mockResolvedValue({ ticker: "AAPL", is_synthetic: false, error: "Backend unavailable", ingested: false });
    const { result } = renderHook(() => useCompany("AAPL"), { wrapper });
    await waitFor(() => expect(result.current.data?.error).toBe("Backend unavailable"));
    mockApi.mockResolvedValue({ ticker: "AAPL", is_synthetic: false, error: null, ingested: true });
    act(() => client.setQueryData(["runtime"], { mode: "live", is_synthetic: false, availability: "healthy" }));
    await waitFor(() => expect(result.current.data?.ingested).toBe(true));
  });
  it("does not carry a cached synthetic overview into live mode", async () => {
    mockApi.mockResolvedValue({ ticker: "AAPL", is_synthetic: true, revenue_b: 99 });
    const { client, wrapper } = setup();
    const { result } = renderHook(() => useOverview("AAPL", true), { wrapper });
    await waitFor(() => expect(result.current.data?.revenue_b).toBe(99));
    mockApi.mockImplementation(() => new Promise(() => {}));
    act(() => client.setQueryData(["runtime"], { mode: "live", is_synthetic: false }));
    await waitFor(() => expect(result.current.data).toBeUndefined());
  });
  it("rejects a synthetic response under a live runtime", async () => {
    mockApi.mockResolvedValue({ ticker: "AAPL", is_synthetic: true, revenue_b: 99 });
    const { client, wrapper } = setup();
    client.setQueryData(["runtime"], { mode: "live", is_synthetic: false });
    const { result } = renderHook(() => useOverview("AAPL", true), { wrapper });
    await waitFor(() => expect(result.current.isError).toBe(true));
    await waitFor(() => expect(result.current.data).toBeUndefined());
  });
  it("suppresses a previously successful value when its refresh fails", async () => {
    mockApi.mockResolvedValue({ ticker: "AAPL", is_synthetic: true, revenue_b: 99 });
    const { wrapper } = setup();
    const { result } = renderHook(() => useOverview("AAPL", true), { wrapper });
    await waitFor(() => expect(result.current.data?.revenue_b).toBe(99));
    mockApi.mockRejectedValue(new Error("Feed unavailable"));
    await act(async () => { await result.current.refetch(); });
    await waitFor(() => expect(result.current.data).toBeUndefined());
  });
});

import type { PropsWithChildren } from "react";
import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

const source = vi.hoisted(() => ({ api: vi.fn(), runtime: { mode: "live", is_synthetic: false, availability: "healthy" } }));
vi.mock("../src/api/client", () => ({ api: source.api }));
vi.mock("../src/api/queries", () => ({ useRuntime: () => ({ data: source.runtime, isError: false, isLoading: false }) }));
import { documentFindPath, useDocumentFind } from "../src/features/documents/queries";

let client: QueryClient;
const target = { ticker: "AAPL", accession: "0000320193-25-000079", documentId: 7, item: "1A" };
function wrapper({ children }: PropsWithChildren) { return <QueryClientProvider client={client}>{children}</QueryClientProvider>; }
beforeEach(() => {
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  source.api.mockReset();
  source.runtime = { mode: "live", is_synthetic: false, availability: "healthy" };
});
afterEach(() => { cleanup(); client.clear(); });

it("requests an exact document and Item without passing page or chunk overrides", () => {
  expect(documentFindPath({ ...target, chunkId: 3, offset: 200 }, "[A+B] growth", 2)).toBe("/api/documents/AAPL/0000320193-25-000079/find?document_id=7&item=1A&q=%5BA%2BB%5D+growth&match=2");
});

it.each([
  { target: { ticker: "AAPL" }, query: "needle" },
  { target: { ticker: "AAPL", accession: target.accession, item: "1A" }, query: "needle" },
  { target, query: "" },
])("does not search until the filing document Item and query are explicit", ({ target, query }) => {
  renderHook(() => useDocumentFind(target, query, 0), { wrapper });
  expect(source.api).not.toHaveBeenCalled();
});

it.each(["query", "source", "mode"])("aborts obsolete search requests and ignores late results after %s changes", async (change) => {
  let resolveOld: (value: unknown) => void = () => undefined;
  let firstSignal: AbortSignal | undefined;
  source.api.mockImplementationOnce((_path, options) => {
    firstSignal = options.signal;
    return new Promise((resolve) => { resolveOld = resolve; });
  }).mockImplementation(() => new Promise(() => undefined));
  const hook = renderHook(({ accession, query }) => useDocumentFind({ ...target, accession }, query, 0), { initialProps: { accession: target.accession, query: "needle" }, wrapper });
  await waitFor(() => expect(source.api).toHaveBeenCalledTimes(1));
  if (change === "mode") source.runtime = { mode: "demo", is_synthetic: true, availability: "healthy" };
  hook.rerender({ accession: change === "source" ? "0000320193-24-000001" : target.accession, query: change === "query" ? "another" : "needle" });
  await waitFor(() => expect(firstSignal?.aborted).toBe(true));
  await act(async () => resolveOld({ is_synthetic: false, query: "needle", total_matches: 7 }));
  expect(hook.result.current.data).toBeUndefined();
});

it("rejects synthetic results returned under the live runtime", async () => {
  source.api.mockResolvedValue({ is_synthetic: true, query: "needle", total_matches: 7 });
  const hook = renderHook(() => useDocumentFind(target, "needle", 0), { wrapper });
  await waitFor(() => expect(hook.result.current.isError).toBe(true));
  expect(hook.result.current.data).toBeUndefined();
});

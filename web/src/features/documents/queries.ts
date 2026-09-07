import { useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useRuntime } from "../../api/queries";
import type { DocumentFindOut, DocumentOut, FilingSearchOut } from "./models";
import type { DocumentTarget } from "./state";

// The runtime is part of every source cache identity. Errors suppress old data
// in the views, so a failed live refresh cannot present an earlier demo result.
export function useWorkspaceQuery<T extends { is_synthetic: boolean }>(path: string, enabled = true) {
  const runtime = useRuntime();
  const query = useQuery({
    queryKey: ["workspace", path, runtime.data?.mode, runtime.data?.is_synthetic, runtime.data?.availability],
    queryFn: async ({ signal }) => {
      const data = await api<T>(path, { signal });
      if (data.is_synthetic !== runtime.data?.is_synthetic) throw new Error("Workspace mode changed. Refresh to reload the source.");
      return data;
    },
    enabled: enabled && Boolean(runtime.data) && !runtime.isError,
    staleTime: 60_000,
    retry: false,
  });
  return { ...query, isLoading: runtime.isLoading || query.isLoading, isError: runtime.isError || query.isError, error: runtime.error ?? query.error };
}

export function documentPath(target: DocumentTarget): string {
  const params = new URLSearchParams({ offset: String(target.offset ?? 0), limit: "100" });
  if (target.form && !target.accession) params.set("form", target.form);
  if (target.item) params.set("item", target.item);
  if (target.documentId) params.set("document_id", String(target.documentId));
  if (target.chunkId) params.set("chunk_id", String(target.chunkId));
  return `/api/documents/${encodeURIComponent(target.ticker)}/${encodeURIComponent(target.accession ?? "latest")}?${params}`;
}

export const useDocument = (target: DocumentTarget) => useWorkspaceQuery<DocumentOut>(documentPath(target));

export function documentFindPath(target: DocumentTarget, query: string, match: number): string {
  const params = new URLSearchParams({ document_id: String(target.documentId ?? ""), item: target.item ?? "", q: query, match: String(match) });
  return `/api/documents/${encodeURIComponent(target.ticker)}/${encodeURIComponent(target.accession ?? "")}/find?${params}`;
}

export function useDocumentFind(target: DocumentTarget, query: string, match: number) {
  return useWorkspaceQuery<DocumentFindOut>(documentFindPath(target, query, match),
    Boolean(query.trim() && target.accession && target.documentId && target.item));
}

export function useFilingSearch(query: string, tickers: string[] | null, form: string, item: string, offset: number) {
  const params = new URLSearchParams({ q: query, offset: String(offset), limit: "20" });
  // An empty watchlist is an empty scope; omission alone means all indexed.
  if (tickers !== null) params.set("tickers", tickers.join(","));
  if (form) params.set("form", form);
  if (item) params.set("item", item);
  return useWorkspaceQuery<FilingSearchOut>(`/api/search?${params}`, Boolean(query.trim()));
}

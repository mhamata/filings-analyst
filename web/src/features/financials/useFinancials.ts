import { useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useRuntime } from "../../api/queries";
import type { FinancialsOut } from "./models";

export function useFinancials(ticker: string) {
  const runtime = useRuntime();
  const query = useQuery({
    queryKey: ["financials", ticker, runtime.data?.mode, runtime.data?.is_synthetic],
    queryFn: async () => {
      const result = await api<FinancialsOut>(`/api/companies/${encodeURIComponent(ticker)}/financials`);
      if (result.ticker !== ticker || result.is_synthetic !== runtime.data?.is_synthetic) {
        throw new Error("Financial data changed. Refresh the workspace to reload its source.");
      }
      return result;
    },
    enabled: Boolean(ticker && runtime.data) && !runtime.isError,
    staleTime: 60_000,
    retry: false,
  });
  return { ...query, isLoading: runtime.isLoading || query.isLoading,
    isError: runtime.isError || query.isError, error: runtime.error ?? query.error,
    refetch: async () => { await runtime.refetch(); await query.refetch(); } };
}

// TanStack Query hooks. staleTime mirrors the server-side TTLs so a pane that
// re-renders does not re-fetch what the API would answer from its own cache.
import { useQuery } from "@tanstack/react-query";

import { api, paths } from "./client";
import type {
  CompanyOut,
  FilingsOut,
  HistoryOut,
  MetricKey,
  MetricSeriesOut,
  OverviewOut,
  QuoteOut,
  RuntimeOut,
  StatsOut,
  SymbolRow,
} from "./models";
import type { CompanyCoverageOut } from "../features/coverage/models";

const SECOND = 1000;

export const useRuntime = () =>
  useQuery({ queryKey: ["runtime"], queryFn: () => api<RuntimeOut>(paths.runtime), staleTime: 20 * SECOND, refetchInterval: 60 * SECOND });

/** Data fetched in demo mode cannot outlive that mode in a live pane. */
function useModeQuery<T>(key: readonly string[], path: string, staleTime: number, enabled = true, refetchInterval?: number) {
  const runtime = useRuntime();
  const query = useQuery({
    // A recovered backend needs fresh company/coverage reads even when the
    // app stayed in live mode throughout the outage.
    queryKey: [...key, runtime.data?.mode, runtime.data?.is_synthetic, runtime.data?.availability],
    queryFn: async ({ signal }) => {
      const result = await api<T>(path, { signal });
      if (result && typeof result === "object" && "is_synthetic" in result && result.is_synthetic !== runtime.data?.is_synthetic) {
        throw new Error("Data mode changed. Refresh the workspace to reload its sources.");
      }
      return result;
    },
    staleTime, refetchInterval, enabled: enabled && Boolean(runtime.data) && !runtime.isError, retry: false,
  });
  const isError = runtime.isError || query.isError;
  // A failed refresh must not leave an old quote or filing number on screen.
  return { ...query, data: isError ? undefined : query.data, isError, error: runtime.error ?? query.error, isLoading: runtime.isLoading || query.isLoading };
}

export const useSymbols = (enabled = true) =>
  useModeQuery<SymbolRow[]>(["symbols"], paths.symbols, 24 * 3600 * SECOND, enabled);

export const useIngested = () =>
  useModeQuery<string[]>(["ingested"], paths.ingested, 60 * SECOND);

export const useCompany = (ticker: string) =>
  useModeQuery<CompanyOut>(["company", ticker], paths.company(ticker), 60 * SECOND);

/** One company's source coverage (classes and rules of the coverage matrix), server-computed. */
export const useCoverage = (ticker: string, enabled = true) =>
  useModeQuery<CompanyCoverageOut>(["coverage", ticker], paths.coverage(ticker), 300 * SECOND, enabled);

export const useOverview = (ticker: string, enabled: boolean) =>
  useModeQuery<OverviewOut>(["overview", ticker], paths.overview(ticker), 300 * SECOND, enabled);

export const useMetricSeries = (ticker: string, metric: MetricKey, enabled: boolean) =>
  useModeQuery<MetricSeriesOut>(["metrics", ticker, metric], paths.metrics(ticker, metric), 300 * SECOND, enabled);

export const useFilings = (ticker: string) =>
  useModeQuery<FilingsOut>(["filings", ticker], paths.filings(ticker), 120 * SECOND);

export const useFeed = (ticker?: string) =>
  useModeQuery<FilingsOut>(["feed", ticker ?? ""], paths.feed(ticker), 60 * SECOND);

export const useQuote = (ticker: string) =>
  useModeQuery<QuoteOut>(["quote", ticker], paths.quote(ticker), 60 * SECOND, true, 60 * SECOND);

export const useHistory = (ticker: string, range: string) =>
  useModeQuery<HistoryOut>(["history", ticker, range], paths.history(ticker, range), 120 * SECOND);

export const useStats = (ticker: string) =>
  useModeQuery<StatsOut>(["stats", ticker], paths.stats(ticker), 1800 * SECOND);

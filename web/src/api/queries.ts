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

const SECOND = 1000;

export const useRuntime = () =>
  useQuery({ queryKey: ["runtime"], queryFn: () => api<RuntimeOut>(paths.runtime), staleTime: 20 * SECOND, refetchInterval: 60 * SECOND });

export const useSymbols = (enabled = true) =>
  useQuery({ queryKey: ["symbols"], queryFn: () => api<SymbolRow[]>(paths.symbols), staleTime: 24 * 3600 * SECOND, enabled });

export const useIngested = () =>
  useQuery({ queryKey: ["ingested"], queryFn: () => api<string[]>(paths.ingested), staleTime: 60 * SECOND });

export const useCompany = (ticker: string) =>
  useQuery({ queryKey: ["company", ticker], queryFn: () => api<CompanyOut>(paths.company(ticker)), staleTime: 60 * SECOND });

export const useOverview = (ticker: string, enabled: boolean) =>
  useQuery({ queryKey: ["overview", ticker], queryFn: () => api<OverviewOut>(paths.overview(ticker)), staleTime: 300 * SECOND, enabled });

export const useMetricSeries = (ticker: string, metric: MetricKey, enabled: boolean) =>
  useQuery({ queryKey: ["metrics", ticker, metric], queryFn: () => api<MetricSeriesOut>(paths.metrics(ticker, metric)), staleTime: 300 * SECOND, enabled });

export const useFilings = (ticker: string) =>
  useQuery({ queryKey: ["filings", ticker], queryFn: () => api<FilingsOut>(paths.filings(ticker)), staleTime: 120 * SECOND });

export const useFeed = (ticker?: string) =>
  useQuery({ queryKey: ["feed", ticker ?? ""], queryFn: () => api<FilingsOut>(paths.feed(ticker)), staleTime: 60 * SECOND });

export const useQuote = (ticker: string) =>
  useQuery({ queryKey: ["quote", ticker], queryFn: () => api<QuoteOut>(paths.quote(ticker)), staleTime: 60 * SECOND, refetchInterval: 60 * SECOND, retry: false });

export const useHistory = (ticker: string, range: string) =>
  useQuery({ queryKey: ["history", ticker, range], queryFn: () => api<HistoryOut>(paths.history(ticker, range)), staleTime: 120 * SECOND, retry: false });

export const useStats = (ticker: string) =>
  useQuery({ queryKey: ["stats", ticker], queryFn: () => api<StatsOut>(paths.stats(ticker)), staleTime: 1800 * SECOND, retry: false });

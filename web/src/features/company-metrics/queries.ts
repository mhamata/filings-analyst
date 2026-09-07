import { useWorkspaceQuery } from "../documents/queries";
import type { CompanyMetricsOut, ValuationPerformanceOut } from "./models";

export const useCompanyMetricRows = (ticker: string, mode: "quarterly" | "ttm", peers: string[], enabled: boolean) =>
  useWorkspaceQuery<CompanyMetricsOut>(`/api/companies/${encodeURIComponent(ticker)}/metrics?${new URLSearchParams({ mode, peers: peers.join(",") })}`, enabled);

export const useValuationPerformance = (ticker: string, enabled: boolean) =>
  useWorkspaceQuery<ValuationPerformanceOut>(`/api/companies/${encodeURIComponent(ticker)}/valuation-performance`, enabled);

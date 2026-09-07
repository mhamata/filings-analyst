import { useWorkspaceQuery } from "../documents/queries";
import type { CompanyMetricsOut, ValuationPerformanceOut } from "./models";

export const companyMetricPath = (ticker: string, mode: "quarterly" | "ttm", peers: string[]) =>
  `/api/companies/${encodeURIComponent(ticker)}/metrics?${new URLSearchParams({ mode, peers: peers.join(",") })}`;

// Retain the single-batch query for callers that already own a bounded scope.
export const useCompanyMetricRows = (ticker: string, mode: "quarterly" | "ttm", peers: string[], enabled: boolean) =>
  useWorkspaceQuery<CompanyMetricsOut>(companyMetricPath(ticker, mode, peers), enabled);

export const useValuationPerformance = (ticker: string, enabled: boolean) =>
  useWorkspaceQuery<ValuationPerformanceOut>(`/api/companies/${encodeURIComponent(ticker)}/valuation-performance`, enabled);

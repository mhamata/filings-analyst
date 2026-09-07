import { useWorkspaceQuery } from "../documents/queries";
import type { ReportedEarningsOut } from "./models";

export function useReportedEarnings(tickers: string[]) {
  const symbols = [...new Set(tickers)].sort();
  return useWorkspaceQuery<ReportedEarningsOut>(`/api/calendar/earnings/reported?${new URLSearchParams({ tickers: symbols.join(",") })}`, symbols.length > 0);
}

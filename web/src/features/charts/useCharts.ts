import { useWorkspaceQuery } from "../documents/queries";
import type { ChartAdjustment, ChartInterval, ChartOut, ChartRange } from "./models";

export function useCharts(ticker: string, range: ChartRange, interval: ChartInterval, adjustment: ChartAdjustment, enabled = true) {
  const params = new URLSearchParams({ range, interval, adjustment });
  const query = useWorkspaceQuery<ChartOut>(`/api/market/${encodeURIComponent(ticker)}/bars?${params}`, enabled);
  const mismatch = query.data && (query.data.ticker !== ticker || query.data.range !== range || query.data.interval !== interval || query.data.adjustment !== adjustment);
  return { ...query, isError: query.isError || Boolean(mismatch), error: mismatch ? new Error("Chart source does not match the selected company or settings.") : query.error };
}

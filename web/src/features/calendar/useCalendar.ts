import { useQuery } from "@tanstack/react-query";

import { api } from "../../api/client";
import { useRuntime } from "../../api/queries";
import type { CalendarOut } from "./models";
import { useAppStore } from "../../state/store";
import { useCalendarView } from "./viewState";

const DEFAULT_TRACKED = ["AAPL", "MSFT", "NVDA", "GOOGL", "AMZN", "META", "TSLA", "NFLX", "HOOD", "MU", "F"];

export function useCalendar() {
  const runtime = useRuntime();
  const watchlist = useAppStore((state) => state.watchlist);
  const scope = useCalendarView((state) => state.scope);
  const tracked = Array.from(new Set(scope === "all" ? [...watchlist, ...DEFAULT_TRACKED] : watchlist)).slice(0, 20);
  const symbols = runtime.data?.is_synthetic || !tracked.length ? "" : tracked.join(",");
  // A runtime mode change creates a new cache entry; a prior demo response
  // must never be displayed under a live workspace badge.
  const query = useQuery({
    queryKey: ["calendar", runtime.data?.mode, runtime.data?.is_synthetic, symbols],
    queryFn: async () => {
      const result = await api<CalendarOut>(`/api/calendar${symbols ? `?tickers=${encodeURIComponent(symbols)}` : ""}`);
      if (runtime.data && result.is_synthetic !== runtime.data.is_synthetic) {
        throw new Error("Calendar mode changed. Refresh the workspace to reload its data.");
      }
      return result;
    },
    enabled: Boolean(runtime.data) && !runtime.isError,
    staleTime: 60_000,
    refetchInterval: 60_000,
    retry: false,
  });
  return {
    ...query,
    isLoading: runtime.isLoading || query.isLoading,
    isError: runtime.isError || query.isError,
    error: runtime.error ?? query.error,
    refetch: async () => { await runtime.refetch(); await query.refetch(); },
  };
}

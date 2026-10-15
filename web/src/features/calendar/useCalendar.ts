import { useQuery } from "@tanstack/react-query";
import { useEffect } from "react";

import { api } from "../../api/client";
import { useRuntime } from "../../api/queries";
import type { CalendarOut } from "./models";
import { useAppStore } from "../../state/store";
import { useCalendarViewStore } from "./viewState";
import { useCalendarCompanyPage } from "./companySelection";
import { pruneCalendarCompanyAnchors } from "./trackedCompanies";

export function useCalendar() {
  const runtime = useRuntime();
  const watchlist = useAppStore((state) => state.watchlist);
  const store = useCalendarViewStore();
  const runtimeKey = runtime.data ? `${runtime.data.mode}:${runtime.data.is_synthetic}` : "pending";
  const companyPage = useCalendarCompanyPage(runtimeKey);
  const symbols = [...companyPage.symbols].sort().join(",");
  useEffect(() => {
    const view = store.getState();
    // Check every saved group/mode on membership updates. The active page may
    // stay identical while an inactive page's anchor disappears and returns.
    const anchors = pruneCalendarCompanyAnchors(watchlist, view.companyAnchors);
    const changed = runtimeKey !== "pending" && view.companySelectionIdentity !== companyPage.identity;
    if (changed || anchors !== view.companyAnchors) store.setState({ companyAnchors: anchors,
      ...(changed ? { companySelectionIdentity: companyPage.identity, selectedWeek: null, focusEventId: null } : {}) });
  }, [store, runtimeKey, companyPage.identity, watchlist]);
  // A runtime mode change creates a new cache entry; a prior demo response
  // must never be displayed under a live workspace badge.
  const query = useQuery({
    queryKey: ["calendar", runtime.data?.mode, runtime.data?.is_synthetic, runtime.data?.availability, symbols],
    queryFn: async ({ signal }) => {
      const parameters = symbols ? `tickers=${encodeURIComponent(symbols)}` : "include_earnings=false";
      const result = await api<CalendarOut>(`/api/calendar?${parameters}`, { signal });
      if (runtime.data && result.is_synthetic !== runtime.data.is_synthetic) {
        throw new Error("Calendar mode changed. Refresh the workspace to reload its data.");
      }
      if (result.earnings.some((event) => !companyPage.symbols.includes(event.ticker))) {
        throw new Error("The earnings response does not match the selected companies. Retry this selection.");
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
    data: runtime.isError || query.isError ? undefined : query.data,
    runtimeKey, companyPage, runtimeSynthetic: runtime.data?.is_synthetic,
    isLoading: runtime.isLoading || query.isLoading,
    isError: runtime.isError || query.isError,
    error: runtime.error ?? query.error,
    refetch: async () => { await runtime.refetch(); await query.refetch(); },
  };
}

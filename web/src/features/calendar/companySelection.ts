import { useAppStore } from "../../state/store";
import { useCalendarView } from "./viewState";
import { calendarCompanyPage, companyPageKey, CALENDAR_COMPANY_LIMIT, type CalendarCompanyPage } from "./trackedCompanies";

// Only a ticker anchor is stored. Queries retain their own source responses;
// this shared choice keeps schedule, reported history and preview aligned.
export function useCalendarCompanyPage(runtimeKey = "pending"): CalendarCompanyPage {
  const watchlist = useAppStore((state) => state.watchlist);
  const scope = useCalendarView((state) => state.scope);
  const anchors = useCalendarView((state) => state.companyAnchors);
  return calendarCompanyPage(watchlist, scope, runtimeKey, anchors[companyPageKey(runtimeKey, scope)]);
}

export function chooseCalendarCompanyPage(page: CalendarCompanyPage, index: number): void {
  if (!Number.isInteger(index) || index < 0 || index >= page.count) return;
  const anchor = page.pool[index * CALENDAR_COMPANY_LIMIT];
  const current = useCalendarView.getState();
  const selected = calendarCompanyPage(useAppStore.getState().watchlist, page.scope, page.runtimeKey, anchor);
  useCalendarView.setState({ companyAnchors: { ...current.companyAnchors, [companyPageKey(page.runtimeKey, page.scope)]: anchor },
    companySelectionIdentity: selected.identity, selectedWeek: null, focusEventId: null });
}

// CAL and ECO host the existing calendar feature (AGENTS.md scope, A14) so its
// behaviour is preserved: week paging, filters, saved events, ICS download,
// source status, reported history, published readings and filing mentions.
// Each window owns its calendar view state (keyed by window uid, so it
// survives page switches) and shows one calendar kind. Clicking a company
// loads that issuer into the window's link group.
import { useMemo } from "react";

import { CalendarTab } from "../../features/calendar/CalendarTab";
import type { CalendarKind } from "../../features/calendar/models";
import { CalendarViewContext, createCalendarViewStore, type CalendarViewStore } from "../../features/calendar/viewState";
import { useTerminalStore } from "../store";
import { useWindowScope } from "../WindowScope";
import "./waKit";

const viewStores = new Map<string, CalendarViewStore>();

/** The calendar view state of one window (created on first use). */
export function calendarViewStoreFor(uid: string, kind: CalendarKind): CalendarViewStore {
  const existing = viewStores.get(uid);
  if (existing) return existing;
  const created = createCalendarViewStore({ kind });
  viewStores.set(uid, created);
  return created;
}

export function HostedCalendar({ kind }: { kind: CalendarKind }) {
  const { uid } = useWindowScope();
  const store = useMemo(() => calendarViewStoreFor(uid, kind), [uid, kind]);
  const selectCompany = (ticker: string) => { useTerminalStore.getState().loadTicker(ticker, uid); };
  return <div className="wa wa-cal">
    <CalendarViewContext.Provider value={store}>
      <CalendarTab fixedKind={kind} onSelectCompany={selectCompany} errorRole="status" />
    </CalendarViewContext.Provider>
  </div>;
}

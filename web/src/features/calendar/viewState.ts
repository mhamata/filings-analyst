import { create } from "zustand";
import type { CalendarKind } from "./models";

interface CalendarView {
  kind: CalendarKind;
  economicView: "schedule" | "published";
  scope: "watchlist" | "all";
  highOnly: boolean;
  savedOnly: boolean;
  period: "upcoming" | "reported";
  selectedWeek: string | null;
  focusEventId: string | null;
  companyAnchors: Record<string, string>;
  companySelectionIdentity: string | null;
}

export const DEFAULT_CALENDAR_VIEW: CalendarView = {
  kind: "earnings", economicView: "schedule", scope: "watchlist", highOnly: false, savedOnly: false,
  period: "upcoming", selectedWeek: null, focusEventId: null,
  companyAnchors: {}, companySelectionIdentity: null,
};

// Keep the research position when Calendar unmounts to open Ask or Report.
// This is session view state; only explicitly saved event IDs persist to disk.
export const useCalendarView = create<CalendarView>(() => ({ ...DEFAULT_CALENDAR_VIEW }));

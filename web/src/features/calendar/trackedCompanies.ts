const DEFAULT_TRACKED = ["AAPL", "MSFT", "NVDA", "GOOGL", "AMZN", "META", "TSLA", "NFLX", "HOOD", "MU", "F"];
export const CALENDAR_COMPANY_LIMIT = 20;
export type CalendarCompanyScope = "watchlist" | "all";

/** Keep the complete eligible population; only a selected request page is bounded. */
export function calendarCompanyPool(watchlist: string[], scope: CalendarCompanyScope): string[] {
  return Array.from(new Set(scope === "all" ? [...watchlist, ...DEFAULT_TRACKED] : watchlist));
}

export interface CalendarCompanyPage {
  pool: string[]; symbols: string[]; index: number; count: number; start: number;
  runtimeKey: string; scope: CalendarCompanyScope; identity: string;
}
export const companyPageKey = (runtimeKey: string, scope: CalendarCompanyScope) => `${runtimeKey}/${scope}`;

/** Removal invalidates inactive mode/group anchors too, before a re-addition. */
export function pruneCalendarCompanyAnchors(watchlist: string[], anchors: Record<string, string>): Record<string, string> {
  const pools = { watchlist: new Set(calendarCompanyPool(watchlist, "watchlist")), all: new Set(calendarCompanyPool(watchlist, "all")) };
  const retained = Object.entries(anchors).filter(([key, anchor]) => {
    const scope = key.slice(key.lastIndexOf("/") + 1);
    return scope !== "watchlist" && scope !== "all" || pools[scope].has(anchor);
  });
  return retained.length === Object.keys(anchors).length ? anchors : Object.fromEntries(retained);
}

export function calendarCompanyPage(watchlist: string[], scope: CalendarCompanyScope, runtimeKey: string, anchor?: string | null): CalendarCompanyPage {
  const pool = calendarCompanyPool(watchlist, scope);
  // An eligible anchor survives insertions/reordering; a removed anchor starts
  // at the first page instead of keeping an obsolete company selection.
  const index = Math.floor(Math.max(0, anchor ? pool.indexOf(anchor) : 0) / CALENDAR_COMPANY_LIMIT);
  const start = index * CALENDAR_COMPANY_LIMIT;
  const symbols = pool.slice(start, start + CALENDAR_COMPANY_LIMIT);
  return { pool, symbols, index, count: Math.ceil(pool.length / CALENDAR_COMPANY_LIMIT), start, runtimeKey, scope,
    identity: JSON.stringify([runtimeKey, scope, symbols]) };
}

/** Existing callers can request the first page; navigation supplies an anchor. */
export function calendarCompanies(watchlist: string[], scope: CalendarCompanyScope, anchor?: string | null): string[] {
  return calendarCompanyPage(watchlist, scope, "", anchor).symbols;
}

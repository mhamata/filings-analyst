const DEFAULT_TRACKED = ["AAPL", "MSFT", "NVDA", "GOOGL", "AMZN", "META", "TSLA", "NFLX", "HOOD", "MU", "F"];

/** Schedules and reported exhibits cover the same bounded company selection. */
export function calendarCompanies(watchlist: string[], scope: "watchlist" | "all"): string[] {
  return Array.from(new Set(scope === "all" ? [...watchlist, ...DEFAULT_TRACKED] : watchlist)).slice(0, 20);
}

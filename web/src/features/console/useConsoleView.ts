// Console views, recorded for the operator's usage picture. A view counts
// once the symbol has rested in the console for a second (a visitor tabbing
// through the watchlist records the last stop, not every step) and at most
// once per symbol per minute. Demo runtimes record nothing, and a failed
// call is swallowed: the view is telemetry, never a visible feature.
import { useEffect } from "react";

import { recordConsoleView } from "../../api/answers";

export const CONSOLE_VIEW_DEBOUNCE_MS = 1000;
export const CONSOLE_VIEW_REPEAT_MS = 60_000;

// When each symbol was last recorded, for this tab's lifetime.
const lastRecorded = new Map<string, number>();

/** Forget the recorded views (tests). */
export function resetConsoleViews(): void {
  lastRecorded.clear();
}

/** True when the symbol is due: never recorded, or recorded over a minute ago. */
export function consoleViewDue(ticker: string, now: number): boolean {
  const last = lastRecorded.get(ticker);
  return last === undefined || now - last >= CONSOLE_VIEW_REPEAT_MS;
}

export function useConsoleView(ticker: string, enabled: boolean): void {
  useEffect(() => {
    const symbol = ticker.toUpperCase();
    if (!enabled || !symbol) return;
    const timer = setTimeout(() => {
      const now = Date.now();
      if (!consoleViewDue(symbol, now)) return;
      lastRecorded.set(symbol, now);
      recordConsoleView(symbol).catch(() => {
        // Telemetry only: a refused or failed call changes nothing on screen.
      });
    }, CONSOLE_VIEW_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [ticker, enabled]);
}

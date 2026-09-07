// Client state that is the browser's to keep: the console symbol, the
// watchlist, appearance. Conversation and quota state arrive with the answer
// stream in Phase 2; nothing here is evidence.
import { create } from "zustand";
import { persist } from "zustand/middleware";

import type { MetricKey, RangeKey } from "../api/models";

export type Theme = "dark" | "light" | "system";
export type Density = "comfortable" | "compact";

interface AppState {
  ticker: string;
  watchlist: string[];
  theme: Theme;
  density: Density;
  range: RangeKey;
  metric: MetricKey;
  evidenceOpen: boolean;
  setTicker: (ticker: string) => void;
  watch: (ticker: string) => void;
  unwatch: (ticker: string) => void;
  setTheme: (theme: Theme) => void;
  toggleTheme: () => void;
  toggleDensity: () => void;
  setRange: (range: RangeKey) => void;
  setMetric: (metric: MetricKey) => void;
  toggleEvidence: () => void;
}

export const useAppStore = create<AppState>()(
  persist(
    (set, get) => ({
      ticker: "AAPL",
      watchlist: ["AAPL", "MSFT", "NVDA", "HOOD", "TSLA"],
      theme: "dark",
      density: "comfortable",
      range: "1M",
      metric: "revenue",
      evidenceOpen: true,
      setTicker: (ticker) => set({ ticker: ticker.toUpperCase() }),
      watch: (ticker) => {
        const symbol = ticker.toUpperCase();
        if (!get().watchlist.includes(symbol)) set({ watchlist: [...get().watchlist, symbol] });
      },
      unwatch: (ticker) => set({ watchlist: get().watchlist.filter((symbol) => symbol !== ticker) }),
      setTheme: (theme) => set({ theme }),
      toggleTheme: () => set({ theme: resolvedTheme(get().theme) === "dark" ? "light" : "dark" }),
      toggleDensity: () => set({ density: get().density === "compact" ? "comfortable" : "compact" }),
      setRange: (range) => set({ range }),
      setMetric: (metric) => set({ metric }),
      toggleEvidence: () => set({ evidenceOpen: !get().evidenceOpen }),
    }),
    {
      name: "fa-web-v1",
      partialize: (state) => ({
        ticker: state.ticker,
        watchlist: state.watchlist,
        theme: state.theme,
        density: state.density,
        range: state.range,
        metric: state.metric,
      }),
    },
  ),
);

export function resolvedTheme(theme: Theme): "dark" | "light" {
  if (theme !== "system") return theme;
  if (typeof window !== "undefined" && window.matchMedia?.("(prefers-color-scheme: light)").matches) return "light";
  return "dark";
}

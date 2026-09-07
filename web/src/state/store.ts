// Client state that is the browser's to keep: the console symbol, the
// watchlist, appearance and which overlays are open. Conversation state lives
// in state/chat.ts and settings in state/settings.ts; nothing here is evidence.
import { create } from "zustand";
import { persist } from "zustand/middleware";

import type { MetricKey, RangeKey } from "../api/models";
import { RANGE_KEYS } from "../api/models";
import { preferenceFields, preferenceStorage } from "../lib/preferenceStorage";

export type Theme = "dark" | "light" | "system";
export type Density = "comfortable" | "compact";
/** Extend the existing conversation/report workbench as prototype stages land. */
export type WorkTab = "ask" | "search" | "document" | "report" | "calendar" | "financials" | "changes" | "chart" | "grid";

// The demo reset restores these same presentation defaults after review.
export const DEFAULT_WORKSPACE_PREFERENCES = {
  ticker: "AAPL", watchlist: ["AAPL", "MSFT", "NVDA", "HOOD", "TSLA"],
  theme: "dark" as Theme, density: "comfortable" as Density, range: "1M" as RangeKey, metric: "revenue" as MetricKey,
};

interface AppState {
  ticker: string;
  watchlist: string[];
  theme: Theme;
  density: Density;
  range: RangeKey;
  metric: MetricKey;
  evidenceOpen: boolean;
  evidenceExpanded: boolean;
  settingsOpen: boolean;
  helpOpen: boolean;
  workTab: WorkTab;
  setTicker: (ticker: string) => void;
  watch: (ticker: string) => void;
  unwatch: (ticker: string) => void;
  setTheme: (theme: Theme) => void;
  toggleTheme: () => void;
  setDensity: (density: Density) => void;
  toggleDensity: () => void;
  setRange: (range: RangeKey) => void;
  setMetric: (metric: MetricKey) => void;
  toggleEvidence: () => void;
  setEvidenceOpen: (open: boolean) => void;
  setEvidenceExpanded: (expanded: boolean) => void;
  setSettingsOpen: (open: boolean) => void;
  toggleSettings: () => void;
  setHelpOpen: (open: boolean) => void;
  toggleHelp: () => void;
  setWorkTab: (tab: WorkTab) => void;
}

type WorkspacePreferences = Pick<AppState, "ticker" | "watchlist" | "theme" | "density" | "range" | "metric">;
const symbol = (value: unknown) => typeof value === "string" && /^[A-Z0-9][A-Z0-9.-]{0,11}$/.test(value);
const workspaceStorage = preferenceStorage<WorkspacePreferences>("fa-web-v1", DEFAULT_WORKSPACE_PREFERENCES,
  (value): value is Partial<WorkspacePreferences> => preferenceFields(value, {
    ticker: symbol, watchlist: (entry) => Array.isArray(entry) && entry.every(symbol),
    theme: (entry) => typeof entry === "string" && ["dark", "light", "system"].includes(entry),
    density: (entry) => typeof entry === "string" && ["comfortable", "compact"].includes(entry),
    range: (entry) => RANGE_KEYS.includes(entry as RangeKey),
    metric: (entry) => typeof entry === "string" && ["revenue", "net_income", "eps", "gross_margin"].includes(entry),
  }));

/** Called only by a confirmed demo reset, after updating the visible choices. */
export function saveDefaultWorkspacePreferences(): void {
  workspaceStorage.saveExplicit({ ...DEFAULT_WORKSPACE_PREFERENCES, watchlist: [...DEFAULT_WORKSPACE_PREFERENCES.watchlist] });
}

export const useAppStore = create<AppState>()(
  persist(
    (set, get) => ({
      ...DEFAULT_WORKSPACE_PREFERENCES,
      evidenceOpen: true,
      evidenceExpanded: false,
      settingsOpen: false,
      helpOpen: false,
      workTab: "ask",
      setTicker: (ticker) => set({ ticker: ticker.toUpperCase() }),
      watch: (ticker) => {
        const symbol = ticker.toUpperCase();
        if (!get().watchlist.includes(symbol)) set({ watchlist: [...get().watchlist, symbol] });
      },
      unwatch: (ticker) => set({ watchlist: get().watchlist.filter((symbol) => symbol !== ticker) }),
      setTheme: (theme) => set({ theme }),
      toggleTheme: () => set({ theme: resolvedTheme(get().theme) === "dark" ? "light" : "dark" }),
      setDensity: (density) => set({ density }),
      toggleDensity: () => set({ density: get().density === "compact" ? "comfortable" : "compact" }),
      setRange: (range) => set({ range }),
      setMetric: (metric) => set({ metric }),
      toggleEvidence: () => set({ evidenceOpen: !get().evidenceOpen, evidenceExpanded: false }),
      setEvidenceOpen: (open) => set({ evidenceOpen: open, ...(!open ? { evidenceExpanded: false } : {}) }),
      setEvidenceExpanded: (expanded) => set({ evidenceExpanded: expanded, evidenceOpen: true }),
      setSettingsOpen: (open) => set({ settingsOpen: open }),
      toggleSettings: () => set({ settingsOpen: !get().settingsOpen }),
      setHelpOpen: (open) => set({ helpOpen: open }),
      toggleHelp: () => set({ helpOpen: !get().helpOpen }),
      // An explicit workbench destination restores that pane, including opening
      // an exact source while the company or research pane is expanded.
      setWorkTab: (tab) => set({ workTab: tab, evidenceExpanded: false }),
    }),
    {
      name: "fa-web-v1",
      storage: workspaceStorage,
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

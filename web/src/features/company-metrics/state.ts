import { create } from "zustand";

type MetricsView = "metrics" | "valuation" | "performance";
type MetricMode = "quarterly" | "ttm";

export const useCompanyMetricsState = create<{
  view: MetricsView;
  mode: MetricMode;
  setView: (view: MetricsView) => void;
  setMode: (mode: MetricMode) => void;
}>((set) => ({ view: "metrics", mode: "quarterly", setView: (view) => set({ view }), setMode: (mode) => set({ mode }) }));

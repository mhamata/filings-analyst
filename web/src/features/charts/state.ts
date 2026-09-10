import { create } from "zustand";
import type { ChartAdjustment, ChartInterval, ChartRange, ChartStyle, Indicator } from "./models";

interface ChartSettings {
  range: ChartRange; interval: ChartInterval; adjustment: ChartAdjustment; style: ChartStyle;
  indicators: Indicator[]; crosshair: boolean; logarithmic: boolean; peer: string;
  markerTypes: ("K" | "Q" | "E" | "4")[];
  insiderTransactions: boolean;
}
export const DEFAULT_CHART_SETTINGS: ChartSettings = {
  range: "6M", interval: "1d", adjustment: "splits", style: "candles",
  indicators: ["volume"], crosshair: true, logarithmic: false, peer: "", markerTypes: ["K", "Q", "E", "4"],
  insiderTransactions: false,
};
// Retain chart controls when the user opens a filing and returns to this workspace.
export const useChartSettings = create<ChartSettings>()(() => DEFAULT_CHART_SETTINGS);

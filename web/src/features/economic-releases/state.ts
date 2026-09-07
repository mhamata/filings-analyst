import { create } from "zustand";
import type { ReleaseFamily } from "./models";

// Release selections survive switching between the calendar and filing research.
export const useEconomicReleaseState = create<{ family: ReleaseFamily; selected: Partial<Record<ReleaseFamily, string>> }>()(() => ({ family: "gdp", selected: {} }));

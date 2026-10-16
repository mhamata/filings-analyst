// Public market-data endpoints (/api/macro/...) for the GC, ECST, FXC, COT
// and NRG windows. Every payload carries one provenance block; a publisher outage is
// a 200 with an unavailable or stale state, never a thrown error. The data
// mode is part of each key so a demo sample never survives into live mode.
import { useQuery } from "@tanstack/react-query";

import { api } from "./client";
import { useRuntime } from "./queries";
import type { components } from "./types";

type Schemas = components["schemas"];
export type Provenance = Schemas["Provenance"];
export type SourceRef = Schemas["SourceRef"];
export type SeriesOut = Schemas["SeriesOut"];
export type MarketRange = SeriesOut["range"];
export type CurveOut = Schemas["CurveOut"];
export type TenorRow = Schemas["TenorRow"];
export type SpreadRow = Schemas["SpreadRow"];
export type AuctionsOut = Schemas["AuctionsOut"];
export type RatesOut = Schemas["RatesOut"];
export type RateTile = Schemas["RateTile"];
export type FxOut = Schemas["FxOut"];
export type FxCell = Schemas["FxCell"];
export type CotOut = Schemas["CotOut"];
export type CotRow = Schemas["CotRow"];
export type EnergyOut = Schemas["EnergyOut"];
export type EnergyRow = Schemas["EnergyRow"];
export type BandSeriesOut = Schemas["BandSeriesOut"];

const MINUTE = 60_000;

export const macroPaths = {
  curve: "/api/macro/treasury/curve",
  auctions: "/api/macro/treasury/auctions",
  treasuryHistory: (series: string, range: MarketRange) =>
    `/api/macro/treasury/history/${encodeURIComponent(series)}?range=${range}`,
  rates: "/api/macro/rates",
  rateHistory: (tile: string, range: MarketRange) => `/api/macro/rates/${encodeURIComponent(tile)}/history?range=${range}`,
  fx: "/api/macro/fx",
  fxHistory: (base: string, quote: string, range: MarketRange) =>
    `/api/macro/fx/history?base=${encodeURIComponent(base)}&quote=${encodeURIComponent(quote)}&range=${range}`,
  cot: (group: string) => `/api/macro/cot?group=${encodeURIComponent(group)}`,
  cotHistory: (contract: string, range: MarketRange) =>
    `/api/macro/cot/history?contract=${encodeURIComponent(contract)}&range=${range}`,
  energy: "/api/macro/energy",
  energyHistory: (series: string, range: MarketRange) =>
    `/api/macro/energy/history?series=${encodeURIComponent(series)}&range=${range}`,
};

function useMacro<T>(key: readonly string[], path: string | null, staleMinutes: number) {
  const runtime = useRuntime();
  return useQuery({
    queryKey: ["macro", ...key, runtime.data?.mode],
    queryFn: ({ signal }) => api<T>(path ?? "", { signal }),
    enabled: path !== null && Boolean(runtime.data),
    staleTime: staleMinutes * MINUTE,
    refetchInterval: 15 * MINUTE,
    retry: false,
  });
}

export const useTreasuryCurve = () => useMacro<CurveOut>(["curve"], macroPaths.curve, 5);
export const useTreasuryAuctions = (enabled: boolean) =>
  useMacro<AuctionsOut>(["auctions"], enabled ? macroPaths.auctions : null, 10);
export const useTreasuryHistory = (series: string | null, range: MarketRange) =>
  useMacro<SeriesOut>(["treasury-history", series ?? "", range], series ? macroPaths.treasuryHistory(series, range) : null, 10);
export const useRates = () => useMacro<RatesOut>(["rates"], macroPaths.rates, 5);
export const useRateHistory = (tile: string | null, range: MarketRange) =>
  useMacro<SeriesOut>(["rate-history", tile ?? "", range], tile ? macroPaths.rateHistory(tile, range) : null, 10);
export const useFx = () => useMacro<FxOut>(["fx"], macroPaths.fx, 5);
export const useFxHistory = (pair: readonly [string, string] | null, range: MarketRange) =>
  useMacro<SeriesOut>(["fx-history", pair?.[0] ?? "", pair?.[1] ?? "", range],
    pair ? macroPaths.fxHistory(pair[0], pair[1], range) : null, 10);
// COT and NRG publish weekly; their windows re-read at the 15-minute interval
// but treat an answer as fresh for 10 minutes.
export const useCot = (group: string) => useMacro<CotOut>(["cot", group], macroPaths.cot(group), 10);
export const useCotHistory = (contract: string | null, range: MarketRange) =>
  useMacro<SeriesOut>(["cot-history", contract ?? "", range], contract ? macroPaths.cotHistory(contract, range) : null, 10);
export const useEnergy = () => useMacro<EnergyOut>(["energy"], macroPaths.energy, 10);
export const useEnergyHistory = (series: string | null, range: MarketRange) =>
  useMacro<BandSeriesOut>(["energy-history", series ?? "", range], series ? macroPaths.energyHistory(series, range) : null, 10);

export const CHART_RANGES = ["1D", "5D", "1M", "3M", "6M", "YTD", "1Y", "5Y", "MAX"] as const;
export type ChartRange = typeof CHART_RANGES[number];
export type ChartInterval = "5m" | "30m" | "1d" | "1wk" | "1mo";
export type ChartAdjustment = "splits" | "splits_and_dividends";
export type ChartStyle = "candles" | "ohlc" | "line" | "area" | "baseline";
export type Indicator = "sma20" | "sma50" | "sma200" | "ema21" | "bollinger" | "vwap" | "volume" | "rsi" | "macd";
export interface PriceBar {
  timestamp: string; session_date: string;
  open: number; high: number; low: number; close: number; volume: number | null;
}
export interface ChartMarker {
  id: string; accession: string; filing_date: string; form: string;
  label: "K" | "Q" | "E" | "4"; title: string; source_url: string | null; can_read: boolean;
}
export interface ChartOut {
  ticker: string; range: ChartRange; interval: ChartInterval; adjustment: ChartAdjustment; adjustment_note: string;
  bars: PriceBar[]; currency: string | null; exchange_timezone: string | null;
  source: string; source_url: string | null; as_of: string | null; retrieved_at: string;
  price_window_end?: string | null;
  availability: "healthy" | "degraded" | "unavailable"; is_synthetic: boolean; message: string;
  discarded_rows: number; markers: ChartMarker[]; marker_message: string;
}
export const INDICATOR_LABELS: Record<Indicator, string> = {
  sma20: "SMA 20", sma50: "SMA 50", sma200: "SMA 200", ema21: "EMA 21",
  bollinger: "Bollinger 20 ±2σ", vwap: "Session VWAP", volume: "Volume + SMA 20", rsi: "RSI 14", macd: "MACD 12/26/9",
};
export function intervalsFor(range: ChartRange): ChartInterval[] {
  return range === "1D" || range === "5D" ? ["5m", "30m"] : range === "MAX" ? ["1wk", "1mo"] : ["1d", "1wk", "1mo"];
}
export function defaultInterval(range: ChartRange): ChartInterval {
  return range === "1D" ? "5m" : range === "5D" ? "30m" : range === "5Y" ? "1wk" : range === "MAX" ? "1mo" : "1d";
}
export const validTicker = (value: string) => /^[A-Z0-9][A-Z0-9.\-]{0,11}$/.test(value);
export const isIntraday = (interval: ChartInterval) => interval === "5m" || interval === "30m";
export function safeSource(url: string | null): string | undefined {
  if (!url) return undefined;
  try { const parsed = new URL(url); return parsed.protocol === "https:" && !parsed.username && !parsed.password ? parsed.href : undefined; }
  catch { return undefined; }
}

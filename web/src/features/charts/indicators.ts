import type { PriceBar } from "./models";

export type Series = (number | null)[];
const finite = (value: number | null | undefined): value is number => typeof value === "number" && Number.isFinite(value);

/** A missing observation breaks the window; it never becomes an invented zero. */
export function sma(values: Series, period: number): Series {
  if (!Number.isInteger(period) || period < 1) throw new Error("Positive whole period required");
  let sum = 0, missing = 0;
  return values.map((value, index) => {
    if (finite(value)) sum += value; else missing++;
    if (index >= period) { const previous = values[index - period]; if (finite(previous)) sum -= previous; else missing--; }
    return index >= period - 1 && !missing ? sum / period : null;
  });
}

/** First-price EMA seed follows the recovered prototype; each gap restarts warm-up. */
export function ema(values: Series, period: number): Series {
  if (!Number.isInteger(period) || period < 1) throw new Error("Positive whole period required");
  const alpha = 2 / (period + 1);
  let previous: number | null = null, count = 0;
  return values.map((value) => {
    if (!finite(value)) { previous = null; count = 0; return null; }
    previous = previous === null ? value : alpha * value + (1 - alpha) * previous;
    count++;
    return count >= period ? previous : null;
  });
}

export function bollinger(values: number[], period = 20, deviations = 2) {
  const middle = sma(values, period);
  const spread = middle.map((mean, index) => mean === null ? null : Math.sqrt(
    values.slice(index - period + 1, index + 1).reduce((sum, value) => sum + (value - mean) ** 2, 0) / period,
  ) * deviations);
  return { middle, upper: middle.map((value, index) => value === null ? null : value + spread[index]!),
    lower: middle.map((value, index) => value === null ? null : value - spread[index]!) };
}

/** RSI uses N initial changes and Wilder smoothing thereafter. Flat windows are 50. */
export function rsi(values: number[], period = 14): Series {
  if (!Number.isInteger(period) || period < 1) throw new Error("Positive whole period required");
  let gain = 0, loss = 0;
  return values.map((value, index) => {
    if (!index) return null;
    const change = value - values[index - 1];
    if (index <= period) { gain += Math.max(change, 0) / period; loss += Math.max(-change, 0) / period; }
    else { gain = (gain * (period - 1) + Math.max(change, 0)) / period; loss = (loss * (period - 1) + Math.max(-change, 0)) / period; }
    if (index < period) return null;
    return !gain && !loss ? 50 : !loss ? 100 : 100 - 100 / (1 + gain / loss);
  });
}

export function macd(values: number[]) {
  const fast = ema(values, 12), slow = ema(values, 26);
  const line = fast.map((value, index) => value === null || slow[index] === null ? null : value - slow[index]!);
  // Signal warm-up starts at the first valid MACD, not at fabricated zeroes.
  const signal = ema(line, 9);
  return { line, signal, histogram: line.map((value, index) => value === null || signal[index] === null ? null : value - signal[index]!) };
}

/** Missing volume invalidates the rest of its session, because its weight is unknown. */
export function sessionVwap(bars: PriceBar[]): Series {
  let date = "", weighted = 0, volume = 0, missing = false;
  return bars.map((bar) => {
    if (date !== bar.session_date) { date = bar.session_date; weighted = 0; volume = 0; missing = false; }
    if (bar.volume === null || !Number.isFinite(bar.volume) || bar.volume < 0) missing = true;
    else { weighted += (bar.high + bar.low + bar.close) / 3 * bar.volume; volume += bar.volume; }
    return missing || volume <= 0 ? null : weighted / volume;
  });
}

/** Normalize independent currencies at the first shared timestamp; never pair by array position. */
export function comparePrices(bars: PriceBar[], peer: PriceBar[]) {
  const other = new Map(peer.map((bar) => [bar.timestamp, bar.close]));
  const start = bars.findIndex((bar) => other.has(bar.timestamp) && bar.close > 0 && other.get(bar.timestamp)! > 0);
  const primary: Series = bars.map(() => null), comparison: Series = bars.map(() => null);
  if (start < 0) return { primary, comparison, start: null };
  const base = bars[start].close, otherBase = other.get(bars[start].timestamp)!;
  bars.forEach((bar, index) => {
    const value = other.get(bar.timestamp);
    if (index >= start && value !== undefined) { primary[index] = (bar.close / base - 1) * 100; comparison[index] = (value / otherBase - 1) * 100; }
  });
  return { primary, comparison, start: bars[start].timestamp };
}

export const canUseLog = (values: Series) => values.every((value) => value === null || finite(value) && value > 0);

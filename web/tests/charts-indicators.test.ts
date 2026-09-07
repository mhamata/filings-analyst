import { describe, expect, it } from "vitest";
import { bollinger, canUseLog, comparePrices, ema, macd, rsi, sessionVwap, sma } from "../src/features/charts/indicators";
import type { PriceBar } from "../src/features/charts/models";

const bar = (date: string, close: number, volume: number | null = 100, minute = "30"): PriceBar => ({ timestamp: `${date}T13:${minute}:00Z`, session_date: date, open: close, high: close + 1, low: close - 1, close, volume });

describe("chart moving averages and bands", () => {
  it("waits for a full rolling SMA window and preserves gaps", () => {
    expect(sma([1, 2, 3, 4, null, 6, 7, 8], 3)).toEqual([null, null, 2, 3, null, null, null, 7]);
  });
  it("seeds EMA at the first close and suppresses the first N minus one bars", () => {
    expect(ema([1, 2, 3, 4], 3)).toEqual([null, null, 2.25, 3.125]);
  });
  it("restarts EMA warm-up after a missing input", () => {
    expect(ema([1, 2, 3, null, 10, 11, 12], 3)).toEqual([null, null, 2.25, null, null, null, 11.25]);
  });
  it("uses population standard deviation for Bollinger bands", () => {
    const bands = bollinger([1, 2, 3], 3);
    expect(bands.upper[2]).toBeCloseTo(2 + 2 * Math.sqrt(2 / 3), 10);
  });
  it("keeps Bollinger bands missing during warm-up", () => {
    expect(bollinger([1, 2], 3)).toEqual({ lower: [null, null], middle: [null, null], upper: [null, null] });
  });
});

describe("chart momentum", () => {
  it("matches Wilder's initial RSI after fourteen price changes", () => {
    const close = [44.34, 44.09, 44.15, 43.61, 44.33, 44.83, 45.10, 45.42, 45.84, 46.08, 45.89, 46.03, 45.61, 46.28, 46.28, 46];
    expect(rsi(close)[14]).toBeCloseTo(70.464135, 5);
  });
  it("applies Wilder smoothing after the initial RSI window", () => {
    const close = [44.34, 44.09, 44.15, 43.61, 44.33, 44.83, 45.10, 45.42, 45.84, 46.08, 45.89, 46.03, 45.61, 46.28, 46.28, 46];
    expect(rsi(close)[15]).toBeCloseTo(66.249619, 5);
  });
  it.each([[Array(15).fill(10), 50], [Array.from({ length: 15 }, (_, index) => index), 100], [Array.from({ length: 15 }, (_, index) => 20 - index), 0]])("handles flat, rising and falling RSI without division errors", (values, expected) => {
    expect(rsi(values as number[]).at(-1)).toBe(expected);
  });
  it("does not produce RSI before fourteen changes", () => {
    expect(rsi(Array.from({ length: 14 }, (_, index) => index))).toEqual(Array(14).fill(null));
  });
  it("waits for nine valid MACD observations before publishing the signal", () => {
    const result = macd(Array.from({ length: 34 }, (_, index) => index + 1));
    expect([result.line.findIndex((value) => value !== null), result.signal.findIndex((value) => value !== null), result.histogram.findIndex((value) => value !== null)]).toEqual([25, 33, 33]);
  });
  it("matches the closed-form EMA difference for a linear price sequence", () => {
    const result = macd(Array.from({ length: 40 }, (_, index) => index + 1));
    const expected = (40 - 5.5 * (1 - (11 / 13) ** 39)) - (40 - 12.5 * (1 - (25 / 27) ** 39));
    expect(result.line[39]).toBeCloseTo(expected, 10);
  });
  it("never injects synthetic zeroes into the MACD signal warm-up", () => {
    const result = macd(Array.from({ length: 34 }, (_, index) => index + 1));
    const valid = result.line.slice(25) as number[];
    const expected = valid[0] * .8 ** 8 + valid.slice(1).reduce((sum, value, index) => sum + .2 * value * .8 ** (7 - index), 0);
    expect(result.signal[33]).toBeCloseTo(expected, 10);
  });
});

describe("chart session volume and comparison alignment", () => {
  it("weights VWAP by volume and resets at the next exchange session", () => {
    expect(sessionVwap([bar("2026-09-03", 10, 100), bar("2026-09-03", 20, 300, "35"), bar("2026-09-04", 50, 100)])).toEqual([10, 17.5, 50]);
  });
  it("marks the rest of a session unknown after missing volume and recovers the next session", () => {
    expect(sessionVwap([bar("2026-09-03", 10), bar("2026-09-03", 20, null, "35"), bar("2026-09-03", 30, 100, "40"), bar("2026-09-04", 50)])).toEqual([10, null, null, 50]);
  });
  it("does not divide by zero volume", () => {
    expect(sessionVwap([bar("2026-09-03", 10, 0)])).toEqual([null]);
  });
  it("normalizes comparison currencies on shared timestamps without filling missing sessions", () => {
    const comparison = comparePrices([bar("2026-09-01", 80), bar("2026-09-02", 100), bar("2026-09-03", 110), bar("2026-09-04", 120)], [bar("2026-09-02", 2000), bar("2026-09-04", 2100)]);
    expect(comparison.comparison.map((value) => value === null ? null : Math.round(value))).toEqual([null, 0, null, 5]);
  });
  it("leaves a comparison unavailable without a shared timestamp", () => {
    expect(comparePrices([bar("2026-09-03", 100)], [bar("2026-09-04", 100)]).start).toBeNull();
  });
  it.each([[0, false], [-1, false], [Number.NaN, false], [1, true]])("allows a logarithmic price axis only for finite positive values", (value, expected) => {
    expect(canUseLog([null, value])).toBe(expected);
  });
});

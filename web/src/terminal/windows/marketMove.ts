// The close-to-close price move around an earnings release, read from daily
// bars. This is a market fact, not a financial value: the result always
// carries the two bar dates and closes it came from so the reader can check
// it. It is computed only when a source states the release session.
import type { PriceBar } from "../../features/charts/models";
import type { ReleaseSession } from "./eventState";

export interface BarClose { date: string; close: number }
export type MoveResult =
  | { ok: true; base: BarClose; reaction: BarClose; change: number }
  | { ok: false; reason: string };

/**
 * After close: release-day close → next session's close.
 * Before open: previous session's close → release-day close.
 * `today` (New York date) marks a reaction session that may still be trading.
 */
export function releaseMove(bars: readonly PriceBar[], releaseDate: string, session: ReleaseSession | null, today: string): MoveResult {
  if (session !== "Before open" && session !== "After close") {
    return { ok: false, reason: "Release time not stated in the sources, so the reaction session cannot be chosen." };
  }
  const closes = bars
    .filter((bar) => Number.isFinite(bar.close) && bar.close > 0)
    .map((bar) => ({ date: bar.session_date, close: bar.close }))
    .sort((a, b) => a.date.localeCompare(b.date));
  const releaseIndex = closes.findIndex((bar) => bar.date === releaseDate);
  let base: BarClose | undefined;
  let reaction: BarClose | undefined;
  if (session === "After close") {
    base = closes[releaseIndex];
    reaction = releaseIndex >= 0 ? closes[releaseIndex + 1] : undefined;
  } else {
    reaction = closes[releaseIndex];
    base = releaseIndex > 0 ? closes[releaseIndex - 1] : undefined;
  }
  if (!base || !reaction) return { ok: false, reason: "The daily bars do not cover both sessions around this release." };
  if (reaction.date >= today) return { ok: false, reason: `The reaction session (${reaction.date}) has not closed yet.` };
  return { ok: true, base, reaction, change: reaction.close / base.close - 1 };
}

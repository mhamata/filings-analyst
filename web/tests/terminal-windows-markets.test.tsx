// Market windows (GC, ECST, FXC) on recorded /api/macro shapes: numbers
// first, the one-line unavailable and stale states, the footer with its
// publishers and notices, and the keyboard flow (arrows, Enter, range keys).
import { cleanup, fireEvent, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import curveFixture from "./fixtures/markets/curve.json";
import auctionsFixture from "./fixtures/markets/auctions.json";
import ratesFixture from "./fixtures/markets/rates.json";
import fxFixture from "./fixtures/markets/fx.json";
import treasuryHistoryFixture from "./fixtures/markets/treasury-history-10Y-1M.json";
import rateHistoryFixture from "./fixtures/markets/rate-history-cpi-1Y.json";
import fxHistoryFixture from "./fixtures/markets/fx-history-EURUSD-1M.json";

type Answer = { data?: unknown; isLoading?: boolean; isError?: boolean; error?: Error };
const { answers, calls, answer } = vi.hoisted(() => {
  const answers: Record<string, Answer> = {};
  const calls: Record<string, unknown[][]> = {};
  const answer = (name: string) => (...args: unknown[]) => {
    (calls[name] ??= []).push(args);
    const state = answers[name] ?? { isLoading: true };
    return { data: state.data, isLoading: state.isLoading ?? false, isError: state.isError ?? false, error: state.error ?? null, refetch: () => undefined };
  };
  return { answers, calls, answer };
});
vi.mock("../src/api/markets", () => ({
  useTreasuryCurve: answer("curve"), useTreasuryAuctions: answer("auctions"), useTreasuryHistory: answer("treasuryHistory"),
  useRates: answer("rates"), useRateHistory: answer("rateHistory"), useFx: answer("fx"), useFxHistory: answer("fxHistory"),
}));

import { ECSTWindow } from "../src/terminal/windows/ECST";
import { FXCWindow, fxRate } from "../src/terminal/windows/FXC";
import { GCWindow } from "../src/terminal/windows/GC";
import { renderWindow } from "./terminal-windows-b.harness";

const live = <T extends { provenance: Record<string, unknown> }>(fixture: T, patch: Record<string, unknown> = {}): T =>
  ({ ...structuredClone(fixture), provenance: { ...structuredClone(fixture.provenance), is_synthetic: false, message: "", ...patch } });

beforeEach(() => {
  for (const key of Object.keys(answers)) delete answers[key];
  for (const key of Object.keys(calls)) delete calls[key];
  answers.curve = { data: live(curveFixture) };
  answers.auctions = { data: live(auctionsFixture) };
  answers.treasuryHistory = { data: live(treasuryHistoryFixture) };
  answers.rates = { data: live(ratesFixture) };
  answers.rateHistory = { data: live(rateHistoryFixture) };
  answers.fx = { data: live(fxFixture) };
  answers.fxHistory = { data: live(fxHistoryFixture) };
});
afterEach(() => cleanup());

const gc = (st = {}) => renderWindow(GCWindow, { fn: "GC", global: true, st });
const rowFor = (name: string) => screen.getAllByRole("row").find((row) => within(row).queryAllByRole("cell")[0]?.textContent === name)!;

describe("GC · Treasury curve", () => {
  it("shows each tenor's yield and its 1D, 1W and 1M changes in bp", () => {
    gc();
    const cells = within(rowFor("10Y")).getAllByRole("cell").map((cell) => cell.textContent);
    expect(cells).toEqual(["10Y", "5.10", "−9", "−12", "+10"]);
  });

  it("puts the 2s10s and 3m10y spreads in bp on the toolbar and in the table", () => {
    gc();
    expect(within(rowFor("2s10s")).getAllByRole("cell")[1].textContent).toBe("33");
    expect(document.querySelector(".wm-chips")!.textContent).toContain("2s10s 33");
  });

  it("names the comparison dates and the source on one footer line", () => {
    gc();
    const footer = document.querySelector(".wm-foot")!;
    expect(footer.textContent).toContain("as of 2026-10-15");
    expect(footer.textContent).toContain("vs 1W 2026-10-08, 1M 2026-09-15, 1Y 2025-10-15");
    expect(within(footer as HTMLElement).getAllByRole("link", { name: /U\.S\. Treasury/ })[0].getAttribute("href")).toContain("home.treasury.gov");
  });

  it("moves through rows with the arrow keys and charts the focused tenor on Enter", () => {
    gc();
    const first = rowFor("1M");
    first.focus();
    fireEvent.keyDown(first, { key: "ArrowDown" });
    expect(document.activeElement).toBe(rowFor("1.5M"));
    fireEvent.keyDown(document.activeElement!, { key: "Enter" });
    expect(rowFor("1.5M").getAttribute("aria-selected")).toBe("true");
    expect(calls.treasuryHistory.at(-1)).toEqual(["1.5M", "1Y"]);
  });

  it("switches the history range with a single key", () => {
    gc({ sel: "10Y" });
    fireEvent.keyDown(rowFor("10Y"), { key: "5" });
    expect(screen.getByRole("button", { name: "5Y" }).getAttribute("aria-pressed")).toBe("true");
    expect(calls.treasuryHistory.at(-1)).toEqual(["10Y", "5Y"]);
  });

  it("shows one unavailable line and no numbers when the feed is withdrawn", () => {
    answers.curve = { data: { curves: [], tenors: [], spreads: [], provenance: { ...live(curveFixture).provenance, as_of: null,
      availability: "unavailable", last_good: "2026-10-15", message: "Treasury feed unavailable · last good 2026-10-15" } } };
    gc();
    expect(screen.getByRole("status").textContent).toBe("Treasury feed unavailable · last good 2026-10-15");
    expect(screen.queryByRole("grid")).toBeNull();
  });

  it("labels a stale read in amber and keeps its dated numbers", () => {
    answers.curve = { data: live(curveFixture, { stale: true, availability: "degraded", message: "Stale · Treasury feed unavailable · last good 2026-10-15" }) };
    gc();
    expect(screen.getByText(/^Stale · Treasury feed unavailable/).className).toContain("wm-warn");
    expect(rowFor("10Y")).toBeTruthy();
  });

  it("lists auctions with the rate kind for bills", () => {
    gc({ tab: "auctions" });
    const bill = screen.getAllByRole("row").find((row) => row.textContent?.includes("Bill"))!;
    expect(within(bill).getByText("inv")).toBeTruthy();
    expect(document.querySelector(".wm-foot")!.textContent).toContain("% · ratio · $B");
  });

  it("marks demo samples in the footer", () => {
    answers.curve = { data: curveFixture };
    gc();
    expect(document.querySelector(".wm-foot")!.textContent).toContain("DEMO sample");
  });
});

const ecst = (st = {}) => renderWindow(ECSTWindow, { fn: "ECST", global: true, st });
const tile = (id: string) => document.querySelector<HTMLButtonElement>(`[data-cell="${id}"]`)!;

describe("ECST · rates and macro tiles", () => {
  it("shows nine dated tiles from NY Fed, the Fed Board and BLS", () => {
    ecst();
    expect(document.querySelectorAll(".wm-tile")).toHaveLength(9);
    expect(tile("effr").textContent).toContain("3.88");
    expect(tile("target").textContent).toContain("3.75–4.00");
    expect(tile("cpi").textContent).toContain("Sep 2026");
    expect(tile("payrolls").textContent).toContain("prev +133K");
  });

  it("states the change basis in the tooltip, not in the tile", () => {
    ecst();
    expect(tile("target").title).toContain("move on 2026-09-17");
  });

  it("carries every publisher's required notice in the footer", () => {
    ecst();
    const notices = document.querySelector(".wm-notices")!.textContent!;
    expect(notices).toContain("BLS.gov cannot vouch for the data");
    expect(notices).toContain("subject to the Terms of Use posted at newyorkfed.org");
    expect(notices).toContain("DTCC Solutions LLC");
    expect(notices).not.toMatch(/FRED/);
  });

  it("shows an unavailable tile as one line and does not open it", () => {
    const data = live(ratesFixture);
    const cpi = data.tiles.find((entry) => entry.id === "cpi")!;
    Object.assign(cpi, { value: null, availability: "unavailable", message: "BLS feed unavailable", spark: [], as_of: null });
    answers.rates = { data };
    ecst();
    expect(tile("cpi").textContent).toContain("BLS feed unavailable");
    expect(tile("cpi").getAttribute("aria-disabled")).toBe("true");
    fireEvent.click(tile("cpi"));
    expect(screen.queryByRole("button", { name: "Tiles" })).toBeNull();
  });

  it("opens a tile's chart with Enter-equivalent click and switches range with X", () => {
    ecst();
    fireEvent.click(tile("cpi"));
    expect(screen.getByRole("button", { name: "Tiles" })).toBeTruthy();
    fireEvent.keyDown(screen.getByRole("button", { name: "Tiles" }), { key: "x" });
    expect(screen.getByRole("button", { name: "MAX" }).getAttribute("aria-pressed")).toBe("true");
    expect(calls.rateHistory.at(-1)).toEqual(["cpi", "MAX"]);
  });

  it("moves between tiles with the arrow keys", () => {
    ecst();
    tile("effr").focus();
    fireEvent.keyDown(tile("effr"), { key: "ArrowRight" });
    expect(document.activeElement).toBe(tile("target"));
  });
});

const fxc = (st = {}) => renderWindow(FXCWindow, { fn: "FXC", global: true, st });
const cell = (pair: string) => document.querySelector<HTMLElement>(`[data-cell="${pair}"]`)!;

describe("FXC · FX cross rates", () => {
  it("formats rates to about five significant figures", () => {
    expect(fxRate(157.976)).toBe("157.98");
    expect(fxRate(1.1208)).toBe("1.1208");
    expect(fxRate(0.8922)).toBe("0.8922");
    expect(fxRate(0.00633)).toBe("0.00633");
  });

  it("shows an 8 × 8 grid with a dash on the diagonal", () => {
    fxc();
    expect(document.querySelectorAll("[data-cell]")).toHaveLength(64);
    expect(cell("USDJPY").textContent).toBe("157.98");
    expect(cell("USDUSD").textContent).toBe("—");
  });

  it("switches to the 1D % view with the D key", () => {
    fxc();
    fireEvent.keyDown(cell("EURUSD"), { key: "d" });
    expect(screen.getByRole("button", { name: "1D %" }).getAttribute("aria-pressed")).toBe("true");
    expect(cell("USDEUR").textContent).toBe("−0.12");
  });

  it("charts the pair chosen with arrows and Enter", () => {
    fxc();
    cell("EURUSD").focus();
    fireEvent.keyDown(cell("EURUSD"), { key: "ArrowRight" });
    expect(document.activeElement).toBe(cell("EURJPY"));
    fireEvent.keyDown(document.activeElement!, { key: "Enter" });
    expect(calls.fxHistory.at(-1)).toEqual([["EUR", "JPY"], "1Y"]);
  });

  it("tells paying users the rates are free from the ECB and for information only", () => {
    fxc();
    const footer = document.querySelector(".wm-foot")!.textContent!;
    expect(footer).toContain("free from the ECB · information only");
    expect(document.querySelector(".wm-notices")!.textContent).toContain("published for information purposes only");
  });
});

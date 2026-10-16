// COT and NRG on recorded /api/macro shapes: numbers first, the one-line
// unavailable and stale states, the footer with its publisher, notices and
// release date, and the keyboard flow (arrows, Enter, Back, range keys).
import { cleanup, fireEvent, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import cotFixture from "./fixtures/markets/cot-rates.json";
import cotHistoryFixture from "./fixtures/markets/cot-history-043602-5Y.json";
import energyFixture from "./fixtures/markets/energy.json";
import energyHistoryFixture from "./fixtures/markets/energy-history-crude-1Y.json";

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
  useCot: answer("cot"), useCotHistory: answer("cotHistory"), useEnergy: answer("energy"), useEnergyHistory: answer("energyHistory"),
}));

import { COTWindow, contractsShort } from "../src/terminal/windows/COT";
import { NRGWindow } from "../src/terminal/windows/NRG";
import { renderWindow } from "./terminal-windows-b.harness";

const live = <T extends { provenance: Record<string, unknown> }>(fixture: T, patch: Record<string, unknown> = {}): T =>
  ({ ...structuredClone(fixture), provenance: { ...structuredClone(fixture.provenance), is_synthetic: false, message: "", ...patch } });

beforeEach(() => {
  for (const key of Object.keys(answers)) delete answers[key];
  for (const key of Object.keys(calls)) delete calls[key];
  answers.cot = { data: live(cotFixture) };
  answers.cotHistory = { data: live(cotHistoryFixture) };
  answers.energy = { data: live(energyFixture) };
  answers.energyHistory = { data: live(energyHistoryFixture) };
});
afterEach(() => cleanup());

const rowFor = (name: string) => screen.getAllByRole("row").find((row) => within(row).queryAllByRole("cell")[0]?.textContent === name)!;
const cells = (name: string) => within(rowFor(name)).getAllByRole("cell").map((cell) => cell.textContent);
const footer = () => document.querySelector(".wm-foot")!.textContent!;
const cot = (st = {}) => renderWindow(COTWindow, { fn: "COT", global: true, st });
const nrg = (st = {}) => renderWindow(NRGWindow, { fn: "NRG", global: true, st });

describe("COT · futures positioning", () => {
  it("shows each contract's net and weekly change in thousand contracts with its 3-year percentile", () => {
    cot();
    expect(cells("10Y note")).toEqual(["10Y note", "−896.5", "+4.1", "18"]);
  });

  it("keeps the full numbers and the CFTC market name in the row tooltip", () => {
    cot();
    expect(rowFor("10Y note").title).toBe("UST 10Y NOTE - CHICAGO BOARD OF TRADE · net −896,481 (−15.6% of open interest) · long 686,494 · short 1,582,975 · open interest 5,742,990 · 2026-10-06");
  });

  it("labels the chart axis in thousands, or millions past a million contracts", () => {
    expect([contractsShort(-896_481), contractsShort(-1_163_531), contractsShort(0)]).toEqual(["−896K", "−1.2M", "0K"]);
  });

  it("lists the seven rates contracts", () => {
    cot();
    expect(screen.getAllByRole("row").filter((row) => row.hasAttribute("data-cell"))).toHaveLength(7);
  });

  it("states the percentile method in the column tooltip", () => {
    cot();
    expect(screen.getByRole("columnheader", { name: "3Y %ile" }).title).toContain("at or below this week's net");
  });

  it("asks for the group picked on the segmented control", () => {
    cot();
    fireEvent.click(screen.getByRole("button", { name: "Energy" }));
    expect(calls.cot.at(-1)).toEqual(["energy"]);
  });

  it("charts the contract chosen with arrows and Enter, then Back returns focus to its row", () => {
    cot();
    rowFor("2Y note").focus();
    fireEvent.keyDown(rowFor("2Y note"), { key: "ArrowDown" });
    expect(document.activeElement).toBe(rowFor("5Y note"));
    fireEvent.keyDown(document.activeElement!, { key: "Enter" });
    expect(calls.cotHistory.at(-1)).toEqual(["044601", "5Y"]);
    const back = screen.getByRole("button", { name: "Back to the positions" });
    expect(document.activeElement).toBe(back);
    fireEvent.click(back);
    expect(document.activeElement).toBe(rowFor("5Y note"));
  });

  it("switches the chart range with a single key", () => {
    cot({ contract: "043602" });
    fireEvent.keyDown(screen.getByRole("button", { name: "Back to the positions" }), { key: "y" });
    expect(screen.getByRole("button", { name: "1Y" }).getAttribute("aria-pressed")).toBe("true");
    expect(calls.cotHistory.at(-1)).toEqual(["043602", "1Y"]);
  });

  it("names the CFTC and the trader category on one footer line, with the CFTC credit", () => {
    cot();
    expect(footer()).toContain("CFTC ↗ · as of 2026-10-06 · K contracts · %ile · non-commercial");
    expect(document.querySelector(".wm-notices")!.textContent).toContain("Source: U.S. Commodity Futures Trading Commission, Commitments of Traders.");
  });

  it("shows one unavailable line and no numbers when the feed is withdrawn", () => {
    answers.cot = { data: { ...live(cotFixture), rows: [], report_date: null, provenance: { ...live(cotFixture).provenance, as_of: null,
      availability: "unavailable", last_good: "2026-10-06", message: "CFTC feed unavailable · last good 2026-10-06" } } };
    cot();
    expect(screen.getByRole("status").textContent).toBe("CFTC feed unavailable · last good 2026-10-06");
    expect(screen.queryByRole("grid")).toBeNull();
  });

  it("labels a stale read in amber and keeps its dated numbers", () => {
    answers.cot = { data: live(cotFixture, { stale: true, availability: "degraded", message: "Stale · CFTC feed unavailable · last good 2026-10-06" }) };
    cot();
    expect(screen.getByText(/^Stale · CFTC feed unavailable/).className).toContain("wm-warn");
    expect(rowFor("10Y note")).toBeTruthy();
  });
});

describe("NRG · energy", () => {
  it("shows crude stocks in million barrels with weekly change and gap to the 5-year average", () => {
    nrg();
    expect(cells("Crude ex SPR").slice(0, 4)).toEqual(["Crude ex SPR", "415.6", "−8.6", "−2.7"]);
  });

  it("shows crude production in thousand barrels per day", () => {
    nrg();
    expect(cells("Crude output").slice(0, 4)).toEqual(["Crude output", "13,679", "−300", "+7.5"]);
  });

  it("names each row group's units", () => {
    nrg();
    expect([...document.querySelectorAll(".wm-group")].map((row) => row.textContent)).toEqual(["Stocks, M bbl", "Production, K b/d"]);
  });

  it("describes the week's place in its 5-year range for screen readers", () => {
    nrg();
    expect(within(rowFor("Crude ex SPR")).getByRole("img").getAttribute("aria-label"))
      .toBe("5-year range 2021–2025, same week: low 420.6, average 426.9, high 439.1; this week 415.6");
  });

  it("cites the EIA with the release date", () => {
    nrg();
    expect(footer()).toContain("EIA ↗ · as of 2026-10-09 · M bbl · K b/d · % · released 2026-10-15");
    expect(document.querySelector(".wm-notices")!.textContent).toContain("Source: U.S. Energy Information Administration (Oct 15, 2026).");
  });

  it("shows no spot price while its licence gate is open", () => {
    nrg();
    expect(document.body.textContent).not.toMatch(/WTI|Brent|Henry Hub/);
  });

  it("charts the series against its 5-year band on Enter and switches range with 5", () => {
    nrg();
    rowFor("Crude ex SPR").focus();
    fireEvent.keyDown(rowFor("Crude ex SPR"), { key: "Enter" });
    expect(calls.energyHistory.at(-1)).toEqual(["crude", "1Y"]);
    expect(document.querySelector(".wm-readout")!.textContent).toBe("Crude ex SPR5Y avg5Y high5Y low");
    fireEvent.keyDown(screen.getByRole("button", { name: "Back to the energy table" }), { key: "5" });
    expect(calls.energyHistory.at(-1)).toEqual(["crude", "5Y"]);
  });

  it("flags an EIA answer older than the latest release in amber", () => {
    answers.energy = { data: { ...live(energyFixture, { message: "EIA answer predates its 2026-10-22 release" }), release_date: null } };
    nrg();
    expect(screen.getByText("EIA answer predates its 2026-10-22 release").className).toContain("wm-warn");
    expect(footer()).not.toContain("released");
  });

  it("shows one unavailable line when the EIA cannot be read", () => {
    answers.energy = { data: { week_ending: null, release_date: null, rows: [], provenance: { ...live(energyFixture).provenance, as_of: null,
      availability: "unavailable", message: "EIA feed unavailable" } } };
    nrg();
    expect(screen.getByRole("status").textContent).toBe("EIA feed unavailable");
    expect(screen.queryByRole("grid")).toBeNull();
  });
});

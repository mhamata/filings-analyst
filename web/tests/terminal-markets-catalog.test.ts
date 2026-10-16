// Markets codes and the Macro page: aliases resolve, no new word collides
// with an existing one, and a layout saved before the Macro page existed
// keeps its pages and gains the Macro page with fresh window ids.
import { describe, expect, it } from "vitest";

import { ARGS, COMMAND_WORDS, FUNCTIONS, FUNCTION_CODES, PAGE_DEFS, PAGE_WORDS, resolveFunction } from "../src/terminal/catalog";
import { completePages, createDefaultPages, defaultPrefs, validPages, validTerminalPrefs, type Pages } from "../src/terminal/layout";

const olderPages = (): Partial<Pages> => {
  const { pages } = createDefaultPages();
  const { macro: _dropped, ...rest } = pages;
  return rest;
};

describe("markets codes", () => {
  it("resolves GC, ECST and FXC from their aliases", () => {
    expect([resolveFunction("YC"), resolveFunction("UST"), resolveFunction("RATES"), resolveFunction("FX")]).toEqual(["GC", "GC", "ECST", "FXC"]);
  });

  it("does not offer FRED as an alias, since the product does not use FRED", () => {
    expect(resolveFunction("FRED")).toBeNull();
  });

  it("keeps every code, alias, page word, option and command distinct", () => {
    const words = [...FUNCTION_CODES, ...FUNCTION_CODES.flatMap((code) => FUNCTIONS[code].aliases), ...Object.keys(PAGE_WORDS), ...Object.keys(ARGS), ...COMMAND_WORDS];
    expect(new Set(words).size).toBe(words.length);
  });

  it("switches to the Macro page with MACRO or MAC", () => {
    expect([PAGE_WORDS.MACRO, PAGE_WORDS.MAC]).toEqual(["macro", "macro"]);
  });

  it("opens the market windows as single global windows", () => {
    for (const code of ["GC", "ECST", "FXC", "NRG", "COT", "WMAC"] as const) expect(FUNCTIONS[code]).toMatchObject({ global: true, single: true });
  });

  it("lays out GC, ECST, FXC, NRG, COT and WMAC on the Macro page", () => {
    expect(PAGE_DEFS.find((page) => page.id === "macro")!.windows.map(([fn]) => fn)).toEqual(["GC", "ECST", "FXC", "NRG", "COT", "WMAC"]);
  });
});

describe("layouts saved before the Macro page", () => {
  it("are still valid preference records", () => {
    expect(validTerminalPrefs({ ...defaultPrefs(), pages: olderPages(), uidN: 27 })).toBe(true);
  });

  it("are refused when a page other than a later one is missing", () => {
    const { market: _dropped, ...rest } = createDefaultPages().pages;
    expect(validTerminalPrefs({ ...defaultPrefs(), pages: rest })).toBe(false);
  });

  it("gain the Macro page with ids above every saved window and keep their own pages", () => {
    const saved = olderPages();
    const { pages, uidN } = completePages(saved, 27);
    expect(validPages(pages)).toBe(true);
    expect(pages.prep).toBe(saved.prep);
    expect(pages.macro.wins.map((win) => win.fn)).toEqual(["GC", "ECST", "FXC", "NRG", "COT", "WMAC"]);
    expect(pages.macro.wins.map((win) => win.uid)).toEqual(["w28", "w29", "w30", "w31", "w32", "w33"]);
    expect(pages.macro.focus).toBe("w28");
    expect(uidN).toBe(33);
  });

  it("leave a complete layout unchanged", () => {
    const { pages, uidN } = createDefaultPages();
    expect(completePages(pages, uidN)).toEqual({ pages, uidN });
  });
});

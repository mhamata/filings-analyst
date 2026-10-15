// The terminal layout store: undo (button, toast, keyboard bursts), D4 drop
// rejection, tile, maximize, and browser-local persistence under its own
// fa-terminal-v1 key with a strict validator and silent degradation (D10).
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { createDefaultPages, defaultPrefs, renumberZ, validTerminalPrefs, type TermWindow } from "../src/terminal/layout";
import { DROP_TAKEN, TERMINAL_STORAGE_KEY, useTerminalStore } from "../src/terminal/store";

const state = () => useTerminalStore.getState();
const current = () => state().pages[state().page];
const byFn = (fn: TermWindow["fn"]) => current().wins.find((win) => win.fn === fn)!;
const geometry = () => current().wins.map(({ uid, x, y, w, h }) => ({ uid, x, y, w, h }));

beforeEach(() => {
  localStorage.clear();
  useTerminalStore.setState({ ...defaultPrefs(), undo: [], history: [], toasts: [], helpOpen: false, flash: null });
});
afterEach(() => { vi.restoreAllMocks(); vi.useRealTimers(); });

describe("undo", () => {
  it("restores a closed window from the close toast's Undo action", () => {
    const before = geometry();
    const fa = byFn("EE");
    state().closeWindow(fa.uid);
    expect(current().wins.some((win) => win.uid === fa.uid)).toBe(false);
    const toast = state().toasts.at(-1)!;
    expect(toast.text).toBe("Closed EE. Ctrl+Z restores it.");
    toast.actions.find((action) => action.label === "Undo")!.run();
    expect(geometry()).toEqual(before);
  });

  it("undoes a tile and reports that nothing was opened or closed", () => {
    const before = geometry();
    state().closeWindow(byFn("EE").uid);
    state().tile();
    expect(state().toasts.at(-1)?.text).toBe("Tiled 5 open windows. Nothing was opened or closed.");
    state().undoLast();
    state().undoLast();
    expect(geometry()).toEqual(before);
  });

  it("restores the page a snapshot belongs to", () => {
    state().closeWindow(byFn("EE").uid);
    state().switchPage("market");
    state().undoLast();
    expect(state().page).toBe("prep");
    expect(current().wins).toHaveLength(6);
  });

  it("says so when there is nothing to undo", () => {
    state().undoLast();
    expect(state().toasts.at(-1)?.text).toBe("Nothing to undo.");
  });

  it("merges a burst of keyboard moves into one undo step", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-10-15T12:00:00Z"));
    state().closeWindow(byFn("GUID").uid);
    const original = geometry();
    const evt = byFn("EVT");
    state().focusWindow(evt.uid);
    // EVT sits at 0,0 7x6; below it GUID's cells are now free.
    state().nudge(evt.uid, 0, 1, false);
    vi.advanceTimersByTime(800);
    state().nudge(evt.uid, 0, 1, false);
    vi.advanceTimersByTime(800);
    state().nudge(evt.uid, 0, 1, false);
    expect(byFn("EVT").y).toBe(3);
    expect(state().undo).toHaveLength(2);
    state().undoLast();
    expect(geometry()).toEqual(original);
  });
});

describe("drops (D4)", () => {
  it("rejects a drop onto another window, leaves the layout unchanged and explains how to swap", () => {
    const before = geometry();
    const ok = state().placeWindow(byFn("EVT").uid, { x: 4, y: 0, w: 7, h: 6 }, "move");
    expect(ok).toBe(false);
    expect(geometry()).toEqual(before);
    expect(state().undo).toEqual([]);
    expect(state().toasts.at(-1)).toMatchObject({ text: DROP_TAKEN, tone: "err" });
  });

  it("swaps two windows and can undo the swap", () => {
    const before = geometry();
    const evt = byFn("EVT");
    const ern = byFn("ERN");
    state().swapWindows(evt.uid, ern.uid);
    expect(byFn("EVT")).toMatchObject({ x: 7, y: 0, w: 10, h: 6 });
    expect(byFn("ERN")).toMatchObject({ x: 0, y: 0, w: 7, h: 6 });
    state().undoLast();
    expect(geometry()).toEqual(before);
  });
});

describe("maximize and focus", () => {
  it("toggles maximize and focuses the window on top", () => {
    const g = byFn("G");
    state().toggleMaximize(g.uid);
    expect(byFn("G")).toMatchObject({ max: true, z: 6 });
    expect(current().focus).toBe(g.uid);
    state().toggleMaximize(g.uid);
    expect(byFn("G").max).toBe(false);
  });
});

describe("persistence validator", () => {
  it("accepts the defaults", () => {
    expect(validTerminalPrefs(defaultPrefs())).toBe(true);
  });

  it("rejects overlapping windows, unknown fields, unknown functions and out-of-range z", () => {
    const { pages } = createDefaultPages();
    const overlap = { ...pages, prep: { ...pages.prep, wins: pages.prep.wins.map((win, index) => (index === 1 ? { ...win, x: 5 } : win)) } };
    expect(validTerminalPrefs({ pages: overlap })).toBe(false);
    const extra = { ...pages, prep: { ...pages.prep, wins: pages.prep.wins.map((win) => ({ ...win, color: "red" })) } };
    expect(validTerminalPrefs({ pages: extra })).toBe(false);
    const unknown = { ...pages, prep: { ...pages.prep, wins: pages.prep.wins.map((win, index) => (index === 0 ? { ...win, fn: "XYZ" } : win)) } };
    expect(validTerminalPrefs({ pages: unknown })).toBe(false);
    const z = { ...pages, prep: { ...pages.prep, wins: pages.prep.wins.map((win, index) => (index === 0 ? { ...win, z: 99 } : win)) } };
    expect(validTerminalPrefs({ pages: z })).toBe(false);
    expect(validTerminalPrefs({ theme: "dark" })).toBe(false);
  });

  it("rejects a focus outside the page, duplicate ids across pages and a counter behind the ids", () => {
    const { pages } = createDefaultPages();
    expect(validTerminalPrefs({ pages: { ...pages, prep: { ...pages.prep, focus: "w99" } } })).toBe(false);
    expect(validTerminalPrefs({ pages: { ...pages, live: { ...pages.live, wins: pages.live.wins.map((win, index) => (index === 0 ? { ...win, uid: "w1" } : win)) } } })).toBe(false);
    expect(validTerminalPrefs({ pages, uidN: 3 })).toBe(false);
  });

  it("rejects malformed link groups, pins and densities", () => {
    expect(validTerminalPrefs({ groups: { red: "aapl", amber: "MSFT", green: "NVDA", blue: "AMZN" } })).toBe(false);
    expect(validTerminalPrefs({ groups: { red: "AAPL", amber: "MSFT", green: "NVDA" } })).toBe(false);
    expect(validTerminalPrefs({ density: "xl" })).toBe(false);
  });
});

describe("persistence", () => {
  const saved = () => JSON.parse(localStorage.getItem(TERMINAL_STORAGE_KEY) ?? "null") as { state: Record<string, unknown>; version: number } | null;

  it("saves the layout under fa-terminal-v1 and leaves the classic key alone", () => {
    state().setDensity("l");
    state().closeWindow(byFn("EE").uid);
    const record = saved();
    expect(record?.version).toBe(0);
    expect(record?.state.density).toBe("l");
    expect(localStorage.getItem("fa-web-v1")).toBeNull();
    expect(Object.keys(record?.state ?? {}).sort()).toEqual(["density", "groups", "page", "pages", "uidN"]);
  });

  it("never saves undo, history or toasts", () => {
    state().closeWindow(byFn("EE").uid);
    expect(JSON.stringify(saved())).not.toContain("Ctrl+Z");
    expect(saved()?.state).not.toHaveProperty("undo");
  });

  it("restores a saved layout on load", async () => {
    const prefs = defaultPrefs();
    const market = prefs.pages.market;
    localStorage.setItem(TERMINAL_STORAGE_KEY, JSON.stringify({ state: { ...prefs, page: "market", density: "s", groups: { ...prefs.groups, red: "NVDA" },
      pages: { ...prefs.pages, market: { wins: renumberZ(market.wins.slice(0, 2), market.wins[1].uid), focus: market.wins[1].uid } } }, version: 0 }));
    vi.resetModules();
    const fresh = await import("../src/terminal/store");
    const loaded = fresh.useTerminalStore.getState();
    expect(loaded).toMatchObject({ page: "market", density: "s", groups: { red: "NVDA" } });
    expect(loaded.pages.market.wins.map((win) => win.fn)).toEqual(["QM", "CAL"]);
  });

  it("keeps an unreadable record untouched, starts from the defaults and warns", async () => {
    localStorage.setItem(TERMINAL_STORAGE_KEY, "{not json");
    vi.resetModules();
    const fresh = await import("../src/terminal/store");
    const { usePreferencePersistence } = await import("../src/lib/preferenceStorage");
    expect(fresh.useTerminalStore.getState().page).toBe("prep");
    fresh.useTerminalStore.getState().setDensity("s");
    expect(localStorage.getItem(TERMINAL_STORAGE_KEY)).toBe("{not json");
    expect(usePreferencePersistence.getState().warnings[TERMINAL_STORAGE_KEY]).toContain("unreadable");
  });

  it("keeps working in memory when storage refuses writes", () => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("Quota denied"); });
    expect(() => { state().setDensity("s"); state().closeWindow(byFn("EE").uid); }).not.toThrow();
    expect(state().density).toBe("s");
    expect(current().wins).toHaveLength(5);
  });

  it("reset restores the default pages and clears the saved record, even an unreadable one", () => {
    state().closeWindow(byFn("EE").uid);
    localStorage.setItem(TERMINAL_STORAGE_KEY, "{not json");
    state().reset();
    expect(localStorage.getItem(TERMINAL_STORAGE_KEY)).toBeNull();
    expect(current().wins).toHaveLength(6);
    expect(state().undo).toEqual([]);
    state().setDensity("l");
    expect(saved()?.state.density).toBe("l");
  });
});

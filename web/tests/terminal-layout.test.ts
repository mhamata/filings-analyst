// The terminal's window-manager rules, exercised as pure functions: placement
// into free space, splitting, snapping, swapping, overlap rejection (D4),
// tiling, undo snapshots with keyboard coalescing, and z renumbering (D5).
import { describe, expect, it } from "vitest";

import { PAGE_DEFS, type FnCode } from "../src/terminal/catalog";
import {
  COLS, MAX_WINDOWS, ROWS, UNDO_LIMIT, closeWindow, createDefaultPages, cycleWindow, dragRect, findSpace, focusWindow,
  insideGrid, nudgeWindow, openWindow, placeStyle, placeWindow, pushUndo, rectsOverlap, renumberZ, restoreSnapshot, snapRect,
  splitLargest, swapTargetAt, swapWindows, tileWindows, type PageLayout, type Pages, type TermWindow, type UndoEntry,
} from "../src/terminal/layout";

let serial = 0;
function win(fn: FnCode, x: number, y: number, w: number, h: number, extra: Partial<TermWindow> = {}): TermWindow {
  serial += 1;
  return { uid: `w${serial}`, fn, x, y, w, h, st: {}, link: "red", pin: null, max: false, z: serial, ...extra };
}
const page = (wins: TermWindow[], focus: string | null = wins[0]?.uid ?? null): PageLayout => ({ wins: renumberZ(wins, focus), focus });
const pagesWith = (layout: PageLayout): Pages => {
  const { pages } = createDefaultPages();
  return { ...pages, prep: layout };
};
const noOverlaps = (wins: readonly TermWindow[]) => wins.every((a, index) => wins.slice(index + 1).every((b) => !rectsOverlap(a, b)));

describe("default pages", () => {
  it("lays out the five prototype pages and the Macro page without overlaps inside the 24 x 12 grid", () => {
    const { pages, uidN } = createDefaultPages();
    expect(Object.keys(pages)).toEqual(["prep", "live", "post", "company", "market", "macro"]);
    for (const def of PAGE_DEFS) {
      const wins = pages[def.id].wins;
      expect(wins.map((entry) => entry.fn)).toEqual(def.windows.map(([fn]) => fn));
      expect(wins.every(insideGrid)).toBe(true);
      expect(noOverlaps(wins)).toBe(true);
      expect(pages[def.id].focus).toBe(wins[0].uid);
    }
    expect(uidN).toBe(33);
  });

  it("links the Market page's chart to amber and gives the Live page's chart a one-day range", () => {
    const { pages } = createDefaultPages();
    expect(pages.market.wins.find((entry) => entry.fn === "G")?.link).toBe("amber");
    expect(pages.live.wins.find((entry) => entry.fn === "G")?.st).toEqual({ range: "1D" });
  });
});

describe("findSpace", () => {
  it("returns the requested size at the top left of an empty grid", () => {
    expect(findSpace([], 8, 6)).toEqual({ x: 0, y: 0, w: 8, h: 6 });
  });

  it("finds the free area beside existing windows", () => {
    expect(findSpace([win("DES", 0, 0, 12, 12)], 8, 6)).toEqual({ x: 12, y: 0, w: 8, h: 6 });
  });

  it("accepts a smaller free area when it still fits at least 16 cells", () => {
    expect(findSpace([win("DES", 0, 0, 20, 12)], 8, 6)).toEqual({ x: 20, y: 0, w: 4, h: 6 });
  });

  it("returns null when the grid is full", () => {
    expect(findSpace([win("DES", 0, 0, 24, 12)], 8, 6)).toBeNull();
  });

  it("ignores gaps narrower than 4 columns or shorter than 3 rows", () => {
    expect(findSpace([win("DES", 0, 0, 21, 12)], 8, 6)).toBeNull();
    expect(findSpace([win("DES", 0, 0, 24, 10)], 8, 6)).toBeNull();
  });
});

describe("splitLargest", () => {
  it("halves the largest window along its longer on-screen side", () => {
    const big = win("FA", 0, 0, 16, 6);
    const small = win("DES", 16, 0, 8, 6);
    const result = splitLargest([big, small], 1);
    expect(result?.rect).toEqual({ x: 8, y: 0, w: 8, h: 6 });
    expect(result?.wins.find((entry) => entry.uid === big.uid)).toMatchObject({ x: 0, w: 8 });
  });

  it("splits vertically when the window is taller on screen", () => {
    const tall = win("CF", 0, 0, 8, 12);
    expect(splitLargest([tall], 1)?.rect).toEqual({ x: 0, y: 6, w: 8, h: 6 });
  });

  it("never leaves a half smaller than the minimum size", () => {
    expect(splitLargest([win("DES", 0, 0, 7, 5)], 1)).toBeNull();
  });

  it("skips maximized windows", () => {
    expect(splitLargest([win("DES", 0, 0, 24, 12, { max: true })], 1)).toBeNull();
  });
});

describe("openWindow", () => {
  it("places a new window in free space and focuses it on top", () => {
    const first = win("DES", 0, 0, 12, 12);
    const result = openWindow(page([first]), "FA", {}, pagesWith(page([first])), 100, 1);
    expect(result.ok).toBe(true);
    if (!result.ok) return;
    const opened = result.page.wins.find((entry) => entry.uid === result.uid)!;
    expect(opened).toMatchObject({ fn: "FA", x: 12, y: 0, w: 9, h: 6, link: "red", pin: null });
    expect(result.page.focus).toBe(result.uid);
    expect(opened.z).toBe(2);
    expect(result.reused).toBe(false);
  });

  it("splits the largest window when no free space remains", () => {
    const full = win("FA", 0, 0, 24, 12);
    const result = openWindow(page([full]), "DES", {}, pagesWith(page([full])), 100, 1);
    expect(result.ok && result.split).toBe(true);
    if (!result.ok) return;
    expect(noOverlaps(result.page.wins)).toBe(true);
  });

  it("reuses the window of the same function in the same group (one per group, D8)", () => {
    const fa = win("FA", 0, 0, 9, 6);
    const result = openWindow(page([fa]), "FA", { st: { per: "Q" } }, pagesWith(page([fa])), 100, 1);
    expect(result.ok && result.reused).toBe(true);
    if (!result.ok) return;
    expect(result.page.wins).toHaveLength(1);
    expect(result.page.wins[0].st).toEqual({ per: "Q" });
  });

  it("opens a second copy for another explicit group", () => {
    const fa = win("FA", 0, 0, 9, 6);
    const result = openWindow(page([fa]), "FA", { link: "amber" }, pagesWith(page([fa])), 100, 1);
    expect(result.ok && !result.reused).toBe(true);
    if (!result.ok) return;
    expect(result.page.wins.map((entry) => entry.link)).toEqual(["red", "amber"]);
  });

  it("keeps the filings reader to one window per page and retargets it to an explicit group", () => {
    const cf = win("CF", 0, 0, 8, 12, { link: "amber" });
    const result = openWindow(page([cf]), "CF", { link: "red" }, pagesWith(page([cf])), 100, 1);
    expect(result.ok && result.reused).toBe(true);
    if (!result.ok) return;
    expect(result.page.wins).toHaveLength(1);
    expect(result.page.wins[0].link).toBe("red");
  });

  it("inherits the pin of a pinned focused window for issuer windows", () => {
    const pinned = win("DES", 0, 0, 7, 6, { pin: "MSFT" });
    const result = openWindow(page([pinned]), "FA", {}, pagesWith(page([pinned])), 100, 1);
    if (!result.ok) throw new Error("expected open");
    expect(result.page.wins.find((entry) => entry.uid === result.uid)?.pin).toBe("MSFT");
  });

  it("refuses a seventeenth window", () => {
    const wins = Array.from({ length: MAX_WINDOWS }, (_, index) => win("DES", (index % 6) * 4, Math.floor(index / 6) * 4, 4, 3, { link: "red", pin: `T${index}` }));
    const result = openWindow(page(wins), "FA", {}, pagesWith(page(wins)), 100, 1);
    expect(result).toEqual({ ok: false, reason: "full" });
  });

  it("issues an id above every id in use, even when the saved counter is behind", () => {
    const first = win("DES", 0, 0, 7, 6, { uid: "w90" });
    const result = openWindow(page([first]), "FA", {}, pagesWith(page([first])), 3, 1);
    expect(result.ok && result.uid).toBe("w91");
  });
});

describe("closeWindow", () => {
  it("removes the window and focuses the previous one in array order", () => {
    const a = win("DES", 0, 0, 7, 6);
    const b = win("FA", 7, 0, 9, 6);
    const c = win("G", 16, 0, 8, 6);
    const next = closeWindow(page([a, b, c], c.uid), c.uid);
    expect(next.wins.map((entry) => entry.uid)).toEqual([a.uid, b.uid]);
    expect(next.focus).toBe(b.uid);
  });
});

describe("snap and drag", () => {
  const cw = 50;
  const ch = 40;

  it("rounds a moved rect to whole cells", () => {
    expect(snapRect({ l: 124, t: 61, w: 400, h: 240 }, cw, ch, "move")).toEqual({ x: 2, y: 2, w: 8, h: 6 });
  });

  it("keeps a moved window inside the grid", () => {
    expect(snapRect({ l: 1180, t: 470, w: 400, h: 240 }, cw, ch, "move")).toEqual({ x: COLS - 8, y: ROWS - 6, w: 8, h: 6 });
  });

  it("never snaps a resize below 4 by 3 cells", () => {
    expect(snapRect({ l: 0, t: 0, w: 60, h: 30 }, cw, ch, "se")).toEqual({ x: 0, y: 0, w: 4, h: 3 });
  });

  it("clamps a pixel move inside the workspace", () => {
    expect(dragRect({ l: 100, t: 100, w: 400, h: 240 }, -500, 900, "move", 1200, 480, cw, ch)).toEqual({ l: 0, t: 240, w: 400, h: 240 });
  });

  it("moves the west edge and keeps the east edge fixed", () => {
    expect(dragRect({ l: 100, t: 0, w: 400, h: 240 }, 50, 0, "w", 1200, 480, cw, ch)).toEqual({ l: 150, t: 0, w: 350, h: 240 });
  });

  it("stops a resize at the minimum width", () => {
    expect(dragRect({ l: 0, t: 0, w: 400, h: 240 }, -390, 0, "e", 1200, 480, cw, ch).w).toBe(4 * cw);
  });
});

describe("swap", () => {
  it("finds the window whose title band is under the pointer", () => {
    const a = win("DES", 0, 0, 8, 6);
    const b = win("FA", 8, 0, 8, 6);
    expect(swapTargetAt([a, b], a.uid, 9 * 50, 20, 50, 40)?.uid).toBe(b.uid);
    expect(swapTargetAt([a, b], a.uid, 9 * 50, 200, 50, 40)).toBeNull();
  });

  it("exchanges the two windows' rects", () => {
    const a = win("DES", 0, 0, 8, 6);
    const b = win("FA", 8, 0, 16, 12);
    const swapped = swapWindows([a, b], a.uid, b.uid);
    expect(swapped[0]).toMatchObject({ x: 8, y: 0, w: 16, h: 12 });
    expect(swapped[1]).toMatchObject({ x: 0, y: 0, w: 8, h: 6 });
  });
});

describe("overlap rejection (D4)", () => {
  it("rejects a drop that would overlap another window and names the blocker", () => {
    const a = win("DES", 0, 0, 8, 6);
    const b = win("FA", 8, 0, 8, 6);
    const result = placeWindow([a, b], a.uid, { x: 4, y: 0, w: 8, h: 6 });
    expect(result.ok).toBe(false);
    if (!result.ok) expect(result.blocker.uid).toBe(b.uid);
  });

  it("accepts a drop into free space", () => {
    const a = win("DES", 0, 0, 8, 6);
    const b = win("FA", 8, 0, 8, 6);
    const result = placeWindow([a, b], a.uid, { x: 0, y: 6, w: 8, h: 6 });
    expect(result).toMatchObject({ ok: true, changed: true });
  });

  it("treats a drop on the window's own cells as no change", () => {
    const a = win("DES", 0, 0, 8, 6);
    expect(placeWindow([a], a.uid, { x: 0, y: 0, w: 8, h: 6 })).toMatchObject({ ok: true, changed: false });
  });

  it("blocks a keyboard move into another window", () => {
    const a = win("DES", 0, 0, 8, 6);
    const b = win("FA", 8, 0, 8, 6);
    expect(nudgeWindow([a, b], a.uid, 1, 0, false).ok).toBe(false);
    expect(nudgeWindow([a, b], a.uid, 0, 1, false)).toMatchObject({ ok: true, changed: true });
  });

  it("resizes by keyboard but never below 4 by 3", () => {
    const a = win("DES", 0, 0, 4, 3);
    expect(nudgeWindow([a], a.uid, -1, -1, true)).toMatchObject({ ok: true, changed: false });
    const grown = nudgeWindow([a], a.uid, 1, 1, true);
    expect(grown.ok && grown.wins[0]).toMatchObject({ w: 5, h: 4 });
  });
});

describe("tileWindows", () => {
  it("arranges six windows in three columns and two rows, filling the grid", () => {
    const { pages } = createDefaultPages();
    const tiled = tileWindows(pages.prep.wins);
    expect(tiled).toHaveLength(6);
    expect(noOverlaps(tiled)).toBe(true);
    expect(tiled.reduce((area, entry) => area + entry.w * entry.h, 0)).toBe(COLS * ROWS);
    expect(new Set(tiled.map((entry) => entry.w))).toEqual(new Set([8]));
  });

  it("lets the last row absorb leftover height and width with five windows", () => {
    const wins = [win("DES", 0, 0, 4, 3), win("FA", 4, 0, 4, 3), win("G", 8, 0, 4, 3), win("N", 12, 0, 4, 3), win("CF", 16, 0, 4, 3)];
    const tiled = tileWindows(wins);
    expect(tiled.map(({ x, y, w, h }) => [x, y, w, h])).toEqual([[0, 0, 8, 6], [8, 0, 8, 6], [16, 0, 8, 6], [0, 6, 12, 6], [12, 6, 12, 6]]);
  });

  it("never opens or closes a window and clears maximize", () => {
    const wins = [win("DES", 0, 0, 4, 3, { max: true }), win("FA", 10, 5, 4, 3)];
    const tiled = tileWindows(wins);
    expect(tiled.map((entry) => entry.uid)).toEqual(wins.map((entry) => entry.uid));
    expect(tiled.every((entry) => !entry.max)).toBe(true);
  });
});

describe("undo", () => {
  const entry = (label: string, at: number, key: string | null = null): UndoEntry => ({ page: "prep", label, wins: [], focus: null, key, at });

  it("keeps at most 40 snapshots", () => {
    let stack: UndoEntry[] = [];
    for (let index = 0; index < UNDO_LIMIT + 5; index += 1) stack = pushUndo(stack, entry(`step ${index}`, index * 10_000));
    expect(stack).toHaveLength(UNDO_LIMIT);
    expect(stack[0].label).toBe("step 5");
  });

  it("coalesces keyboard moves of one window within 1.5 seconds into the oldest snapshot", () => {
    let stack = pushUndo([], entry("keyboard move DES", 0, "keyboard:w1"));
    stack = pushUndo(stack, entry("keyboard move DES", 1000, "keyboard:w1"));
    stack = pushUndo(stack, entry("keyboard move DES", 2400, "keyboard:w1"));
    expect(stack).toHaveLength(1);
    expect(stack[0].at).toBe(2400);
  });

  it("starts a new snapshot after a 1.5 second pause or for another window", () => {
    let stack = pushUndo([], entry("keyboard move DES", 0, "keyboard:w1"));
    stack = pushUndo(stack, entry("keyboard move DES", 1600, "keyboard:w1"));
    stack = pushUndo(stack, entry("keyboard move FA", 1700, "keyboard:w2"));
    expect(stack).toHaveLength(3);
  });

  it("restores geometry and closed windows but keeps current link and pin (D7)", () => {
    const a = win("DES", 0, 0, 8, 6);
    const b = win("FA", 8, 0, 8, 6);
    const snapshot = [a, b];
    const now = [{ ...a, x: 0, y: 6, link: "blue" as const, pin: "NVDA" }];
    const restored = restoreSnapshot(now, snapshot);
    expect(restored).toHaveLength(2);
    expect(restored[0]).toMatchObject({ x: 0, y: 0, link: "blue", pin: "NVDA" });
    expect(restored[1]).toMatchObject({ uid: b.uid, fn: "FA", x: 8 });
  });
});

describe("focus and z order (D5)", () => {
  it("renumbers z to 1..n with the focused window on top", () => {
    const wins = [win("DES", 0, 0, 4, 3, { z: 500 }), win("FA", 4, 0, 4, 3, { z: 7 }), win("G", 8, 0, 4, 3, { z: 90 })];
    const renumbered = renumberZ(wins, wins[1].uid);
    expect(renumbered.map((entry) => entry.z)).toEqual([2, 3, 1]);
  });

  it("keeps z bounded however often focus changes", () => {
    let layout = page([win("DES", 0, 0, 4, 3), win("FA", 4, 0, 4, 3), win("G", 8, 0, 4, 3)]);
    for (let index = 0; index < 1000; index += 1) layout = focusWindow(layout, layout.wins[index % 3].uid);
    expect(Math.max(...layout.wins.map((entry) => entry.z))).toBe(3);
  });

  it("cycles windows top to bottom, then left to right, in both directions", () => {
    const a = win("DES", 8, 0, 4, 3);
    const b = win("FA", 0, 0, 4, 3);
    const c = win("G", 0, 6, 4, 3);
    expect(cycleWindow([a, b, c], b.uid, false)).toBe(a.uid);
    expect(cycleWindow([a, b, c], c.uid, false)).toBe(b.uid);
    expect(cycleWindow([a, b, c], b.uid, true)).toBe(c.uid);
  });
});

describe("placeStyle", () => {
  it("places a window in percent of the workspace with half the gap on each side", () => {
    expect(placeStyle({ x: 6, y: 3, w: 12, h: 6 }, false)).toEqual({
      left: "calc(25.0000% + 4px)", top: "calc(25.0000% + 4px)", width: "calc(50.0000% - 8px)", height: "calc(50.0000% - 8px)",
    });
    expect(placeStyle({ x: 6, y: 3, w: 12, h: 6 }, true)).toEqual({ left: "0px", top: "0px", width: "100%", height: "100%" });
  });
});

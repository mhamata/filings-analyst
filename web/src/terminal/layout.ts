// Window-manager geometry and layout rules as pure functions over plain data:
// placement, split, snap, swap, overlap rejection (D4), tile, z renumbering
// (D5), undo snapshots, link-group propagation and the multi-issuer warning.
// Nothing here touches React or the DOM, so every rule is unit-testable.
import {
  DEFAULT_GROUPS, FUNCTIONS, GROUPS, GROUP_NAME, LATER_PAGES, PAGE_DEFS, PAGE_IDS, isFnCode,
  type FnCode, type GroupId, type PageId,
} from "./catalog";

export const COLS = 24;
export const ROWS = 12;
export const GAP = 8;
export const MIN_W = 4;
export const MIN_H = 3;
/** Tile keeps every window at least MIN_W by MIN_H only up to this count. */
export const MAX_WINDOWS = 16;
export const UNDO_LIMIT = 40;
export const UNDO_COALESCE_MS = 1500;

export interface Rect { x: number; y: number; w: number; h: number }
export type WindowStateValue = string | number | boolean;
export type WindowState = Record<string, WindowStateValue>;

export interface TermWindow extends Rect {
  uid: string;
  fn: FnCode;
  st: WindowState;
  link: GroupId;
  /** A pinned window keeps this issuer and stops following its group. */
  pin: string | null;
  max: boolean;
  /** Stacking order, always 1..n on a page (D5). */
  z: number;
}

export interface PageLayout { wins: TermWindow[]; focus: string | null }
export type Pages = Record<PageId, PageLayout>;
export type Groups = Record<GroupId, string>;
export type Density = "s" | "m" | "l";

export interface TerminalPrefs {
  page: PageId;
  groups: Groups;
  pages: Pages;
  density: Density;
  uidN: number;
}

const SYMBOL = /^[A-Z0-9][A-Z0-9.-]{0,11}$/;
export const isSymbol = (value: unknown): value is string => typeof value === "string" && SYMBOL.test(value);

const rectOf = ({ x, y, w, h }: Rect): Rect => ({ x, y, w, h });
const sameRect = (a: Rect, b: Rect) => a.x === b.x && a.y === b.y && a.w === b.w && a.h === b.h;
const clamp = (value: number, low: number, high: number) => Math.max(low, Math.min(high, value));

// ---------------------------------------------------------------- defaults

export function createDefaultPages(): { pages: Pages; uidN: number } {
  let uidN = 0;
  const pages = {} as Pages;
  for (const def of PAGE_DEFS) {
    const wins = def.windows.map(([fn, x, y, w, h, st, link], index): TermWindow =>
      ({ uid: `w${++uidN}`, fn, x, y, w, h, st: { ...(st ?? {}) }, link: link ?? "red", pin: null, max: false, z: index + 1 }));
    // The first window is focused, so it sits on top of the stack.
    pages[def.id] = { wins: renumberZ(wins, wins[0]?.uid ?? null), focus: wins[0]?.uid ?? null };
  }
  return { pages, uidN };
}

export function defaultPrefs(): TerminalPrefs {
  const { pages, uidN } = createDefaultPages();
  return { page: "prep", groups: { ...DEFAULT_GROUPS }, pages, density: "m", uidN };
}

/** The next unused window id, robust to a saved counter that fell behind. */
export function nextUid(pages: Pages, uidN: number): { uid: string; uidN: number } {
  let highest = uidN;
  for (const id of PAGE_IDS) for (const win of pages[id]?.wins ?? []) highest = Math.max(highest, Number(win.uid.slice(1)) || 0);
  return { uid: `w${highest + 1}`, uidN: highest + 1 };
}

// ---------------------------------------------------------------- issuers

export function effectiveIssuer(win: Pick<TermWindow, "pin" | "link">, groups: Groups): string {
  return win.pin ?? groups[win.link];
}

/** Issuers of the page's non-global windows, de-duplicated in window order. */
export function pageIssuers(wins: readonly TermWindow[], groups: Groups): string[] {
  const seen: string[] = [];
  for (const win of wins) {
    if (FUNCTIONS[win.fn].global) continue;
    const issuer = effectiveIssuer(win, groups);
    if (!seen.includes(issuer)) seen.push(issuer);
  }
  return seen;
}

/** Prototype inventory §4.5: shown for two or more issuers, otherwise none. */
export function issuerWarning(wins: readonly TermWindow[], groups: Groups): { count: number; issuers: string[] } | null {
  const issuers = pageIssuers(wins, groups);
  return issuers.length > 1 ? { count: issuers.length, issuers } : null;
}

export interface TickerLoad {
  kind: "pin" | "group";
  wins: TermWindow[];
  groups: Groups;
  /** The group whose issuer changed (null when a pinned window was re-pinned). */
  link: GroupId | null;
  /** The window that was re-pinned. */
  uid: string | null;
  changed: boolean;
  /** Unpinned, non-global windows on the page that follow the changed group. */
  moved: number;
  /** Issuers that other non-global windows on the page kept. */
  kept: string[];
}

/**
 * Load an issuer from a window (prototype loadTicker, p5:138-143). From a
 * pinned non-global window only its pin changes; otherwise the window's group
 * takes the issuer and every unpinned window following that group re-targets.
 */
export function loadTicker(wins: readonly TermWindow[], groups: Groups, ticker: string, from: TermWindow | null): TickerLoad {
  if (from && from.pin && !FUNCTIONS[from.fn].global) {
    const next = wins.map((win) => (win.uid === from.uid ? { ...win, pin: ticker } : win));
    return { kind: "pin", wins: next, groups, link: null, uid: from.uid, changed: from.pin !== ticker, moved: 0, kept: [] };
  }
  return assignGroup(wins, groups, from ? from.link : "red", ticker);
}

/** Give a group a new issuer; unpinned windows following it re-target. */
export function assignGroup(wins: readonly TermWindow[], groups: Groups, link: GroupId, ticker: string): TickerLoad {
  const nextGroups = { ...groups, [link]: ticker };
  const local = wins.filter((win) => !FUNCTIONS[win.fn].global);
  const moved = local.filter((win) => !win.pin && win.link === link).length;
  const kept = [...new Set(local.map((win) => effectiveIssuer(win, nextGroups)).filter((issuer) => issuer !== ticker))];
  return { kind: "group", wins: [...wins], groups: nextGroups, link, uid: null, changed: groups[link] !== ticker, moved, kept };
}

export function tickerLoadMessage(result: TickerLoad, ticker: string, fn?: FnCode): string {
  if (result.kind === "pin") return `${fn ?? "This window"} is pinned · now pinned to ${ticker}. Linked windows unchanged.`;
  const group = GROUP_NAME[result.link ?? "red"];
  const windows = `${result.moved} window${result.moved === 1 ? "" : "s"} updated`;
  const kept = result.kept.length ? ` · ${result.kept.length} kept their issuer (${result.kept.join(", ")})` : "";
  return `${group} group → ${ticker} · ${windows}${kept}.`;
}

// ---------------------------------------------------------------- stacking and focus

/** D5: z becomes 1..n in the current stacking order, with `top` last. */
export function renumberZ(wins: readonly TermWindow[], top: string | null): TermWindow[] {
  const order = [...wins].sort((a, b) => (a.uid === top ? 1 : 0) - (b.uid === top ? 1 : 0) || a.z - b.z);
  const rank = new Map(order.map((win, index) => [win.uid, index + 1]));
  return wins.map((win) => (win.z === rank.get(win.uid) ? win : { ...win, z: rank.get(win.uid) ?? 1 }));
}

export function focusWindow(page: PageLayout, uid: string): PageLayout {
  if (!page.wins.some((win) => win.uid === uid)) return page;
  const top = page.wins.find((win) => win.uid === uid);
  if (page.focus === uid && top?.z === page.wins.length) return page;
  return { wins: renumberZ(page.wins, uid), focus: uid };
}

/** F6 order: top to bottom, then left to right. */
export function cycleWindow(wins: readonly TermWindow[], focus: string | null, backwards: boolean): string | null {
  const list = [...wins].sort((a, b) => a.y - b.y || a.x - b.x);
  if (!list.length) return null;
  const index = list.findIndex((win) => win.uid === focus);
  const step = backwards ? -1 : 1;
  return list[(index + step + list.length) % list.length].uid;
}

// ---------------------------------------------------------------- overlap and placement

export function rectsOverlap(a: Rect, b: Rect): boolean {
  return a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
}

/** The first other window that `rect` would overlap (D4), or null. */
export function overlapping(wins: readonly TermWindow[], uid: string | null, rect: Rect): TermWindow | null {
  return wins.find((win) => win.uid !== uid && rectsOverlap(win, rect)) ?? null;
}

export function insideGrid(rect: Rect): boolean {
  return Number.isInteger(rect.x) && Number.isInteger(rect.y) && Number.isInteger(rect.w) && Number.isInteger(rect.h) &&
    rect.x >= 0 && rect.y >= 0 && rect.w >= MIN_W && rect.h >= MIN_H && rect.x + rect.w <= COLS && rect.y + rect.h <= ROWS;
}

/**
 * The largest free rectangle at least MIN_W by MIN_H (prototype findSpace,
 * p5:58-63): fit = min(w, fw) * min(h, fh); accepted when
 * fit >= min(16, fw * fh). Null when nothing fits.
 */
export function findSpace(wins: readonly Rect[], fw: number, fh: number): Rect | null {
  const occupied = Array.from({ length: ROWS }, () => Array<boolean>(COLS).fill(false));
  for (const win of wins) {
    for (let y = win.y; y < Math.min(ROWS, win.y + win.h); y++) {
      for (let x = win.x; x < Math.min(COLS, win.x + win.w); x++) occupied[y][x] = true;
    }
  }
  // Free run length downwards from each cell.
  const down = Array.from({ length: ROWS }, () => Array<number>(COLS).fill(0));
  for (let y = ROWS - 1; y >= 0; y--) {
    for (let x = 0; x < COLS; x++) down[y][x] = occupied[y][x] ? 0 : 1 + (y < ROWS - 1 ? down[y + 1][x] : 0);
  }
  let best: (Rect & { fit: number }) | null = null;
  for (let y = 0; y < ROWS; y++) {
    for (let x = 0; x < COLS; x++) {
      if (occupied[y][x]) continue;
      let height = Number.POSITIVE_INFINITY;
      for (let x2 = x; x2 < COLS && !occupied[y][x2]; x2++) {
        height = Math.min(height, down[y][x2]);
        const width = x2 - x + 1;
        const fit = Math.min(width, fw) * Math.min(height, fh);
        // As in the prototype, a tie wins only when its whole free area is
        // smaller than the best rect itself, so the first good spot usually stays.
        if (width >= MIN_W && height >= MIN_H && (!best || fit > best.fit || (fit === best.fit && width * height < best.w * best.h))) {
          best = { x, y, w: Math.min(width, fw), h: Math.min(height, fh), fit };
        }
      }
    }
  }
  return best && best.fit >= Math.min(16, fw * fh) ? rectOf(best) : null;
}

/**
 * Halve the largest non-maximized window that can be halved without going
 * under the minimum size, along its longer on-screen axis when possible.
 * `cellAspect` is one cell's width divided by its height in pixels.
 */
export function splitLargest(wins: readonly TermWindow[], cellAspect: number): { wins: TermWindow[]; rect: Rect } | null {
  const candidates = wins.filter((win) => !win.max).sort((a, b) => b.w * b.h - a.w * a.h);
  for (const big of candidates) {
    const canWide = big.w >= MIN_W * 2;
    const canTall = big.h >= MIN_H * 2;
    if (!canWide && !canTall) continue;
    const wide = canWide && (!canTall || big.w * cellAspect >= big.h);
    if (wide) {
      const half = Math.floor(big.w / 2);
      const kept = { ...big, w: big.w - half };
      return { wins: wins.map((win) => (win.uid === big.uid ? kept : win)), rect: { x: kept.x + kept.w, y: big.y, w: half, h: big.h } };
    }
    const half = Math.floor(big.h / 2);
    const kept = { ...big, h: big.h - half };
    return { wins: wins.map((win) => (win.uid === big.uid ? kept : win)), rect: { x: big.x, y: kept.y + kept.h, w: big.w, h: half } };
  }
  return null;
}

export interface OpenOptions {
  st?: WindowState;
  /** Open in this group (a command's target group). */
  link?: GroupId;
  /** Open pinned to this issuer. */
  pin?: string | null;
  /** The window the request came from; defaults to the focused window. */
  from?: string | null;
}

export type OpenResult =
  | { ok: true; page: PageLayout; uid: string; reused: boolean; split: boolean; uidN: number }
  | { ok: false; reason: "full" | "no-room" };

/**
 * Open or focus a function window (prototype openFn, p5:64-69). One window
 * per function per group (D8): an existing window with the same code and the
 * same link (or pin, or any copy of a global or single-instance function) is
 * reused; without an explicit link or pin any unpinned copy is reused.
 */
export function openWindow(page: PageLayout, fn: FnCode, options: OpenOptions, pages: Pages, uidN: number, cellAspect: number): OpenResult {
  const def = FUNCTIONS[fn];
  const wins = page.wins;
  const fromUid = options.from === undefined ? page.focus : options.from;
  const from = wins.find((win) => win.uid === fromUid) ?? null;
  const link: GroupId = options.link ?? (from ? (from.pin && !def.global ? null : from.link) : null) ?? "red";
  const pin = options.pin !== undefined ? options.pin : (from?.pin && !def.global && !options.link ? from.pin : null);

  let existing: TermWindow | undefined;
  if (def.single) existing = wins.find((win) => win.fn === fn);
  else {
    existing = wins.find((win) => win.fn === fn && (def.global || (pin ? win.pin === pin : !win.pin && win.link === link))) ??
      wins.find((win) => win.fn === fn && !def.global && !pin && !options.link);
  }
  if (existing) {
    // An explicit link re-targets a single-instance window (CF); an explicit
    // pin as well, so a citation can show its own issuer without moving the group.
    const retarget = def.single && (options.link || options.pin)
      ? { link: options.link ?? existing.link, pin: options.pin ?? null } : {};
    const updated: TermWindow = { ...existing, ...retarget, st: { ...existing.st, ...(options.st ?? {}) }, max: false };
    const next = wins.map((win) => (win.uid === existing.uid ? updated : win));
    return { ok: true, page: focusWindow({ wins: next, focus: page.focus }, existing.uid), uid: existing.uid, reused: true, split: false, uidN };
  }

  if (wins.length >= MAX_WINDOWS) return { ok: false, reason: "full" };
  let base = wins;
  let rect = findSpace(wins, def.w, def.h);
  let split = false;
  if (!rect) {
    const halved = splitLargest(wins, cellAspect);
    if (!halved) return { ok: false, reason: "no-room" };
    base = halved.wins;
    rect = halved.rect;
    split = true;
  }
  const id = nextUid(pages, uidN);
  const created: TermWindow = { uid: id.uid, fn, ...rect, st: { ...(options.st ?? {}) }, link, pin: pin ?? null, max: false, z: base.length + 1 };
  return { ok: true, page: { wins: renumberZ([...base, created], created.uid), focus: created.uid }, uid: created.uid, reused: false, split, uidN: id.uidN };
}

/** Remove a window; focus passes to the previous window in array order. */
export function closeWindow(page: PageLayout, uid: string): PageLayout {
  const index = page.wins.findIndex((win) => win.uid === uid);
  if (index < 0) return page;
  const wins = page.wins.filter((win) => win.uid !== uid);
  const focus = page.focus === uid ? (wins[Math.max(0, index - 1)]?.uid ?? null) : page.focus;
  return { wins: renumberZ(wins, focus), focus };
}

// ---------------------------------------------------------------- drag, snap, swap

export interface PixelRect { l: number; t: number; w: number; h: number }
export type DragMode = "move" | "n" | "s" | "e" | "w" | "ne" | "nw" | "se" | "sw";
export const RESIZE_EDGES: readonly Exclude<DragMode, "move">[] = ["n", "s", "e", "w", "ne", "nw", "se", "sw"];

/** The window's pixel rect while dragging (prototype pointermove, p5:85-89). */
export function dragRect(start: PixelRect, dx: number, dy: number, mode: DragMode, width: number, height: number, cw: number, ch: number): PixelRect {
  let { l, t, w, h } = start;
  if (mode === "move") {
    l = clamp(l + dx, 0, Math.max(0, width - w));
    t = clamp(t + dy, 0, Math.max(0, height - h));
    return { l, t, w, h };
  }
  if (mode.includes("e")) w = Math.max(MIN_W * cw, Math.min(width - l, w + dx));
  if (mode.includes("s")) h = Math.max(MIN_H * ch, Math.min(height - t, h + dy));
  if (mode.includes("w")) {
    const left = clamp(l + dx, 0, l + w - MIN_W * cw);
    w += l - left;
    l = left;
  }
  if (mode.includes("n")) {
    const top = clamp(t + dy, 0, t + h - MIN_H * ch);
    h += t - top;
    t = top;
  }
  return { l, t, w, h };
}

/** Snap a pixel rect to whole cells inside the grid (prototype p5:90). */
export function snapRect(rect: PixelRect, cw: number, ch: number, mode: DragMode): Rect {
  const w = clamp(Math.round(rect.w / cw), MIN_W, COLS);
  const h = clamp(Math.round(rect.h / ch), MIN_H, ROWS);
  const x = clamp(Math.round(rect.l / cw), 0, COLS - w);
  const y = clamp(Math.round(rect.t / ch), 0, ROWS - h);
  if (mode === "move") return { x, y, w, h };
  return { x, y, w: Math.min(w, COLS - x), h: Math.min(h, ROWS - y) };
}

/** The window whose title band (top min(1.2, h) rows) is under the pointer. */
export function swapTargetAt(wins: readonly TermWindow[], uid: string, px: number, py: number, cw: number, ch: number): TermWindow | null {
  return wins.find((win) => win.uid !== uid && !win.max &&
    px >= win.x * cw && px <= (win.x + win.w) * cw && py >= win.y * ch && py <= (win.y + Math.min(1.2, win.h)) * ch) ?? null;
}

export function swapWindows(wins: readonly TermWindow[], a: string, b: string): TermWindow[] {
  const first = wins.find((win) => win.uid === a);
  const second = wins.find((win) => win.uid === b);
  if (!first || !second || a === b) return [...wins];
  return wins.map((win) => (win.uid === a ? { ...win, ...rectOf(second), max: false } : win.uid === b ? { ...win, ...rectOf(first), max: false } : win));
}

export type PlaceResult = { ok: true; wins: TermWindow[]; changed: boolean } | { ok: false; blocker: TermWindow };

/** Move or resize a window to `rect`; a rect over another window is rejected (D4). */
export function placeWindow(wins: readonly TermWindow[], uid: string, rect: Rect): PlaceResult {
  const win = wins.find((candidate) => candidate.uid === uid);
  if (!win || !insideGrid(rect)) return { ok: true, wins: [...wins], changed: false };
  if (sameRect(win, rect)) return { ok: true, wins: [...wins], changed: false };
  const blocker = overlapping(wins, uid, rect);
  if (blocker) return { ok: false, blocker };
  return { ok: true, wins: wins.map((candidate) => (candidate.uid === uid ? { ...candidate, ...rect } : candidate)), changed: true };
}

/** Keyboard move (Shift+arrows) or resize (Ctrl/Cmd+Shift+arrows) by one cell. */
export function nudgeWindow(wins: readonly TermWindow[], uid: string, dx: number, dy: number, resize: boolean): PlaceResult {
  const win = wins.find((candidate) => candidate.uid === uid);
  if (!win) return { ok: true, wins: [...wins], changed: false };
  const rect = resize
    ? { x: win.x, y: win.y, w: clamp(win.w + dx, MIN_W, COLS - win.x), h: clamp(win.h + dy, MIN_H, ROWS - win.y) }
    : { x: clamp(win.x + dx, 0, COLS - win.w), y: clamp(win.y + dy, 0, ROWS - win.h), w: win.w, h: win.h };
  return placeWindow(wins, uid, rect);
}

/**
 * Tile only the windows already open (prototype p5:72-75): sorted by row then
 * column; 1-2 windows side by side, then 2, 3 or 4 columns; the last row and
 * column absorb leftover cells. Never opens or closes a window.
 */
export function tileWindows(wins: readonly TermWindow[]): TermWindow[] {
  const sorted = [...wins].sort((a, b) => a.y - b.y || a.x - b.x);
  const n = sorted.length;
  if (!n) return [];
  const cols = n <= 2 ? n : n <= 4 ? 2 : n <= 6 ? 3 : 4;
  const rows = Math.ceil(n / cols);
  const rowHeight = Math.floor(ROWS / rows);
  const rects = new Map<string, Rect>();
  sorted.forEach((win, index) => {
    const row = Math.floor(index / cols);
    const inRow = row === rows - 1 ? n - row * cols : cols;
    const column = index - row * cols;
    const width = Math.floor(COLS / inRow);
    const x = column * width;
    const y = row * rowHeight;
    rects.set(win.uid, { x, y, w: column === inRow - 1 ? COLS - x : width, h: row === rows - 1 ? ROWS - y : rowHeight });
  });
  return wins.map((win) => ({ ...win, ...(rects.get(win.uid) ?? rectOf(win)), max: false }));
}

// ---------------------------------------------------------------- undo

export interface UndoEntry {
  page: PageId;
  label: string;
  wins: TermWindow[];
  focus: string | null;
  /** Entries with the same key within UNDO_COALESCE_MS merge (keyboard moves). */
  key: string | null;
  at: number;
}

export function pushUndo(stack: readonly UndoEntry[], entry: UndoEntry): UndoEntry[] {
  const top = stack.at(-1);
  if (entry.key && top && top.key === entry.key && entry.at - top.at <= UNDO_COALESCE_MS) {
    // Keep the oldest snapshot so one Undo reverts the whole burst.
    return [...stack.slice(0, -1), { ...top, at: entry.at }];
  }
  return [...stack, entry].slice(-UNDO_LIMIT);
}

/**
 * Restore a snapshot's geometry and its set of windows. Windows still open
 * keep their current link, pin and state, because link, pin and page changes
 * are not undoable (D7); closed windows come back as they were.
 */
export function restoreSnapshot(current: readonly TermWindow[], snapshot: readonly TermWindow[]): TermWindow[] {
  const live = new Map(current.map((win) => [win.uid, win]));
  return snapshot.map((saved) => {
    const now = live.get(saved.uid);
    return now ? { ...now, ...rectOf(saved), max: saved.max, z: saved.z } : { ...saved, st: { ...saved.st } };
  });
}

// ---------------------------------------------------------------- rendering helpers

/** CSS placement in percent of the workspace, inset by half the gap. */
export function placeStyle(rect: Rect, max: boolean): { left: string; top: string; width: string; height: string } {
  if (max) return { left: "0px", top: "0px", width: "100%", height: "100%" };
  const pct = (value: number, total: number) => `${((value / total) * 100).toFixed(4)}%`;
  return {
    left: `calc(${pct(rect.x, COLS)} + ${GAP / 2}px)`,
    top: `calc(${pct(rect.y, ROWS)} + ${GAP / 2}px)`,
    width: `calc(${pct(rect.w, COLS)} - ${GAP}px)`,
    height: `calc(${pct(rect.h, ROWS)} - ${GAP}px)`,
  };
}

// ---------------------------------------------------------------- persistence validation

const STATE_KEY = /^[A-Za-z][A-Za-z0-9]{0,23}$/;
const UID = /^w\d{1,6}$/;
const isRecord = (value: unknown): value is Record<string, unknown> => Boolean(value) && typeof value === "object" && !Array.isArray(value);
const hasExactly = (value: Record<string, unknown>, keys: readonly string[]) =>
  Object.keys(value).length === keys.length && keys.every((key) => Object.hasOwn(value, key));

const WINDOW_KEYS = ["uid", "fn", "x", "y", "w", "h", "st", "link", "pin", "max", "z"] as const;

function validState(value: unknown): value is WindowState {
  if (!isRecord(value)) return false;
  const entries = Object.entries(value);
  return entries.length <= 16 && entries.every(([key, entry]) => STATE_KEY.test(key) &&
    ((typeof entry === "string" && entry.length <= 64) || (typeof entry === "number" && Number.isFinite(entry)) || typeof entry === "boolean"));
}

function validWindow(value: unknown, count: number): value is TermWindow {
  if (!isRecord(value) || !hasExactly(value, WINDOW_KEYS)) return false;
  const { uid, fn, x, y, w, h, st, link, pin, max, z } = value;
  return typeof uid === "string" && UID.test(uid) && typeof fn === "string" && isFnCode(fn) &&
    typeof x === "number" && typeof y === "number" && typeof w === "number" && typeof h === "number" && insideGrid({ x, y, w, h }) &&
    validState(st) && typeof link === "string" && (GROUPS as readonly string[]).includes(link) &&
    (pin === null || isSymbol(pin)) && typeof max === "boolean" && typeof z === "number" && Number.isInteger(z) && z >= 1 && z <= count;
}

export function validPage(value: unknown): value is PageLayout {
  if (!isRecord(value) || !hasExactly(value, ["wins", "focus"]) || !Array.isArray(value.wins)) return false;
  const wins: unknown[] = value.wins;
  if (wins.length > MAX_WINDOWS || !wins.every((win) => validWindow(win, wins.length))) return false;
  const typed = wins as TermWindow[];
  const uids = new Set(typed.map((win) => win.uid));
  if (uids.size !== typed.length || new Set(typed.map((win) => win.z)).size !== typed.length) return false;
  if (typed.some((win, index) => typed.slice(index + 1).some((other) => rectsOverlap(win, other)))) return false;
  return value.focus === null || (typeof value.focus === "string" && uids.has(value.focus));
}

export function validPages(value: unknown): value is Pages {
  if (!isRecord(value) || !hasExactly(value, PAGE_IDS) || !PAGE_IDS.every((id) => validPage(value[id]))) return false;
  const all = PAGE_IDS.flatMap((id) => (value[id] as PageLayout).wins.map((win) => win.uid));
  return new Set(all).size === all.length;
}

/** A saved page set: every page, or every page except some added later
 *  (an older browser record or account layout); completePages fills them. */
export function validSavedPages(value: unknown): value is Partial<Pages> {
  if (!isRecord(value)) return false;
  const present = PAGE_IDS.filter((id) => Object.hasOwn(value, id));
  const missing = PAGE_IDS.filter((id) => !Object.hasOwn(value, id));
  if (Object.keys(value).length !== present.length || !missing.every((id) => LATER_PAGES.includes(id))) return false;
  if (!present.every((id) => validPage(value[id]))) return false;
  const all = present.flatMap((id) => (value[id] as PageLayout).wins.map((win) => win.uid));
  return new Set(all).size === all.length;
}

/** Add any later page an older saved layout lacks, with its default windows
 *  numbered above every saved window id; saved pages are kept as they are. */
export function completePages(saved: Partial<Pages>, uidN: number): { pages: Pages; uidN: number } {
  const defaults = createDefaultPages().pages;
  let next = uidN;
  for (const id of PAGE_IDS) for (const win of saved[id]?.wins ?? []) next = Math.max(next, Number(win.uid.slice(1)) || 0);
  const pages = { ...saved } as Pages;
  for (const id of PAGE_IDS) {
    if (saved[id]) continue;
    const renamed = new Map<string, string>();
    const wins = defaults[id].wins.map((win) => {
      const uid = `w${++next}`;
      renamed.set(win.uid, uid);
      return { ...win, uid, st: { ...win.st } };
    });
    pages[id] = { wins, focus: defaults[id].focus ? renamed.get(defaults[id].focus) ?? null : null };
  }
  return { pages, uidN: next };
}

export function validGroups(value: unknown): value is Groups {
  return isRecord(value) && hasExactly(value, GROUPS) && GROUPS.every((group) => isSymbol(value[group]));
}

/** Field rules for the `fa-terminal-v1` preference record. */
export const TERMINAL_PREF_RULES: Record<keyof TerminalPrefs, (value: unknown) => boolean> = {
  page: (value) => typeof value === "string" && (PAGE_IDS as readonly string[]).includes(value),
  groups: validGroups,
  pages: validSavedPages,
  density: (value) => value === "s" || value === "m" || value === "l",
  uidN: (value) => typeof value === "number" && Number.isInteger(value) && value >= 0 && value < 1_000_000,
};

export function validTerminalPrefs(value: unknown): value is Partial<TerminalPrefs> {
  if (!isRecord(value)) return false;
  if (!Object.entries(value).every(([key, entry]) => Object.hasOwn(TERMINAL_PREF_RULES, key) && TERMINAL_PREF_RULES[key as keyof TerminalPrefs](entry))) return false;
  if (value.pages !== undefined && value.uidN !== undefined) {
    const pages = value.pages as Pages;
    const highest = Math.max(0, ...PAGE_IDS.flatMap((id) => (pages[id]?.wins ?? []).map((win) => Number(win.uid.slice(1)))));
    if ((value.uidN as number) < highest) return false;
  }
  return true;
}

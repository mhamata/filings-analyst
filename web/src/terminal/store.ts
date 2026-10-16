// The terminal's layout store: pages of windows, focus, link-group issuers,
// density, undo, command history and toasts. Geometry rules live in layout.ts;
// this store sequences them, records undo snapshots and reports results.
// Layout is browser-local (D10) under its own preference key; undo, command
// history and toasts stay in memory.
import { create } from "zustand";
import { persist } from "zustand/middleware";

import { preferenceStorage } from "../lib/preferenceStorage";
import { FUNCTIONS, GROUP_NAME, PAGE_DEFS, type FnCode, type GroupId, type PageId } from "./catalog";
import {
  assignGroup, closeWindow, cycleWindow, defaultPrefs, effectiveIssuer, focusWindow, loadTicker, nudgeWindow, openWindow,
  completePages, placeWindow, pushUndo, renumberZ, restoreSnapshot, swapWindows, tickerLoadMessage, tileWindows, validTerminalPrefs,
  type Density, type OpenOptions, type PageLayout, type Rect, type TermWindow, type TerminalPrefs, type TickerLoad,
  type UndoEntry, type WindowState,
} from "./layout";
import type { ParsedCommand } from "./parser";
import { windowTarget } from "./dock/context";
import { useDockStore } from "./dock/dockStore";

export const TERMINAL_STORAGE_KEY = "fa-terminal-v1";
export const HISTORY_LIMIT = 30;
const TOAST_LIMIT = 4;
const PAGE_NAME = new Map(PAGE_DEFS.map((page) => [page.id, page.name]));

export const DROP_TAKEN = "That space is taken. Drop on a title bar to swap.";
export const RESIZE_TAKEN = "That space is taken. Windows never overlap; resize into free space.";

export interface ToastAction { label: string; run: () => void }
export interface Toast {
  id: number;
  text: string;
  tone: "info" | "ok" | "err";
  actions: ToastAction[];
  ttl: number;
}

export interface CommandOutcome { ok: boolean; text: string }

interface TerminalState extends TerminalPrefs {
  undo: UndoEntry[];
  history: string[];
  toasts: Toast[];
  helpOpen: boolean;
  /** Bumped to replay a window's flash animation. */
  flash: { uid: string; n: number } | null;
  /** One cell's width over its height in pixels, for the split axis. */
  cellAspect: number;

  switchPage: (page: PageId) => void;
  focusWindow: (uid: string) => void;
  /** Focus a window and flash it (tray, switcher). */
  reveal: (uid: string) => void;
  cycleFocus: (backwards: boolean) => string | null;
  openFunction: (fn: FnCode, options?: OpenOptions) => { ok: boolean; uid: string | null };
  closeWindow: (uid: string) => void;
  /** Commit a drag; false when the drop was rejected (D4). */
  placeWindow: (uid: string, rect: Rect, kind: "move" | "resize") => boolean;
  swapWindows: (a: string, b: string) => void;
  tile: () => void;
  undoLast: () => void;
  toggleMaximize: (uid: string) => void;
  nudge: (uid: string, dx: number, dy: number, resize: boolean) => void;
  setLink: (uid: string, link: GroupId) => void;
  togglePin: (uid: string) => void;
  loadTicker: (ticker: string, fromUid?: string | null) => TickerLoad | null;
  setWindowState: (uid: string, patch: WindowState) => void;
  setDensity: (density: Density) => void;
  setHelpOpen: (open: boolean) => void;
  setCellAspect: (aspect: number) => void;
  runCommand: (command: ParsedCommand, ingested?: ReadonlySet<string> | null) => CommandOutcome;
  toast: (text: string, options?: Partial<Omit<Toast, "id" | "text">>) => void;
  dismissToast: (id: number) => void;
  reset: () => void;
}

const terminalStorage = preferenceStorage<TerminalPrefs>(TERMINAL_STORAGE_KEY, defaultPrefs(), validTerminalPrefs);
let toastId = 0;

const copyWins = (wins: readonly TermWindow[]) => wins.map((win) => ({ ...win, st: { ...win.st } }));

export const useTerminalStore = create<TerminalState>()(
  persist(
    (set, get) => {
      const current = (): PageLayout => get().pages[get().page];
      const setCurrent = (layout: PageLayout, extra: Partial<TerminalState> = {}) =>
        set({ pages: { ...get().pages, [get().page]: layout }, ...extra });
      const snapshot = (label: string, key: string | null = null) =>
        pushUndo(get().undo, { page: get().page, label, wins: copyWins(current().wins), focus: current().focus, key, at: Date.now() });
      const flashed = (uid: string) => ({ uid, n: (get().flash?.n ?? 0) + 1 });
      const toast: TerminalState["toast"] = (text, options = {}) => {
        const entry: Toast = { id: ++toastId, text, tone: options.tone ?? "info", actions: options.actions ?? [], ttl: options.ttl ?? 5200 };
        set({ toasts: [...get().toasts, entry].slice(-TOAST_LIMIT) });
      };
      const undoAction = (): ToastAction => ({ label: "Undo", run: () => get().undoLast() });
      const windowNamed = (uid: string) => current().wins.find((win) => win.uid === uid);

      return {
        ...defaultPrefs(),
        undo: [],
        history: [],
        toasts: [],
        helpOpen: false,
        flash: null,
        cellAspect: 1.4,

        switchPage: (page) => {
          if (page !== get().page) set({ page });
        },

        focusWindow: (uid) => {
          const next = focusWindow(current(), uid);
          if (next !== current()) setCurrent(next);
        },

        reveal: (uid) => {
          if (!windowNamed(uid)) return;
          setCurrent(focusWindow(current(), uid), { flash: flashed(uid) });
        },

        cycleFocus: (backwards) => {
          const uid = cycleWindow(current().wins, current().focus, backwards);
          if (uid) setCurrent(focusWindow(current(), uid), { flash: flashed(uid) });
          return uid;
        },

        openFunction: (fn, options = {}) => {
          const state = get();
          const result = openWindow(current(), fn, options, state.pages, state.uidN, state.cellAspect);
          if (!result.ok) {
            toast(result.reason === "full"
              ? "This page already holds 16 windows. Close one before opening another."
              : "There is no free space and no window large enough to split. Close or shrink a window first.", { tone: "err" });
            return { ok: false, uid: null };
          }
          const undo = result.reused ? state.undo : snapshot(`open ${fn}`);
          setCurrent(result.page, { uidN: result.uidN, undo, flash: flashed(result.uid) });
          return { ok: true, uid: result.uid };
        },

        closeWindow: (uid) => {
          const win = windowNamed(uid);
          if (!win) return;
          const undo = snapshot(`close ${win.fn}`);
          setCurrent(closeWindow(current(), uid), { undo });
          toast(`Closed ${win.fn}. Ctrl+Z restores it.`, { actions: [undoAction()] });
        },

        placeWindow: (uid, rect, kind) => {
          const win = windowNamed(uid);
          if (!win) return false;
          const result = placeWindow(current().wins, uid, rect);
          if (!result.ok) {
            toast(kind === "move" ? DROP_TAKEN : RESIZE_TAKEN, { tone: "err" });
            return false;
          }
          if (!result.changed) return true;
          setCurrent({ ...current(), wins: result.wins }, { undo: snapshot(`${kind} ${win.fn}`) });
          return true;
        },

        swapWindows: (a, b) => {
          const first = windowNamed(a);
          const second = windowNamed(b);
          if (!first || !second || a === b) return;
          const undo = snapshot(`swap ${first.fn} and ${second.fn}`);
          setCurrent({ ...current(), wins: swapWindows(current().wins, a, b) }, { undo });
          toast(`Swapped ${first.fn} and ${second.fn}.`, { actions: [undoAction()] });
        },

        tile: () => {
          const wins = current().wins;
          if (!wins.length) {
            toast("There are no windows on this page to tile.");
            return;
          }
          const undo = snapshot("tile");
          setCurrent({ ...current(), wins: tileWindows(wins) }, { undo });
          toast(`Tiled ${wins.length} open window${wins.length === 1 ? "" : "s"}. Nothing was opened or closed.`, { actions: [undoAction()] });
        },

        undoLast: () => {
          const entry = get().undo.at(-1);
          if (!entry) {
            toast("Nothing to undo.");
            return;
          }
          const pages = get().pages;
          const live = pages[entry.page];
          const wins = restoreSnapshot(live.wins, entry.wins);
          const focus = entry.focus && wins.some((win) => win.uid === entry.focus) ? entry.focus : (wins[0]?.uid ?? null);
          set({
            page: entry.page,
            pages: { ...pages, [entry.page]: { wins: renumberZ(wins, focus), focus } },
            undo: get().undo.slice(0, -1),
          });
          toast(`Undid: ${entry.label}.`, { tone: "ok" });
        },

        toggleMaximize: (uid) => {
          const layout = current();
          if (!layout.wins.some((win) => win.uid === uid)) return;
          const wins = layout.wins.map((win) => (win.uid === uid ? { ...win, max: !win.max } : win));
          setCurrent({ wins: renumberZ(wins, uid), focus: uid });
        },

        nudge: (uid, dx, dy, resize) => {
          const win = windowNamed(uid);
          if (!win || win.max) return;
          const result = nudgeWindow(current().wins, uid, dx, dy, resize);
          if (!result.ok) {
            toast(`${result.blocker.fn} is in the way. Windows never overlap.`, { tone: "err", ttl: 1800 });
            return;
          }
          if (!result.changed) return;
          const undo = snapshot(`keyboard ${resize ? "resize" : "move"} ${win.fn}`, `keyboard:${uid}`);
          setCurrent({ ...current(), wins: result.wins }, { undo });
        },

        setLink: (uid, link) => {
          const layout = current();
          setCurrent({ ...layout, wins: layout.wins.map((win) => (win.uid === uid ? { ...win, link, pin: null } : win)) });
        },

        togglePin: (uid) => {
          const layout = current();
          const groups = get().groups;
          setCurrent({ ...layout, wins: layout.wins.map((win) => (win.uid === uid
            ? { ...win, pin: win.pin ? null : effectiveIssuer(win, groups) } : win)) });
        },

        loadTicker: (ticker, fromUid) => {
          const layout = current();
          const fromId = fromUid === undefined ? layout.focus : fromUid;
          const from = layout.wins.find((win) => win.uid === fromId) ?? null;
          const result = loadTicker(layout.wins, get().groups, ticker, from);
          setCurrent({ ...layout, wins: result.wins }, { groups: result.groups });
          if (result.changed) toast(tickerLoadMessage(result, ticker, from?.fn), { tone: "ok" });
          return result;
        },

        setWindowState: (uid, patch) => {
          const pages = get().pages;
          for (const page of PAGE_DEFS) {
            const layout = pages[page.id];
            if (!layout.wins.some((win) => win.uid === uid)) continue;
            const wins = layout.wins.map((win) => (win.uid === uid ? { ...win, st: { ...win.st, ...patch } } : win));
            set({ pages: { ...pages, [page.id]: { ...layout, wins } } });
            return;
          }
        },

        setDensity: (density) => set({ density }),
        setHelpOpen: (open) => set({ helpOpen: open }),
        setCellAspect: (aspect) => {
          if (Number.isFinite(aspect) && aspect > 0 && Math.abs(aspect - get().cellAspect) > 0.01) set({ cellAspect: aspect });
        },

        runCommand: (command, ingested) => {
          set({ history: [command.raw, ...get().history.filter((entry) => entry !== command.raw)].slice(0, HISTORY_LIMIT) });
          const notes: string[] = [];
          if (command.page) {
            get().switchPage(command.page);
            notes.push(`Page: ${PAGE_NAME.get(command.page)}`);
          }
          if (command.action === "TILE") {
            get().tile();
            notes.push("Tiled the open windows");
          } else if (command.action === "UNDO") {
            const label = get().undo.at(-1)?.label;
            get().undoLast();
            notes.push(label ? `Undid: ${label}` : "Nothing to undo");
          } else if (command.action === "HELP") {
            get().setHelpOpen(true);
            notes.push("Keyboard and command help");
          } else if (command.action === "AI") {
            const focused = current().wins.find((win) => win.uid === current().focus) ?? null;
            const target = focused ? windowTarget(focused, get().groups) : null;
            useDockStore.getState().askAbout(target);
            notes.push(`AI dock · ask about ${target ? `${target.fn} · ${target.issuer}` : get().groups.red}`);
          }

          const { ticker, fn } = command;
          const options = command.options.length ? ` · ${command.options.join(" ")}` : "";
          const coverage = ticker && ingested && !ingested.has(ticker) ? ` · ${ticker} is not indexed in the corpus yet` : "";
          if (ticker && fn) {
            const layout = current();
            const focused = layout.wins.find((win) => win.uid === layout.focus) ?? null;
            const pinnedFocus = Boolean(focused?.pin && !FUNCTIONS[focused.fn].global);
            // Hazard 7: a pinned focused window cannot take a group, so the
            // command uses the red group and says so.
            const link: GroupId = focused && !pinnedFocus ? focused.link : "red";
            const result = assignGroup(layout.wins, get().groups, link, ticker);
            set({ groups: result.groups });
            if (result.changed) toast(tickerLoadMessage(result, ticker), { tone: "ok" });
            const opened = get().openFunction(fn, { st: command.st, link });
            const prefix = pinnedFocus && focused ? `${focused.fn} is pinned to ${focused.pin}, so the Red group is used · ` : "";
            notes.push(`${prefix}${GROUP_NAME[link]} group → ${ticker} · ${fn} ${FUNCTIONS[fn].title}${options}${coverage}`);
            if (!opened.ok) return { ok: false, text: notes.join(" · ") };
          } else if (ticker) {
            const layout = current();
            const from = layout.wins.find((win) => win.uid === layout.focus) ?? null;
            const result = get().loadTicker(ticker);
            notes.push(result?.kind === "pin" ? `${tickerLoadMessage(result, ticker, from?.fn)}${coverage}` : `${GROUP_NAME[result?.link ?? "red"]} group → ${ticker}${coverage}`);
          } else if (fn) {
            const opened = get().openFunction(fn, { st: command.st });
            if (!opened.ok) return { ok: false, text: `${fn} could not be opened on this page.` };
            const win = windowNamed(opened.uid ?? "");
            const target = FUNCTIONS[fn].global ? "all issuers" : win ? effectiveIssuer(win, get().groups) : "";
            notes.push(`${fn} ${FUNCTIONS[fn].title} · ${target}${options}`);
          }
          return { ok: true, text: notes.join(" · ") || "Done." };
        },

        toast,
        dismissToast: (id) => set({ toasts: get().toasts.filter((entry) => entry.id !== id) }),

        reset: () => {
          const fresh = defaultPrefs();
          set({ ...fresh, undo: [], history: [], flash: null, helpOpen: false });
          // Reset clears the saved layout, including a record this version
          // could not read; the defaults above need no stored copy.
          try {
            localStorage.removeItem(TERMINAL_STORAGE_KEY);
          } catch {
            // Storage that cannot be reached holds nothing to clear.
          }
          terminalStorage.removeItem(TERMINAL_STORAGE_KEY);
          toast("Layout reset to the default pages. Saved layout cleared from this browser.", { tone: "ok" });
        },
      };
    },
    {
      name: TERMINAL_STORAGE_KEY,
      storage: terminalStorage,
      partialize: (state): TerminalPrefs => ({ page: state.page, groups: state.groups, pages: state.pages, density: state.density, uidN: state.uidN }),
      // A layout saved before a page existed gets that page's defaults.
      merge: (persisted, current) => {
        const merged = { ...current, ...(persisted as Partial<TerminalPrefs>) };
        return { ...merged, ...completePages(merged.pages, merged.uidN) };
      },
    },
  ),
);

/** The focused window of the current page, if any. */
export function focusedWindow(state: Pick<TerminalState, "pages" | "page">): TermWindow | null {
  const layout = state.pages[state.page];
  return layout.wins.find((win) => win.uid === layout.focus) ?? null;
}

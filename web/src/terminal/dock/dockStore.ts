// The AI dock's own state, memory only (D10): whether the dock is shown (wide)
// or its bottom sheet is open (narrow), whether its issuer follows the focused
// window or is locked, the window an "AI" button asked about, one conversation
// id per issuer thread, the exact-filing scope chosen per issuer, and the
// stamp each question was sent with. The messages themselves stay in the
// shared chat store; this store never persists anything.
import { create } from "zustand";

import type { WebTiers } from "../../api/answers";
import { newId } from "../../state/chat";
import type { FnCode } from "../catalog";

/** The window an "AI" button or Ctrl/Cmd+J asked about. */
export interface AskTarget {
  uid: string;
  fn: FnCode;
  issuer: string;
}

/** What a question was sent with, shown on its bubble and in its coverage. */
export interface QuestionStamp {
  at: number;
  issuer: string;
  fn: FnCode | null;
  accessions: string[];
  enrich: boolean;
  webTiers: WebTiers;
}

/** Exact-filing questions take one or two accessions (contract FilingScope). */
export const MAX_SCOPE_FILINGS = 2;

interface DockData {
  /** Wide layout: the dock column is shown. */
  visible: boolean;
  /** Narrow layout: the bottom sheet is open. Closed by default. */
  sheetOpen: boolean;
  follow: boolean;
  locked: string | null;
  target: AskTarget | null;
  /** Bumped to move focus to the question box. */
  focusRequest: number;
  conversations: Record<string, string>;
  scopes: Record<string, string[]>;
  stamps: Record<string, QuestionStamp>;
}

interface DockState extends DockData {
  show: () => void;
  hide: () => void;
  toggle: () => void;
  openSheet: () => void;
  closeSheet: () => void;
  followFocus: () => void;
  lockTo: (issuer: string) => void;
  /** Show the dock (and the sheet), follow the window asked about, and focus
   *  the question box. A null target only focuses the box. */
  askAbout: (target: AskTarget | null) => void;
  requestFocus: () => void;
  /** The issuer thread's conversation id, minted on first use. */
  conversationFor: (issuer: string) => string;
  /** A fresh conversation id for the issuer; its old messages are dropped by the caller. */
  newThread: (issuer: string) => void;
  toggleFiling: (issuer: string, accession: string) => void;
  clearScope: (issuer: string) => void;
  stamp: (assistantId: string, stamp: QuestionStamp) => void;
  reset: () => void;
}

const initialData = (): DockData => ({
  visible: true,
  sheetOpen: false,
  follow: true,
  locked: null,
  target: null,
  focusRequest: 0,
  conversations: {},
  scopes: {},
  stamps: {},
});

export const useDockStore = create<DockState>()((set, get) => ({
  ...initialData(),

  show: () => set({ visible: true }),
  hide: () => set({ visible: false, sheetOpen: false }),
  toggle: () => set({ visible: !get().visible }),
  openSheet: () => set({ sheetOpen: true, visible: true }),
  closeSheet: () => set({ sheetOpen: false }),
  followFocus: () => set({ follow: true }),
  lockTo: (issuer) => set({ follow: false, locked: issuer.toUpperCase() }),

  askAbout: (target) => set({
    visible: true,
    sheetOpen: true,
    target,
    ...(target ? { follow: true } : {}),
    focusRequest: get().focusRequest + 1,
  }),
  requestFocus: () => set({ focusRequest: get().focusRequest + 1 }),

  conversationFor: (issuer) => {
    const key = issuer.toUpperCase();
    const existing = get().conversations[key];
    if (existing) return existing;
    const id = newId();
    set({ conversations: { ...get().conversations, [key]: id } });
    return id;
  },
  newThread: (issuer) => set({ conversations: { ...get().conversations, [issuer.toUpperCase()]: newId() } }),

  toggleFiling: (issuer, accession) => {
    const key = issuer.toUpperCase();
    const current = get().scopes[key] ?? [];
    const next = current.includes(accession)
      ? current.filter((entry) => entry !== accession)
      : current.length >= MAX_SCOPE_FILINGS ? current : [...current, accession];
    set({ scopes: { ...get().scopes, [key]: next } });
  },
  clearScope: (issuer) => set({ scopes: { ...get().scopes, [issuer.toUpperCase()]: [] } }),

  stamp: (assistantId, stamp) => set({ stamps: { ...get().stamps, [assistantId]: stamp } }),
  reset: () => set(initialData()),
}));

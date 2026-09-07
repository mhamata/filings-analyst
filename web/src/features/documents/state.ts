import { create } from "zustand";
import { useAppStore } from "../../state/store";
import { useChatStore } from "../../state/chat";

export interface DocumentTarget {
  ticker: string;
  accession?: string;
  form?: string;
  item?: string;
  documentId?: number;
  chunkId?: number;
  offset?: number;
  blockId?: string;
  selection?: DocumentSelection;
}

/** Literal UTF-16 offsets in one original block, never rewritten source text. */
export interface DocumentSelection {
  sourceKey: string;
  blockId: string;
  start: number;
  end: number;
  text: string;
}

export const useDocumentStore = create<{ target: DocumentTarget | null; setTarget: (target: DocumentTarget) => void }>()((set) => ({
  target: null,
  setTarget: (target) => set({ target }),
}));

export interface DocumentFindState {
  text: string;
  query: string;
  match: number;
  navigation: number;
  appliedNavigation: number;
  originTarget: DocumentTarget | null;
}
export const emptyDocumentFind: DocumentFindState = { text: "", query: "", match: 0, navigation: 0, appliedNavigation: 0, originTarget: null };

// Keep a small in-memory history across Reader placement/page remounts. Exact
// source and runtime mode isolate searches; this never writes research storage.
export const useDocumentFindStore = create<{
  searches: Record<string, DocumentFindState>;
  update: (key: string, patch: Partial<DocumentFindState>) => void;
  clearSynthetic: () => void;
}>()((set) => ({
  searches: {},
  update: (key, patch) => set((state) => ({ searches: Object.fromEntries([
    ...Object.entries(state.searches).filter(([existing]) => existing !== key).slice(-19),
    [key, { ...emptyDocumentFind, ...state.searches[key], ...patch }],
  ]) })),
  clearSynthetic: () => set((state) => ({ searches: Object.fromEntries(Object.entries(state.searches).filter(([key]) => {
    // Unknown identities are preserved. Only explicit synthetic source keys
    // belong to the reviewed demo reset, including their pending navigation.
    try { const identity: unknown = JSON.parse(key); return !Array.isArray(identity) || identity[0] !== true; }
    catch { return true; }
  })) })),
}));

/** Opening an exact source never substitutes a newer filing. */
export function openDocument(target: DocumentTarget): void {
  useDocumentStore.getState().setTarget(target);
  useAppStore.getState().setWorkTab("document");
  useChatStore.getState().setMobile("work");
}

export type SearchScope = "company" | "watchlist" | "all";
export const useSearchStore = create<{
  text: string; query: string; scope: SearchScope; form: string; item: string; offset: number; scopeIdentity: string | null;
}>()(() => ({ text: "", query: "", scope: "company", form: "", item: "", offset: 0, scopeIdentity: null }));

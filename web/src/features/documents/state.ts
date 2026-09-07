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
}

export const useDocumentStore = create<{ target: DocumentTarget | null; setTarget: (target: DocumentTarget) => void }>()((set) => ({
  target: null,
  setTarget: (target) => set({ target }),
}));

/** Opening an exact source never substitutes a newer filing. */
export function openDocument(target: DocumentTarget): void {
  useDocumentStore.getState().setTarget(target);
  useAppStore.getState().setWorkTab("document");
  useChatStore.getState().setMobile("work");
}

export type SearchScope = "company" | "watchlist" | "all";
export const useSearchStore = create<{
  text: string; query: string; scope: SearchScope; form: string; item: string; offset: number;
}>()(() => ({ text: "", query: "", scope: "company", form: "", item: "", offset: 0 }));

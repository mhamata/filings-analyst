import { create } from "zustand";
import { safeSource, validTicker } from "../charts/models";
import type { NewsItem } from "./models";

const PREFIX = "fa-headline-bookmark-v1:";
export interface HeadlineBookmark { id: string; item: NewsItem; synthetic: boolean; savedAt: string }
const identity = (item: NewsItem, synthetic: boolean) => `${synthetic ? "demo" : "live"}:${item.ticker}:${item.id}`;
const storageError = "Headline bookmarks are kept in this tab, but browser storage could not save them. Retry before closing this tab.";
const pending = new Map<string, HeadlineBookmark | null>();

function parseSaved(raw: string, key: string): HeadlineBookmark | null {
  const value = JSON.parse(raw) as HeadlineBookmark | { deleted: boolean } | null;
  if (value && "deleted" in value && value.deleted === true) return null;
  if (!value || !("item" in value)) throw new Error("Invalid bookmark");
  const item = value.item;
  if (typeof value.synthetic !== "boolean" || !item || typeof item.ticker !== "string" || !validTicker(item.ticker) || value.id !== key.slice(PREFIX.length) || value.id !== identity(item, value.synthetic) || typeof item.title !== "string" || typeof item.publisher !== "string" || !Number.isFinite(Date.parse(item.published_at)) || !Number.isFinite(Date.parse(value.savedAt)) || !["company", "regulatory", "community"].includes(item.category) || !["official", "press", "community"].includes(item.source_tier) || !value.synthetic && !safeSource(item.url)) throw new Error("Invalid bookmark");
  return value;
}

function read(): { bookmarks: HeadlineBookmark[]; error: string | null } {
  const values = new Map<string, HeadlineBookmark>();
  let error: string | null = null;
  try {
    for (let index = 0; index < localStorage.length; index++) {
      const key = localStorage.key(index);
      if (!key?.startsWith(PREFIX)) continue;
      try {
        const value = parseSaved(localStorage.getItem(key) ?? "null", key);
        if (value) values.set(value.id, value);
      } catch { error = "Some saved headline bookmarks could not be read and were left untouched."; }
    }
  } catch { error = storageError; }
  for (const [id, value] of pending) { if (value) values.set(id, value); else values.delete(id); }
  return { bookmarks: [...values.values()].sort((a, b) => b.savedAt.localeCompare(a.savedAt)), error };
}

interface BookmarkState {
  bookmarks: HeadlineBookmark[]; error: string | null;
  toggle: (item: NewsItem, synthetic: boolean) => void; remove: (id: string) => void; hydrate: () => void; retry: () => void;
}
export const useHeadlineBookmarks = create<BookmarkState>()((set, get) => {
  const flush = () => {
    try {
      for (const [id, value] of pending) {
        const key = PREFIX + id;
        const previous = localStorage.getItem(key);
        // Preserve an unreadable saved snapshot instead of replacing it silently.
        try { if (previous !== null) parseSaved(previous, key); }
        catch { set({ error: "This headline's saved record is unreadable and was left untouched. Your change remains in this tab." }); return; }
        localStorage.setItem(key, JSON.stringify(value ?? { deleted: true }));
        pending.delete(id);
      }
      set(read());
    } catch { set({ error: storageError }); }
  };
  return {
    ...read(),
    toggle: (item, synthetic) => {
      const id = identity(item, synthetic);
      const current = get().bookmarks;
      const exists = current.some((value) => value.id === id);
      if (!exists && current.length >= 100) { set({ error: "This browser has 100 headline bookmarks. Remove one before pinning another; existing bookmarks are kept." }); return; }
      const value = exists ? null : { id, item: structuredClone(item), synthetic, savedAt: new Date().toISOString() };
      pending.set(id, value);
      set({ bookmarks: exists ? current.filter((entry) => entry.id !== id) : [value!, ...current] });
      flush();
    },
    remove: (id) => {
      // Deletion is idempotent: a concurrent tab's tombstone must never become
      // an add when a reviewed list removes several saved demo bookmarks.
      if (!get().bookmarks.some((bookmark) => bookmark.id === id)) return;
      pending.set(id, null);
      set({ bookmarks: get().bookmarks.filter((bookmark) => bookmark.id !== id) });
      flush();
    },
    hydrate: () => { const snapshot = read(); set({ ...snapshot, error: pending.size ? storageError : snapshot.error }); },
    retry: flush,
  };
});
if (typeof window !== "undefined") window.addEventListener("storage", (event) => {
  if (event.key === null || event.key.startsWith(PREFIX)) useHeadlineBookmarks.getState().hydrate();
});

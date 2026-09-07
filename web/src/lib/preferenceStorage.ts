import { create } from "zustand";
import type { PersistStorage, StorageValue } from "zustand/middleware";

const unavailable = "Browser preferences could not be saved or confirmed. Your current choices stay in this tab; retry saving before closing.";
const unreadable = "Some saved browser preferences are unreadable and have been left untouched. Your current choices stay in this tab.";
const retries = new Map<string, () => void>();

export const usePreferencePersistence = create<{ warnings: Record<string, string>; retry: () => void }>(() => ({
  warnings: {}, retry: () => { for (const retry of retries.values()) retry(); },
}));

interface PreferenceStorage<T extends object> extends PersistStorage<T> {
  /** A reviewed reset expresses intent even when memory already has defaults. */
  saveExplicit: (preferences: Partial<T>) => void;
}

/** Nonthrowing preference storage leaves evidence/navigation in memory. Only
 * changed preference fields are queued; transient UI state and credentials
 * never enter this adapter. Unknown or unreadable saved records stay intact. */
export function preferenceStorage<T extends object>(name: string, defaults: T,
  valid: (value: unknown) => value is Partial<T>, storage: () => Storage = () => localStorage): PreferenceStorage<T> {
  let previous = { ...defaults };
  let pending: Partial<T> = {};
  const warn = (message: string | null) => usePreferencePersistence.setState((state) => {
    const warnings = { ...state.warnings };
    if (message) warnings[name] = message; else delete warnings[name];
    return { warnings };
  });
  const parse = (raw: string | null): StorageValue<T> | null => {
    if (raw === null) return null;
    const parsed: unknown = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("Unreadable preferences");
    const record = parsed as Record<string, unknown>;
    if (Object.keys(record).some((key) => key !== "state" && key !== "version") || record.version !== undefined && record.version !== 0 || !valid(record.state)) throw new Error("Unreadable preferences");
    return { state: { ...defaults, ...record.state }, version: 0 };
  };
  const read = (saved: Storage) => {
    const raw = saved.getItem(name);
    try { return parse(raw); }
    catch { warn(unreadable); return undefined; }
  };
  const flush = () => {
    try {
      const saved = storage(), current = read(saved);
      if (current === undefined) return;
      if (Object.keys(pending).length) {
        // Preserve another tab's unrelated preference changes. This shallow
        // schema contains only scalar choices and an atomic watchlist array.
        const state = { ...(current?.state ?? defaults), ...pending };
        saved.setItem(name, JSON.stringify({ state, version: 0 }));
        pending = {};
      }
      warn(null);
    } catch { warn(unavailable); }
  };
  retries.set(name, flush);
  return {
    saveExplicit: (preferences) => {
      if (!valid(preferences)) { warn(unreadable); return; }
      // Initial read failure can leave memory at defaults while storage holds
      // different choices. A confirmed reset must queue all reviewed fields,
      // not infer intent from a difference against those memory defaults.
      pending = { ...pending, ...preferences };
      previous = { ...previous, ...preferences };
      flush();
    },
    getItem: () => {
      try {
        const current = read(storage());
        if (current === undefined) return null;
        previous = { ...(current?.state ?? defaults), ...pending };
        if (!Object.keys(pending).length) warn(null);
        return current || Object.keys(pending).length ? { state: previous, version: 0 } : null;
      } catch { warn(unavailable); return null; }
    },
    setItem: (_key, value) => {
      // Invalid in-memory fields must not corrupt an existing valid record.
      if (!valid(value.state)) { warn(unreadable); return; }
      const changes = Object.fromEntries(Object.entries(value.state).filter(([key, next]) =>
        JSON.stringify(next) !== JSON.stringify(previous[key as keyof T]))) as Partial<T>;
      previous = { ...value.state };
      if (!Object.keys(changes).length) return;
      pending = { ...pending, ...changes }; flush();
    },
    removeItem: () => {
      try {
        const saved = storage();
        if (read(saved) === undefined) return;
        saved.removeItem(name); pending = {}; warn(null);
      } catch { warn(unavailable); }
    },
  };
}

export function preferenceFields(value: unknown, rules: Record<string, (value: unknown) => boolean>): boolean {
  return Boolean(value && typeof value === "object" && !Array.isArray(value) && Object.entries(value).every(([key, entry]) =>
    Object.hasOwn(rules, key) && rules[key](entry)));
}

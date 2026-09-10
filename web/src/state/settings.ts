// Visitor settings. The bring-your-own key lives in memory; "remember for this
// tab" mirrors it to sessionStorage (cleared when the tab closes), never to
// localStorage, never to a URL, never to a log line. The web background
// switch and the source tiers persist under "fa-settings-v1" without the key.
import { create } from "zustand";
import { persist } from "zustand/middleware";

import type { WebTiers } from "../api/answers";
import { preferenceFields, preferenceStorage } from "../lib/preferenceStorage";

const KEY_STORAGE = "fa-key";

export interface KeyStatus {
  masked: string | null;
  message: string | null;
}

interface SettingsState {
  apiKey: string | null;
  rememberKey: boolean;
  keyStatus: KeyStatus;
  /** The visitor's override; null follows the runtime default. */
  webEnabled: boolean | null;
  /** runtime.web_enrich_default, set once the runtime query resolves. */
  webDefault: boolean;
  webTiers: WebTiers;
  setKey: (key: string, masked?: string | null, message?: string | null) => void;
  clearKey: () => void;
  setRememberKey: (remember: boolean) => void;
  setKeyMessage: (message: string | null) => void;
  setWebEnabled: (enabled: boolean) => void;
  setWebDefault: (enabled: boolean) => void;
  setWebTiers: (tiers: WebTiers) => void;
}

function readRememberedKey(): string | null {
  try {
    return window.sessionStorage.getItem(KEY_STORAGE);
  } catch {
    return null;
  }
}

function rememberInTab(key: string | null): void {
  try {
    if (key) window.sessionStorage.setItem(KEY_STORAGE, key);
    else window.sessionStorage.removeItem(KEY_STORAGE);
  } catch {
    // Storage is blocked (private mode, policy): the key stays in memory only.
  }
}

/** "sk-…abcd": enough to recognise a key, never enough to reuse it. */
export function maskKey(key: string): string {
  return key.length > 10 ? `${key.slice(0, 3)}…${key.slice(-4)}` : "key set";
}

export function keyChipLabel(state: Pick<SettingsState, "apiKey" | "keyStatus">): string {
  if (!state.apiKey) return "key · none";
  return `key · ${state.keyStatus.masked ?? maskKey(state.apiKey)}`;
}

export function webEnabledOf(state: Pick<SettingsState, "webEnabled" | "webDefault">): boolean {
  return state.webEnabled ?? state.webDefault;
}

const remembered = readRememberedKey();
type WebPreferences = Pick<SettingsState, "webEnabled" | "webTiers">;
const webStorage = preferenceStorage<WebPreferences>("fa-settings-v1", { webEnabled: null, webTiers: "all" },
  (value): value is Partial<WebPreferences> => preferenceFields(value, {
    webEnabled: (entry) => entry === null || typeof entry === "boolean",
    webTiers: (entry) => typeof entry === "string" && ["all", "press", "official"].includes(entry),
  }));

/** Explicit reset intent includes only the two persisted web preferences. */
export function saveDefaultWebPreferences(): void {
  webStorage.saveExplicit({ webEnabled: null, webTiers: "all" });
}

export const useSettingsStore = create<SettingsState>()(
  persist(
    (set, get) => ({
      apiKey: remembered,
      rememberKey: remembered !== null,
      keyStatus: { masked: remembered ? maskKey(remembered) : null, message: null },
      webEnabled: null,
      webDefault: false,
      webTiers: "all",
      setKey: (key, masked = null, message = null) => {
        if (get().rememberKey) rememberInTab(key);
        set({ apiKey: key, keyStatus: { masked: masked ?? maskKey(key), message } });
      },
      clearKey: () => {
        rememberInTab(null);
        set({ apiKey: null, rememberKey: false, keyStatus: { masked: null, message: null } });
      },
      setRememberKey: (remember) => {
        rememberInTab(remember ? get().apiKey : null);
        set({ rememberKey: remember });
      },
      setKeyMessage: (message) => set({ keyStatus: { ...get().keyStatus, message } }),
      setWebEnabled: (enabled) => set({ webEnabled: enabled }),
      setWebDefault: (enabled) => set({ webDefault: enabled }),
      setWebTiers: (tiers) => set({ webTiers: tiers }),
    }),
    {
      name: "fa-settings-v1",
      storage: webStorage,
      // The key is deliberately absent: only preferences reach localStorage.
      partialize: (state) => ({ webEnabled: state.webEnabled, webTiers: state.webTiers }),
    },
  ),
);

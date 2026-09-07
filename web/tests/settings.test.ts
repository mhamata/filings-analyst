// The bring-your-own key lives in memory, mirrors to sessionStorage only when
// the visitor asks, and never reaches localStorage.
import { beforeEach, describe, expect, it } from "vitest";

import { keyChipLabel, maskKey, useSettingsStore, webEnabledOf } from "../src/state/settings";

const KEY = "sk-proj-abcdefghijklmnopqrstuvwxyz";

describe("settings store", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
    window.localStorage.clear();
    useSettingsStore.getState().clearKey();
    useSettingsStore.setState({ webEnabled: null, webDefault: false, webTiers: "all" });
  });

  it("masks a key to its first three and last four characters", () => {
    expect(maskKey(KEY)).toBe("sk-…wxyz");
    expect(maskKey("short")).toBe("key set");
  });

  it("labels the command bar chip from the key state", () => {
    expect(keyChipLabel({ apiKey: null, keyStatus: { masked: null, message: null } })).toBe("key · none");
    expect(keyChipLabel({ apiKey: KEY, keyStatus: { masked: null, message: null } })).toBe("key · sk-…wxyz");
    expect(keyChipLabel({ apiKey: KEY, keyStatus: { masked: "sk-…1234", message: null } })).toBe("key · sk-…1234");
  });

  it("keeps the key in memory only unless the tab remembers it", () => {
    useSettingsStore.getState().setKey(KEY);
    expect(useSettingsStore.getState().apiKey).toBe(KEY);
    expect(window.sessionStorage.getItem("fa-key")).toBeNull();
    expect(window.localStorage.getItem("fa-settings-v1") ?? "").not.toContain(KEY);

    useSettingsStore.getState().setRememberKey(true);
    expect(window.sessionStorage.getItem("fa-key")).toBe(KEY);
    expect(window.localStorage.getItem("fa-settings-v1") ?? "").not.toContain(KEY);

    useSettingsStore.getState().clearKey();
    expect(useSettingsStore.getState().apiKey).toBeNull();
    expect(window.sessionStorage.getItem("fa-key")).toBeNull();
  });

  it("follows the runtime default for web background until the visitor chooses", () => {
    expect(webEnabledOf(useSettingsStore.getState())).toBe(false);
    useSettingsStore.getState().setWebDefault(true);
    expect(webEnabledOf(useSettingsStore.getState())).toBe(true);
    useSettingsStore.getState().setWebEnabled(false);
    expect(webEnabledOf(useSettingsStore.getState())).toBe(false);
  });
});

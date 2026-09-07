import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { preferenceFields, preferenceStorage, usePreferencePersistence } from "../src/lib/preferenceStorage";
import { PreferenceStorageNotice } from "../src/features/settings/PreferenceStorageNotice";
import { openStandaloneEvidence } from "../src/features/evidence/open";
import { DEFAULT_WORKSPACE_PREFERENCES, useAppStore } from "../src/state/store";
import { useChatStore } from "../src/state/chat";
import { useSettingsStore } from "../src/state/settings";

type Preferences = { theme: string; watchlist: string[] };
const defaults: Preferences = { theme: "dark", watchlist: ["AAPL"] };
const record = (state: Preferences) => JSON.stringify({ state, version: 0 });
const original = record({ theme: "light", watchlist: ["META"] });
function adapter(name = "test-preferences", storage = () => localStorage) {
  return preferenceStorage<Preferences>(name, defaults, (value): value is Partial<Preferences> => preferenceFields(value, {
    theme: (entry) => typeof entry === "string", watchlist: (entry) => Array.isArray(entry) && entry.every((symbol) => typeof symbol === "string"),
  }), storage);
}

beforeEach(() => {
  localStorage.clear(); sessionStorage.clear();
  useAppStore.setState({ ...DEFAULT_WORKSPACE_PREFERENCES });
  useSettingsStore.setState({ apiKey: null, webEnabled: null, webTiers: "all" });
  localStorage.clear();
  usePreferencePersistence.setState({ warnings: {} });
  useChatStore.getState().reset();
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("browser preference persistence", () => {
  it("keeps navigation and exact evidence selection working when preference writes are denied", () => {
    const before = localStorage.getItem("fa-web-v1");
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("Quota denied"); });
    expect(() => {
      useAppStore.getState().setTheme(useAppStore.getState().theme === "light" ? "dark" : "light");
      useAppStore.getState().setWorkTab("document");
      openStandaloneEvidence({ id: "saved-source", ticker: "AAPL", title: "Exact source", is_synthetic: true,
        citations: [{ n: 1, ticker: "AAPL", accession: "demo-AAPL-10-K-2024", snippet: "Exact quote" }] }, "1");
    }).not.toThrow();
    expect([useChatStore.getState().evidence, useChatStore.getState().etab, useAppStore.getState().workTab,
      localStorage.getItem("fa-web-v1"), usePreferencePersistence.getState().warnings["fa-web-v1"]]).toEqual([
      { answerId: "saved-source", n: "1" }, "evidence", "document", before, expect.stringContaining("stay in this tab"),
    ]);
  });

  it("keeps the prior saved record intact until a pending preference write succeeds", () => {
    localStorage.setItem("test-preferences", original);
    const saved = adapter(); saved.getItem("test-preferences");
    const write = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("Full"); });
    saved.setItem("test-preferences", { state: { theme: "dark", watchlist: ["META"] }, version: 0 });
    expect(localStorage.getItem("test-preferences")).toBe(original);
    write.mockRestore(); usePreferencePersistence.getState().retry();
    expect([JSON.parse(localStorage.getItem("test-preferences")!).state, usePreferencePersistence.getState().warnings["test-preferences"]]).toEqual([{ theme: "dark", watchlist: ["META"] }, undefined]);
  });

  it("restores the last successful preferences in a fresh reader", () => {
    localStorage.setItem("test-preferences", original);
    expect(adapter().getItem("test-preferences")).toEqual({ state: { theme: "light", watchlist: ["META"] }, version: 0 });
  });

  it("retains pending choices during a rehydrate without claiming they were saved", () => {
    localStorage.setItem("test-preferences", original); const saved = adapter(); saved.getItem("test-preferences");
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("Full"); });
    saved.setItem("test-preferences", { state: { theme: "dark", watchlist: ["META"] }, version: 0 });
    expect([saved.getItem("test-preferences"), localStorage.getItem("test-preferences"), usePreferencePersistence.getState().warnings["test-preferences"]]).toEqual([
      { state: { theme: "dark", watchlist: ["META"] }, version: 0 }, original, expect.stringContaining("stay in this tab"),
    ]);
  });

  it.each(["{invalid", JSON.stringify({ version: 1, state: defaults }), JSON.stringify({ version: 0, state: { theme: 8 } }),
    JSON.stringify({ version: 0, state: { ...defaults, private_future_field: "retain" } })])("leaves unreadable or unknown saved preferences untouched: %s", (raw) => {
    localStorage.setItem("test-preferences", raw); const saved = adapter();
    saved.getItem("test-preferences"); saved.setItem("test-preferences", { state: { theme: "light", watchlist: ["MSFT"] }, version: 0 });
    saved.saveExplicit(defaults);
    usePreferencePersistence.getState().retry();
    expect([localStorage.getItem("test-preferences"), usePreferencePersistence.getState().warnings["test-preferences"]]).toEqual([raw, expect.stringContaining("left untouched")]);
  });

  it("does not overwrite an unseen watchlist after an initial read outage", () => {
    localStorage.setItem("test-preferences", original); let blocked = true;
    const saved = adapter("test-preferences", () => { if (blocked) throw new Error("Denied"); return localStorage; });
    expect(saved.getItem("test-preferences")).toBeNull();
    saved.setItem("test-preferences", { state: { theme: "system", watchlist: ["AAPL"] }, version: 0 });
    blocked = false; usePreferencePersistence.getState().retry();
    expect(JSON.parse(localStorage.getItem("test-preferences")!).state).toEqual({ theme: "system", watchlist: ["META"] });
  });

  it("persists an explicit reset after an initial read outage even when memory already has defaults", () => {
    localStorage.setItem("test-preferences", original); let blocked = true;
    const saved = adapter("test-preferences", () => { if (blocked) throw new Error("Denied"); return localStorage; });
    expect(saved.getItem("test-preferences")).toBeNull();
    saved.setItem("test-preferences", { state: defaults, version: 0 });
    saved.saveExplicit(defaults);
    expect(localStorage.getItem("test-preferences")).toBe(original);
    blocked = false; usePreferencePersistence.getState().retry();
    expect([adapter().getItem("test-preferences"), usePreferencePersistence.getState().warnings["test-preferences"]]).toEqual([{ state: defaults, version: 0 }, undefined]);
  });

  it("preserves another tab's unrelated watchlist while saving an appearance change", () => {
    localStorage.setItem("test-preferences", original); const saved = adapter(); saved.getItem("test-preferences");
    localStorage.setItem("test-preferences", record({ theme: "light", watchlist: ["NVDA"] }));
    saved.setItem("test-preferences", { state: { theme: "dark", watchlist: ["META"] }, version: 0 });
    expect(JSON.parse(localStorage.getItem("test-preferences")!).state).toEqual({ theme: "dark", watchlist: ["NVDA"] });
  });

  it("does not write preferences for a transient pane change", () => {
    const write = vi.spyOn(Storage.prototype, "setItem");
    useAppStore.getState().setEvidenceOpen(!useAppStore.getState().evidenceOpen);
    expect(write).not.toHaveBeenCalled();
  });

  it("rejects array-valued appearance choices without coercing them to valid strings", async () => {
    const raw = JSON.stringify({ state: { theme: ["dark"] }, version: 0 });
    localStorage.setItem("fa-web-v1", raw);
    await useAppStore.persist.rehydrate();
    useAppStore.getState().setDensity(useAppStore.getState().density === "compact" ? "comfortable" : "compact");
    expect([localStorage.getItem("fa-web-v1"), Array.isArray(useAppStore.getState().theme)]).toEqual([raw, false]);
  });

  it("rejects malformed web preferences while preserving the memory-only key", async () => {
    useSettingsStore.getState().setKey("private-test-key");
    const raw = JSON.stringify({ state: { webTiers: ["official"] }, version: 0 });
    localStorage.setItem("fa-settings-v1", raw);
    await useSettingsStore.persist.rehydrate();
    useSettingsStore.getState().setWebEnabled(true);
    expect([localStorage.getItem("fa-settings-v1"), useSettingsStore.getState().apiKey, Array.isArray(useSettingsStore.getState().webTiers)]).toEqual([raw, "private-test-key", false]);
  });

  it("never queues or stores the API key with web preferences, including a failed write and retry", () => {
    const secret = "private-test-key-not-real";
    const attempted: string[] = [];
    const write = vi.spyOn(Storage.prototype, "setItem").mockImplementation((_key, value) => { attempted.push(value); throw new Error("Full"); });
    expect(() => {
      useSettingsStore.getState().setKey(secret);
      useSettingsStore.getState().setWebDefault(true);
      useSettingsStore.getState().setWebTiers("official");
    }).not.toThrow();
    expect(attempted.join("\n")).not.toContain(secret);
    write.mockRestore(); usePreferencePersistence.getState().retry();
    expect(JSON.parse(localStorage.getItem("fa-settings-v1")!).state).toEqual({ webEnabled: null, webTiers: "official" });
    expect(useSettingsStore.getState().apiKey).toBe(secret);
  });

  it("shows one warning and one retry control for a shared browser-storage failure", () => {
    const first = adapter("first-preferences", () => { throw new Error("Denied"); });
    const second = adapter("second-preferences", () => { throw new Error("Denied"); });
    first.getItem("first-preferences"); second.getItem("second-preferences");
    const { container } = render(<PreferenceStorageNotice />);
    expect([screen.getAllByRole("alert").length, container.querySelectorAll("p").length,
      screen.getAllByRole("button", { name: "Retry saving preferences" }).length]).toEqual([1, 1, 1]);
  });

  it("clears the displayed warning only after a successful retry", () => {
    let blocked = true;
    const saved = adapter("retry-preferences", () => { if (blocked) throw new Error("Denied"); return localStorage; });
    saved.setItem("retry-preferences", { state: { theme: "light", watchlist: ["AAPL"] }, version: 0 });
    render(<PreferenceStorageNotice />);
    fireEvent.click(screen.getByRole("button", { name: "Retry saving preferences" }));
    expect(screen.getByRole("alert")).toBeInTheDocument();
    // Replace earlier test adapters' unavailable handles before retrying all.
    adapter("first-preferences"); adapter("second-preferences");
    blocked = false; act(() => usePreferencePersistence.getState().retry());
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});

import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createResearchStore, NOTE_PREFIX, PIN_PREFIX } from "../src/features/research/store";
import { ResearchPane } from "../src/features/research/ResearchPane";
import { useAppStore } from "../src/state/store";

let store: ReturnType<typeof createResearchStore>;
vi.mock("../src/features/research/store", async (importOriginal) => {
  const original = await importOriginal<typeof import("../src/features/research/store")>();
  return { ...original, useResearchStore: () => store() };
});
vi.mock("../src/features/alerts/AlertsPane", () => ({ AlertsPane: () => null }));

const firstSave = "2026-09-07T18:00:00.000Z";
const laterSave = "2026-09-07T19:00:00.000Z";
const savedRecord = (text: string, savedAt?: string) => JSON.stringify({ version: 2, ticker: "AAPL", text, revision: crypto.randomUUID(), savedAt });

beforeEach(() => {
  localStorage.clear(); vi.useFakeTimers(); vi.setSystemTime(firstSave);
  useAppStore.setState({ ticker: "AAPL" }); store = createResearchStore();
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.useRealTimers(); });

describe("note saved status", () => {
  it("shows an unknown save time for an existing note without inventing one", () => {
    localStorage.setItem(NOTE_PREFIX + "AAPL", savedRecord("Legacy note")); store = createResearchStore();
    const { container } = render(<ResearchPane />);
    expect([screen.getByRole("status").textContent, container.querySelector("time")]).toEqual([
      "Saved in this browser · Save time unknown", null,
    ]);
  });
  it("shows the successful save time after editing the company note", () => {
    const { container } = render(<ResearchPane />);
    fireEvent.change(screen.getByRole("textbox", { name: "Notes for AAPL" }), { target: { value: "My research" } });
    expect([screen.getByRole("status").textContent?.startsWith("Saved in this browser · Last saved"),
      container.querySelector("time")?.getAttribute("datetime")]).toEqual([true, firstSave]);
  });
  it("shows an unsaved edit beside its prior successful save time when browser storage fails", () => {
    store.getState().setNote("AAPL", "Saved text"); const { container } = render(<ResearchPane />);
    vi.setSystemTime(laterSave); vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("Storage full"); });
    fireEvent.change(screen.getByRole("textbox", { name: "Notes for AAPL" }), { target: { value: "New unsaved text" } });
    expect([screen.getByRole("status").textContent?.startsWith("Unsaved changes in this tab"),
      container.querySelector("time")?.getAttribute("datetime")]).toEqual([true, firstSave]);
  });
  it("shows conflict state until the chosen saved version supplies its own timestamp", () => {
    store.getState().setNote("AAPL", "Local text"); const { container } = render(<ResearchPane />);
    localStorage.setItem(NOTE_PREFIX + "AAPL", savedRecord("Remote text", laterSave)); act(() => store.getState().hydrate());
    expect(screen.getByRole("status")).toHaveTextContent("Conflict with another tab");
    fireEvent.click(screen.getByRole("button", { name: "Use the other saved version" }));
    expect([screen.getByRole("status").textContent?.startsWith("Saved in this browser"),
      container.querySelector("time")?.getAttribute("datetime")]).toEqual([true, laterSave]);
  });
  it("shows save status unavailable with the prior timestamp when its saved record becomes unreadable", () => {
    store.getState().setNote("AAPL", "Preserved local text"); const { container } = render(<ResearchPane />);
    localStorage.setItem(NOTE_PREFIX + "AAPL", "{unreadable"); act(() => store.getState().hydrate());
    expect([screen.getByRole("status").textContent?.startsWith("Save status unavailable"),
      container.querySelector("time")?.getAttribute("datetime"),
      (screen.getByRole("textbox", { name: "Notes for AAPL" }) as HTMLTextAreaElement).value,
      localStorage.getItem(NOTE_PREFIX + "AAPL")]).toEqual([
      true, firstSave, "Preserved local text", "{unreadable",
    ]);
  });
  it("keeps the saved-note status when an unrelated saved pin is unreadable", () => {
    store.getState().setNote("AAPL", "Saved text"); render(<ResearchPane />);
    localStorage.setItem(PIN_PREFIX + "bad-pin", "{unreadable"); act(() => store.getState().hydrate());
    expect(screen.getByRole("status")).toHaveTextContent("Saved in this browser");
  });
});

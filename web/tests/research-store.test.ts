import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createResearchPin, createResearchStore, normalizeCitation, NOTE_PREFIX, PIN_PREFIX, useResearchStore, type ResearchPin } from "../src/features/research/store";
import { researchMemo } from "../src/features/research/export";
import type { Citation } from "../src/api/answers";

function memoryStorage(): Storage {
  const values = new Map<string, string>();
  return {
    get length() { return values.size; },
    key: (index) => [...values.keys()][index] ?? null,
    getItem: (key) => values.get(key) ?? null,
    setItem: (key, value) => { values.set(key, value); },
    removeItem: (key) => { values.delete(key); },
    clear: () => { values.clear(); },
  };
}
const fact = (id = "F1", ticker = "AAPL"): Citation => ({ n: id, ticker, header: "Revenue", snippet: "Revenue source", value: 10, unit: "USD", accession: "0000320193-25-000079", evidence_span: { kind: "structured_fact", value: 10, unit: "USD" } });
const pin = (ticker = "AAPL"): ResearchPin => createResearchPin(fact("F1", ticker), () => null, false)!;
const noteRecord = (ticker: string, text: string) => JSON.stringify({ version: 2, ticker, text, revision: crypto.randomUUID() });

beforeEach(() => { vi.restoreAllMocks(); localStorage.clear(); });
afterEach(() => { vi.useRealTimers(); });

describe("note save timestamps", () => {
  const firstSave = "2026-09-07T18:00:00.000Z";
  const laterSave = "2026-09-07T19:00:00.000Z";
  const savedRecord = (text: string, savedAt: string) => JSON.stringify({ version: 2, ticker: "AAPL", text, revision: crypto.randomUUID(), savedAt });
  beforeEach(() => { vi.useFakeTimers(); vi.setSystemTime(firstSave); });

  it("persists and reloads the successful save time for the same company", () => {
    const storage = memoryStorage(), store = createResearchStore(() => storage);
    store.getState().setNote("AAPL", "Saved research");
    expect([JSON.parse(storage.getItem(NOTE_PREFIX + "AAPL")!).savedAt,
      createResearchStore(() => storage).getState().noteSavedAt.AAPL, store.getState().unsavedNotes.AAPL]).toEqual([firstSave, firstSave, undefined]);
  });
  it("keeps legacy note timestamps unknown without writing a migration", () => {
    const storage = memoryStorage();
    storage.setItem("fa-research-v1", JSON.stringify({ notes: { AAPL: "Legacy Apple" }, pins: [] }));
    const oldRecord = noteRecord("MSFT", "Existing Microsoft"); storage.setItem(NOTE_PREFIX + "MSFT", oldRecord);
    const state = createResearchStore(() => storage).getState();
    expect([state.noteSavedAt, storage.getItem(NOTE_PREFIX + "AAPL"), storage.getItem(NOTE_PREFIX + "MSFT")]).toEqual([
      { AAPL: null, MSFT: null }, null, oldRecord,
    ]);
  });
  it("does not assign a save time to a failed first write and timestamps its successful retry", () => {
    const storage = memoryStorage(), store = createResearchStore(() => storage);
    const write = vi.spyOn(storage, "setItem").mockImplementation(() => { throw new Error("Storage full"); });
    store.getState().setNote("AAPL", "Pending research");
    expect([store.getState().noteSavedAt.AAPL, store.getState().unsavedNotes.AAPL]).toEqual([undefined, true]);
    write.mockRestore(); vi.setSystemTime(laterSave); store.getState().retryPersistence();
    expect([store.getState().noteSavedAt.AAPL, store.getState().unsavedNotes.AAPL, store.getState().notes.AAPL]).toEqual([laterSave, undefined, "Pending research"]);
  });
  it("retains the last successful timestamp through a failed edit and hydration", () => {
    const storage = memoryStorage(), store = createResearchStore(() => storage);
    store.getState().setNote("AAPL", "Saved research"); vi.setSystemTime(laterSave);
    vi.spyOn(storage, "setItem").mockImplementation(() => { throw new Error("Storage full"); });
    store.getState().setNote("AAPL", "Unsaved addition"); store.getState().hydrate();
    expect([store.getState().noteSavedAt.AAPL, store.getState().unsavedNotes.AAPL, store.getState().notes.AAPL]).toEqual([firstSave, true, "Unsaved addition"]);
  });
  it("adopts the actual selected saved version time when resolving a conflict", () => {
    const storage = memoryStorage(), store = createResearchStore(() => storage);
    store.getState().setNote("AAPL", "My text"); storage.setItem(NOTE_PREFIX + "AAPL", savedRecord("Other version", laterSave)); store.getState().hydrate();
    expect([store.getState().noteSavedAt.AAPL, store.getState().unsavedNotes.AAPL]).toEqual([firstSave, true]);
    store.getState().resolveNoteConflict("AAPL", "use-saved");
    expect([store.getState().noteSavedAt.AAPL, store.getState().unsavedNotes.AAPL, store.getState().noteConflicts.AAPL]).toEqual([laterSave, undefined, undefined]);
  });
  it("does not timestamp a failed keep-local conflict write", () => {
    const storage = memoryStorage(), store = createResearchStore(() => storage);
    store.getState().setNote("AAPL", "My text"); storage.setItem(NOTE_PREFIX + "AAPL", savedRecord("Other version", laterSave)); store.getState().hydrate();
    vi.spyOn(storage, "setItem").mockImplementation(() => { throw new Error("Storage full"); });
    vi.setSystemTime(laterSave); store.getState().resolveNoteConflict("AAPL", "keep-local");
    expect([store.getState().noteSavedAt.AAPL, store.getState().unsavedNotes.AAPL, store.getState().notes.AAPL]).toEqual([firstSave, true, "My text"]);
  });
  it("clears a pending conflict when a readable saved record already contains the local text", () => {
    const storage = memoryStorage(), store = createResearchStore(() => storage);
    store.getState().setNote("AAPL", "My text"); storage.setItem(NOTE_PREFIX + "AAPL", savedRecord("Other version", laterSave)); store.getState().hydrate();
    storage.setItem(NOTE_PREFIX + "AAPL", savedRecord("My text", laterSave)); store.getState().hydrate();
    expect([store.getState().noteSavedAt.AAPL, store.getState().unsavedNotes.AAPL, store.getState().noteConflicts.AAPL]).toEqual([laterSave, undefined, undefined]);
  });
  it("keeps each company's save time through unrelated writes from another tab", () => {
    const storage = memoryStorage(), first = createResearchStore(() => storage), second = createResearchStore(() => storage);
    first.getState().setNote("AAPL", "Apple"); vi.setSystemTime(laterSave); second.getState().setNote("MSFT", "Microsoft"); first.getState().hydrate();
    expect(first.getState().noteSavedAt).toEqual({ AAPL: firstSave, MSFT: laterSave });
  });
  it("marks an unreadable saved note unconfirmed without overwriting its record or known local text", () => {
    const storage = memoryStorage(), store = createResearchStore(() => storage);
    store.getState().setNote("AAPL", "Last known saved text"); storage.setItem(NOTE_PREFIX + "AAPL", "{unreadable");
    const write = vi.spyOn(storage, "setItem"); store.getState().hydrate(); store.getState().retryPersistence();
    expect([store.getState().notes.AAPL, store.getState().noteSavedAt.AAPL, store.getState().unconfirmedNotes.AAPL,
      store.getState().unsavedNotes.AAPL, storage.getItem(NOTE_PREFIX + "AAPL"), write.mock.calls.length]).toEqual([
      "Last known saved text", firstSave, true, undefined, "{unreadable", 0,
    ]);
  });
  it("clears unavailable status only after confirming the restored note record", () => {
    const storage = memoryStorage(), store = createResearchStore(() => storage);
    store.getState().setNote("AAPL", "Saved text"); const original = storage.getItem(NOTE_PREFIX + "AAPL")!;
    storage.setItem(NOTE_PREFIX + "AAPL", "{unreadable"); store.getState().hydrate();
    storage.setItem(NOTE_PREFIX + "AAPL", original); const write = vi.spyOn(storage, "setItem"); store.getState().hydrate();
    expect([store.getState().unconfirmedNotes.AAPL, store.getState().noteSavedAt.AAPL, write.mock.calls.length]).toEqual([undefined, firstSave, 0]);
  });
  it("keeps readable notes confirmed when an unrelated pin record is malformed", () => {
    const storage = memoryStorage(), store = createResearchStore(() => storage);
    store.getState().setNote("AAPL", "Saved text"); storage.setItem(PIN_PREFIX + "bad-pin", "{unreadable"); store.getState().hydrate();
    expect([store.getState().unconfirmedNotes.AAPL, Boolean(store.getState().storageError)]).toEqual([undefined, true]);
  });
  it("keeps readable legacy notes confirmed when only a legacy pin is malformed", () => {
    const storage = memoryStorage(); storage.setItem("fa-research-v1", JSON.stringify({ notes: { AAPL: "Legacy text" }, pins: [{ invalid: true }] }));
    const state = createResearchStore(() => storage).getState();
    expect([state.notes.AAPL, state.unconfirmedNotes.AAPL, Boolean(state.storageError)]).toEqual(["Legacy text", undefined, true]);
  });
  it("preserves the prior timestamp but marks confirmation unavailable when reading storage fails", () => {
    const storage = memoryStorage(), store = createResearchStore(() => storage);
    store.getState().setNote("AAPL", "Saved text"); vi.spyOn(storage, "getItem").mockImplementation(() => { throw new Error("Storage denied"); });
    store.getState().hydrate();
    expect([store.getState().notes.AAPL, store.getState().noteSavedAt.AAPL, store.getState().unconfirmedNotes.AAPL]).toEqual(["Saved text", firstSave, true]);
  });
});

describe("research persistence", () => {
  it("keeps unrelated company notes when two tabs write from stale snapshots", () => {
    const storage = memoryStorage();
    const first = createResearchStore(() => storage), second = createResearchStore(() => storage);
    first.getState().setNote("AAPL", "Apple research");
    second.getState().setNote("MSFT", "Microsoft research");
    expect(createResearchStore(() => storage).getState().notes).toEqual({ AAPL: "Apple research", MSFT: "Microsoft research" });
  });
  it("does not remove pins saved by another tab when a stale tab removes its own pin", () => {
    const storage = memoryStorage();
    const first = createResearchStore(() => storage), second = createResearchStore(() => storage);
    const apple = pin(), microsoft = pin("MSFT");
    first.getState().addPin(apple); second.getState().addPin(microsoft); first.getState().removePin(apple.id);
    expect(createResearchStore(() => storage).getState().pins.map((entry) => entry.id)).toEqual([microsoft.id]);
  });
  it("preserves the read-only legacy backup after note changes and explicit pin removal", () => {
    const storage = memoryStorage(), source = pin();
    const legacy = JSON.stringify({ notes: { AAPL: "Original notes" }, pins: [source] });
    storage.setItem("fa-research-v1", legacy);
    const store = createResearchStore(() => storage);
    store.getState().setNote("AAPL", "Updated notes"); store.getState().removePin(source.id);
    expect([storage.getItem("fa-research-v1"), createResearchStore(() => storage).getState().pins.length]).toEqual([legacy, 0]);
  });
  it("preserves local text and surfaces a same-company conflict before overwriting a newer note", () => {
    const storage = memoryStorage();
    const first = createResearchStore(() => storage), second = createResearchStore(() => storage);
    first.getState().setNote("AAPL", "From first tab"); second.getState().setNote("AAPL", "From second tab");
    expect([second.getState().notes.AAPL, second.getState().noteConflicts.AAPL, JSON.parse(storage.getItem(NOTE_PREFIX + "AAPL")!).text]).toEqual([
      "From second tab", { localText: "From second tab", savedText: "From first tab" }, "From first tab",
    ]);
  });
  it("retains a later local edit while a same-company conflict is unresolved", () => {
    const storage = memoryStorage(), store = createResearchStore(() => storage);
    store.getState().setNote("AAPL", "Local draft"); storage.setItem(NOTE_PREFIX + "AAPL", noteRecord("AAPL", "Remote draft"));
    store.getState().hydrate(); store.getState().setNote("AAPL", "Local draft with addition");
    expect(store.getState().noteConflicts.AAPL.localText).toBe("Local draft with addition");
  });
  it("keeps the local version only after explicit conflict resolution", () => {
    const storage = memoryStorage(), store = createResearchStore(() => storage);
    store.getState().setNote("AAPL", "Local draft"); storage.setItem(NOTE_PREFIX + "AAPL", noteRecord("AAPL", "Remote draft"));
    store.getState().hydrate(); store.getState().resolveNoteConflict("AAPL", "keep-local");
    expect([JSON.parse(storage.getItem(NOTE_PREFIX + "AAPL")!).text, store.getState().noteConflicts]).toEqual(["Local draft", {}]);
  });
  it("loads the current saved version at conflict resolution instead of an older conflict snapshot", () => {
    const storage = memoryStorage(), store = createResearchStore(() => storage);
    store.getState().setNote("AAPL", "Local draft"); storage.setItem(NOTE_PREFIX + "AAPL", noteRecord("AAPL", "Remote first")); store.getState().hydrate();
    storage.setItem(NOTE_PREFIX + "AAPL", noteRecord("AAPL", "Remote newest")); store.getState().resolveNoteConflict("AAPL", "use-saved");
    expect(store.getState().notes.AAPL).toBe("Remote newest");
  });
  it("keeps pending edits through a failed save and hydration then retries them", () => {
    const storage = memoryStorage(), store = createResearchStore(() => storage);
    const write = vi.spyOn(storage, "setItem").mockImplementation(() => { throw new DOMException("Full", "QuotaExceededError"); });
    store.getState().setNote("AAPL", "Unsaved draft"); store.getState().hydrate();
    expect([store.getState().notes.AAPL, Boolean(store.getState().storageError)]).toEqual(["Unsaved draft", true]);
    write.mockRestore(); store.getState().retryPersistence();
    expect([JSON.parse(storage.getItem(NOTE_PREFIX + "AAPL")!).text, store.getState().storageError]).toEqual(["Unsaved draft", null]);
  });
  it("keeps a pin snapshot through a quota error and saves it on retry", () => {
    const storage = memoryStorage(), store = createResearchStore(() => storage), source = pin();
    const write = vi.spyOn(storage, "setItem").mockImplementation(() => { throw new Error("storage denied"); });
    store.getState().addPin(source); store.getState().hydrate(); write.mockRestore(); store.getState().retryPersistence();
    expect(createResearchStore(() => storage).getState().pins[0].id).toBe(source.id);
  });
  it("does not discard a pending conflict when reading the saved version fails", () => {
    const storage = memoryStorage(), store = createResearchStore(() => storage);
    store.getState().setNote("AAPL", "Local draft"); storage.setItem(NOTE_PREFIX + "AAPL", noteRecord("AAPL", "Remote draft")); store.getState().hydrate();
    vi.spyOn(storage, "getItem").mockImplementation(() => { throw new Error("storage denied"); });
    store.getState().resolveNoteConflict("AAPL", "use-saved");
    expect([store.getState().notes.AAPL, Boolean(store.getState().noteConflicts.AAPL)]).toEqual(["Local draft", true]);
  });
  it("does not overwrite a malformed note record while retaining new text for export", () => {
    const storage = memoryStorage(); storage.setItem(NOTE_PREFIX + "AAPL", "{unreadable");
    const store = createResearchStore(() => storage); store.getState().setNote("AAPL", "Recoverable draft");
    expect([storage.getItem(NOTE_PREFIX + "AAPL"), store.getState().notes.AAPL, Boolean(store.getState().storageError)]).toEqual(["{unreadable", "Recoverable draft", true]);
  });
  it("reports unreadable storage at startup instead of claiming an empty saved workspace", () => {
    const store = createResearchStore(() => { throw new Error("Storage denied"); });
    expect(store.getState().storageError).toContain("storage is unavailable");
  });
  it("syncs research keys from external storage events", () => {
    const hydrate = vi.spyOn(useResearchStore.getState(), "hydrate");
    window.dispatchEvent(new StorageEvent("storage", { key: NOTE_PREFIX + "MSFT", newValue: noteRecord("MSFT", "Other tab") }));
    expect(hydrate).toHaveBeenCalledTimes(1);
  });
});

describe("saved source validation", () => {
  it("withholds a conflicting saved figure before normalization and leaves its original record untouched", () => {
    const storage = memoryStorage(), source = pin();
    source.bundle.citations[0].evidence_span = { kind: "company_fact", value: 20, unit: "USD" };
    const raw = JSON.stringify({ version: 2, id: source.id, pin: source });
    storage.setItem(PIN_PREFIX + source.id, raw);
    storage.setItem(NOTE_PREFIX + "AAPL", noteRecord("AAPL", "My personal notes"));
    const state = createResearchStore(() => storage).getState();
    expect([state.pins, state.notes.AAPL, state.storageError, storage.getItem(PIN_PREFIX + source.id)]).toEqual([
      [], "My personal notes", expect.stringContaining("unreadable and has been left untouched"), raw,
    ]);
  });
  it("does not create a pin by choosing a conflicting root or formula input value", () => {
    const conflicting = { ...fact(), evidence_span: { kind: "structured_fact", value: 20, unit: "USD" } };
    const derived: Citation = { n: "D1", ticker: "AAPL", inputs: ["F1"], formula: "F1" };
    expect([createResearchPin(conflicting, () => null, false), createResearchPin(derived, () => conflicting, false)]).toEqual([null, null]);
  });
  it("restores a legitimate span-only zero without treating an absent top-level value as a conflict", () => {
    const storage = memoryStorage(), source = pin();
    delete source.bundle.citations[0].value;
    source.bundle.citations[0].evidence_span = { kind: "company_fact", value: 0, unit: "USD" };
    storage.setItem(PIN_PREFIX + source.id, JSON.stringify({ version: 2, id: source.id, pin: source }));
    const state = createResearchStore(() => storage).getState();
    expect([state.pins[0].bundle.citations[0].value, state.storageError]).toEqual([0, null]);
  });
  it.each([
    { header: { invalid: true } }, { snippet: [] }, { inputs: {} }, { chunk_ids: ["wrong"] },
    { evidence_span: { inputs: "F1" } }, { evidence_span: { value: "zero" } },
  ])("rejects malformed citation fields on hydration: %j", (patch) => {
    const storage = memoryStorage(), source = pin();
    source.bundle.citations[0] = { ...source.bundle.citations[0], ...patch } as Citation;
    storage.setItem("fa-research-v1", JSON.stringify({ notes: { AAPL: "Preserved note" }, pins: [source] }));
    const state = createResearchStore(() => storage).getState();
    expect([state.notes.AAPL, state.pins.length, Boolean(state.storageError)]).toEqual(["Preserved note", 0, true]);
  });
  it("rejects a saved bundle whose company or root identity differs from its pin", () => {
    const storage = memoryStorage(), source = pin(); source.bundle.ticker = "MSFT";
    storage.setItem(PIN_PREFIX + source.id, JSON.stringify({ version: 2, id: source.id, pin: source }));
    expect(createResearchStore(() => storage).getState().pins).toEqual([]);
  });
  it("rejects incomplete formula dependencies in previously saved pins", () => {
    const storage = memoryStorage(), source = pin(); source.bundle.citations[0].inputs = ["F2"];
    storage.setItem("fa-research-v1", JSON.stringify({ notes: {}, pins: [source] }));
    expect(createResearchStore(() => storage).getState().pins).toEqual([]);
  });
  it("rejects a formula that depends on itself", () => {
    const root: Citation = { n: "D1", ticker: "AAPL", inputs: ["D1"] };
    expect(createResearchPin(root, () => null, false)).toBeNull();
  });
  it("preserves distinct company identities for a cross-company formula input", () => {
    const root: Citation = { n: "D1", ticker: "AAPL", inputs: ["F1"] };
    expect(createResearchPin(root, () => fact("F1", "MSFT"), false)?.bundle.citations.map((citation) => citation.ticker)).toEqual(["AAPL", "MSFT"]);
  });
});

describe("formula and memo preservation", () => {
  it("saves span-only input dependencies transitively", () => {
    const root: Citation = { n: "D1", ticker: "AAPL", evidence_span: { kind: "derived_fact", formula: "D2 / F1", inputs: ["D2", "F1"] } };
    const inputs: Record<string, Citation> = { D2: { n: "D2", ticker: "AAPL", evidence_span: { inputs: ["F2"] } }, F1: fact("F1"), F2: fact("F2") };
    expect(createResearchPin(root, (id) => inputs[id], false)?.bundle.citations.map((citation) => citation.n)).toEqual(["D1", "D2", "F1", "F2"]);
  });
  it("uses the same span-first precedence as the evidence pane including zero", () => {
    expect(normalizeCitation({ n: "D1", value: 25, formula: "old", inputs: ["old"], evidence_span: { value: 0, formula: "new", inputs: [] } })).toMatchObject({ value: 0, formula: "new", inputs: [] });
  });
  it("exports span-only formula details and full notes without dropping their inputs", () => {
    const root: Citation = { n: "D1", ticker: "AAPL", evidence_span: { kind: "derived_fact", formula: "F1 - F2", value: 0, unit: "USD", inputs: ["F1", "F2"] } };
    const saved = createResearchPin(root, (id) => fact(id), false)!;
    const notes = "Research notes\nwith intentional newlines\nand unfinished thoughts.";
    const memo = researchMemo("AAPL", notes, [saved]);
    expect([memo.includes(notes), memo.includes("Formula: F1 - F2"), memo.includes("Inputs: F1, F2"), memo.includes("Exact value: 0 USD")]).toEqual([true, true, true, true]);
  });
  it("exports an unavailable figure without inventing zero", () => {
    const saved = createResearchPin({ n: "D1", ticker: "AAPL", evidence_span: { kind: "derived_fact", value: undefined } }, () => null, false)!;
    const memo = researchMemo("AAPL", "", [saved]);
    expect([memo.includes("Exact value: Unavailable"), memo.includes("Exact value: 0")]).toEqual([true, false]);
  });
  it("exports the complete saved passage and suppresses unsafe source URLs", () => {
    const saved = createResearchPin({ n: 1, ticker: "AAPL", snippet: "Short excerpt", url: "javascript:alert(1)", evidence_span: { text: "Complete passage\nwith source context and <script>literal text</script>." } }, () => null, false)!;
    const memo = researchMemo("AAPL", "", [saved]);
    expect([memo.includes("Complete passage\nwith source context"), memo.includes("<script>"), memo.includes("javascript:")]).toEqual([true, false, false]);
  });
});

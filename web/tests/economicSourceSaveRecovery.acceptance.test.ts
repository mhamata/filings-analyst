// @vitest-environment node
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createEconomicSourceSaveIntent, normalizeEconomicSourceSaveIntent, verifyEconomicSourceSaveIntent,
  type EconomicSourceSaveIntent } from "../src/features/research/economicSourceSaveIntent";
import { reviewEconomicSourceSave, commitEconomicSourceSave, keepEconomicSourceSaveReadings } from "../src/features/research/economicSourceSaveRecovery";
import * as journal from "../src/features/research/economicSourceSaveJournal";
import * as assets from "../src/features/research/economicSourceAssets";
import { verifyEconomicSourceAsset, type EconomicSourceAsset } from "../src/features/research/economicSourceModels";
import { createInvestigationStore, INVESTIGATION_DRAFT_PREFIX, INVESTIGATION_VERSION_PREFIX } from "../src/features/research/investigationStore";
import { emptyInvestigationContent, type InvestigationContent, type InvestigationDraft, type InvestigationVersion } from "../src/features/research/investigationModels";
import { createCalendarPreparation, associateCalendarPublication } from "../src/features/research/calendarPreparation";
import { snapshotCalendarEvent } from "../src/features/research/calendarSnapshot";
import type { CalendarOut, EconomicEvent } from "../src/features/calendar/models";
import type { EconomicSnapshot } from "../src/features/research/economicSnapshot";
import golden from "../src/features/research/__fixtures__/economic-sources/cross-language-golden.json";

// The real intent model, research store and WebCrypto remain in this suite.
// Journal/asset I/O below are explicit fault simulators, not evidence of real
// IndexedDB transaction durability or publisher access.
const clone = <T,>(value: T): T => JSON.parse(JSON.stringify(value));
const uuid = (prefix: string) => `${prefix}-${crypto.randomUUID()}`;
function source(name: string): EconomicSourceAsset {
  const item = golden.assets.find((entry) => entry.name === name)!;
  return { capture: clone(item.capture), view: clone(item.view),
    body: Uint8Array.from(atob(item.body_base64), (character) => character.charCodeAt(0)) } as EconomicSourceAsset;
}
function snapshot(mode: "complete" | "partial" | "unavailable" | "legacy" = "complete"): EconomicSnapshot {
  const pair = golden.snapshots.find((entry) => entry.name === "generated-fomc")!;
  const value = clone(mode === "legacy" ? pair.legacy : pair.retained) as unknown as EconomicSnapshot;
  if (mode === "partial" || mode === "unavailable") {
    value.release.original_sources!.status = mode;
    value.release.original_sources!.captures = mode === "partial" ? value.release.original_sources!.captures.slice(0, 1) : [];
    value.release.original_sources!.reason = "The earlier statement was not retained in this explicit fixture.";
  }
  return value;
}
class MemoryStorage implements Storage {
  values = new Map<string, string>();
  beforeWrite?: (key: string, raw: string) => void;
  afterWrite?: (key: string, raw: string) => void;
  get length() { return this.values.size; }
  key(index: number) { return [...this.values.keys()][index] ?? null; }
  getItem(key: string) { return this.values.get(key) ?? null; }
  setItem(key: string, raw: string) { this.beforeWrite?.(key, raw); this.values.set(key, raw); this.afterWrite?.(key, raw); }
  removeItem(key: string) { this.values.delete(key); }
  clear() { this.values.clear(); }
}
function deferred() { let resolve!: () => void; const promise = new Promise<void>((done) => { resolve = done; }); return { promise, resolve }; }
let trace: string[], intents: Map<string, EconomicSourceSaveIntent>, files: Map<string, EconomicSourceAsset>, archive: Map<string, EconomicSourceAsset>;
let afterJournal: (() => void | Promise<void>) | undefined, afterCopy: (() => void | Promise<void>) | undefined;
let beforeComplete: (() => void | Promise<void>) | undefined;
const intentIdentity = (value: EconomicSourceSaveIntent) => JSON.stringify({ ...value, status: "pending", completedAt: null, completionMode: null });
beforeEach(() => {
  trace = []; intents = new Map(); files = new Map(); archive = new Map();
  afterJournal = undefined; afterCopy = undefined; beforeComplete = undefined;
  for (const name of ["generated-fomc-primary", "generated-fomc-comparison"]) { const item = source(name); archive.set(item.capture.capture_id, item); }
  vi.stubGlobal("fetch", vi.fn(() => { throw new Error("No publisher or private research HTTP is allowed in this acceptance"); }));
  vi.spyOn(journal, "saveEconomicSourceSaveIntent").mockImplementation(async (value) => {
    const checked = await verifyEconomicSourceSaveIntent(value); trace.push("intent");
    const existing = intents.get(checked.id);
    if (existing && intentIdentity(existing) !== intentIdentity(checked)) throw new Error("Changed durable operation");
    if (!existing) intents.set(checked.id, checked);
    await afterJournal?.();
  });
  vi.spyOn(journal, "readEconomicSourceSaveIntent").mockImplementation(async (id) => {
    trace.push("journal-read"); const value = intents.get(id);
    return value ? verifyEconomicSourceSaveIntent(value) : null;
  });
  vi.spyOn(journal, "completeEconomicSourceSaveIntent").mockImplementation(async (value, mode) => {
    trace.push("complete"); await beforeComplete?.();
    const existing = intents.get(value.id);
    if (!existing || intentIdentity(existing) !== intentIdentity(value)) throw new Error("No matching durable operation");
    if (existing.status === "pending") intents.set(value.id, await verifyEconomicSourceSaveIntent({ ...existing, status: "complete", completedAt: new Date().toISOString(), completionMode: mode }));
  });
  vi.spyOn(assets, "readEconomicSourceAsset").mockImplementation(async (capture) => {
    trace.push("read:" + capture.capture_id); const item = files.get(capture.capture_id);
    return item ? verifyEconomicSourceAsset(item) : null;
  });
  vi.spyOn(assets, "saveEconomicSourceAssets").mockImplementation(async (captures) => {
    trace.push("copy");
    const checked = await Promise.all(captures.map(async (capture) => {
      const item = files.get(capture.capture_id) ?? archive.get(capture.capture_id);
      if (!item) throw new Error("Exact archived capture unavailable");
      return verifyEconomicSourceAsset(item);
    }));
    checked.forEach((item) => files.set(item.capture.capture_id, item)); await afterCopy?.();
  });
});
afterEach(() => { expect(vi.mocked(fetch)).not.toHaveBeenCalled(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

function calendarContent(): InvestigationContent {
  const event: EconomicEvent = { id: "save-fomc-event", date: "2026-07-29", time: null, title: "FOMC decision", agency: "Federal Reserve", topic: "rates", importance: "high", previous: null,
    description: "Explicitly synthetic schedule", source_url: "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm", exposed_tickers: [] };
  const data: CalendarOut = { earnings: [], economic: [event], source: "Synthetic schedule", availability: "healthy", is_synthetic: true, as_of: "2026-07-01", timezone: "America/New_York", message: "Fixture only" };
  return { ...emptyInvestigationContent(), title: "Private calendar preparation", question: "Will the policy discussion change my view?",
    calendarPreparations: [createCalendarPreparation(snapshotCalendarEvent("economic", event, data)!, "My original preparation question")] };
}
async function setup(options: { target?: "new" | "owned" | "external" | "version"; calendar?: boolean; source?: "complete" | "partial" | "unavailable" | "legacy" } = {}) {
  const storage = new MemoryStorage(); let store = createInvestigationStore(() => storage);
  const initial = options.calendar ? calendarContent() : { ...emptyInvestigationContent(), title: "Private entered title", question: "Private entered question", assumptions: "My original assumptions" };
  let target: InvestigationDraft | InvestigationVersion | null = null;
  if (options.target && options.target !== "new" || options.calendar) {
    const id = store.getState().createInvestigation("MSFT", initial)!;
    if (options.target === "version") {
      const versionId = store.getState().saveUpdate(id).versionId!;
      target = store.getState().versions[versionId];
    } else target = store.getState().drafts[id];
    if (options.target === "external") store = createInvestigationStore(() => storage);
  }
  const economic = snapshot(options.source), content = clone(target?.content ?? initial), investigationId = target?.investigationId ?? uuid("investigation");
  if (options.calendar) {
    const preparation = content.calendarPreparations![0];
    content.calendarPreparations = [associateCalendarPublication(preparation, { kind: "economic", economic }, "My private publication association explanation")!];
  } else content.attachments.push({ id: uuid("attachment"), stance: "context", note: "My private attachment explanation", snapshot: { kind: "economic", economic } });
  const before = [...storage.values]; trace.length = 0; storage.beforeWrite = () => { trace.push("metadata"); };
  const input = { kind: options.calendar ? "calendar_publication" as const : "economic_attachment" as const,
    source: economic, target, content, ticker: "MSFT", investigationId, baselineSignature: store.getState().sourceSaveSignature(investigationId) };
  const intent = await createEconomicSourceSaveIntent(input);
  return { storage, store, input, intent, economic, before, target, investigationId };
}
async function ready(options: Parameters<typeof setup>[0] = {}) {
  const data = await setup(options); await journal.saveEconomicSourceSaveIntent(data.intent);
  return { ...data, review: await reviewEconomicSourceSave(data.intent.id, data.store.getState()) };
}
const withOriginals = { mode: "with_originals" as const, allowArchive: true };
const localOriginals = { mode: "with_originals" as const, allowArchive: false };
const readingsOnly = { mode: "readings_only" as const, allowArchive: false };

describe("independent initial economic-source save recovery", () => {
  it("constructs a detached exact proposal without journal, source or metadata I/O", async () => {
    const data = await setup(), expected = clone(data.intent);
    data.input.content.question = "Later UI question"; data.economic.release.title = "Later response";
    expect([trace, data.storage.length, data.intent]).toEqual([[], 0, expected]);
  });

  it("saves private intent before any source read or copy and preserves a complete new research draft", async () => {
    const data = await ready(), result = await commitEconomicSourceSave(data.review, withOriginals);
    expect([result.status, trace[0], trace.indexOf("intent") < trace.findIndex((item) => item.startsWith("read:")),
      trace.indexOf("copy") < trace.indexOf("metadata"), trace.indexOf("metadata") < trace.indexOf("complete"),
      result.draft, data.storage.length, intents.get(data.intent.id)?.completionMode])
      .toEqual(["saved", "intent", true, true, true, data.intent.candidate, 1, "originals_checked"]);
  });

  it("sends only the exact public capture manifests to the source-copy boundary", async () => {
    const data = await ready(); await commitEconomicSourceSave(data.review, withOriginals);
    const sent = vi.mocked(assets.saveEconomicSourceAssets).mock.calls.flatMap(([values]) => values);
    expect([sent.map((item) => item.capture_id).sort(), JSON.stringify(sent).includes("Private"), JSON.stringify(sent).includes("My private")])
      .toEqual([data.intent.captureIds, false, false]);
  });

  it.each(["owned", "external", "version"] as const)("preserves the original %s record and saves one separate deterministic result", async (target) => {
    const data = await ready({ target }), result = await commitEconomicSourceSave(data.review, withOriginals);
    expect([result.status, data.before.every(([key, value]) => data.storage.getItem(key) === value), result.draft?.id === data.target!.id,
      result.draft?.id, data.storage.length]).toEqual(["saved", true, false, data.intent.candidate.id, data.before.length + 1]);
  });

  it("preserves the calendar question and explicit association explanation through reload", async () => {
    const data = await ready({ calendar: true });
    const reloaded = createInvestigationStore(() => data.storage), review = await reviewEconomicSourceSave(data.intent.id, reloaded.getState());
    const result = await commitEconomicSourceSave(review, withOriginals);
    expect([result.status, result.draft, data.before.every(([key, value]) => data.storage.getItem(key) === value)])
      .toEqual(["saved", data.intent.candidate, true]);
  });

  it("surfaces an existing resumed draft's later edits without creating another clone or changing the original target", async () => {
    const data = await setup({ target: "external" }), resumed = data.store.getState().resumeDraft(data.target!.id)!;
    data.store.getState().updateDraft(resumed, { question: "Later question in this editor" });
    const before = [...data.storage.values], selected = data.store.getState().sourceSaveTarget(data.target!.id);
    expect([selected.record, selected.reviewDraft?.id, selected.reviewDraft?.content.question, [...data.storage.values]])
      .toEqual([data.target, resumed, "Later question in this editor", before]);
  });

  it("requires a genuine fresh review capability instead of a copied or serialized review", async () => {
    const data = await ready(); trace.length = 0;
    const result = await commitEconomicSourceSave({ ...data.review }, withOriginals);
    expect([result.status, trace, data.storage.length]).toEqual(["invalid", [], 0]);
  });

  it("keeps the original semantic IDs when public reviewed data is mutated", async () => {
    const data = await ready();
    try { data.review.intent.candidate.content.question = "Retargeted question"; } catch { /* Frozen review data is acceptable. */ }
    try { data.review.intent.candidate.id = uuid("draft"); } catch { /* Frozen identities are acceptable. */ }
    const result = await commitEconomicSourceSave(data.review, withOriginals);
    expect([result.status, result.draft]).toEqual(["saved", data.intent.candidate]);
  });

  it("does not read or copy sources when the durable intent write fails", async () => {
    const data = await setup(); vi.mocked(journal.saveEconomicSourceSaveIntent).mockRejectedValueOnce(new Error("Intent quota"));
    await expect(journal.saveEconomicSourceSaveIntent(data.intent)).rejects.toThrow("Intent quota");
    await expect(reviewEconomicSourceSave(data.intent.id, data.store.getState())).rejects.toThrow();
    expect([files.size, data.storage.length, vi.mocked(assets.readEconomicSourceAsset).mock.calls.length, vi.mocked(assets.saveEconomicSourceAssets).mock.calls.length])
      .toEqual([0, 0, 0, 0]);
  });

  it("keeps useful readings explicitly after journal failure without pretending the operation or originals were saved", async () => {
    const data = await setup(); vi.mocked(journal.saveEconomicSourceSaveIntent).mockRejectedValueOnce(new Error("Journal quota"));
    await expect(journal.saveEconomicSourceSaveIntent(data.intent)).rejects.toThrow();
    const result = await keepEconomicSourceSaveReadings(data.intent, data.store.getState());
    expect([result.status, result.draft, intents.size, files.size, vi.mocked(assets.readEconomicSourceAsset).mock.calls.length,
      vi.mocked(assets.saveEconomicSourceAssets).mock.calls.length, /No durable.*confirmed/.test(result.message), /Original files were not checked/.test(result.message)])
      .toEqual(["saved", data.intent.candidate, 0, 0, 0, 0, true, true]);
  });

  it("requires a new destination review even for the explicit journal-failure readings fallback", async () => {
    const data = await setup({ target: "owned" }); data.store.getState().updateDraft(data.target!.id, { question: "Changed destination question" });
    const before = [...data.storage.values], result = await keepEconomicSourceSaveReadings(data.intent, data.store.getState());
    expect([result.status, [...data.storage.values], intents.size, files.size]).toEqual(["review", before, 0, 0]);
  });

  it("recovers the exact persisted title and question after acknowledgement loss and query replacement", async () => {
    const data = await setup(); afterJournal = () => { throw new Error("Lost intent acknowledgement"); };
    await expect(journal.saveEconomicSourceSaveIntent(data.intent)).rejects.toThrow(); afterJournal = undefined;
    data.input.content.title = "New live title"; data.input.content.question = "New live question"; data.input.source.release.title = "New live release";
    const reloaded = createInvestigationStore(() => data.storage), review = await reviewEconomicSourceSave(data.intent.id, reloaded.getState());
    const result = await commitEconomicSourceSave(review, withOriginals);
    expect([result.status, result.draft, intents.size]).toEqual(["saved", data.intent.candidate, 1]);
  });

  it("keeps the durable action without creating a draft when exact source copying fails", async () => {
    const data = await ready(); archive.clear();
    const result = await commitEconomicSourceSave(data.review, withOriginals);
    expect([result.status, data.storage.length, intents.get(data.intent.id)?.status]).toEqual(["unconfirmed", 0, "pending"]);
  });

  it("requires an explicit archive choice when local originals are missing", async () => {
    const data = await ready(), result = await commitEconomicSourceSave(data.review, localOriginals);
    expect([result.status, data.storage.length, vi.mocked(assets.saveEconomicSourceAssets).mock.calls.length]).toEqual(["review", 0, 0]);
  });

  it("keeps verified copied files after metadata quota and retries the same candidate after reload", async () => {
    const data = await ready(); data.storage.beforeWrite = () => { throw new DOMException("Full", "QuotaExceededError"); };
    const first = await commitEconomicSourceSave(data.review, withOriginals); data.storage.beforeWrite = undefined;
    const reloaded = createInvestigationStore(() => data.storage), review = await reviewEconomicSourceSave(data.intent.id, reloaded.getState());
    const second = await commitEconomicSourceSave(review, localOriginals);
    expect([first.status, second.status, second.draft, files.size, data.storage.length]).toEqual(["unconfirmed", "saved", data.intent.candidate, 2, 1]);
  });

  it("does not acknowledge completion when metadata writes silently do nothing", async () => {
    const data = await ready(); vi.spyOn(data.storage, "setItem").mockImplementation(() => undefined);
    const result = await commitEconomicSourceSave(data.review, withOriginals);
    expect([result.status, data.storage.length, files.size, intents.get(data.intent.id)?.status]).toEqual(["unconfirmed", 0, 2, "pending"]);
  });

  it("leaves completion unconfirmed when an original disappears after the metadata write", async () => {
    const data = await ready(); data.storage.afterWrite = () => { files.delete(data.intent.captureIds[1]); };
    const result = await commitEconomicSourceSave(data.review, withOriginals);
    expect([result.status, data.storage.length, intents.get(data.intent.id)?.status]).toEqual(["unconfirmed", 1, "pending"]);
  });

  it("does not acknowledge a corrupt original after saving the exact research candidate", async () => {
    const data = await ready(); data.storage.afterWrite = () => { files.get(data.intent.captureIds[0])!.body[0] ^= 1; };
    const result = await commitEconomicSourceSave(data.review, withOriginals);
    expect([result.status, data.storage.length, intents.get(data.intent.id)?.status]).toEqual(["unconfirmed", 1, "pending"]);
  });

  it("keeps a readings-only choice from becoming originals-checked when caller options change during metadata write", async () => {
    const data = await ready(), options: { mode: "with_originals" | "readings_only"; allowArchive: boolean } = { ...readingsOnly };
    data.storage.afterWrite = () => { options.mode = "with_originals"; };
    const result = await commitEconomicSourceSave(data.review, options);
    expect([result.status, files.size, intents.get(data.intent.id)?.completionMode, vi.mocked(assets.saveEconomicSourceAssets).mock.calls.length])
      .toEqual(["saved", 0, "readings_only", 0]);
  });

  it("does not accept archive permission added by mutating caller options during the journal reread", async () => {
    const data = await ready(), options = { ...localOriginals };
    vi.mocked(journal.readEconomicSourceSaveIntent).mockImplementationOnce(async (id) => {
      options.allowArchive = true;
      return verifyEconomicSourceSaveIntent(intents.get(id));
    });
    const result = await commitEconomicSourceSave(data.review, options);
    expect([result.status, data.storage.length, vi.mocked(assets.saveEconomicSourceAssets).mock.calls.length]).toEqual(["review", 0, 0]);
  });

  it("rechecks the exact result after source readback so a competing draft change cannot be acknowledged", async () => {
    const data = await ready(), expected = clone(data.intent.candidate), key = INVESTIGATION_DRAFT_PREFIX + expected.id;
    expected.content.workingView = "Another browser changed the saved result";
    const actualRead = vi.mocked(assets.readEconomicSourceAsset).getMockImplementation()!;
    vi.mocked(assets.readEconomicSourceAsset).mockImplementation(async (capture) => {
      const checked = await actualRead(capture);
      if (data.storage.values.has(key)) data.storage.values.set(key, JSON.stringify(expected));
      return checked;
    });
    const result = await commitEconomicSourceSave(data.review, withOriginals);
    expect([result.status === "saved", data.storage.getItem(key), intents.get(data.intent.id)?.status,
      trace.filter((event) => event === "metadata").length])
      .toEqual([false, JSON.stringify(expected), "pending", 1]);
  });

  it.each([false, true])("never recreates a result removed during final readback with viewClosed=%s", async (viewClosed) => {
    const data = await ready(), key = INVESTIGATION_DRAFT_PREFIX + data.intent.candidate.id;
    let current = true, removed = false;
    const actualRead = vi.mocked(assets.readEconomicSourceAsset).getMockImplementation()!;
    vi.mocked(assets.readEconomicSourceAsset).mockImplementation(async (capture) => {
      const checked = await actualRead(capture);
      if (!removed && data.storage.values.has(key)) {
        removed = true; data.storage.values.delete(key);
        if (viewClosed) current = false;
      }
      return checked;
    });
    const result = await commitEconomicSourceSave(data.review, { ...withOriginals, isCurrent: () => current });
    expect([removed, result.status === "saved", data.storage.getItem(key), trace.filter((event) => event === "metadata").length,
      intents.get(data.intent.id)?.status, trace.includes("complete")]).toEqual([true, false, null, 1, "pending", false]);
  });

  it.each(["missing parent", "missing starting draft", "changed starting draft"])("does not confuse exact result presence with complete current metadata after %s", async (change) => {
    const data = await ready({ target: change === "missing parent" ? "version" : "owned" });
    const resultKey = INVESTIGATION_DRAFT_PREFIX + data.intent.candidate.id;
    const targetKey = (change === "missing parent" ? INVESTIGATION_VERSION_PREFIX : INVESTIGATION_DRAFT_PREFIX) + data.target!.id;
    const changed = clone(data.target!); changed.content.question = "Changed starting point during final source check";
    const actualRead = vi.mocked(assets.readEconomicSourceAsset).getMockImplementation()!;
    vi.mocked(assets.readEconomicSourceAsset).mockImplementation(async (capture) => {
      const checked = await actualRead(capture);
      if (data.storage.values.has(resultKey)) {
        if (change === "changed starting draft") data.storage.values.set(targetKey, JSON.stringify(changed));
        else data.storage.values.delete(targetKey);
      }
      return checked;
    });
    const result = await commitEconomicSourceSave(data.review, withOriginals);
    expect([result.status === "saved", data.storage.getItem(resultKey), intents.get(data.intent.id)?.status, trace.includes("complete")])
      .toEqual([false, JSON.stringify(data.intent.candidate), "pending", false]);
  });

  it.each([false, true])("deduplicates semantic IDs after metadata acknowledgement loss with calendar=%s", async (calendar) => {
    const data = await ready({ calendar }); data.storage.afterWrite = () => { throw new Error("Lost metadata acknowledgement"); };
    const first = await commitEconomicSourceSave(data.review, withOriginals), written = [...data.storage.values]; data.storage.afterWrite = undefined;
    const reloaded = createInvestigationStore(() => data.storage), review = await reviewEconomicSourceSave(data.intent.id, reloaded.getState());
    const second = await commitEconomicSourceSave(review, localOriginals);
    expect([first.status, second.status, second.draft, [...data.storage.values]]).toEqual(["unconfirmed", "saved", data.intent.candidate, written]);
  });

  it("rechecks an already-saved candidate after completion acknowledgement failure without duplication", async () => {
    const data = await ready(); beforeComplete = () => { throw new Error("Completion unavailable"); };
    const first = await commitEconomicSourceSave(data.review, withOriginals), written = [...data.storage.values]; beforeComplete = undefined;
    const review = await reviewEconomicSourceSave(data.intent.id, createInvestigationStore(() => data.storage).getState());
    const second = await commitEconomicSourceSave(review, localOriginals);
    expect([first.status, review.alreadySaved, second.status, [...data.storage.values]]).toEqual(["unconfirmed", true, "saved", written]);
  });

  it("does not treat a complete historical receipt as proof of current originals", async () => {
    const data = await ready(); await commitEconomicSourceSave(data.review, withOriginals); files.clear();
    const review = await reviewEconomicSourceSave(data.intent.id, createInvestigationStore(() => data.storage).getState());
    const result = await commitEconomicSourceSave(review, localOriginals);
    expect([[...review.missingCaptureIds].sort(), result.status, vi.mocked(assets.saveEconomicSourceAssets).mock.calls.length])
      .toEqual([data.intent.captureIds, "review", 1]);
  });

  it.each(["corrupt original", "unavailable local read"])("keeps the exact durable proposal inspectable after reload with %s", async (failure) => {
    const data = await ready();
    if (failure === "corrupt original") {
      for (const [id, item] of archive) files.set(id, await verifyEconomicSourceAsset(item));
      files.get(data.intent.captureIds[0])!.body[0] ^= 1;
    } else vi.mocked(assets.readEconomicSourceAsset).mockRejectedValue(new Error("IndexedDB read is unavailable"));
    const review = await reviewEconomicSourceSave(data.intent.id, createInvestigationStore(() => data.storage).getState());
    expect([review.intent, review.canCommit, [...review.unreadableCaptureIds].sort(), review.missingCaptureIds, data.storage.length])
      .toEqual([data.intent, true, failure === "corrupt original" ? [data.intent.captureIds[0]] : data.intent.captureIds, [], 0]);
  });

  it.each(["corrupt original", "unavailable local read"])("retains useful exact readings from %s without asset writes or original completion", async (failure) => {
    const data = await ready();
    for (const [id, item] of archive) files.set(id, await verifyEconomicSourceAsset(item));
    if (failure === "corrupt original") files.get(data.intent.captureIds[0])!.body[0] ^= 1;
    else vi.mocked(assets.readEconomicSourceAsset).mockRejectedValue(new Error("IndexedDB read is unavailable"));
    const bodies = [...files].map(([id, asset]) => [id, Array.from(asset.body)]);
    const reloaded = createInvestigationStore(() => data.storage), review = await reviewEconomicSourceSave(data.intent.id, reloaded.getState());
    const result = await commitEconomicSourceSave(review, readingsOnly);
    expect([result.status, result.draft, intents.get(data.intent.id)?.completionMode,
      [...files].map(([id, asset]) => [id, Array.from(asset.body)]), vi.mocked(assets.saveEconomicSourceAssets).mock.calls.length])
      .toEqual(["saved", data.intent.candidate, "readings_only", bodies, 0]);
  });

  it.each(["corrupt original", "unavailable local read"])("does not overwrite or claim originals complete after a review reports %s", async (failure) => {
    const data = await ready();
    for (const [id, item] of archive) files.set(id, await verifyEconomicSourceAsset(item));
    if (failure === "corrupt original") files.get(data.intent.captureIds[0])!.body[0] ^= 1;
    else vi.mocked(assets.readEconomicSourceAsset).mockRejectedValue(new Error("IndexedDB read is unavailable"));
    const bodies = [...files].map(([id, asset]) => [id, Array.from(asset.body)]);
    const review = await reviewEconomicSourceSave(data.intent.id, createInvestigationStore(() => data.storage).getState());
    const result = await commitEconomicSourceSave(review, withOriginals);
    expect([result.status === "saved", data.storage.length, intents.get(data.intent.id)?.status,
      [...files].map(([id, asset]) => [id, Array.from(asset.body)]), vi.mocked(assets.saveEconomicSourceAssets).mock.calls.length])
      .toEqual([false, 0, "pending", bodies, 0]);
  });

  it("preserves a changed destination and requests review instead of applying the old baseline", async () => {
    const data = await ready({ target: "owned" });
    data.store.getState().updateDraft(data.target!.id, { workingView: "New local conclusion" });
    const changed = [...data.storage.values], result = await commitEconomicSourceSave(data.review, withOriginals);
    expect([result.status, [...data.storage.values], intents.get(data.intent.id)?.status]).toEqual(["review", changed, "pending"]);
  });

  it("preserves concurrent history changes while source copying is pending", async () => {
    const data = await ready({ target: "owned" });
    afterCopy = () => { data.store.getState().saveUpdate(data.target!.id); };
    const result = await commitEconomicSourceSave(data.review, withOriginals);
    expect([result.status, data.storage.getItem(INVESTIGATION_DRAFT_PREFIX + data.intent.candidate.id), files.size, intents.get(data.intent.id)?.status])
      .toEqual(["review", null, 2, "pending"]);
  });

  it("does not overwrite a competing native record using the proposed result identity", async () => {
    const data = await ready(), competing = clone(data.intent.candidate); competing.content.question = "Another browser's question";
    afterCopy = () => { data.storage.values.set(INVESTIGATION_DRAFT_PREFIX + competing.id, JSON.stringify(competing)); };
    const result = await commitEconomicSourceSave(data.review, withOriginals);
    expect([["review", "invalid"].includes(result.status), data.storage.getItem(INVESTIGATION_DRAFT_PREFIX + competing.id), intents.get(data.intent.id)?.status])
      .toEqual([true, JSON.stringify(competing), "pending"]);
  });

  it("stops after unmount or selection change while the source copy is pending", async () => {
    const data = await ready(); let current = true; afterCopy = () => { current = false; };
    const result = await commitEconomicSourceSave(data.review, { ...withOriginals, isCurrent: () => current });
    expect([result.status, files.size, data.storage.length, intents.get(data.intent.id)?.status]).toEqual(["review", 2, 0, "pending"]);
  });

  it("does not execute two simultaneous metadata commits for the same reviewed action", async () => {
    const data = await ready(), entered = deferred(), gate = deferred();
    afterCopy = async () => { entered.resolve(); await gate.promise; };
    const first = commitEconomicSourceSave(data.review, withOriginals); await entered.promise;
    const second = await commitEconomicSourceSave(data.review, withOriginals); gate.resolve();
    // Both callers may receive confirmation of the same immutable result;
    // the behavioral requirement is one metadata write and one semantic draft.
    expect([second.status, (await first).status, data.storage.length, trace.filter((entry) => entry === "metadata").length])
      .toEqual(["saved", "saved", 1, 1]);
  });

  it("retains the valid partial FOMC snapshot without claiming both original statements were saved", async () => {
    const data = await ready({ source: "partial" }), result = await commitEconomicSourceSave(data.review, withOriginals);
    expect([result.status, result.draft, data.review.sourceCompleteness, files.size, intents.get(data.intent.id)?.completionMode])
      .toEqual(["saved", data.intent.candidate, "partial", 1, "partial_originals_checked"]);
  });

  it.each(["complete", "partial", "unavailable", "legacy"] as const)("preserves useful %s readings through an explicit readings-only choice", async (sourceMode) => {
    const data = await ready({ source: sourceMode }), result = await commitEconomicSourceSave(data.review, readingsOnly);
    expect([result.status, result.draft, files.size, intents.get(data.intent.id)?.completionMode, vi.mocked(assets.saveEconomicSourceAssets).mock.calls.length])
      .toEqual(["saved", data.intent.candidate, 0, "readings_only", 0]);
  });
});

describe("independent save-intent serialized integrity", () => {
  it("refuses an attachment proposal that also rewrites unrelated starting research", async () => {
    const data = await setup({ target: "owned" }), content = clone(data.input.content);
    content.workingView = "Unreviewed replacement conclusion";
    await expect(createEconomicSourceSaveIntent({ ...data.input, content })).rejects.toThrow();
  });

  it("rejects a changed private question with stale intent hashes", async () => {
    const data = await setup(), changed = clone(data.intent); changed.candidate.content.question = "Changed conclusion";
    await expect(verifyEconomicSourceSaveIntent(changed)).rejects.toThrow();
  });

  it.each(["future schema", "extra authority", "wrong result ID", "wrong company", "omitted prior", "newline digest"])("rejects an intent with %s before authority or source use", async (change) => {
    const data = await setup(), changed = clone(data.intent) as unknown as Record<string, unknown>;
    if (change === "future schema") changed.schemaVersion = 99;
    if (change === "extra authority") changed.ownsDraft = true;
    if (change === "wrong result ID") (changed.candidate as InvestigationDraft).id = uuid("draft");
    if (change === "wrong company") (changed.candidate as InvestigationDraft).ticker = "AAPL";
    if (change === "omitted prior") changed.captureIds = data.intent.captureIds.slice(0, 1);
    if (change === "newline digest") changed.candidateSha256 = data.intent.candidateSha256 + "\n";
    await expect(verifyEconomicSourceSaveIntent(changed)).rejects.toThrow();
  });

  it("refuses to evaluate supplied getters or silently discard unsupported private fields", async () => {
    const data = await setup(); let reads = 0;
    const changed = { ...data.intent }; Object.defineProperty(changed, "source", { enumerable: true, get() { reads++; return data.intent.source; } });
    expect([normalizeEconomicSourceSaveIntent(changed), reads]).toEqual([null, 0]);
  });

  it("rejects oversized complete private research before any journal or original copy", async () => {
    const data = await setup(), content = clone(data.input.content); content.question = "q".repeat(50_001);
    await expect(createEconomicSourceSaveIntent({ ...data.input, content })).rejects.toThrow();
    expect(trace).toEqual([]);
  });
});

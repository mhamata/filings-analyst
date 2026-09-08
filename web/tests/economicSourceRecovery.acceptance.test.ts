// @vitest-environment node
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  prepareEconomicSourceRestore, resumeEconomicSourceRestore, restoreEconomicSourcePlan,
  economicSourceRestorePreviewAssets,
} from "../src/features/research/economicSourceRecovery";
import * as receipts from "../src/features/research/economicSourceRestoreReceipts";
import * as assets from "../src/features/research/economicSourceAssets";
import { verifyEconomicSourceAsset, type EconomicSourceAsset } from "../src/features/research/economicSourceModels";
import { assembleEconomicPortableBackup } from "../src/features/research/economicSourcePortable";
import { createInvestigationStore, INVESTIGATION_DRAFT_PREFIX } from "../src/features/research/investigationStore";
import { createInvestigationBackup, INVESTIGATION_RESTORE_PREFIX, normalizeInvestigationRestoreBatch } from "../src/features/research/investigationTransfer";
import type { EconomicSnapshot } from "../src/features/research/economicSnapshot";
import golden from "../src/features/research/__fixtures__/economic-sources/cross-language-golden.json";

// This suite runs the actual coordinator, research persistence, portable format,
// receipt constructor, and cryptographic validators. Only IndexedDB I/O is
// substituted. Separate browser tests establish real transaction behavior.
const clone = <T,>(value: T): T => JSON.parse(JSON.stringify(value));
function source(name: string): EconomicSourceAsset {
  const item = golden.assets.find((entry) => entry.name === name)!;
  return { capture: clone(item.capture), view: clone(item.view),
    body: Uint8Array.from(atob(item.body_base64), (character) => character.charCodeAt(0)) } as EconomicSourceAsset;
}
function snapshot(name: string): EconomicSnapshot {
  return clone(golden.snapshots.find((entry) => entry.name === name)!.retained) as unknown as EconomicSnapshot;
}
class MemoryStorage implements Storage {
  values = new Map<string, string>();
  beforeWrite?: (key: string, value: string) => void;
  afterWrite?: (key: string, value: string) => void;
  get length() { return this.values.size; }
  key(index: number) { return [...this.values.keys()][index] ?? null; }
  getItem(key: string) { return this.values.get(key) ?? null; }
  setItem(key: string, value: string) { this.beforeWrite?.(key, value); this.values.set(key, value); this.afterWrite?.(key, value); }
  removeItem(key: string) { this.values.delete(key); }
  clear() { this.values.clear(); }
}
function deferred() {
  let resolve!: () => void;
  const promise = new Promise<void>((done) => { resolve = done; });
  return { promise, resolve };
}
let trace: string[], savedReceipts: Map<string, receipts.EconomicSourceRestoreReceipt>, savedAssets: Map<string, EconomicSourceAsset>;
let afterIntent: (() => void | Promise<void>) | undefined, afterImport: (() => void | Promise<void>) | undefined;
let beforeComplete: (() => void | Promise<void>) | undefined;

beforeEach(() => {
  trace = []; savedReceipts = new Map(); savedAssets = new Map();
  afterIntent = undefined; afterImport = undefined; beforeComplete = undefined;
  vi.stubGlobal("fetch", vi.fn(() => { throw new Error("Recovery must not contact a publisher or source API"); }));
  vi.spyOn(assets, "saveEconomicSourceAssets").mockRejectedValue(new Error("Recovery must not retrieve sources"));
  vi.spyOn(receipts, "saveEconomicSourceRestoreReceipt").mockImplementation(async (receipt) => {
    // Complete input may only recheck an already-complete matching receipt;
    // it cannot insert or promote an intent. Real IndexedDB tests own this rule.
    trace.push("intent");
    const previous = savedReceipts.get(receipt.id);
    if (receipt.status === "complete" && previous?.status !== "complete") throw new Error("A complete receipt cannot insert or promote intent");
    if (previous && JSON.stringify({ ...previous, status: "pending", completedAt: null }) !== JSON.stringify({ ...receipt, status: "pending", completedAt: null })) throw new Error("Changed receipt identity");
    if (!previous) savedReceipts.set(receipt.id, clone(receipt));
    await afterIntent?.();
  });
  vi.spyOn(receipts, "readEconomicSourceRestoreReceipt").mockImplementation(async (id) => clone(savedReceipts.get(id) ?? null));
  vi.spyOn(receipts, "completeEconomicSourceRestoreReceipt").mockImplementation(async (receipt) => {
    trace.push("complete"); await beforeComplete?.();
    const previous = savedReceipts.get(receipt.id);
    if (!previous) throw new Error("No durable intent");
    if (previous.status === "pending") savedReceipts.set(receipt.id, { ...previous, status: "complete", completedAt: new Date().toISOString() });
  });
  vi.spyOn(assets, "importEconomicSourceAssets").mockImplementation(async (incoming) => {
    trace.push("assets");
    const checked = await Promise.all(incoming.map((asset) => verifyEconomicSourceAsset(asset)));
    checked.forEach((asset) => savedAssets.set(asset.capture.capture_id, asset));
    await afterImport?.();
  });
  vi.spyOn(assets, "readEconomicSourceAsset").mockImplementation(async (capture) => {
    trace.push("read:" + capture.capture_id);
    const asset = savedAssets.get(capture.capture_id);
    return asset ? verifyEconomicSourceAsset(asset) : null;
  });
});
afterEach(() => {
  expect([vi.mocked(fetch).mock.calls.length, vi.mocked(assets.saveEconomicSourceAssets).mock.calls.length]).toEqual([0, 0]);
  vi.restoreAllMocks(); vi.unstubAllGlobals();
});

async function setup() {
  const newStorage = new MemoryStorage(), original = createInvestigationStore(() => newStorage);
  const draft = original.getState().createInvestigation("MSFT", { title: "Private policy research", question: "What changed?",
    attachments: [{ id: "fomc", stance: "context", note: "My association", snapshot: { kind: "economic", economic: snapshot("generated-fomc") } }] })!;
  const first = original.getState().saveUpdate(draft).versionId!;
  original.getState().updateDraft(draft, { workingView: "My later assessment" });
  const second = original.getState().saveUpdate(draft).versionId!;
  const other = original.getState().createInvestigation("AAPL", { title: "EXCLUDED_PRIVATE_RESEARCH",
    attachments: [{ id: "michigan", stance: "challenges", note: "Separate inquiry", snapshot: { kind: "economic", economic: snapshot("retained-michigan") } }] })!;
  const id = original.getState().drafts[draft].investigationId, otherId = original.getState().drafts[other].investigationId;
  const metadata = createInvestigationBackup(original.getState(), [id, otherId]);
  const bundle = await assembleEconomicPortableBackup(metadata, [source("generated-fomc-primary"), source("generated-fomc-comparison"), source("retained-michigan-html")]);
  const storage = new MemoryStorage();
  storage.beforeWrite = () => { trace.push("metadata"); };
  const destination = createInvestigationStore(() => storage);
  const plan = await prepareEconomicSourceRestore(bundle, [id], destination.getState());
  return { metadata, bundle, id, otherId, draft, first, second, storage, destination, plan };
}
function storedBatches(storage: MemoryStorage) { return [...storage.values].filter(([key]) => key.startsWith(INVESTIGATION_RESTORE_PREFIX)); }

describe("independent complete-source recovery coordination", () => {
  it("prepares an exact selected closure without writing or reading either persistent store", async () => {
    const data = await setup();
    expect([trace, data.storage.length, data.plan.receipt.captureIds.length,
      data.plan.receipt.metadata.records.every((item) => item.record.investigationId === data.id),
      JSON.stringify(data.plan).includes("EXCLUDED_PRIVATE_RESEARCH")]).toEqual([[], 0, 2, true, false]);
  });

  it("persists intent before originals before bound metadata and confirms every original before completion", async () => {
    const data = await setup(), result = await restoreEconomicSourcePlan(data.plan);
    const batches = storedBatches(data.storage), batch = JSON.parse(batches[0][1]);
    expect([result.status, trace, batches.length, batch.schemaVersion, batch.id, batch.sourceReceipt, batch.backup.schemaVersion,
      batch.backup.records, Object.keys(batch.backup).includes("originals"), [...data.storage.values.values()].some((raw) => raw.includes("base64")),
      [...savedAssets.keys()].sort(), savedReceipts.get(data.plan.receipt.id)?.status]).toEqual([
      "restored", ["intent", "assets", "metadata", ...data.plan.receipt.captureIds.map((id) => "read:" + id), "complete"], 1, 2, data.plan.receipt.id,
      { schemaVersion: 1, attemptId: data.plan.receipt.id, metadataSha256: data.plan.receipt.metadataSha256, assetSetSha256: data.plan.receipt.assetSetSha256 },
      1, data.plan.receipt.metadata.records, false, false, data.plan.receipt.captureIds, "complete",
    ]);
  });

  it("detaches preview bodies, views and manifests from the exact files later imported", async () => {
    const data = await setup(), shown = economicSourceRestorePreviewAssets(data.plan), expected = economicSourceRestorePreviewAssets(data.plan);
    shown[0].body.fill(0); shown[0].capture.source_url = "https://example.invalid/changed"; shown[0].view.pages[0] = "changed";
    const result = await restoreEconomicSourcePlan(data.plan);
    expect([result.status, vi.mocked(assets.importEconomicSourceAssets).mock.calls[0][0]]).toEqual(["restored", expected]);
  });

  it("does not let exposed receipt edits retarget the durable intent away from the reviewed metadata batch", async () => {
    const data = await setup(), originalId = data.plan.receipt.id;
    try { data.plan.receipt.id = "source-restore-11111111-1111-4111-8111-111111111111"; } catch { /* A frozen public receipt is acceptable. */ }
    const result = await restoreEconomicSourcePlan(data.plan);
    expect([result.status, [...savedReceipts.keys()], JSON.parse(storedBatches(data.storage)[0][1]).sourceReceipt.attemptId])
      .toEqual(["restored", [originalId], originalId]);
  });

  it("rejects a copied plan rather than treating its displayed preview as an authorized operation", async () => {
    const data = await setup(), result = await restoreEconomicSourcePlan({ ...data.plan });
    expect([result.status, trace, data.storage.length]).toEqual(["invalid", [], 0]);
  });

  it("rejects changed portable bytes before creating persistent intent", async () => {
    const data = await setup(), changed = clone(data.bundle);
    changed.originals.bodies[0].base64 = "AAAA";
    await expect(prepareEconomicSourceRestore(changed, [data.id], data.destination.getState())).rejects.toThrow();
    expect([trace, data.storage.length]).toEqual([[], 0]);
  });

  it("freezes the chosen investigation list before asynchronous verification", async () => {
    const data = await setup(), ids = [data.id], pending = prepareEconomicSourceRestore(data.bundle, ids, data.destination.getState());
    ids[0] = data.otherId;
    expect((await pending).receipt.metadata.records.every((item) => item.record.investigationId === data.id)).toBe(true);
  });

  it("writes no originals or research when the durable intent fails", async () => {
    const data = await setup(); vi.mocked(receipts.saveEconomicSourceRestoreReceipt).mockRejectedValueOnce(new Error("Receipt quota"));
    const result = await restoreEconomicSourcePlan(data.plan);
    expect([result.status, trace, savedAssets.size, data.storage.length]).toEqual(["unconfirmed", [], 0, 0]);
  });

  it("retries the same receipt after intent committed before its acknowledgement failed", async () => {
    const data = await setup(); afterIntent = () => { throw new Error("Lost intent acknowledgement"); };
    const first = await restoreEconomicSourcePlan(data.plan); afterIntent = undefined;
    const second = await restoreEconomicSourcePlan(data.plan);
    expect([first.status, second.status, [...savedReceipts.keys()], storedBatches(data.storage).length])
      .toEqual(["unconfirmed", "restored", [data.plan.receipt.id], 1]);
  });

  it("does not restore research when importing originals fails", async () => {
    const data = await setup(); vi.mocked(assets.importEconomicSourceAssets).mockRejectedValueOnce(new Error("Asset quota"));
    const result = await restoreEconomicSourcePlan(data.plan);
    expect([result.status, data.storage.length, savedReceipts.get(data.plan.receipt.id)?.status, trace.includes("complete")]).toEqual(["unconfirmed", 0, "pending", false]);
  });

  it("keeps imported shared files after a lost acknowledgement and reuses the same intent on retry", async () => {
    const data = await setup(); afterImport = () => { throw new Error("Lost asset acknowledgement"); };
    const first = await restoreEconomicSourcePlan(data.plan), files = [...savedAssets.keys()]; afterImport = undefined;
    const second = await restoreEconomicSourcePlan(data.plan);
    expect([first.status, second.status, [...savedAssets.keys()], files, savedReceipts.size, data.storage.length])
      .toEqual(["unconfirmed", "restored", data.plan.receipt.captureIds, data.plan.receipt.captureIds, 1, 1]);
  });

  it("keeps originals and pending intent when research storage is full, then retries the same batch", async () => {
    const data = await setup(); data.storage.beforeWrite = () => { throw new DOMException("Full", "QuotaExceededError"); };
    const first = await restoreEconomicSourcePlan(data.plan), pending = savedReceipts.get(data.plan.receipt.id)?.status;
    data.storage.beforeWrite = undefined; const second = await restoreEconomicSourcePlan(data.plan);
    expect([first.status, pending, second.status, savedAssets.size, storedBatches(data.storage)[0][0]])
      .toEqual(["unconfirmed", "pending", "restored", 2, INVESTIGATION_RESTORE_PREFIX + data.plan.receipt.id]);
  });

  it("preserves exact immutable batch bytes on retry after the research write lost its acknowledgement", async () => {
    const data = await setup(); data.storage.afterWrite = () => { throw new Error("Lost research acknowledgement"); };
    const first = await restoreEconomicSourcePlan(data.plan), raw = [...data.storage.values]; data.storage.afterWrite = undefined;
    const second = await restoreEconomicSourcePlan(data.plan);
    expect([first.status, second.status, [...data.storage.values]]).toEqual(["unconfirmed", "restored", raw]);
  });

  it("keeps the receipt pending when metadata storage silently ignores its write", async () => {
    const data = await setup(); vi.spyOn(data.storage, "setItem").mockImplementation(() => undefined);
    const result = await restoreEconomicSourcePlan(data.plan);
    expect([result.status, data.storage.length, savedAssets.size, savedReceipts.get(data.plan.receipt.id)?.status, trace.includes("complete")])
      .toEqual(["unconfirmed", 0, 2, "pending", false]);
  });

  it("rechecks metadata after reading sources so a competing update cannot receive completion", async () => {
    const data = await setup(), competing = clone(data.plan.receipt.metadata.records.find((item) => item.kind === "draft")!.record);
    competing.content.workingView = "Competing conclusion during final source check";
    const actualRead = vi.mocked(assets.readEconomicSourceAsset).getMockImplementation()!;
    vi.mocked(assets.readEconomicSourceAsset).mockImplementationOnce(async (capture) => {
      const checked = await actualRead(capture);
      data.storage.values.set(INVESTIGATION_DRAFT_PREFIX + competing.id, JSON.stringify(competing));
      return checked;
    });
    const result = await restoreEconomicSourcePlan(data.plan);
    expect([result.status, data.storage.getItem(INVESTIGATION_DRAFT_PREFIX + competing.id), storedBatches(data.storage).length,
      savedReceipts.get(data.plan.receipt.id)?.status, trace.includes("complete")])
      .toEqual(["review", JSON.stringify(competing), 1, "pending", false]);
  });

  it("refuses completion if a required comparison file disappears after metadata recovery", async () => {
    const data = await setup(); data.storage.afterWrite = () => { savedAssets.delete(data.plan.receipt.captureIds[1]); };
    const result = await restoreEconomicSourcePlan(data.plan);
    expect([result.status, data.storage.length, savedReceipts.get(data.plan.receipt.id)?.status, trace.includes("complete")])
      .toEqual(["unconfirmed", 1, "pending", false]);
  });

  it("refuses completion when fresh source integrity verification fails after metadata recovery", async () => {
    const data = await setup(); data.storage.afterWrite = () => { savedAssets.get(data.plan.receipt.captureIds[0])!.body[0] ^= 1; };
    const result = await restoreEconomicSourcePlan(data.plan);
    expect([result.status, data.storage.length, savedReceipts.get(data.plan.receipt.id)?.status]).toEqual(["unconfirmed", 1, "pending"]);
  });

  it("rechecks an already committed research batch after reload using a newly reviewed plan", async () => {
    const data = await setup(); beforeComplete = () => { throw new Error("Receipt acknowledgement unavailable"); };
    await restoreEconomicSourcePlan(data.plan); const original = [...data.storage.values]; beforeComplete = undefined;
    const reloaded = createInvestigationStore(() => data.storage), plan = await resumeEconomicSourceRestore(data.plan.receipt.id, undefined, reloaded.getState());
    const result = await restoreEconomicSourcePlan(plan);
    expect([plan.preview.id === data.plan.preview.id, result.status, [...data.storage.values], Object.keys(reloaded.getState().versions).sort()])
      .toEqual([false, "restored", original, [data.first, data.second].sort()]);
  });

  it("treats a historical completed receipt as requiring fresh reads and can recover lost research metadata", async () => {
    const data = await setup(); await restoreEconomicSourcePlan(data.plan);
    data.storage.clear(); const reloaded = createInvestigationStore(() => data.storage); trace.length = 0;
    const plan = await resumeEconomicSourceRestore(data.plan.receipt.id, undefined, reloaded.getState());
    const result = await restoreEconomicSourcePlan(plan);
    expect([result.status, Object.keys(reloaded.getState().versions).sort(), trace.filter((event) => event.startsWith("read:")).length])
      .toEqual(["restored", [data.first, data.second].sort(), 4]);
  });

  it("does not trust a historical complete receipt when the original files are now missing", async () => {
    const data = await setup(); await restoreEconomicSourcePlan(data.plan); savedAssets.clear();
    await expect(resumeEconomicSourceRestore(data.plan.receipt.id, undefined, data.destination.getState())).rejects.toThrow(/missing/i);
  });

  it("recovers missing originals from the exact supplied backup without contacting any source API", async () => {
    const data = await setup(); afterIntent = () => { throw new Error("Interrupted"); };
    await restoreEconomicSourcePlan(data.plan); afterIntent = undefined;
    const reloaded = createInvestigationStore(() => data.storage), plan = await resumeEconomicSourceRestore(data.plan.receipt.id, data.bundle, reloaded.getState());
    expect([(await restoreEconomicSourcePlan(plan)).status, savedAssets.size, Object.keys(reloaded.getState().versions).length]).toEqual(["restored", 2, 2]);
  });

  it("rejects a different backup's selected research when resuming an exact receipt", async () => {
    const data = await setup(); await restoreEconomicSourcePlan(data.plan); const changed = clone(data.bundle);
    changed.records.find((item) => item.record.investigationId === data.id)!.record.content.workingView = "Changed imported conclusion";
    await expect(resumeEconomicSourceRestore(data.plan.receipt.id, changed, data.destination.getState())).rejects.toThrow(/does not match/i);
  });

  it("preserves a competing same-ID native draft and asks for review after sources finish importing", async () => {
    const data = await setup(), incoming = clone(data.plan.receipt.metadata.records.find((item) => item.kind === "draft")!.record);
    incoming.content.workingView = "Existing local conclusion";
    afterImport = () => { data.storage.values.set(INVESTIGATION_DRAFT_PREFIX + incoming.id, JSON.stringify(incoming)); };
    const result = await restoreEconomicSourcePlan(data.plan);
    expect([result.status, data.storage.getItem(INVESTIGATION_DRAFT_PREFIX + incoming.id), storedBatches(data.storage).length,
      savedAssets.size, savedReceipts.get(data.plan.receipt.id)?.status]).toEqual(["review", JSON.stringify(incoming), 0, 2, "pending"]);
  });

  it.each(["intent", "assets"])("requires a new review when the selection changes after %s is written", async (step) => {
    const data = await setup(); let current = true;
    if (step === "intent") afterIntent = () => { current = false; }; else afterImport = () => { current = false; };
    const result = await restoreEconomicSourcePlan(data.plan, () => current);
    expect([result.status, data.storage.length, savedReceipts.get(data.plan.receipt.id)?.status, savedAssets.size])
      .toEqual(["review", 0, "pending", step === "intent" ? 0 : 2]);
  });

  it("does not execute a second concurrent copy of the same reviewed operation", async () => {
    const data = await setup(), gate = deferred(), entered = deferred();
    afterIntent = async () => { entered.resolve(); await gate.promise; };
    const first = restoreEconomicSourcePlan(data.plan); await entered.promise;
    const second = await restoreEconomicSourcePlan(data.plan); gate.resolve();
    expect([second.status, (await first).status, trace.filter((event) => event === "assets").length, data.storage.length])
      .toEqual(["unconfirmed", "restored", 1, 1]);
  });

  it("keeps incomplete parent history explicit even after all referenced originals are recovered", async () => {
    const data = await setup(), changed = clone(data.bundle);
    // Keep the other investigation's record so its Michigan asset stays in
    // the valid full-file closure; the reviewed selection remains MSFT only.
    changed.records = changed.records.filter((item) => item.record.id !== data.first && item.record.id !== data.draft);
    const plan = await prepareEconomicSourceRestore(changed, [data.id], data.destination.getState());
    expect([(await restoreEconomicSourcePlan(plan)).status, savedReceipts.get(plan.receipt.id)?.status]).toEqual(["incomplete", "complete"]);
  });
});

describe("bound research batch compatibility", () => {
  it("continues to read legacy V1 research batches without changing their saved bytes", async () => {
    const data = await setup(), legacy = { schemaVersion: 1, id: "old-restore", restoredAt: "2026-09-08T00:00:00.000Z", backup: data.plan.receipt.metadata };
    const raw = JSON.stringify(legacy); data.storage.values.set(INVESTIGATION_RESTORE_PREFIX + legacy.id, raw);
    const reloaded = createInvestigationStore(() => data.storage);
    expect([normalizeInvestigationRestoreBatch(legacy), data.storage.getItem(INVESTIGATION_RESTORE_PREFIX + legacy.id), Object.keys(reloaded.getState().versions).length])
      .toEqual([legacy, raw, 2]);
  });

  it.each(["wrong attempt", "missing binding", "binary extra", "future schema", "malformed digest", "newline after digest"])("rejects a schema2 batch with %s without rewriting the original bytes", async (change) => {
    const data = await setup(); await restoreEconomicSourcePlan(data.plan);
    const [key, raw] = storedBatches(data.storage)[0], invalid = JSON.parse(raw);
    if (change === "wrong attempt") invalid.sourceReceipt.attemptId = "another-attempt";
    if (change === "missing binding") delete invalid.sourceReceipt;
    if (change === "binary extra") invalid.originals = data.bundle.originals;
    if (change === "future schema") invalid.schemaVersion = 99;
    if (change === "malformed digest") invalid.sourceReceipt.metadataSha256 = "unverified";
    if (change === "newline after digest") invalid.sourceReceipt.metadataSha256 += "\n";
    const damaged = JSON.stringify(invalid); data.storage.values.set(key, damaged);
    const reloaded = createInvestigationStore(() => data.storage);
    expect([normalizeInvestigationRestoreBatch(invalid), data.storage.getItem(key), Object.keys(reloaded.getState().versions).length, reloaded.getState().issues.length > 0])
      .toEqual([null, damaged, 0, true]);
  });
});

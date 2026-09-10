import { test, expect, type Page } from "@playwright/test";
import { build } from "esbuild";
import { fileURLToPath } from "node:url";
import type * as Harness from "../tests/economicSourceSaveJournal.harness";
declare global { interface Window { economicSourceSaveJournalHarness: typeof Harness } }
let bundle: string;
test.beforeAll(async () => { bundle = (await build({ entryPoints: [fileURLToPath(new URL("../tests/economicSourceSaveJournal.harness.ts", import.meta.url))], bundle: true, write: false, format: "iife", globalName: "economicSourceSaveJournalHarness", target: "es2022" })).outputFiles[0].text; });
async function open(page: Page) { await page.goto("/economic-source-save-journal-harness"); await page.addScriptTag({ content: bundle }); await page.evaluate(() => { window.fetch = async () => { throw new Error("Journal attempted network"); }; }); }
test.beforeEach(async ({ context, page }) => { await context.route("**/economic-source-save-journal-harness", (route) => route.fulfill({ contentType: "text/html", body: "<!doctype html><title>Source save journal acceptance</title>" })); await context.route("**/api/**", (route) => route.abort()); await open(page); });
const create = (page: Page) => page.evaluate(() => window.economicSourceSaveJournalHarness.fixtureIntent());
const attempt = (page: Page, operation: "save" | "complete" | "read" | "list", value?: unknown) => page.evaluate(({ operation, value }) => window.economicSourceSaveJournalHarness.attempt(operation, value), { operation, value });

test("reopens a complete immutable proposal before files or metadata exist, then retains completion", async ({ page }) => {
  const intent = await create(page); expect(await attempt(page, "save", intent)).toEqual({ status: "saved" }); await open(page);
  expect(await attempt(page, "read", intent.id)).toEqual({ status: "read", intent });
  expect(await page.evaluate(async (id) => { const raw = await window.economicSourceSaveJournalHarness.raw(id); return { blob: raw.payload instanceof Blob, text: await raw.payload.text(), databases: (await indexedDB.databases()).map((entry) => entry.name), local: localStorage.length }; }, intent.id))
    .toEqual({ blob: true, text: JSON.stringify(intent), databases: ["fa-economic-source-save-intents-v1"], local: 0 });
  expect(await attempt(page, "complete", intent)).toEqual({ status: "saved" }); await open(page);
  const completed = (await attempt(page, "read", intent.id)).intent!;
  expect({ ...completed, status: "pending", completedAt: null, completionMode: null }).toEqual(intent); expect(completed.completionMode).toBe("originals_checked");
});
test("retains the same attempt after the initiating page closes before asset copying", async ({ context, page }) => {
  const intent = await create(page); await attempt(page, "save", intent); await page.close();
  const recovered = await context.newPage(); await open(recovered); expect(await attempt(recovered, "read", intent.id)).toEqual({ status: "read", intent });
});
test("keeps the first completion clock through complete and pending retries", async ({ page }) => {
  const intent = await create(page); await attempt(page, "save", intent); await attempt(page, "complete", intent);
  const completed = (await attempt(page, "read", intent.id)).intent!;
  for (const value of [intent, completed]) { expect(await attempt(page, "save", value)).toEqual({ status: "saved" }); expect(await attempt(page, "complete", value)).toEqual({ status: "saved" }); }
  expect(await attempt(page, "read", intent.id)).toEqual({ status: "read", intent: completed });
});
test("rejects a different valid proposal under the same operation without overwriting", async ({ page }) => {
  const intent = await create(page), changed = await page.evaluate((intent) => window.economicSourceSaveJournalHarness.changedIntent(intent), intent);
  await attempt(page, "save", intent); expect(await attempt(page, "save", changed)).toMatchObject({ status: "error", code: "integrity" });
  expect(await attempt(page, "read", intent.id)).toEqual({ status: "read", intent });
});
test("lists verified headers without decoding private proposal blobs", async ({ page }) => {
  const intent = await create(page); await attempt(page, "save", intent);
  const result = await page.evaluate(async () => { const original = Blob.prototype.arrayBuffer; let reads = 0; Blob.prototype.arrayBuffer = async () => { reads++; throw new Error("No decoding"); }; try { return { result: await window.economicSourceSaveJournalHarness.attempt("list"), reads }; } finally { Blob.prototype.arrayBuffer = original; } });
  expect(result).toMatchObject({ reads: 0, result: { status: "listed", summaries: [{ id: intent.id, resultDraftId: intent.candidate.id, question: intent.candidate.content.question }] } });
});
for (const field of ["header", "payload", "unknown"] as const) test(`rejects changed stored ${field} and preserves recovery bytes`, async ({ page }) => {
  const intent = await create(page); await attempt(page, "save", intent);
  const before = await page.evaluate(async ({ id, field }) => { const h = window.economicSourceSaveJournalHarness, raw = await h.raw(id); if (field === "header") raw.header.title = "Changed"; if (field === "payload") raw.payload = new Blob(["x".repeat(raw.payload.size)], { type: "application/json" }); if (field === "unknown") Object.assign(raw, { future: true }); await h.put(raw); return { text: await raw.payload.text(), header: raw.header }; }, { id: intent.id, field });
  expect(await attempt(page, "read", intent.id)).toMatchObject({ status: "error", code: "integrity" }); expect(await attempt(page, "save", intent)).toMatchObject({ status: "error", code: "integrity" });
  expect(await page.evaluate(async (id) => { const raw = await window.economicSourceSaveJournalHarness.raw(id); return { text: await raw.payload.text(), header: raw.header }; }, intent.id)).toEqual(before);
});
test("aborts a quota failure without losing earlier intent and retries the same operation", async ({ page }) => {
  const prior = await create(page), intent = await create(page); await attempt(page, "save", prior);
  const failed = await page.evaluate(async (intent) => { const original = IDBObjectStore.prototype.add; IDBObjectStore.prototype.add = function () { throw new DOMException("Quota", "QuotaExceededError"); }; try { return await window.economicSourceSaveJournalHarness.attempt("save", intent); } finally { IDBObjectStore.prototype.add = original; } }, intent);
  expect(failed).toMatchObject({ status: "error", code: "storage" }); expect(await attempt(page, "read", intent.id)).toEqual({ status: "read", intent: null }); expect(await attempt(page, "read", prior.id)).toEqual({ status: "read", intent: prior });
  expect(await attempt(page, "save", intent)).toEqual({ status: "saved" });
});
test("retries a committed write whose completion acknowledgement is lost", async ({ page }) => {
  const intent = await create(page);
  const failed = await page.evaluate(async (intent) => { const original = IDBDatabase.prototype.transaction; let intercepted = false;
    IDBDatabase.prototype.transaction = function (...args) { const transaction = original.apply(this, args); if (args[1] === "readwrite" && !intercepted) { intercepted = true; Object.defineProperty(transaction, "oncomplete", { set() { /* Discard only acknowledgement; IDB still commits. */ } }); } return transaction; };
    try { return await window.economicSourceSaveJournalHarness.attempt("save", intent); } finally { IDBDatabase.prototype.transaction = original; }
  }, intent);
  expect(failed).toMatchObject({ status: "error", code: "unconfirmed" }); expect(await attempt(page, "read", intent.id)).toEqual({ status: "read", intent }); expect(await attempt(page, "save", intent)).toEqual({ status: "saved" });
});
test("rejects blocked opens and bounds an open that never acknowledges", async ({ page }) => {
  const intent = await create(page);
  for (const mode of ["blocked", "timeout"] as const) {
    const failed = await page.evaluate(async ({ intent, mode }) => { const original = indexedDB.open; indexedDB.open = (() => { const request = {} as IDBOpenDBRequest; if (mode === "blocked") setTimeout(() => request.onblocked?.call(request, new Event("blocked") as IDBVersionChangeEvent), 0); return request; }) as typeof indexedDB.open; try { return await window.economicSourceSaveJournalHarness.attempt("save", intent); } finally { indexedDB.open = original; } }, { intent, mode });
    expect(failed).toMatchObject({ status: "error", code: "storage" });
  }
  expect(await attempt(page, "read", intent.id)).toEqual({ status: "read", intent: null });
});
test("serializes competing connections without replacing the first immutable intent", async ({ context, page }) => {
  const intent = await create(page), changed = await page.evaluate((value) => window.economicSourceSaveJournalHarness.changedIntent(value), intent), other = await context.newPage(); await open(other);
  const outcomes = await Promise.all([attempt(page, "save", intent), attempt(other, "save", changed)]);
  expect(outcomes.map((entry) => entry.status).sort()).toEqual(["error", "saved"]);
  const result = (await attempt(page, "read", intent.id)).intent; expect([JSON.stringify(intent), JSON.stringify(changed)]).toContain(JSON.stringify(result));
});
test("copies input before storage and hashing can yield", async ({ page }) => {
  const intent = await create(page);
  const result = await page.evaluate(async (intent) => { const h = window.economicSourceSaveJournalHarness, pending = h.attempt("save", intent); intent.candidate.content.question = "Later mutation"; await pending; return h.attempt("read", intent.id); }, intent);
  expect(result).toEqual({ status: "read", intent });
});
test("cannot insert or upgrade completion through the pending-save API", async ({ page }) => {
  const intent = await create(page), completed = { ...intent, status: "complete", completedAt: intent.createdAt, completionMode: "originals_checked" };
  expect(await attempt(page, "save", completed)).toMatchObject({ status: "error", code: "integrity" });
  await attempt(page, "save", intent); expect(await attempt(page, "save", completed)).toMatchObject({ status: "error", code: "integrity" });
  expect(await attempt(page, "read", intent.id)).toEqual({ status: "read", intent });
});
test("enforces the journal count ceiling without deleting unknown existing rows", async ({ page }) => {
  const intent = await create(page); await attempt(page, "read", intent.id);
  await page.evaluate(async () => { const db = await window.economicSourceSaveJournalHarness.database(); try { await new Promise<void>((resolve, reject) => {
    const transaction = db.transaction("receipts", "readwrite"), store = transaction.objectStore("receipts");
    // Deliberately unknown recovery rows count toward capacity; they cannot be
    // automatically discarded simply because this client cannot read them.
    for (let index = 0; index < 256; index++) store.add({ header: { id: `unknown-${index}` }, retained: true });
    transaction.oncomplete = () => resolve(); transaction.onabort = () => reject(transaction.error);
  }); } finally { db.close(); } });
  expect(await attempt(page, "save", intent)).toMatchObject({ status: "error", code: "storage" });
  expect(await page.evaluate(async () => { const db = await window.economicSourceSaveJournalHarness.database(); try { return await new Promise((resolve) => { const request = db.transaction("receipts").objectStore("receipts").count(); request.onsuccess = () => resolve(request.result); }); } finally { db.close(); } })).toBe(256);
});
test("rejects an oversized proposal Blob before trying to decode it", async ({ page }) => {
  const intent = await create(page); await attempt(page, "save", intent);
  const result = await page.evaluate(async (id) => { const h = window.economicSourceSaveJournalHarness, raw = await h.raw(id); raw.payload = new Blob([new Uint8Array(h.ECONOMIC_SOURCE_SAVE_INTENT_LIMIT + 1)], { type: "application/json" }); await h.put(raw);
    const original = Blob.prototype.arrayBuffer; let reads = 0; Blob.prototype.arrayBuffer = async () => { reads++; throw new Error("Oversized decode"); }; try { return { attempt: await h.attempt("read", id), reads }; } finally { Blob.prototype.arrayBuffer = original; }
  }, intent.id);
  expect(result).toMatchObject({ reads: 0, attempt: { status: "error", code: "integrity" } });
});
test("keeps a committed intent after readback fails and permits exact retry", async ({ page }) => {
  const intent = await create(page);
  const failed = await page.evaluate(async (intent) => { const original = IDBObjectStore.prototype.get; let calls = 0;
    IDBObjectStore.prototype.get = function (...args) { if (this.name === "receipts" && ++calls === 2) throw new Error("Lost readback"); return original.apply(this, args); };
    try { return await window.economicSourceSaveJournalHarness.attempt("save", intent); } finally { IDBObjectStore.prototype.get = original; }
  }, intent);
  expect(failed).toMatchObject({ status: "error", code: "unconfirmed" }); expect(await attempt(page, "read", intent.id)).toEqual({ status: "read", intent });
  expect(await attempt(page, "save", intent)).toEqual({ status: "saved" });
});

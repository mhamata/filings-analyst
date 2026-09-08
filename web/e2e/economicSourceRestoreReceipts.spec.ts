import { test, expect, type Page } from "@playwright/test";
import { build } from "esbuild";
import { fileURLToPath } from "node:url";
import type * as Harness from "../tests/economicSourceRestoreReceipts.harness";
import type { EconomicSourceRestoreReceipt } from "../src/features/research/economicSourceRestoreReceipts";

declare global { interface Window { economicSourceRestoreReceiptsHarness: typeof Harness } }
let bundle: string;
test.beforeAll(async () => {
  const result = await build({ entryPoints: [fileURLToPath(new URL("../tests/economicSourceRestoreReceipts.harness.ts", import.meta.url))],
    bundle: true, write: false, format: "iife", globalName: "economicSourceRestoreReceiptsHarness", target: "es2022" });
  bundle = result.outputFiles[0].text;
});
async function open(page: Page) {
  await page.goto("/economicSourceRestoreReceipts-harness"); await page.addScriptTag({ content: bundle });
}
test.beforeEach(async ({ context, page }) => {
  await context.route("**/economicSourceRestoreReceipts-harness", (route) => route.fulfill({ contentType: "text/html", body: "<!doctype html><title>Restore receipt service test</title>" }));
  await context.route("**/api/**", (route) => route.abort("blockedbyclient")); await open(page);
  await page.evaluate(() => { window.fetch = async () => { throw new Error("Receipt service attempted network"); }; });
});
const create = (page: Page) => page.evaluate(() => window.economicSourceRestoreReceiptsHarness.createEconomicSourceRestoreReceipt(window.economicSourceRestoreReceiptsHarness.fixtureMetadata()));
const attempt = (page: Page, operation: "save" | "complete" | "read" | "list", value?: unknown) => page.evaluate(({ operation, value }) =>
  window.economicSourceRestoreReceiptsHarness.attempt(operation, value), { operation, value });

test("reopens exact pending and complete research receipts with three direct/calendar originals", async ({ page }) => {
  const receipt = await create(page);
  expect(receipt.captureIds).toHaveLength(3);
  expect(await attempt(page, "save", receipt)).toEqual({ status: "saved" }); await open(page);
  expect(await attempt(page, "read", receipt.id)).toEqual({ status: "read", receipt });
  const { metadata: _metadata, ...summary } = receipt;
  expect(await attempt(page, "list")).toEqual({ status: "listed", summaries: [summary] });
  expect(await page.evaluate(async (id) => {
    const value = await window.economicSourceRestoreReceiptsHarness.raw(id);
    return { blob: value.metadata instanceof Blob, type: value.metadata.type, raw: await value.metadata.text(), stores: (await indexedDB.databases()).map((value) => value.name), local: localStorage.length };
  }, receipt.id)).toEqual({ blob: true, type: "application/json", raw: JSON.stringify(receipt.metadata), stores: ["fa-economic-source-restore-receipts-v1"], local: 0 });
  expect(await attempt(page, "complete", receipt)).toEqual({ status: "saved" }); await open(page);
  const completed = (await attempt(page, "read", receipt.id)).receipt!;
  expect({ ...completed, status: "pending", completedAt: null }).toEqual(receipt);
  expect(completed.status).toBe("complete"); expect(Date.parse(completed.completedAt!)).toBeGreaterThanOrEqual(Date.parse(receipt.createdAt));
});

test("retries complete and old pending inputs without regressing the acknowledgement", async ({ page }) => {
  const receipt = await create(page);
  await attempt(page, "save", receipt); await attempt(page, "complete", receipt);
  const completed = (await attempt(page, "read", receipt.id)).receipt!;
  for (const value of [completed, receipt]) {
    expect(await attempt(page, "save", value)).toEqual({ status: "saved" });
    expect(await attempt(page, "complete", value)).toEqual({ status: "saved" });
  }
  expect(await attempt(page, "read", receipt.id)).toEqual({ status: "read", receipt: completed });
});

test("cannot insert completion or upgrade pending intent through the save API", async ({ page }) => {
  const receipt = await create(page), completed = { ...receipt, status: "complete", completedAt: receipt.createdAt };
  expect(await attempt(page, "save", completed)).toMatchObject({ status: "error", code: "integrity" });
  expect(await attempt(page, "read", receipt.id)).toEqual({ status: "read", receipt: null });
  await attempt(page, "save", receipt);
  expect(await attempt(page, "save", completed)).toMatchObject({ status: "error", code: "integrity" });
  expect(await attempt(page, "read", receipt.id)).toEqual({ status: "read", receipt });
});

test("rejects different valid content under the same attempt id without overwriting either pending or complete intent", async ({ page }) => {
  const receipt = await create(page);
  const other = await page.evaluate(async (original) => {
    const metadata = structuredClone(original.metadata); metadata.records[0].record.content.title = "Different private research";
    const value = await window.economicSourceRestoreReceiptsHarness.createEconomicSourceRestoreReceipt(metadata);
    return { ...value, id: original.id, createdAt: original.createdAt };
  }, receipt);
  await attempt(page, "save", receipt);
  expect(await attempt(page, "save", other)).toMatchObject({ status: "error", code: "integrity" });
  expect(await attempt(page, "complete", other)).toMatchObject({ status: "error", code: "integrity" });
  expect(await attempt(page, "read", receipt.id)).toEqual({ status: "read", receipt });
  await attempt(page, "complete", receipt);
  expect(await attempt(page, "save", other)).toMatchObject({ status: "error", code: "integrity" });
  expect((await attempt(page, "read", receipt.id)).receipt!.metadata).toEqual(receipt.metadata);
});

test("listing discovers headers without reading or decoding private metadata Blobs", async ({ page }) => {
  const receipt = await create(page); await attempt(page, "save", receipt);
  const result = await page.evaluate(async () => {
    const text = Blob.prototype.text, arrayBuffer = Blob.prototype.arrayBuffer; let reads = 0;
    Blob.prototype.text = async () => { reads++; throw new Error("Do not decode"); };
    Blob.prototype.arrayBuffer = async () => { reads++; throw new Error("Do not decode"); };
    try { return { listing: await window.economicSourceRestoreReceiptsHarness.attempt("list"), reads }; }
    finally { Blob.prototype.text = text; Blob.prototype.arrayBuffer = arrayBuffer; }
  });
  expect(result.listing).toMatchObject({ status: "listed", summaries: [{ id: receipt.id, status: "pending" }] }); expect(result.reads).toBe(0);
});

for (const target of ["header", "metadata", "unknown"] as const) test(`rejects altered stored ${target} while keeping its bytes available for recovery`, async ({ page }) => {
  const receipt = await create(page); await attempt(page, "save", receipt);
  const altered = await page.evaluate(async ({ id, target }) => {
    const value = await window.economicSourceRestoreReceiptsHarness.raw(id);
    if (target === "header") value.header.metadataSha256 = "0".repeat(64);
    if (target === "metadata") value.metadata = new Blob([" ".repeat(value.metadata.size)], { type: "application/json" });
    if (target === "unknown") Object.assign(value, { futureMeaning: "preserve" });
    await window.economicSourceRestoreReceiptsHarness.put(value);
    return { text: await value.metadata.text(), header: value.header };
  }, { id: receipt.id, target });
  expect(await attempt(page, "read", receipt.id)).toMatchObject({ status: "error", code: "integrity" });
  expect(await attempt(page, "save", receipt)).toMatchObject({ status: "error", code: "integrity" });
  expect(await page.evaluate(async (id) => { const value = await window.economicSourceRestoreReceiptsHarness.raw(id); return { text: await value.metadata.text(), header: value.header }; }, receipt.id)).toEqual(altered);
});

test("a quota abort keeps existing receipts and the exact failed intent can retry", async ({ page }) => {
  const prior = await create(page); await attempt(page, "save", prior); const next = await create(page);
  const failed = await page.evaluate(async (receipt) => {
    const add = IDBObjectStore.prototype.add;
    IDBObjectStore.prototype.add = function (...args) { if (this.name === "receipts") throw new DOMException("Injected quota failure", "QuotaExceededError"); return add.apply(this, args); };
    try { return await window.economicSourceRestoreReceiptsHarness.attempt("save", receipt); }
    finally { IDBObjectStore.prototype.add = add; }
  }, next);
  expect(failed).toMatchObject({ status: "error", code: "storage" });
  expect(await attempt(page, "read", prior.id)).toEqual({ status: "read", receipt: prior });
  expect(await attempt(page, "read", next.id)).toEqual({ status: "read", receipt: null });
  expect(await attempt(page, "save", next)).toEqual({ status: "saved" });
});

test("a lost write acknowledgement remains unconfirmed and retries the same one durable intent", async ({ page }) => {
  const receipt = await create(page);
  const failed = await page.evaluate(async (value) => {
    const property = Object.getOwnPropertyDescriptor(IDBTransaction.prototype, "oncomplete")!;
    Object.defineProperty(IDBTransaction.prototype, "oncomplete", { ...property, set(callback) { property.set!.call(this, this.mode === "readwrite" ? null : callback); } });
    try { return await window.economicSourceRestoreReceiptsHarness.attempt("save", value); }
    finally { Object.defineProperty(IDBTransaction.prototype, "oncomplete", property); }
  }, receipt);
  expect(failed).toMatchObject({ status: "error", code: "unconfirmed" }); await open(page);
  expect(await attempt(page, "read", receipt.id)).toEqual({ status: "read", receipt });
  expect(await attempt(page, "save", receipt)).toEqual({ status: "saved" });
  expect((await attempt(page, "list")).summaries).toHaveLength(1);
});

test("a lost completion acknowledgement preserves its first completion clock on retry", async ({ page }) => {
  const receipt = await create(page); await attempt(page, "save", receipt);
  const failed = await page.evaluate(async (value) => {
    const original = IDBDatabase.prototype.transaction;
    IDBDatabase.prototype.transaction = function (...args) {
      const transaction = original.apply(this, args);
      if (args[1] === "readwrite") Object.defineProperty(transaction, "oncomplete", { configurable: true, set: () => undefined });
      return transaction;
    };
    try { return await window.economicSourceRestoreReceiptsHarness.attempt("complete", value); }
    finally { IDBDatabase.prototype.transaction = original; }
  }, receipt);
  expect(failed).toMatchObject({ status: "error", code: "unconfirmed" }); await open(page);
  const completed = (await attempt(page, "read", receipt.id)).receipt!;
  expect(completed.status).toBe("complete");
  expect(await attempt(page, "save", receipt)).toEqual({ status: "saved" });
  expect(await attempt(page, "complete", completed)).toEqual({ status: "saved" });
  expect(await attempt(page, "read", receipt.id)).toEqual({ status: "read", receipt: completed });
});

test("a failed exact readback stays unconfirmed until retry confirms the already saved intent", async ({ page }) => {
  const receipt = await create(page);
  const failed = await page.evaluate(async (value) => {
    const original = IDBDatabase.prototype.transaction; let committed = false;
    IDBDatabase.prototype.transaction = function (...args) {
      if (committed && args[1] === "readonly") throw new DOMException("Injected missing readback", "UnknownError");
      const transaction = original.apply(this, args);
      if (args[1] === "readwrite") transaction.addEventListener("complete", () => { committed = true; });
      return transaction;
    };
    try { return await window.economicSourceRestoreReceiptsHarness.attempt("save", value); }
    finally { IDBDatabase.prototype.transaction = original; }
  }, receipt);
  expect(failed).toMatchObject({ status: "error", code: "unconfirmed" });
  expect(await attempt(page, "read", receipt.id)).toEqual({ status: "read", receipt });
  expect(await attempt(page, "save", receipt)).toEqual({ status: "saved" });
});

test("copies the supplied intent before a caller edits it during asynchronous saving", async ({ page }) => {
  const receipt = await create(page);
  const result = await page.evaluate(async (input) => {
    const pending = window.economicSourceRestoreReceiptsHarness.attempt("save", input);
    input.metadata.records[0].record.content.title = "Edited after click"; input.captureIds.length = 0; input.metadataSha256 = "0".repeat(64);
    return await pending;
  }, receipt);
  expect(result).toEqual({ status: "saved" }); expect(await attempt(page, "read", receipt.id)).toEqual({ status: "read", receipt });
});

test("concurrent tabs cannot overwrite one attempt with competing private research", async ({ context, page }) => {
  const receipt = await create(page), other = await page.evaluate(async (original) => {
    original.metadata.records[0].record.content.title = "Competing private research";
    const result = await window.economicSourceRestoreReceiptsHarness.createEconomicSourceRestoreReceipt(original.metadata);
    return { ...result, id: original.id, createdAt: original.createdAt };
  }, receipt);
  const second = await context.newPage(); await open(second);
  const results = await Promise.all([attempt(page, "save", receipt), attempt(second, "save", other)]);
  expect(results.map((value) => value.status).sort()).toEqual(["error", "saved"]);
  const saved = (await attempt(page, "read", receipt.id)).receipt;
  expect([receipt, other]).toContainEqual(saved); expect((await attempt(page, "list")).summaries).toHaveLength(1);
});

test("a verified 256-receipt database rejects the next intent without eviction", async ({ page }) => {
  const receipt = await create(page); await attempt(page, "save", receipt);
  await page.evaluate(async (id) => {
    const original = await window.economicSourceRestoreReceiptsHarness.raw(id), entries = [];
    for (let index = 1; index < 256; index++) {
      const header = { ...original.header, id: `source-restore-00000000-0000-4000-8000-${index.toString(16).padStart(12, "0")}` };
      const headerSha256 = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(JSON.stringify(header)))), (byte) => byte.toString(16).padStart(2, "0")).join("");
      entries.push({ ...original, header, headerSha256 });
    }
    const db = await window.economicSourceRestoreReceiptsHarness.database();
    await new Promise<void>((resolve, reject) => { const transaction = db.transaction("receipts", "readwrite");
      entries.forEach((value) => transaction.objectStore("receipts").add(value));
      transaction.oncomplete = () => resolve(); transaction.onabort = () => reject(transaction.error); }); db.close();
  }, receipt.id);
  const next = await create(page);
  expect(await attempt(page, "save", next)).toMatchObject({ status: "error", code: "storage" });
  expect((await attempt(page, "list")).summaries).toHaveLength(256);
  expect(await attempt(page, "read", receipt.id)).toEqual({ status: "read", receipt });
});

for (const failure of ["blocked", "timeout"] as const) test(`reports an explicit ${failure} open without claiming persistence`, async ({ page }) => {
  const receipt = await create(page);
  const result = await page.evaluate(async ({ receipt, failure }) => {
    const open = indexedDB.open;
    indexedDB.open = () => {
      const request = {} as IDBOpenDBRequest;
      if (failure === "blocked") setTimeout(() => request.onblocked?.call(request, new Event("blocked") as IDBVersionChangeEvent), 0);
      return request;
    };
    try { return await window.economicSourceRestoreReceiptsHarness.attempt("save", receipt); }
    finally { indexedDB.open = open; }
  }, { receipt, failure });
  expect(result).toMatchObject({ status: "error", code: "storage" });
  expect(await page.evaluate(() => indexedDB.databases())).toEqual([]);
});

test("an unreadable metadata Blob times out without losing the pending receipt", async ({ page }) => {
  const receipt = await create(page); await attempt(page, "save", receipt);
  const result = await page.evaluate(async (id) => {
    const arrayBuffer = Blob.prototype.arrayBuffer;
    Blob.prototype.arrayBuffer = () => new Promise(() => {});
    try { return await window.economicSourceRestoreReceiptsHarness.attempt("read", id); }
    finally { Blob.prototype.arrayBuffer = arrayBuffer; }
  }, receipt.id);
  expect(result).toMatchObject({ status: "error", code: "storage" });
  expect(await attempt(page, "read", receipt.id)).toEqual({ status: "read", receipt });
});

test("completion requires an existing pending intent and never creates a substitute", async ({ page }) => {
  const receipt: EconomicSourceRestoreReceipt = await create(page);
  expect(await attempt(page, "complete", receipt)).toMatchObject({ status: "error", code: "integrity" });
  expect(await attempt(page, "read", receipt.id)).toEqual({ status: "read", receipt: null });
});

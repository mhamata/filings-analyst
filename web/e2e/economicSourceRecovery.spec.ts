/** Assembled portable-recovery acceptance. These are frozen source fixtures,
 * not fresh publisher observations. Network routes simulate unavailable APIs;
 * actual static-only operation is recorded separately from this suite. */
import { test, expect, type BrowserContext, type Page } from "@playwright/test";
import { build } from "esbuild";
import { fileURLToPath } from "node:url";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { createHash } from "node:crypto";
import type * as Harness from "../tests/economicSourceRecovery.harness";
import type { EconomicPortableBackup } from "../src/features/research/economicSourcePortable";

declare global { interface Window { sourceRecoveryHarness: typeof Harness } }
const evidence = "/tmp/goal-stage34-portable-browser";
let harness: string;
test.beforeAll(async () => {
  await mkdir(evidence, { recursive: true });
  harness = (await build({ entryPoints: [fileURLToPath(new URL("../tests/economicSourceRecovery.harness.ts", import.meta.url))],
    bundle: true, write: false, format: "iife", globalName: "sourceRecoveryHarness", target: "es2022" })).outputFiles[0].text;
});
async function openTransfer(page: Page) {
  if ((page.viewportSize()?.width ?? 1440) < 960) await page.getByRole("navigation", { name: "Panes", exact: true }).getByRole("button", { name: "Navigator", exact: true }).click();
  const index = page.getByRole("region", { name: "Investigations across companies", exact: true });
  await index.getByText("Back up or restore investigations", { exact: true }).click();
  return index;
}
async function upload(page: Page, bundle: EconomicPortableBackup) {
  await page.getByLabel("Investigation recovery file", { exact: true }).setInputFiles({ name: "portable-originals.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify(bundle)) });
  await expect(page.getByRole("button", { name: "Preview selected restore", exact: true })).toBeEnabled();
}
async function sourceFilePreview(page: Page, origin = "file") {
  const review = page.getByLabel("Restore preview", { exact: true });
  await review.getByText(/Inspect record details/).click();
  await review.getByText("Question and embedded sources", { exact: true }).first().click();
  await review.getByText("Inspect saved economic publication", { exact: true }).first().click();
  const attachment = review.locator(".economic-investigation-snapshot").first();
  const button = attachment.getByRole("button", { name: "Read retained original", exact: true });
  await button.click();
  await expect(attachment).toContainText(origin === "file" ? "Original verified in this recovery file for this view" : "Original verified for this saved recovery review");
  return attachment;
}
async function records(page: Page) {
  return page.evaluate(() => Object.fromEntries(Object.keys(localStorage).filter((key) => key.startsWith("fa-investigation-"))
    .sort().map((key) => [key, localStorage.getItem(key)])));
}
async function offline(context: BrowserContext) {
  const requests: string[] = [];
  context.on("request", (request) => requests.push(request.url() + (request.postData() ?? "")));
  await context.route("**/api/**", (route) => route.abort("blockedbyclient"));
  return requests;
}

test("a downloaded selected backup restores exact originals in another browser and survives reload at 360px", async ({ page, browser }) => {
  test.setTimeout(90_000);
  await page.goto("/?ticker=MSFT"); await page.addScriptTag({ content: harness });
  const seeded = await page.evaluate(() => window.sourceRecoveryHarness.seedPortableResearch());
  await page.reload(); const index = await openTransfer(page);
  await index.getByRole("group", { name: "Investigations to back up", exact: true }).getByRole("checkbox", { name: /MSFT · Portable original-source review/ }).check();
  await index.getByRole("button", { name: "Prepare backup with originals", exact: true }).click();
  const downloadReady = page.waitForEvent("download");
  await index.getByRole("button", { name: "Download backup with originals", exact: true }).click();
  const download = await downloadReady, raw = await readFile((await download.path())!);
  const portable = JSON.parse(raw.toString("utf8")) as EconomicPortableBackup;
  expect(portable.schemaVersion).toBe(2); expect(raw.byteLength).toBeLessThanOrEqual(25_000_000);
  expect(raw.toString("utf8")).not.toContain("DO_NOT_EXPORT_THIS_RESEARCH");
  expect(portable.records).toEqual(seeded.bundle.records);
  expect(portable.originals).toEqual(seeded.bundle.originals);

  const destination = await browser.newContext({ viewport: { width: 360, height: 844 } });
  try {
    const requested = await offline(destination), target = await destination.newPage(), errors: string[] = [];
    target.setDefaultTimeout(8000);
    target.on("pageerror", (error) => errors.push(error.message));
    await target.goto("/?ticker=MSFT"); await openTransfer(target); await upload(target, portable);
    await target.getByRole("button", { name: "Preview selected restore", exact: true }).click();
    const sourcePreview = await sourceFilePreview(target);
    await sourcePreview.getByText("Retained text view", { exact: true }).scrollIntoViewIfNeeded();
    await target.screenshot({ path: `${evidence}/portable-original-preview-360.png` });
    expect(await records(target)).toEqual({});
    const dbNames = await target.evaluate(async () => (await indexedDB.databases()).map((database) => database.name));
    expect(dbNames).not.toContain("fa-economic-source-assets-v1"); expect(dbNames).not.toContain("fa-economic-source-restore-receipts-v1");
    await target.getByRole("button", { name: "Restore reviewed investigations", exact: true }).click();
    await expect(target.getByRole("status").filter({ hasText: "selected research and all recorded original files were restored" })).toBeVisible();
    const stored = await records(target), batches = Object.values(stored).map((value) => JSON.parse(value!));
    expect(batches).toHaveLength(1); expect(batches[0].schemaVersion).toBe(2);
    expect(batches[0].backup.records).toEqual(portable.records); expect(batches[0].backup.originals).toBeUndefined();
    await target.reload(); await openTransfer(target); await target.addScriptTag({ content: harness });
    const receipts = await target.evaluate(() => window.sourceRecoveryHarness.listEconomicSourceRestoreReceipts());
    expect(receipts).toHaveLength(1); expect(receipts[0].status).toBe("complete");
    expect(await target.evaluate(() => window.sourceRecoveryHarness.counts())).toEqual({ captures: 3, bodies: 3, views: 3 });
    await target.getByRole("button", { name: "Review interrupted recoveries", exact: true }).click();
    await target.getByRole("button", { name: `Review this recovery: ${receipts[0].id}`, exact: true }).click();
    await sourceFilePreview(target, "saved");
    await target.getByRole("button", { name: "Restore reviewed investigations", exact: true }).click();
    await expect(target.getByRole("status").filter({ hasText: "0 records added; 2 exact duplicates retained" })).toBeVisible();
    expect(await records(target)).toEqual(stored);
    expect((await target.evaluate(() => window.sourceRecoveryHarness.listEconomicSourceRestoreReceipts()))[0].completedAt).toBe(receipts[0].completedAt);
    expect(await target.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
    expect(requested.filter((url) => url.includes("/api/calendar/economic/sources/") || url.includes("PRIVATE_PORTABLE_RESEARCH"))).toEqual([]);
    expect(errors).toEqual([]);
    await target.getByLabel("Restore preview", { exact: true }).getByRole("heading", { name: "Recovered selection", exact: true }).scrollIntoViewIfNeeded();
    await target.screenshot({ path: `${evidence}/portable-recovered-360.png` });
    await writeFile(`${evidence}/portable-recovered-results.json`, JSON.stringify({ scope: "Frozen original fixtures; source APIs intercepted as unavailable", bytes: raw.byteLength,
      backupSha256: createHash("sha256").update(raw).digest("hex"), captures: portable.originals.captures.map((capture) => capture.capture_id), receipts, records: portable.records.map((item) => item.record.id), pageErrors: errors }, null, 2));
  } catch (error) {
    const target = destination.pages()[0];
    if (target && !target.isClosed()) {
      await writeFile(`${evidence}/failure-page.html`, await target.content());
      await target.screenshot({ path: `${evidence}/failure-page.png` });
    }
    throw error;
  } finally { await destination.close(); }
});

test("an interrupted metadata write resumes its exact saved selection after reload without a recovery file", async ({ page, browser }) => {
  test.setTimeout(60_000);
  await page.goto("/?ticker=MSFT"); await page.addScriptTag({ content: harness });
  const { bundle } = await page.evaluate(() => window.sourceRecoveryHarness.seedPortableResearch());
  const context = await browser.newContext();
  try {
    const requested = await offline(context), target = await context.newPage();
    await target.goto("/?ticker=MSFT"); await openTransfer(target); await upload(target, bundle);
    await target.getByRole("button", { name: "Preview selected restore", exact: true }).click();
    await target.evaluate(() => {
      const original = Storage.prototype.setItem;
      Storage.prototype.setItem = function (key, value) { if (key.startsWith("fa-investigation-restore-v1:")) throw new DOMException("Injected metadata quota", "QuotaExceededError"); original.call(this, key, value); };
    });
    await target.getByRole("button", { name: "Restore reviewed investigations", exact: true }).click();
    await expect(target.getByRole("button", { name: "Retry reviewed restore", exact: true })).toBeEnabled();
    expect(await records(target)).toEqual({});
    await target.addScriptTag({ content: harness });
    const pending = await target.evaluate(() => window.sourceRecoveryHarness.listEconomicSourceRestoreReceipts());
    expect(pending).toHaveLength(1); expect(pending[0].status).toBe("pending");
    expect(await target.evaluate(() => window.sourceRecoveryHarness.counts())).toEqual({ captures: 3, bodies: 3, views: 3 });
    await target.reload(); await openTransfer(target);
    await target.getByRole("button", { name: "Review interrupted recoveries", exact: true }).click();
    await target.getByRole("button", { name: `Review this recovery: ${pending[0].id}`, exact: true }).click();
    await expect(target.getByLabel("Restore preview", { exact: true })).toContainText("PRIVATE_PORTABLE_RESEARCH");
    expect(await records(target)).toEqual({});
    await target.getByRole("button", { name: "Restore reviewed investigations", exact: true }).click();
    await expect(target.getByRole("status").filter({ hasText: "selected research and all recorded original files were restored" })).toBeVisible();
    const restored = Object.values(await records(target)).map((raw) => JSON.parse(raw!));
    expect(restored[0].id).toBe(pending[0].id); expect(restored[0].backup.records).toEqual(bundle.records);
    expect(requested.filter((url) => url.includes("/api/calendar/economic/sources/") || url.includes("PRIVATE_PORTABLE_RESEARCH"))).toEqual([]);
    await target.screenshot({ path: `${evidence}/interrupted-recovery-desktop.png` });
  } finally { await context.close(); }
});

test("an altered original is rejected before preview or either storage write", async ({ page, browser }) => {
  await page.goto("/?ticker=MSFT"); await page.addScriptTag({ content: harness });
  const { bundle } = await page.evaluate(() => window.sourceRecoveryHarness.seedPortableResearch());
  bundle.originals.bodies[0].base64 = "A" + bundle.originals.bodies[0].base64.slice(1);
  const context = await browser.newContext();
  try {
    await offline(context); const target = await context.newPage(); await target.goto("/?ticker=MSFT"); await openTransfer(target);
    await target.getByLabel("Investigation recovery file", { exact: true }).setInputFiles({ name: "altered-original.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify(bundle)) });
    await expect(target.getByRole("status").filter({ hasText: /integrity|base64/ })).toBeVisible();
    expect(await records(target)).toEqual({});
    await expect(target.getByRole("button", { name: "Preview selected restore", exact: true })).toHaveCount(0);
    const names = await target.evaluate(async () => (await indexedDB.databases()).map((database) => database.name));
    expect(names.filter((name) => name?.startsWith("fa-economic-source"))).toEqual([]);
  } finally { await context.close(); }
});

test("two generated vintages of one URL remain distinct originals after portable restore and reload", async ({ page, browser }) => {
  test.setTimeout(60_000);
  await page.goto("/?ticker=MSFT"); await page.addScriptTag({ content: harness });
  const { bundle, expected } = await page.evaluate(() => window.sourceRecoveryHarness.seedTwoPortableVintages());
  expect(expected[0].capture.source_url).toBe(expected[1].capture.source_url);
  expect(expected[0].capture.body_sha256).not.toBe(expected[1].capture.body_sha256);
  const context = await browser.newContext();
  try {
    const requested = await offline(context), target = await context.newPage();
    target.setDefaultTimeout(8000);
    await target.goto("/?ticker=MSFT"); await openTransfer(target); await upload(target, bundle);
    await target.getByRole("button", { name: "Preview selected restore", exact: true }).click();
    await target.getByRole("button", { name: "Restore reviewed investigations", exact: true }).click();
    await expect(target.getByRole("status").filter({ hasText: "selected research and all recorded original files were restored" })).toBeVisible();
    const saved = await records(target);
    await target.reload(); await openTransfer(target);
    await target.getByRole("button", { name: "Review interrupted recoveries", exact: true }).click();
    await target.getByRole("button", { name: /^Review this recovery:/ }).click();
    await target.getByRole("button", { name: "Restore reviewed investigations", exact: true }).click();
    await expect(target.getByRole("status").filter({ hasText: "0 records added; 3 exact duplicates retained" })).toBeVisible();
    const review = target.getByLabel("Restore preview", { exact: true });
    await review.getByText(/Inspect record details/).click();
    await review.getByText("Question and embedded sources", { exact: true }).first().click();
    for (let index = 0; index < expected.length; index++) {
      await review.getByText("Inspect saved economic publication", { exact: true }).nth(index).click();
      const attachment = review.locator(".economic-investigation-snapshot").nth(index);
      await attachment.getByRole("button", { name: "Read retained original", exact: true }).click();
      await expect(attachment).toContainText("Original verified in this browser for this view");
      expect(await attachment.getByText("Retained text view", { exact: true }).locator("..").locator("pre").allTextContents()).toEqual(expected[index].view.pages);
      const downloadReady = target.waitForEvent("download");
      await attachment.getByRole("button", { name: "Download retained original", exact: true }).click();
      const downloaded = await downloadReady, body = await readFile((await downloaded.path())!);
      expect(body).toEqual(Buffer.from(expected[index].body_base64, "base64"));
      expect(createHash("sha256").update(body).digest("hex")).toBe(expected[index].capture.body_sha256);
    }
    expect(await records(target)).toEqual(saved);
    expect(requested.filter((url) => url.includes("/api/calendar/economic/sources/"))).toEqual([]);
  } finally { await context.close(); }
});

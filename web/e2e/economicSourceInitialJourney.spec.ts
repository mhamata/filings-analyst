/** Normal source-save and recovery controls with real browser persistence.
 * Retained Michigan and generated FOMC originals are injected archive fixtures.
 * Route unavailability is not a physical API shutdown or a fresh publication. */
import { test, expect, type Page } from "@playwright/test";
import { build } from "esbuild";
import { fileURLToPath } from "node:url";
import { readFileSync } from "node:fs";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { createHash } from "node:crypto";
import type * as Harness from "../tests/economicSourceInitialJourney.harness";
import type { EconomicSnapshot } from "../src/features/research/economicSnapshot";
import type { EconomicSourceCapture, EconomicSourceView } from "../src/features/research/economicSourceModels";
declare global { interface Window { initialSourceJourney: typeof Harness } }
const evidence = "/tmp/goal-stage35-initial-source-journey";
const golden = JSON.parse(readFileSync(new URL("../src/features/research/__fixtures__/economic-sources/cross-language-golden.json", import.meta.url), "utf8")) as {
  snapshots: Array<{ name: string; retained: EconomicSnapshot }>;
  assets: Array<{ capture: EconomicSourceCapture; view: EconomicSourceView; body_base64: string }>;
};
let harness: string;
test.beforeAll(async () => {
  await mkdir(evidence, { recursive: true });
  harness = (await build({ entryPoints: [fileURLToPath(new URL("../tests/economicSourceInitialJourney.harness.ts", import.meta.url))], bundle: true, write: false, format: "iife", globalName: "initialSourceJourney", target: "es2022" })).outputFiles[0].text;
});
async function inspectAttempts(page: Page, id: string) {
  if ((page.viewportSize()?.width ?? 1440) < 960) await page.getByRole("navigation", { name: "Panes", exact: true }).getByRole("button", { name: "Navigator", exact: true }).click();
  await page.getByText("Interrupted source saves", { exact: true }).click();
  await page.getByRole("button", { name: "Check saved source attempts", exact: true }).click();
  await page.getByRole("button", { name: `Review source save: ${id}`, exact: true }).click();
  return page.getByRole("region", { name: "Interrupted source save review", exact: true });
}
async function storedRecords(page: Page) {
  return page.evaluate(() => Object.fromEntries(Object.keys(localStorage).filter((key) => key.startsWith("fa-investigation-")).sort().map((key) => [key, localStorage.getItem(key)])));
}

for (const scenario of [
  { name: "new-attachment-before-files", calendar: false, failure: "archive", width: 1440 },
  { name: "new-attachment-after-files", calendar: false, failure: "quota", width: 360 },
  { name: "calendar-association-after-files", calendar: true, failure: "quota", width: 360 },
  { name: "new-attachment-lost-write-acknowledgement", calendar: false, failure: "lost_ack", width: 1440 },
  { name: "new-attachment-corrupt-local-original", calendar: false, failure: "corrupt", width: 360 },
]) test(`${scenario.name} retains its exact attempt through reload and reviewed recovery`, async ({ page }) => {
  test.setTimeout(60_000); page.setDefaultTimeout(8000);
  const source = structuredClone(golden.snapshots.find((entry) => entry.name === (scenario.calendar ? "generated-fomc" : "retained-michigan"))!.retained);
  // Label the injected response as an interface fixture without changing the
  // retained release, capture manifests, original bytes or extracted views.
  source.provenance.is_synthetic = true;
  source.provenance.message = "Isolated interface acceptance with retained Michigan or generated FOMC originals; no current publisher retrieval.";
  const captures = source.release.original_sources!.captures;
  let archiveAvailable = scenario.failure !== "archive", publicationsAvailable = true;
  const sourceRequests: string[] = [], requests: string[] = [], errors: string[] = [];
  page.on("request", (request) => requests.push(request.url() + (request.postData() ?? "")));
  page.on("pageerror", (error) => errors.push(error.message));
  await page.route("**/api/calendar/economic/releases?*", (route) => route.fulfill({ json: { ...source.provenance,
    releases: publicationsAvailable && new URL(route.request().url()).searchParams.get("family") === source.release.family ? [source.release] : [] } }));
  await page.route("**/api/calendar/economic/sources/**", (route) => {
    const path = new URL(route.request().url()).pathname; sourceRequests.push(path);
    if (!archiveAvailable) return route.fulfill({ status: 503, json: { detail: "Injected archive interruption" } });
    const match = path.match(/^\/api\/calendar\/economic\/sources\/([0-9a-f]{64})(\/original)?$/);
    const asset = match && captures.some((capture) => capture.capture_id === match[1]) ? golden.assets.find((entry) => entry.capture.capture_id === match[1]) : null;
    if (!asset) return route.fulfill({ status: 404, json: { detail: "No matching original" } });
    return match![2] ? route.fulfill({ body: Buffer.from(asset.body_base64, "base64"), contentType: "application/octet-stream", headers: { "X-Content-SHA256": asset.capture.body_sha256 } })
      : route.fulfill({ json: { capture: asset.capture, view: asset.view } });
  });
  await page.setViewportSize({ width: scenario.width, height: 900 }); await page.goto("/?ticker=MSFT"); await page.addScriptTag({ content: harness });
  const seeded = scenario.calendar ? await page.evaluate(() => window.initialSourceJourney.seedSourcePreparation()) : null;
  if (seeded) { await page.reload(); await page.addScriptTag({ content: harness }); }
  const before = await storedRecords(page);
  if (scenario.failure !== "archive") await page.evaluate((failure) => {
    const set = Storage.prototype.setItem;
    Storage.prototype.setItem = function (key, value) {
      if (key.startsWith("fa-investigation-draft-v1:draft-source-save-")) {
        if (failure === "lost_ack") set.call(this, key, value);
        throw new DOMException("Injected metadata persistence interruption", "QuotaExceededError");
      }
      set.call(this, key, value);
    };
  }, scenario.failure);
  if (scenario.width < 960) await page.getByRole("navigation", { name: "Panes", exact: true }).getByRole("button", { name: "Workbench", exact: true }).click();
  await page.getByRole("tab", { name: "Calendar", exact: true }).click();
  const calendar = page.getByRole("region", { name: "Calendar workspace", exact: true });
  await calendar.getByRole("button", { name: "Economic", exact: true }).click(); await calendar.getByRole("button", { name: "Published readings", exact: true }).click();
  const published = page.getByRole("region", { name: "Published economic readings", exact: true });
  await published.getByRole("button", { name: scenario.calendar ? "FOMC" : "Michigan sentiment", exact: true }).click();
  const summary = scenario.calendar ? "Associate this publication with a preparation" : "Attach this release to an investigation";
  await published.getByText(summary, { exact: true }).click();
  const picker = published.locator("details").filter({ has: page.getByText(summary, { exact: true }) });
  await picker.getByRole("combobox", { name: scenario.calendar ? "Preparation investigation" : "Target investigation", exact: true }).selectOption(seeded ? seeded.target.investigationId : "new");
  if (seeded) {
    await picker.getByRole("combobox", { name: "Preparation working draft", exact: true }).selectOption(`draft:${seeded.target.id}`);
    await picker.getByRole("combobox", { name: "Calendar preparation", exact: true }).selectOption(seeded.preparationId);
    await picker.getByRole("textbox", { name: "My publication association explanation", exact: true }).fill("PRIVATE_INITIAL_SAVE: selected association explanation");
  } else {
    await picker.getByRole("textbox", { name: "New investigation title", exact: true }).fill("Exact interrupted initial save");
    await picker.getByRole("textbox", { name: "New research question", exact: true }).fill("PRIVATE_INITIAL_SAVE: What did this original establish?");
  }
  await picker.getByRole("button", { name: scenario.calendar ? "Associate publication and save originals" : "Attach research and save originals", exact: true }).click();
  await expect(picker.getByRole("button", { name: "Retry saving originals", exact: true })).toBeEnabled();
  const attempts = await page.evaluate(() => window.initialSourceJourney.listEconomicSourceSaveIntents());
  expect(attempts).toHaveLength(1); expect(attempts[0].status).toBe("pending");
  const intent = await page.evaluate((id) => window.initialSourceJourney.readEconomicSourceSaveIntent(id), attempts[0].id);
  expect(intent!.source.release).toEqual(source.release);
  if (scenario.failure !== "lost_ack") expect(await storedRecords(page)).toEqual(before);
  if (scenario.failure !== "archive") expect((await page.evaluate(() => window.initialSourceJourney.counts())).captures).toBe(captures.length);
  if (scenario.failure === "corrupt") await page.evaluate((key) => window.initialSourceJourney.tamper("bodies", key, "Injected corrupt original; preserve this exact bad value"), captures[0].body_sha256);
  publicationsAvailable = false; archiveAvailable = scenario.failure === "archive";
  await page.reload(); await page.addScriptTag({ content: harness });
  const atReload = sourceRequests.length, review = await inspectAttempts(page, attempts[0].id);
  await expect(review).toContainText("PRIVATE_INITIAL_SAVE");
  if (scenario.failure === "lost_ack") await expect(review).toContainText("The exact result draft is already saved");
  if (scenario.failure === "corrupt") {
    await expect(review.getByRole("alert")).toContainText("could not be verified or read");
    await expect(review.getByRole("button", { name: "Save reviewed draft with local originals", exact: true })).toBeDisabled();
    await review.getByRole("button", { name: "Read complete proposed draft", exact: true }).click();
    await expect(page.getByRole("dialog")).toContainText("PRIVATE_INITIAL_SAVE");
    await page.keyboard.press("Escape");
  }
  await review.getByRole("button", { name: scenario.failure === "corrupt" ? "Save reviewed readings without confirming originals" : scenario.failure === "archive" ? "Retrieve exact originals and save reviewed draft" : "Save reviewed draft with local originals", exact: true }).click();
  await expect(review.getByRole("button", { name: "Inspect saved source draft", exact: true })).toBeVisible();
  const after = await storedRecords(page);
  const result = Object.values(after).map((raw) => JSON.parse(raw!)).find((record) => record.id === intent!.candidate.id);
  expect(result).toEqual(intent!.candidate);
  expect(Object.keys(after)).toHaveLength(Object.keys(before).length + 1);
  for (const [key, value] of Object.entries(before)) expect(after[key]).toBe(value);
  if (scenario.failure !== "archive") expect(sourceRequests).toHaveLength(atReload);
  await page.screenshot({ path: `${evidence}/${scenario.name}-recovery.png` });
  await review.getByRole("button", { name: "Inspect the exact attempted publication", exact: true }).click();
  const dialog = page.getByRole("dialog");
  for (let index = scenario.failure === "corrupt" ? 1 : 0; index < captures.length; index++) {
    const capture = captures[index], asset = golden.assets.find((entry) => entry.capture.capture_id === capture.capture_id)!;
    const original = dialog.getByRole("region", { name: "Retained original economic sources", exact: true }).getByRole("article").nth(index);
    await original.getByRole("button", { name: "Read retained original", exact: true }).click();
    const textPages = original.getByText("Retained text view", { exact: true }).locator("..").locator("pre");
    await expect(textPages).toHaveCount(asset.view.pages.length);
    expect(await textPages.allTextContents()).toEqual(asset.view.pages);
    const ready = page.waitForEvent("download"); await original.getByRole("button", { name: "Download retained original", exact: true }).click();
    const downloaded = await ready, bytes = await readFile((await downloaded.path())!);
    expect(createHash("sha256").update(bytes).digest("hex")).toBe(capture.body_sha256);
  }
  await page.screenshot({ path: `${evidence}/${scenario.name}.png` }); await page.keyboard.press("Escape");
  const completed = (await page.evaluate(() => window.initialSourceJourney.listEconomicSourceSaveIntents()))[0];
  expect(completed.status).toBe("complete"); expect(completed.completionMode).toBe(scenario.failure === "corrupt" ? "readings_only" : "originals_checked");
  await page.reload(); await page.addScriptTag({ content: harness });
  const duplicateReview = await inspectAttempts(page, completed.id);
  await duplicateReview.getByRole("button", { name: scenario.failure === "corrupt" ? "Save reviewed readings without confirming originals" : "Save reviewed draft with local originals", exact: true }).click();
  await expect(duplicateReview.getByRole("button", { name: "Inspect saved source draft", exact: true })).toBeVisible();
  expect(await storedRecords(page)).toEqual(after);
  expect((await page.evaluate(() => window.initialSourceJourney.listEconomicSourceSaveIntents()))[0].completedAt).toBe(completed.completedAt);
  if (scenario.failure === "corrupt") expect(await page.evaluate((key) => window.initialSourceJourney.raw("bodies", key), captures[0].body_sha256)).toBe("Injected corrupt original; preserve this exact bad value");
  if (scenario.failure !== "archive") expect(sourceRequests).toHaveLength(atReload);
  expect(requests.some((request) => request.includes("PRIVATE_INITIAL_SAVE"))).toBe(false);
  expect(errors).toEqual([]);
  await writeFile(`${evidence}/${scenario.name}.json`, JSON.stringify({ scenario, attemptId: intent!.id, exactDraftId: result.id, captures: intent!.captureIds,
    sourceRequests, completedAt: completed.completedAt, pageErrors: errors, scope: "Injected retained/generated source fixtures, real browser persistence and normal source/recovery UI; no physical API shutdown or current publisher claim" }, null, 2));
});

import { readFileSync } from "node:fs";
import { readFile } from "node:fs/promises";
import { expect, test, type Page } from "@playwright/test";
import type { EconomicRelease, EconomicReleasesOut, ReleaseFamily } from "../src/features/economic-releases/models";
import type { InvestigationVersion } from "../src/features/research/investigationModels";
import { counter } from "./helpers";

const fixtures = JSON.parse(readFileSync(new URL("../tests/fixtures/economic-investigation-responses.json", import.meta.url), "utf8")) as {
  responses: Record<ReleaseFamily, EconomicReleasesOut>; release_variants: { ppi_january: EconomicRelease };
};
const VERSION_PREFIX = "fa-investigation-update-v1:";

async function showPublished(page: Page, familyLabel: string) {
  if ((page.viewportSize()?.width ?? 1440) < 960) await page.getByRole("navigation", { name: "Panes", exact: true }).getByRole("button", { name: "Workbench", exact: true }).click();
  await page.getByRole("tab", { name: "Calendar", exact: true }).click();
  const calendar = page.getByRole("region", { name: "Calendar workspace", exact: true });
  await calendar.getByRole("button", { name: "Economic", exact: true }).click();
  await calendar.getByRole("button", { name: "Published readings", exact: true }).click();
  const published = page.getByRole("region", { name: "Published economic readings", exact: true });
  await published.getByRole("button", { name: familyLabel, exact: true }).click();
  return published;
}

async function openAttachmentPicker(page: Page) {
  const published = page.getByRole("region", { name: "Published economic readings", exact: true });
  await published.getByText("Attach this release to an investigation", { exact: true }).click();
  return published.locator("details").filter({ has: page.getByText("Attach this release to an investigation", { exact: true }) });
}

async function readVersions(page: Page): Promise<InvestigationVersion[]> {
  return page.evaluate((prefix) => Object.keys(localStorage).filter((key) => key.startsWith(prefix))
    .map((key) => JSON.parse(localStorage.getItem(key)!)), VERSION_PREFIX);
}

async function downloadUpdate(page: Page) {
  const saved = page.getByRole("region", { name: "Saved investigation update", exact: true });
  const waiting = page.waitForEvent("download");
  await saved.getByRole("button", { name: "Export this update", exact: true }).click();
  const download = await waiting;
  return { name: download.suggestedFilename(), text: await readFile((await download.path())!, "utf8") };
}

test("an analyst preserves two PPI vintages and retrieves the exact earlier source after query replacement and phone reload", async ({ page }) => {
  test.setTimeout(90_000);
  expect(await (await page.request.get("/api/runtime")).json()).toMatchObject({ mode: "demo", is_synthetic: true });
  // Both selected responses remain explicitly synthetic. The January release
  // is traced to retained parser output, not a fabricated fetched history page.
  const january = structuredClone(fixtures.release_variants.ppi_january);
  const earlier: EconomicReleasesOut = { ...structuredClone(fixtures.responses.ppi), releases: [january],
    message: "Synthetic acceptance response containing the retained January parser snapshot.", more_available: false };
  const july = structuredClone(fixtures.responses.ppi);
  let phase: "earlier" | "later" | "cleared" = "earlier";
  let economicRequests = 0;
  const requests: Array<{ url: string; path: string; method: string; body: string }> = [];
  page.on("request", (request) => requests.push({ url: request.url(), path: new URL(request.url()).pathname, method: request.method(), body: request.postData() ?? "" }));
  await page.route("**/api/calendar/economic/releases?*", (route) => {
    economicRequests += 1;
    const family = new URL(route.request().url()).searchParams.get("family") as ReleaseFamily;
    const data = family === "ppi" ? phase === "earlier" ? earlier : july : fixtures.responses[family];
    return route.fulfill({ json: phase === "cleared" ? { ...data, releases: [], availability: "unavailable", message: "Original query data was cleared for recovery acceptance." } : data });
  });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/?ticker=AAPL");
  const published = await showPublished(page, "PPI");
  await expect(published.getByRole("article", { name: "Selected published release", exact: true })).toContainText(january.title);
  let picker = await openAttachmentPicker(page);
  await expect(picker.getByRole("button", { name: "Attach economic snapshot and open draft", exact: true })).toBeDisabled();
  await picker.getByRole("combobox", { name: "Investigation company", exact: true }).selectOption("MSFT");
  await picker.getByRole("combobox", { name: "Target investigation", exact: true }).selectOption("new");
  await picker.getByRole("textbox", { name: "New investigation title", exact: true }).fill("Producer prices and company margins");
  await picker.getByRole("textbox", { name: "New research question", exact: true }).fill("Private-beryl-question: which producer-price observations inform my margin explanation?");
  await picker.getByRole("button", { name: "Attach economic snapshot and open draft", exact: true }).click();
  const section = page.getByRole("region", { name: "Personal investigations for MSFT", exact: true });
  const draft = section.getByRole("region", { name: "Investigation working draft", exact: true });
  const januaryAttachment = draft.getByRole("article", { name: `Attached economic release: ${january.title}`, exact: true });
  await expect(januaryAttachment.getByRole("combobox", { name: "How this relates to my question", exact: true })).toHaveValue("context");
  await expect(januaryAttachment).toContainText(earlier.source);
  await expect(januaryAttachment).toContainText("Synthetic demo snapshot");
  await draft.getByRole("textbox", { name: "My conclusion", exact: true }).fill("Private-beryl-V1: I still need company-specific cost evidence.");
  await januaryAttachment.getByRole("combobox", { name: "How this relates to my question", exact: true }).selectOption("challenges");
  await januaryAttachment.getByRole("textbox", { name: "My explanation", exact: true }).fill("My classification: economic readings alone do not establish this company's costs.");
  await draft.getByRole("button", { name: "Save update", exact: true }).click();
  const saved = section.getByRole("region", { name: "Saved investigation update", exact: true });
  await expect(saved).toContainText("Update 1 · Read-only snapshot");
  const first = (await readVersions(page))[0];
  const firstBytes = await page.evaluate((key) => localStorage.getItem(key), VERSION_PREFIX + first.id);
  const firstSnapshot = first.content.attachments[0].snapshot;
  expect(firstSnapshot.kind).toBe("economic");
  if (firstSnapshot.kind !== "economic") throw new Error("The selected release must retain its economic source type.");
  const { releases: _ignored, ...earlierProvenance } = earlier;
  expect(firstSnapshot.economic.release).toEqual(january);
  expect(firstSnapshot.economic.provenance).toEqual(earlierProvenance);

  // A reload clears the original query cache. The new response supplies July;
  // attaching it from exact V1 must create a new draft and leave V1 untouched.
  phase = "later";
  await page.reload();
  await showPublished(page, "PPI");
  await expect(published.getByRole("article", { name: "Selected published release", exact: true })).toContainText(july.releases[0].title);
  picker = await openAttachmentPicker(page);
  await picker.getByRole("combobox", { name: "Investigation company", exact: true }).selectOption("MSFT");
  await picker.getByRole("combobox", { name: "Target investigation", exact: true }).selectOption(first.investigationId);
  await expect(picker.getByRole("combobox", { name: "Target working draft", exact: true })).toHaveValue("");
  await expect(picker.getByRole("button", { name: "Attach economic snapshot and open draft", exact: true })).toBeDisabled();
  await picker.getByRole("combobox", { name: "Target working draft", exact: true }).selectOption(`version:${first.id}`);
  await picker.getByRole("button", { name: "Attach economic snapshot and open draft", exact: true }).click();
  await expect(draft.getByRole("article", { name: /^Attached economic release:/ })).toHaveCount(2);
  await januaryAttachment.getByRole("button", { name: "Remove attachment from draft", exact: true }).click();
  await draft.getByRole("textbox", { name: "My conclusion", exact: true }).fill("Private-beryl-V2: later readings inform a different question.");
  await draft.getByRole("button", { name: "Save update", exact: true }).click();
  await expect(saved).toContainText("Update 2 · Read-only snapshot");
  expect(await page.evaluate((key) => localStorage.getItem(key), VERSION_PREFIX + first.id)).toBe(firstBytes);

  phase = "cleared";
  await page.reload();
  await page.getByRole("tab", { name: "Ask", exact: true }).click();
  const company = page.getByRole("combobox", { name: "Search companies by ticker or name", exact: true });
  await company.fill("AAPL");
  await page.getByRole("listbox", { name: "Matching companies", exact: true }).getByRole("option").filter({ hasText: "Apple" }).click();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("navigation", { name: "Panes", exact: true }).getByRole("button", { name: "Navigator", exact: true }).click();
  const index = page.getByRole("region", { name: "Investigations across companies", exact: true });
  await index.getByRole("searchbox", { name: "Search investigations", exact: true }).fill(january.source_sha256!);
  const oldResult = index.getByRole("article").filter({ hasText: "Saved update 1" });
  await expect(oldResult).toHaveCount(1);
  await expect(oldResult).toContainText("Economic release snapshot");
  const readsBeforeReopen = economicRequests;
  await oldResult.getByRole("button", { name: "Open this saved update", exact: true }).click();
  await expect(page.getByRole("contentinfo")).toContainText("Context MSFT");
  await expect(saved).toContainText("Private-beryl-V1");
  await expect(saved).not.toContainText("Private-beryl-V2");
  const retained = saved.getByRole("article", { name: `Attached economic release: ${january.title}`, exact: true });
  await retained.getByText("Read complete attached snapshot", { exact: true }).click();
  const release = retained.getByRole("article", { name: "Saved published economic release", exact: true });
  await expect(release).toContainText("January 2026");
  await expect(release).toContainText("0.5%");
  await expect(release.getByRole("article")).toHaveCount(4);
  await expect(retained).toContainText("This does not establish which release is latest now.");
  await expect(retained).toContainText("separate from company filing evidence");
  await release.getByText("Source retrieval details", { exact: true }).click();
  await expect(release).toContainText(january.source_sha256!);
  await retained.getByText("Coverage when this snapshot was captured", { exact: true }).click();
  await expect(retained).toContainText(earlier.message);
  const exported = await downloadUpdate(page);
  expect(exported.name).toContain(first.id);
  expect(exported.text).toContain(JSON.stringify(first, null, 2));
  expect(exported.text).toContain("SYNTHETIC ECONOMIC SNAPSHOT");
  expect(exported.text).toContain("not an archive of the complete source document");
  expect(exported.text).not.toContain("Private-beryl-V2");
  expect(economicRequests).toBe(readsBeforeReopen);
  expect(requests.filter((request) => request.path === "/api/answers" && request.method === "POST")).toHaveLength(0);
  expect(requests.some((request) => /Private-beryl/i.test(decodeURIComponent(request.url) + request.body))).toBe(false);
  expect(requests.some((request) => /https:\/\/(?:www\.)?(?:bls\.gov|bea\.gov|census\.gov|federalreserve\.gov|dol\.gov|sca\.isr\.umich\.edu)/.test(request.url))).toBe(false);
  await expect(counter(page)).toHaveText("Questions 0 / 40");
  await release.scrollIntoViewIfNeeded();
  await page.screenshot({ path: "/tmp/economic-investigations-stage29-ppi-phone-20260907.png" });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});

test("an advisor's saved explanation keeps Michigan's unknown publication and employment's revised job counts in their original source snapshots", async ({ page }) => {
  test.setTimeout(60_000);
  const survey = fixtures.responses.michigan_sentiment.releases[0], employment = fixtures.responses.employment.releases[0];
  let answerCalls = 0;
  page.on("request", (request) => { if (new URL(request.url()).pathname === "/api/answers" && request.method() === "POST") answerCalls += 1; });
  await page.route("**/api/calendar/economic/releases?*", (route) => route.fulfill({ json: fixtures.responses[new URL(route.request().url()).searchParams.get("family") as ReleaseFamily] }));
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/?ticker=AAPL");
  await showPublished(page, "Michigan sentiment");
  let picker = await openAttachmentPicker(page);
  await picker.getByRole("combobox", { name: "Target investigation", exact: true }).selectOption("new");
  await picker.getByRole("textbox", { name: "New investigation title", exact: true }).fill("Household context for an advisor explanation");
  await picker.getByRole("textbox", { name: "New research question", exact: true }).fill("What do these separate household readings establish and leave uncertain?");
  await picker.getByRole("button", { name: "Attach economic snapshot and open draft", exact: true }).click();
  const draft = page.getByRole("region", { name: "Investigation working draft", exact: true });
  await draft.getByRole("textbox", { name: "My assumptions", exact: true }).fill("The publisher's distinct populations and measurement bases remain material.");
  await draft.getByRole("button", { name: "Save update", exact: true }).click();
  const first = (await readVersions(page))[0];
  await showPublished(page, "Employment");
  picker = await openAttachmentPicker(page);
  await picker.getByRole("combobox", { name: "Target investigation", exact: true }).selectOption(first.investigationId);
  await picker.getByRole("combobox", { name: "Target working draft", exact: true }).selectOption(`version:${first.id}`);
  await picker.getByRole("button", { name: "Attach economic snapshot and open draft", exact: true }).click();
  await draft.getByRole("textbox", { name: "My conclusion", exact: true }).fill("These snapshots describe different questions; a company outlook needs its own evidence.");
  await draft.getByRole("button", { name: "Save update", exact: true }).click();
  const saved = page.getByRole("region", { name: "Saved investigation update", exact: true });
  const surveyAttachment = saved.getByRole("article", { name: `Attached economic release: ${survey.title}`, exact: true });
  await surveyAttachment.getByText("Read complete attached snapshot", { exact: true }).click();
  const surveyRelease = surveyAttachment.getByRole("article", { name: "Saved published economic release", exact: true });
  await expect(surveyRelease).toContainText("Publication date/time not stated");
  await expect(surveyRelease).toContainText("51.7 index points");
  await expect(surveyRelease).toContainText("-6.3%");
  await expect(surveyRelease).toContainText("A next-release notice does not establish when these results were published.");
  const jobsAttachment = saved.getByRole("article", { name: `Attached economic release: ${employment.title}`, exact: true });
  await jobsAttachment.getByText("Read complete attached snapshot", { exact: true }).click();
  const jobsRelease = jobsAttachment.getByRole("article", { name: "Saved published economic release", exact: true });
  await expect(jobsRelease).toContainText("+162,000 jobs");
  await expect(jobsRelease).toContainText("+21,000 jobs");
  await expect(jobsRelease).toContainText("-23,000 jobs");
  await expect(jobsRelease).toContainText("4.1%");
  await expect(jobsRelease).toContainText("before revision");
  const second = (await readVersions(page)).find((record) => record.generation === 2)!;
  expect(second.content.attachments.map((entry) => entry.snapshot.kind === "economic" && entry.snapshot.economic.release)).toEqual([survey, employment]);
  const exported = await downloadUpdate(page);
  expect(exported.text).toContain(JSON.stringify(second, null, 2));
  expect(exported.text).toContain("Publication precision as supplied: unknown");
  expect(exported.text).toContain("Prior period before revision");
  expect(exported.text).toContain("not a verified filing answer");
  await expect(counter(page)).toHaveText("Questions 0 / 40");
  expect(answerCalls).toBe(0);
});

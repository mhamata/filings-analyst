/** Assembled browser acceptance with injected immutable archive responses.
 * Michigan bytes are a retained historical original; FOMC bodies are labelled
 * generated fixtures. Blocking these routes simulates API unavailability, not
 * an actual server shutdown or a completed portable-backup recovery workflow.
 */
import { createHash } from "node:crypto";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { readFileSync } from "node:fs";
import { expect, test, type Locator, type Page } from "@playwright/test";
import type { EconomicReleasesOut, ReleaseFamily } from "../src/features/economic-releases/models";
import type { EconomicSnapshot } from "../src/features/research/economicSnapshot";
import type { EconomicSourceCapture, EconomicSourceView } from "../src/features/research/economicSourceModels";
import type { InvestigationVersion } from "../src/features/research/investigationModels";
import { counter } from "./helpers";

const evidenceDirectory = "/tmp/goal-stage33-original-viewer";
const golden = JSON.parse(readFileSync(new URL("../src/features/research/__fixtures__/economic-sources/cross-language-golden.json", import.meta.url), "utf8")) as {
  assets: Array<{ name: string; notice: string; capture: EconomicSourceCapture; view: EconomicSourceView; body_base64: string }>;
  snapshots: Array<{ name: string; retained: EconomicSnapshot }>;
};
const VERSION_PREFIX = "fa-investigation-update-v1:";

async function publishedReadings(page: Page, label: string) {
  if ((page.viewportSize()?.width ?? 1440) < 960) {
    await page.getByRole("navigation", { name: "Panes", exact: true }).getByRole("button", { name: "Workbench", exact: true }).click();
  }
  await page.getByRole("tab", { name: "Calendar", exact: true }).click();
  const calendar = page.getByRole("region", { name: "Calendar workspace", exact: true });
  await calendar.getByRole("button", { name: "Economic", exact: true }).click();
  await calendar.getByRole("button", { name: "Published readings", exact: true }).click();
  const published = page.getByRole("region", { name: "Published economic readings", exact: true });
  await published.getByRole("button", { name: label, exact: true }).click();
  return published;
}

async function savedViewer(page: Page, releaseTitle: string) {
  const saved = page.getByRole("region", { name: "Saved investigation update", exact: true });
  const attachment = saved.getByRole("article", { name: `Attached economic release: ${releaseTitle}`, exact: true });
  await attachment.getByText("Read complete attached snapshot", { exact: true }).click();
  return attachment.getByRole("region", { name: "Retained original economic sources", exact: true });
}

async function readAndDownload(page: Page, viewer: Locator, captures: EconomicSourceCapture[], tag: string) {
  const downloaded: Array<{ capture_id: string; sha256: string; bytes: number; name: string }> = [];
  for (let index = 0; index < captures.length; index++) {
    const capture = captures[index];
    const fixture = golden.assets.find((entry) => entry.capture.capture_id === capture.capture_id)!;
    const role = capture.role === "primary" ? "Primary source" : "Comparison source";
    const source = viewer.getByRole("article", { name: `${role} ${index + 1}`, exact: true });
    await source.getByRole("button", { name: "Read retained original", exact: true }).click();
    await expect(source.getByRole("status")).toContainText("Original verified in this browser for this view");
    await expect(source.getByRole("button", { name: "Retrieve exact archived file", exact: true })).toHaveCount(0);
    const text = source.locator("details[open] pre");
    expect(await text.allTextContents()).toEqual(fixture.view.pages);
    await expect(source.locator("iframe,img,object,embed,script")).toHaveCount(0);
    await expect(source).toContainText("does not reproduce the original visual layout");
    const waiting = page.waitForEvent("download");
    await source.getByRole("button", { name: "Download retained original", exact: true }).click();
    const download = await waiting;
    const body = await readFile((await download.path())!);
    expect(body).toEqual(Buffer.from(fixture.body_base64, "base64"));
    const sha256 = createHash("sha256").update(body).digest("hex");
    expect(sha256).toBe(capture.body_sha256);
    expect(download.suggestedFilename()).toBe(`economic-source-${capture.capture_id}.${capture.media_type === "pdf" ? "pdf" : capture.media_type === "feed" ? "xml" : "html"}`);
    downloaded.push({ capture_id: capture.capture_id, sha256, bytes: body.byteLength, name: download.suggestedFilename() });
    await source.getByRole("button", { name: "Download retained original", exact: true }).scrollIntoViewIfNeeded();
    await page.screenshot({ path: `${evidenceDirectory}/${tag}-${capture.role}.png` });
  }
  return downloaded;
}

for (const scenario of [
  { name: "retained-michigan", label: "Michigan sentiment", width: 1440, height: 1000 },
  { name: "generated-fomc", label: "FOMC", width: 360, height: 844 },
]) {
  test(`${scenario.name} originals survive explicit save and reload with injected archive unavailability at ${scenario.width}px`, async ({ page }) => {
    test.setTimeout(90_000);
    await mkdir(evidenceDirectory, { recursive: true });
    const snapshot = structuredClone(golden.snapshots.find((entry) => entry.name === scenario.name)!.retained);
    const captures = snapshot.release.original_sources!.captures;
    const publication: EconomicReleasesOut = { ...snapshot.provenance, releases: [snapshot.release], is_synthetic: true,
      message: `Isolated interface acceptance: ${scenario.name === "retained-michigan" ? "historical retained Michigan bytes" : "generated FOMC primary and comparison bodies"}. No current publisher retrieval.`,
    };
    const privateQuestion = `Private-original-${scenario.name}: what source qualifications matter to my company question?`;
    let archiveBlocked = false;
    const archiveRequests: string[] = [];
    const requests: Array<{ url: string; method: string; body: string }> = [];
    const errors: string[] = [];
    page.on("pageerror", (error) => errors.push(error.message));
    page.on("request", (request) => requests.push({ url: request.url(), method: request.method(), body: request.postData() ?? "" }));
    await page.route("**/api/calendar/economic/releases?*", (route) => {
      const family = new URL(route.request().url()).searchParams.get("family") as ReleaseFamily;
      return route.fulfill({ json: family === snapshot.release.family && !archiveBlocked ? publication : {
        ...publication, family, releases: [], availability: "unavailable", message: "Injected source response unavailable for this acceptance step.",
      } });
    });
    await page.route("**/api/calendar/economic/sources/**", (route) => {
      const path = new URL(route.request().url()).pathname;
      archiveRequests.push(path);
      if (archiveBlocked) return route.fulfill({ status: 503, json: { detail: "Injected exact archive unavailability" } });
      const match = path.match(/^\/api\/calendar\/economic\/sources\/([0-9a-f]{64})(\/original)?$/);
      const fixture = match && captures.some((capture) => capture.capture_id === match[1])
        ? golden.assets.find((entry) => entry.capture.capture_id === match[1]) : null;
      if (!fixture) return route.fulfill({ status: 404, json: { detail: "No selected immutable fixture" } });
      if (!match![2]) return route.fulfill({ json: { capture: fixture.capture, view: fixture.view } });
      return route.fulfill({ body: Buffer.from(fixture.body_base64, "base64"), contentType: "application/octet-stream",
        headers: { "X-Content-SHA256": fixture.capture.body_sha256, "X-Content-Type-Options": "nosniff",
          "Content-Disposition": `attachment; filename="economic-source-${fixture.capture.capture_id}.html"`,
          "Content-Security-Policy": "default-src 'none'; sandbox", "Cache-Control": "private, no-store" } });
    });
    await page.setViewportSize({ width: scenario.width, height: scenario.height });
    await page.goto("/?ticker=MSFT");
    const published = await publishedReadings(page, scenario.label);
    await expect(published.getByRole("article", { name: "Selected published release", exact: true })).toContainText(snapshot.release.title);
    expect(archiveRequests).toHaveLength(0);
    await published.getByText("Attach this release to an investigation", { exact: true }).click();
    const picker = published.locator("details").filter({ has: page.getByText("Attach this release to an investigation", { exact: true }) });
    await picker.getByRole("combobox", { name: "Investigation company", exact: true }).selectOption("MSFT");
    await picker.getByRole("combobox", { name: "Target investigation", exact: true }).selectOption("new");
    await picker.getByRole("textbox", { name: "New investigation title", exact: true }).fill(`Original sources · ${scenario.name}`);
    await picker.getByRole("textbox", { name: "New research question", exact: true }).fill(privateQuestion);
    expect(archiveRequests).toHaveLength(0);
    await picker.getByRole("button", { name: "Attach research and save originals", exact: true }).click();
    const draft = page.getByRole("region", { name: "Investigation working draft", exact: true });
    await expect(draft.getByRole("textbox", { name: "Research question", exact: true })).toHaveValue(privateQuestion);
    const expectedRequests = captures.flatMap((capture) => [`/api/calendar/economic/sources/${capture.capture_id}`, `/api/calendar/economic/sources/${capture.capture_id}/original`]);
    expect([...archiveRequests].sort()).toEqual([...expectedRequests].sort());
    await draft.getByRole("button", { name: "Save update", exact: true }).click();
    const saved = page.getByRole("region", { name: "Saved investigation update", exact: true });
    await expect(saved).toContainText("Update 1 · Read-only snapshot");
    const versions = await page.evaluate((prefix) => Object.keys(localStorage).filter((key) => key.startsWith(prefix))
      .map((key) => JSON.parse(localStorage.getItem(key)!)), VERSION_PREFIX) as InvestigationVersion[];
    expect(versions).toHaveLength(1);
    const attachment = versions[0].content.attachments[0].snapshot;
    expect(attachment.kind).toBe("economic");
    if (attachment.kind !== "economic") throw new Error("Expected the exact economic snapshot");
    expect(attachment.economic.release).toEqual(snapshot.release);
    const savedBytes = await page.evaluate((key) => localStorage.getItem(key), VERSION_PREFIX + versions[0].id);
    const firstViewer = await savedViewer(page, snapshot.release.title);
    const firstDownloads = await readAndDownload(page, firstViewer, captures, `${scenario.name}-${scenario.width}-saved`);
    expect(archiveRequests).toHaveLength(expectedRequests.length);

    // An intercepted 503 is a deliberately unavailable source API. The live
    // application server remains running; this is not a shutdown claim.
    archiveBlocked = true;
    const requestsBeforeReload = archiveRequests.length;
    await page.reload();
    if (scenario.width < 960) await page.getByRole("navigation", { name: "Panes", exact: true }).getByRole("button", { name: "Navigator", exact: true }).click();
    const index = page.getByRole("region", { name: "Investigations across companies", exact: true });
    await index.getByRole("searchbox", { name: "Search investigations", exact: true }).fill(`Private-original-${scenario.name}`);
    await index.getByRole("button", { name: "Open this saved update", exact: true }).click();
    await expect(saved).toContainText(privateQuestion);
    const reopened = await savedViewer(page, snapshot.release.title);
    const reopenedDownloads = await readAndDownload(page, reopened, captures, `${scenario.name}-${scenario.width}-reopened`);
    expect(reopenedDownloads).toEqual(firstDownloads);
    expect(archiveRequests).toHaveLength(requestsBeforeReload);
    expect(await page.evaluate((key) => localStorage.getItem(key), VERSION_PREFIX + versions[0].id)).toBe(savedBytes);
    await expect(counter(page)).toHaveText("Questions 0 / 40");
    expect(requests.filter((request) => new URL(request.url).pathname === "/api/answers" && request.method === "POST")).toHaveLength(0);
    expect(requests.some((request) => (request.url + request.body).includes("Private-original-"))).toBe(false);
    // Existing application typography loads these two Google Fonts domains.
    // Every other external request, including arbitrary embedded content, is
    // forbidden; a list of known publishers alone would miss unknown hosts.
    const allowedHosts = new Set(["127.0.0.1", "localhost", "fonts.googleapis.com", "fonts.gstatic.com"]);
    expect(requests.filter((request) => {
      const url = new URL(request.url);
      return (url.protocol === "http:" || url.protocol === "https:") && !allowedHosts.has(url.hostname);
    })).toEqual([]);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(scenario.width);
    expect(errors).toEqual([]);
    await writeFile(`${evidenceDirectory}/${scenario.name}-${scenario.width}-results.json`, JSON.stringify({
      limitation: "Exact archive responses are injected fixtures; blocked routes simulate API unavailability. No actual shutdown or portable recovery is claimed.",
      fixture: scenario.name, width: scenario.width, releaseId: snapshot.release.id, versionId: versions[0].id,
      archiveRequests, sourceRequestsAfterReload: archiveRequests.length - requestsBeforeReload,
      downloads: reopenedDownloads, questions: 0, pageErrors: errors,
      applicationAssets: [...new Set(requests.map((request) => new URL(request.url).pathname).filter((path) => path.startsWith("/assets/")))],
    }, null, 2));
  });
}

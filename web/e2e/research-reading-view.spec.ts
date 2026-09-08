/** Source integrity and privacy must survive opening a wider reading surface.
 * The publication bytes are frozen acceptance inputs, not fresh observations. */
import { test, expect } from "@playwright/test";
import { build } from "esbuild";
import { fileURLToPath } from "node:url";
import { mkdir, readFile } from "node:fs/promises";
import { createHash } from "node:crypto";
import type * as Harness from "../tests/economicSourceRecovery.harness";

declare global { interface Window { sourceRecoveryHarness: typeof Harness } }
let harness: string;
const evidence = "/tmp/goal-stage35-reading-view";
test.beforeAll(async () => {
  await mkdir(evidence, { recursive: true });
  harness = (await build({ entryPoints: [fileURLToPath(new URL("../tests/economicSourceRecovery.harness.ts", import.meta.url))],
    bundle: true, write: false, format: "iife", globalName: "sourceRecoveryHarness", target: "es2022" })).outputFiles[0].text;
});

for (const width of [360, 1440]) for (const colorScheme of ["light", "dark"] as const) {
  test(`verified file originals remain exact in the ${width}px ${colorScheme} reading view`, async ({ browser }) => {
    const source = await browser.newPage();
    await source.goto("/?ticker=MSFT"); await source.addScriptTag({ content: harness });
    const { bundle } = await source.evaluate(() => window.sourceRecoveryHarness.seedPortableResearch());
    await source.close();
    const context = await browser.newContext({ viewport: { width, height: 900 }, colorScheme });
    try {
      const requests: string[] = [], errors: string[] = [];
      await context.route("**/api/**", (route) => { requests.push(route.request().url()); return route.abort(); });
      const page = await context.newPage(); page.setDefaultTimeout(8000);
      page.on("pageerror", (error) => errors.push(error.message));
      await page.goto("/?ticker=MSFT");
      // Exercise both app token palettes explicitly; OS preference alone does
      // not change a previously selected app theme. This is a render check.
      await page.evaluate((theme) => document.documentElement.setAttribute("data-theme", theme), colorScheme);
      if (width < 960) await page.getByRole("navigation", { name: "Panes", exact: true }).getByRole("button", { name: "Navigator", exact: true }).click();
      await page.getByText("Back up or restore investigations", { exact: true }).click();
      await page.getByLabel("Investigation recovery file", { exact: true }).setInputFiles({ name: "frozen-originals.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify(bundle)) });
      await page.getByRole("button", { name: "Preview selected restore", exact: true }).click();
      const review = page.getByLabel("Restore preview", { exact: true });
      await review.getByText(/Inspect record details/).click();
      await review.getByText("Question and embedded sources", { exact: true }).first().click();
      const opener = review.getByRole("button", { name: /^Open publication reading view:/ }).first();
      await opener.click();
      const dialog = page.getByRole("dialog");
      await expect(dialog.getByRole("button", { name: "Close reading view", exact: true })).toBeFocused();
      await dialog.getByRole("button", { name: "Read retained original", exact: true }).click();
      await expect(dialog).toContainText("Original verified in this recovery file for this view");
      const body = dialog.locator(".research-reading-content");
      expect((await body.boundingBox())!.width).toBeGreaterThan(width === 1440 ? 900 : 320);
      const capture = bundle.originals.captures.find((entry) => entry.family === "michigan_sentiment") ?? bundle.originals.captures.find((entry) => entry.source_url.includes("umich"));
      expect(capture).toBeDefined();
      const retainedText = dialog.getByText("Retained text view", { exact: true }).locator("..").locator("pre");
      expect(await retainedText.allTextContents()).toEqual(bundle.originals.views.find((entry) => entry.sha256 === capture!.view_sha256)!.view.pages);
      expect(await retainedText.first().evaluate((element) => getComputedStyle(element).fontSize)).toBe("14px");
      const ready = page.waitForEvent("download");
      await dialog.getByRole("button", { name: "Download retained original", exact: true }).click();
      const downloaded = await ready;
      const original = await readFile((await downloaded.path())!);
      expect(createHash("sha256").update(original).digest("hex")).toBe(capture!.body_sha256);
      await retainedText.first().scrollIntoViewIfNeeded();
      expect(await dialog.evaluate((element) => element.scrollWidth)).toBeLessThanOrEqual(width);
      await page.screenshot({ path: `${evidence}/publication-${width}-${colorScheme}.png` });
      await page.keyboard.press("Escape"); await expect(opener).toBeFocused();
      await review.getByRole("button", { name: /^Open calendar reading view:/ }).first().click();
      await expect(page.getByRole("dialog")).toContainText("Private review question");
      await page.getByRole("dialog").getByRole("button", { name: "Close reading view", exact: true }).click();
      expect(await page.evaluate(() => Object.keys(localStorage).filter((key) => key.startsWith("fa-investigation-")))).toEqual([]);
      expect(await page.evaluate(async () => (await indexedDB.databases()).filter((database) => database.name?.startsWith("fa-economic-source")))).toEqual([]);
      expect(requests.filter((url) => url.includes("/economic/sources/") || url.includes("PRIVATE_"))).toEqual([]);
      expect(errors).toEqual([]);
    } finally { await context.close(); }
  });
}

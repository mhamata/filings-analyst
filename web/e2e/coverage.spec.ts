// S4.6 on the demo API: source coverage in the terminal DES and CF windows and
// the classic company view. The demo has no filing corpus, so every surface
// must say coverage is not assessed and why (never a fabricated count), and
// an unknown ticker keeps the API's 404 envelope. axe: zero serious or
// critical findings on each coverage surface, no rule disabled.
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

import { openTerminal as openShell, pageTab, run, setTheme, windowFor } from "./terminal-helpers";

/** The terminal on its Company page, where DES is open. */
async function openTerminal(page: Page): Promise<void> {
  await openShell(page);
  await pageTab(page, /^Company/).click();
}

const DEMO_REASON = "Coverage is measured against the filing corpus";

test.beforeEach(async ({ page }) => {
  expect(await (await page.request.get("/api/runtime")).json()).toMatchObject({ mode: "demo" });
  await page.setViewportSize({ width: 1440, height: 900 });
});

async function blocking(page: Page, selector: string): Promise<string[]> {
  const results = await new AxeBuilder({ page }).include(selector).analyze();
  return results.violations.filter((violation) => violation.impact === "serious" || violation.impact === "critical")
    .map((violation) => `${violation.impact} ${violation.id} × ${violation.nodes.length} (${violation.nodes.map((node) => node.target.join(" ")).join(" | ")})`);
}

test("the coverage endpoint answers a demo company and 404s an unknown ticker", async ({ page }) => {
  const known = await page.request.get("/api/companies/AAPL/coverage");
  expect(await known.json()).toMatchObject({ ticker: "AAPL", availability: "unavailable", is_synthetic: true });
  const unknown = await page.request.get("/api/companies/ZZZZQ/coverage");
  expect(unknown.status()).toBe(404);
  expect((await unknown.json()).error.code).toBe("not_found");
});

test("DES shows the source coverage block with the reason it is not assessed", async ({ page }) => {
  await openTerminal(page);
  const block = windowFor(page, "DES").getByRole("region", { name: /^Source coverage for / });
  await expect(block).toContainText("Source coverage");
  await expect(block).toContainText(`not available (${DEMO_REASON}`);
});

test("CF marks each filing's coverage state in the filing index", async ({ page }) => {
  await openTerminal(page);
  await windowFor(page, "DES").locator(".tm-win-t").click();
  await run(page, "CF");
  const cf = windowFor(page, "CF");
  await cf.getByRole("group", { name: "Filings view" }).getByRole("button", { name: "Filing index" }).click();
  await expect(cf.getByText(`Coverage states: not available (${DEMO_REASON}`)).toBeVisible();
  await expect(cf.getByText("coverage not assessed").first()).toBeVisible();
});

test("the classic company view shows the same coverage summary", async ({ page }) => {
  await page.goto("/");
  const block = page.getByTestId("console").getByRole("region", { name: /^Source coverage for / });
  await expect(block).toContainText(`not available (${DEMO_REASON}`);
});

for (const theme of ["dark", "light"] as const) {
  test(`axe finds no serious or critical violations on the coverage surfaces · ${theme}`, async ({ page }) => {
    await openTerminal(page);
    await setTheme(page, theme);
    await expect(windowFor(page, "DES").getByRole("region", { name: /^Source coverage for / })).toContainText("not available");
    expect(await blocking(page, "[data-testid=coverage-summary]")).toEqual([]);
    await windowFor(page, "DES").locator(".tm-win-t").click();
    await run(page, "CF");
    const cf = windowFor(page, "CF");
    await cf.getByRole("group", { name: "Filings view" }).getByRole("button", { name: "Filing index" }).click();
    await expect(cf.getByText(/^Coverage states:/)).toBeVisible();
    expect(await blocking(page, ".wa-cf")).toEqual([]);
    await page.goto("/");
    await expect(page.getByTestId("console").getByRole("region", { name: /^Source coverage for / })).toContainText("not available");
    expect(await blocking(page, "[data-testid=coverage-summary]")).toEqual([]);
  });
}

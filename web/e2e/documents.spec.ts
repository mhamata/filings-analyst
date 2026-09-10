import { expect, test } from "@playwright/test";

test("search opens exact filing passages and preserves the source when company context changes", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("tab", { name: "Search", exact: true }).click();
  const search = page.getByRole("tabpanel", { name: "Search", exact: true });
  await search.getByLabel("Words or phrase").fill("tariffs");
  await search.getByRole("button", { name: "Search filings" }).click();
  await expect(search.getByRole("article").first()).toContainText("AAPL");
  await search.getByRole("button", { name: "Read passage in filing" }).first().click();
  const document = page.getByRole("tabpanel", { name: "Document", exact: true });
  await expect(document.getByLabel("Filing content")).toContainText(/tariff/i);
  await expect(document).toContainText("Synthetic demo document");
  await page.getByRole("button", { name: "Show MSFT in the console" }).click();
  await expect(document.getByRole("heading", { name: "Apple Inc." })).toBeVisible();
  await expect(document.getByRole("button", { name: "Latest MSFT 10-K" })).toBeVisible();
  await expect(page.locator("footer.status")).toContainText("Questions 0 / 40");
});

test("financial cells open evidence and export exact values with their source columns", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("tab", { name: "Financials", exact: true }).click();
  const financials = page.getByRole("region", { name: "Financials workspace" });
  await expect(financials.getByRole("region", { name: "Income statement table" })).toBeVisible();
  await financials.getByRole("button", { name: /Revenue,.*Open source/ }).first().click();
  await expect(page.getByRole("region", { name: "Evidence", exact: true })).toContainText("AAPL financial statements");
  await expect(page.locator("footer.status")).toContainText("Questions 0 / 40");
  const download = page.waitForEvent("download");
  await financials.getByRole("button", { name: "Export CSV", exact: true }).click();
  expect((await download).suggestedFilename()).toBe("AAPL-income-quarter-demo.csv");
});

test("the document reader and financial tables fit a phone viewport", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await page.getByRole("tab", { name: "Document", exact: true }).click();
  await expect(page.getByLabel("Filing content")).toBeVisible();
  await page.getByLabel("Find in selected Item").fill("company");
  await page.getByRole("button", { name: "Find", exact: true }).click();
  await expect(page.getByRole("button", { name: "Next match" })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.getByRole("tab", { name: "Financials", exact: true }).click();
  await expect(page.getByRole("region", { name: "Income statement table" })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});

test("company notes and an evidence pin survive reload and reopen the saved source", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("tab", { name: "Financials", exact: true }).click();
  await page.getByRole("region", { name: "Financials workspace" }).getByRole("button", { name: /Revenue,.*Open source/ }).first().click();
  const evidence = page.getByRole("region", { name: "Evidence", exact: true });
  await evidence.getByRole("button", { name: "Save source", exact: true }).click();
  await expect(evidence.getByRole("status")).toContainText("Source saved in this browser");
  await page.getByRole("tab", { name: "Notes & pins", exact: true }).click();
  await page.getByLabel("Notes for AAPL").fill("Verify the revenue mix next quarter.");
  await page.reload();
  await page.getByRole("tab", { name: "Notes & pins", exact: true }).click();
  await expect(page.getByLabel("Notes for AAPL")).toHaveValue("Verify the revenue mix next quarter.");
  await page.getByRole("tabpanel", { name: "Notes & pins", exact: true }).getByRole("button", { name: "Open saved source", exact: true }).click();
  await expect(evidence).toContainText("AAPL saved source");
  await expect(evidence).toContainText("Synthetic demo data");
  await expect(page.locator("footer.status")).toContainText("Questions 0 / 40");
});

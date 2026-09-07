import { expect, test } from "@playwright/test";

test("the exact filing moves beside search and back without replacing the source or search", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("tab", { name: "Search", exact: true }).click();
  const search = page.getByRole("tabpanel", { name: "Search", exact: true });
  await search.getByLabel("Words or phrase").fill("tariffs");
  await search.getByRole("button", { name: "Search filings" }).click();
  await search.getByRole("button", { name: "Read passage in filing" }).first().click();
  const wide = page.getByRole("tabpanel", { name: "Document", exact: true });
  await expect(wide.getByLabel("Filing content")).toContainText(/tariff/i);
  await expect(wide.locator(".document-block.focused")).toBeFocused();
  const accession = await wide.locator(".document-meta .mono").innerText();
  await wide.getByLabel("Find in selected Item").fill("tariff");
  await wide.getByRole("button", { name: "Find", exact: true }).click();
  await expect(wide.getByRole("form", { name: "Find within Item" })).toContainText("Match 1 of");
  await wide.getByRole("button", { name: "Read alongside workspace" }).click();
  const reader = page.getByRole("tabpanel", { name: "Reader", exact: true });
  await expect(reader.getByLabel("Filing content")).toContainText(/tariff/i);
  await expect(reader.locator(".document-meta .mono")).toHaveText(accession);
  await expect(reader.getByLabel("Find in selected Item")).toHaveValue("tariff");
  await expect(search.getByLabel("Words or phrase")).toHaveValue("tariffs");
  await expect(page.getByLabel("Filing content")).toHaveCount(1);
  const tabs = page.getByRole("tablist", { name: "Evidence pane", exact: true });
  await tabs.getByRole("tab", { name: "Company", exact: true }).click();
  await page.keyboard.press("End");
  await expect(tabs.getByRole("tab", { name: "Reader", exact: true })).toBeFocused();
  await reader.getByRole("button", { name: "Wide view" }).click();
  await expect(wide.locator(".document-meta .mono")).toHaveText(accession);
  await expect(wide.getByLabel("Find in selected Item")).toHaveValue("tariff");
  await expect(page.getByLabel("Filing content")).toHaveCount(1);
  await expect(reader.getByRole("button", { name: "Back to the reader pane" })).toBeVisible();
  await expect(page.locator("footer.status")).toContainText("Questions 0 / 40");
});

test("a phone can switch the same reader between its side pane and workbench", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await page.getByRole("tab", { name: "Document", exact: true }).click();
  const wide = page.getByRole("tabpanel", { name: "Document", exact: true });
  await expect(wide.getByLabel("Filing content")).toBeVisible();
  await wide.getByRole("button", { name: "Read alongside workspace" }).click();
  const reader = page.getByRole("tabpanel", { name: "Reader", exact: true });
  await expect(reader.getByLabel("Filing content")).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await reader.getByRole("button", { name: "Wide view" }).click();
  await expect(wide.getByLabel("Filing content")).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Panes" }).getByRole("button", { name: "Workbench" })).toHaveAttribute("aria-pressed", "true");
});

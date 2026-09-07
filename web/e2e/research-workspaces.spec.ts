import { expect, test } from "@playwright/test";
import { ask, ANALYSIS_QUESTION } from "./helpers";

test("command navigation and the mixed calendar preview open the intended view without charging", async ({ page }) => {
  await page.goto("/");
  const command = page.getByRole("combobox", { name: "Search companies by ticker or name" });
  await command.fill(">economic");
  await command.press("Enter");
  await expect(page.getByRole("tab", { name: "Calendar", exact: true })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("button", { name: "Economic", exact: true })).toHaveAttribute("aria-pressed", "true");
  const preview = page.getByRole("region", { name: "Upcoming calendar preview" });
  const firstEvent = preview.locator(".calendar-preview-event").first();
  const title = await firstEvent.locator("strong").innerText();
  await firstEvent.click();
  await expect(page.getByRole("tabpanel", { name: "Calendar", exact: true })).toContainText(title.replace(" earnings", ""));
  await expect(page.locator("[id^='calendar-']:focus")).toBeVisible();
  await page.locator("body").click({ position: { x: 5, y: 5 } });
  await page.keyboard.press("9");
  await expect(page.getByRole("tab", { name: "Grid", exact: true })).toHaveAttribute("aria-selected", "true");
  await expect(page.locator("footer.status")).toContainText("Questions 0 / 40");
});

test("printing includes source references and allows the complete conversation to flow across pages", async ({ page }) => {
  await page.goto("/");
  const print = page.getByRole("button", { name: "Print / PDF", exact: true });
  await expect(print).toBeDisabled();
  const card = await ask(page, ANALYSIS_QUESTION);
  await expect(print).toBeEnabled();
  await page.evaluate(() => { window.print = () => { document.body.dataset.printRequested = "true"; }; });
  await print.click();
  await expect(page.locator("body")).toHaveAttribute("data-print-requested", "true");
  await page.getByRole("button", { name: "Settings", exact: true }).click();
  const settings = page.getByRole("dialog", { name: "Settings", exact: true });
  await expect(settings.getByRole("button", { name: "Export conversation as PDF", exact: true })).toBeEnabled();
  await settings.getByRole("button", { name: "Export conversation as PDF", exact: true }).click();
  await expect(settings).toHaveCount(0);
  await page.emulateMedia({ media: "print" });
  const references = card.getByRole("region", { name: "Printed source references" });
  await expect(references).toBeVisible();
  await expect(references).toContainText("Synthetic demo references");
  await expect(references).toContainText("Exact value:");
  await expect(page.locator(".pane.work")).toHaveCSS("overflow", "visible");
  await expect(page.locator(".cmdbar")).toBeHidden();
  // Dark-theme screen variables must not turn printed numbers white on paper.
  await expect(card.locator(".body .num").first()).toHaveCSS("color", "rgb(0, 0, 0)");
  await expect(card.locator(".chartbox").first()).toHaveCSS("break-inside", "avoid");
  await expect(references.locator(".print-source").first()).toHaveCSS("break-inside", "avoid");
});

test("watchlist Add and keyboard help are reachable from visible controls", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Add a company to the watchlist", exact: true }).click();
  await expect(page.getByRole("combobox", { name: "Search companies by ticker or name" })).toBeFocused();
  await page.getByRole("button", { name: "Keyboard shortcuts", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "Keyboard shortcuts", exact: true })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: "Keyboard shortcuts", exact: true })).toBeFocused();
});

test("risk changes preserve the exact prior filing when opening its source", async ({ page, request }) => {
  const response = await request.get("/api/companies/AAPL/changes");
  const comparison = await response.json();
  await page.goto("/");
  await page.getByRole("tab", { name: "Changes", exact: true }).click();
  const changes = page.getByRole("region", { name: "Filing changes" });
  await expect(changes.getByRole("region", { name: "Prior comparison filing" })).toContainText(comparison.prior.accession);
  await changes.getByLabel("Filter changed wording").fill("tariff");
  await expect(changes.getByRole("article").first()).toContainText(/tariff/i);
  await changes.getByRole("button", { name: "Read prior Item 1A", exact: true }).click();
  const reader = page.getByRole("tabpanel", { name: "Document", exact: true });
  await expect(reader).toContainText(comparison.prior.accession);
  await page.getByRole("tab", { name: "Changes", exact: true }).click();
  await expect(changes.getByLabel("Filter changed wording")).toHaveValue("tariff");
  await expect(page.locator("footer.status")).toContainText("Questions 0 / 40");
});

test("the chart supports inspection, comparison and fullscreen without attaching real filings to demo prices", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("tab", { name: "Chart", exact: true }).click();
  const chart = page.getByRole("region", { name: "Chart workspace", exact: true });
  const canvas = chart.getByRole("group", { name: "AAPL price chart. Use left and right arrows to inspect bars." });
  await expect(canvas).toBeVisible();
  const latestBar = await chart.getByRole("slider", { name: "Inspect price bar" }).inputValue();
  await canvas.focus();
  await page.keyboard.press("ArrowLeft");
  await expect(chart.getByRole("slider", { name: "Inspect price bar" })).toHaveValue(String(Number(latestBar) - 1));
  await chart.getByText("Compare & filed events", { exact: true }).click();
  await chart.getByLabel("Comparison ticker").fill("MSFT");
  await chart.getByRole("button", { name: "Apply comparison", exact: true }).click();
  await expect(chart.locator(".chart-comparison-source")).toContainText("MSFT");
  await chart.getByRole("button", { name: "Fullscreen", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "Chart workspace" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog", { name: "Chart workspace" })).toHaveCount(0);
  // Demo bars deliberately have no real filing markers; marker navigation is
  // covered separately with exact source identities in the component suite.
  await expect(chart).toContainText("Real filing markers are not attached to synthetic price history.");
  await expect(chart.locator(".chart-marker-list")).toHaveCount(0);
  await expect(page.locator("footer.status")).toContainText("Questions 0 / 40");
});

test("grid values open company-specific evidence and the new workspaces fit a phone", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("tab", { name: "Grid", exact: true }).click();
  const grid = page.getByRole("region", { name: "Verified Grid workspace" });
  await expect(grid.getByRole("region", { name: "Watchlist comparison table" })).toBeVisible();
  await grid.getByRole("button", { name: /^Open MSFT .*source$/ }).first().click();
  await expect(page.getByRole("region", { name: "Evidence", exact: true })).toContainText("MSFT");
  const download = page.waitForEvent("download");
  await grid.getByRole("button", { name: "Export grid CSV", exact: true }).click();
  expect((await download).suggestedFilename()).toMatch(/grid.*\.csv$/);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("button", { name: "Workbench", exact: true }).click();
  for (const name of ["Grid", "Changes", "Chart"]) {
    await page.getByRole("tab", { name, exact: true }).click();
    await expect(page.getByRole("tabpanel", { name, exact: true })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  }
  await expect(page.locator("footer.status")).toContainText("Questions 0 / 40");
});

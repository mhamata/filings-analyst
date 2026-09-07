import { expect, test } from "@playwright/test";

test("reader comparison follows the selected annual filing and refuses a newer pair for the oldest source", async ({ page, request }) => {
  const pair = await (await request.get("/api/companies/AAPL/changes")).json();
  await page.goto("/");
  await page.getByRole("button", { name: "Risk factors", exact: true }).click();
  const reader = page.getByRole("tabpanel", { name: "Document", exact: true });
  await reader.getByRole("button", { name: "Compare with prior indexed 10-K", exact: true }).click();
  const comparison = reader.getByRole("region", { name: "Selected filing comparison" });
  await expect(comparison).toContainText(pair.prior.accession);
  await comparison.getByRole("button", { name: "Read prior Item 1A", exact: true }).click();
  await expect(reader).toContainText(pair.prior.accession);
  await reader.getByRole("button", { name: "Compare with prior indexed 10-K", exact: true }).click();
  await expect(comparison).toContainText("No earlier indexed annual fiscal period");
  await expect(comparison).not.toContainText(pair.latest.accession);
  await expect(page.locator("footer.status")).toContainText("Questions 0 / 40");
});

test("trailing statement amounts open their full source formula without using a question", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("tab", { name: "Financials", exact: true }).click();
  const financials = page.getByRole("tabpanel", { name: "Financials", exact: true });
  await financials.getByRole("combobox", { name: "Period view", exact: true }).selectOption("annual_ttm");
  await financials.getByRole("button", { name: /^Revenue, TTM .*Open source$/ }).click();
  const evidence = page.getByRole("tabpanel", { name: "Evidence", exact: true });
  await expect(evidence).toContainText("Sum of four normalized revenue quarters");
  await expect(evidence).toContainText("Inputs open their own cells");
  await expect(page.locator("footer.status")).toContainText("Questions 0 / 40");
});

test("historical disclosure cells reopen the selected filing version and exact source", async ({ page, request }) => {
  const data = await (await request.get("/api/companies/AAPL/disclosures")).json();
  const version = data.versions.filter((entry: { tables: number }) => entry.tables > 0).at(-1);
  await page.goto("/");
  await page.getByRole("tab", { name: "Segments & KPIs", exact: true }).click();
  await page.getByRole("button", { name: "Expand company and research pane", exact: true }).click();
  const disclosures = page.getByRole("region", { name: "AAPL historical segments and operating metrics", exact: true });
  await disclosures.getByRole("combobox", { name: "Filing version", exact: true }).selectOption(version.accession);
  await disclosures.getByRole("button", { name: /disclosure source$/ }).first().click();
  const evidence = page.getByRole("tabpanel", { name: "Evidence", exact: true });
  await expect(evidence).toContainText(version.accession);
  await evidence.getByRole("button", { name: "Read document", exact: true }).click();
  await expect(page.getByRole("tabpanel", { name: "Document", exact: true })).toContainText(version.accession);
  await expect(page.locator("footer.status")).toContainText("Questions 0 / 40");
});

test("published economic readings remain reachable when the schedule source fails", async ({ page }) => {
  // Match both the demo's bare URL and a live company's query string.
  await page.route(/\/api\/calendar(?:\?.*)?$/, (route) => route.fulfill({ status: 503, json: { error: { code: "source_unavailable", message: "Schedule temporarily unavailable" } } }));
  await page.goto("/");
  await page.getByRole("tab", { name: "Calendar", exact: true }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Schedule temporarily unavailable" })).toBeVisible();
  await page.getByRole("button", { name: "Economic", exact: true }).click();
  await page.getByRole("button", { name: "Published readings", exact: true }).click();
  const readings = page.getByRole("region", { name: "Published economic readings", exact: true });
  await expect(readings).toContainText("no dated published-release snapshots");
  await readings.getByRole("button", { name: "Income & PCE", exact: true }).click();
  await expect(readings).toContainText("No verified published readings");
  await expect(page.locator("footer.status")).toContainText("Questions 0 / 40");
});

test("reported source history opens independently of a failed date schedule", async ({ page }) => {
  await page.route(/\/api\/calendar(?:\?.*)?$/, (route) => route.fulfill({ status: 503, json: { error: { code: "source_unavailable", message: "Schedule temporarily unavailable" } } }));
  await page.goto("/");
  await page.getByRole("tab", { name: "Calendar", exact: true }).click();
  await page.getByRole("combobox", { name: "Earnings period", exact: true }).selectOption("reported");
  await expect(page.getByRole("region", { name: "Reported earnings history", exact: true })).toContainText("Synthetic mode");
  await expect(page.getByRole("heading", { name: "Calendar unavailable", exact: true })).toHaveCount(0);
  await expect(page.locator("footer.status")).toContainText("Questions 0 / 40");
});

test("financial research links reach historical disclosures and export the selected table", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("tab", { name: "Financials", exact: true }).click();
  await page.getByRole("button", { name: "Historical segments & KPIs", exact: true }).click();
  await expect(page.getByRole("tab", { name: "Segments & KPIs", exact: true })).toHaveAttribute("aria-selected", "true");
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export table CSV", exact: true }).click();
  expect((await download).suggestedFilename()).toMatch(/AAPL.*\.csv$/);
  await expect(page.locator("footer.status")).toContainText("Questions 0 / 40");
});

test("filing tables compare exact source versions from the Financials workspace", async ({ page, request }) => {
  const data = await (await request.get("/api/companies/AAPL/disclosures")).json();
  const table = data.tables.find((entry: { category: string; layout_verified: boolean }) => entry.category === "segments" && entry.layout_verified);
  await page.goto("/");
  await page.getByRole("tab", { name: "Financials", exact: true }).click();
  const financials = page.getByRole("tabpanel", { name: "Financials", exact: true });
  await financials.getByRole("button", { name: "Filing tables", exact: true }).click();
  const disclosures = financials.getByRole("region", { name: "AAPL historical segments and operating metrics", exact: true });
  await expect(disclosures).toContainText("Products");
  await disclosures.getByRole("button", { name: "Compare filing versions", exact: true }).click();
  const comparison = disclosures.getByRole("region", { name: "Compare filing versions", exact: true });
  await comparison.locator("label").filter({ hasText: table.title }).filter({ hasText: table.filing.accession }).getByRole("checkbox").check();
  await expect(comparison).toContainText(table.filing.accession);
  await comparison.getByRole("button", { name: new RegExp(`^Open ${table.filing.accession} · .*Products`) }).first().click();
  const evidence = page.getByRole("tabpanel", { name: "Evidence", exact: true });
  await expect(evidence).toContainText(table.filing.accession);
  await evidence.getByRole("button", { name: "Read document", exact: true }).click();
  await expect(page.getByRole("tabpanel", { name: "Document", exact: true })).toContainText(table.filing.accession);
  await expect(page.locator("footer.status")).toContainText("Questions 0 / 40");
});

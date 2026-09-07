import { expect, test, type Locator } from "@playwright/test";
import type { CompanyDisclosuresOut, DisclosureTable } from "../src/features/company-disclosures/models";
import { counter, evidencePane } from "./helpers";

function tableChoice(comparison: Locator, table: DisclosureTable): Locator {
  return comparison.locator("label").filter({ hasText: table.title })
    .filter({ hasText: table.filing.accession }).filter({ hasText: table.filing.filename! })
    .getByRole("checkbox");
}

test("historical disclosure values and comparison selections survive exact evidence visits", async ({ page }) => {
  expect(await (await page.request.get("/api/runtime")).json()).toMatchObject({ mode: "demo", is_synthetic: true });
  const response = await page.request.get("/api/companies/AAPL/disclosures");
  expect(response.ok()).toBe(true);
  const data = await response.json() as CompanyDisclosuresOut;
  expect(data).toMatchObject({ ticker: "AAPL", is_synthetic: true, coverage: "synthetic" });

  // Choose from the actual served fixtures, keeping the historical accession
  // independent of the latest filing and every expected amount source-backed.
  const tables = data.tables.filter((table) => table.category === "segments" && table.layout_verified)
    .sort((left, right) => left.filing.filing_date.localeCompare(right.filing.filing_date));
  const historical = tables.find((table) => table.rows.some((row) => row.cells.some((cell) =>
    cell.share.evidence_id && cell.share.value !== null && cell.share.value > 0 && cell.share.value < 100)))!;
  const latest = tables.at(-1)!;
  expect(historical).toBeTruthy();
  expect(latest.filing.accession).not.toBe(historical.filing.accession);
  expect(historical.filing.filing_date < latest.filing.filing_date).toBe(true);
  const row = historical.rows.find((candidate) => candidate.cells.some((cell) =>
    cell.share.evidence_id && cell.share.value !== null && cell.share.value > 0 && cell.share.value < 100))!;
  const column = row.cells.findIndex((cell) => cell.share.evidence_id && cell.share.value !== null && cell.share.value > 0 && cell.share.value < 100);
  const cell = row.cells[column];
  const shareLabel = `Open ${row.label} ${historical.periods[column].header} share calculation`;
  const shareValue = `${new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 }).format(cell.share.value!)}%`;

  let answerRequests = 0;
  page.on("request", (request) => {
    if (new URL(request.url()).pathname === "/api/answers" && request.method() === "POST") answerRequests += 1;
  });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/?ticker=AAPL");
  await page.getByRole("tablist", { name: "Company sections", exact: true })
    .getByRole("tab", { name: "Segments & KPIs", exact: true }).click();
  await page.getByRole("button", { name: "Expand company and research pane", exact: true }).click();
  const disclosures = page.getByRole("region", { name: "AAPL historical segments and operating metrics", exact: true });
  const company = page.getByRole("tablist", { name: "Evidence pane", exact: true }).getByRole("tab", { name: "Company", exact: true });
  await disclosures.getByRole("combobox", { name: "Filing version", exact: true }).selectOption(historical.filing.accession);
  await disclosures.getByRole("combobox", { name: "Disclosure type", exact: true }).selectOption("segments");
  await disclosures.getByRole("combobox", { name: "Table", exact: true }).selectOption(historical.id);
  await disclosures.getByRole("button", { name: "Share of reported total", exact: true }).click();
  await expect(disclosures.getByRole("button", { name: shareLabel, exact: true })).toHaveText(shareValue);
  await disclosures.getByRole("button", { name: shareLabel, exact: true }).click();
  await expect(evidencePane(page)).toContainText(`Binding · [${cell.share.evidence_id}]`);
  // Inspect the exact original input, not just a derived percentage label.
  await evidencePane(page).getByRole("button", { name: `Go to source ${cell.evidence_id}`, exact: true }).first().click();
  await expect(evidencePane(page)).toContainText(`Binding · [${cell.evidence_id}]`);
  await expect(evidencePane(page)).toContainText(historical.filing.accession);
  await company.click();

  const expectHistoricalShare = async () => {
    await expect(disclosures.getByRole("combobox", { name: "Filing version", exact: true })).toHaveValue(historical.filing.accession);
    await expect(disclosures.getByRole("combobox", { name: "Disclosure type", exact: true })).toHaveValue("segments");
    await expect(disclosures.getByRole("combobox", { name: "Table", exact: true })).toHaveValue(historical.id);
    await expect(disclosures.getByRole("button", { name: "Share of reported total", exact: true })).toHaveAttribute("aria-pressed", "true");
    await expect(disclosures.getByRole("button", { name: shareLabel, exact: true })).toHaveText(shareValue);
  };
  await expectHistoricalShare();

  await disclosures.getByRole("button", { name: "Compare filing versions", exact: true }).click();
  const comparison = disclosures.getByRole("region", { name: "Compare filing versions", exact: true });
  await tableChoice(comparison, historical).check();
  await tableChoice(comparison, latest).check();
  await comparison.getByRole("article", { name: `${historical.title} · ${historical.filing.accession}`, exact: true })
    .getByRole("button", { name: "Open table source", exact: true }).click();
  await expect(evidencePane(page)).toContainText(`Binding · [${historical.evidence_id}]`);
  await expect(evidencePane(page)).toContainText(historical.filing.accession);
  await company.click();
  await expect(disclosures.getByRole("button", { name: "Compare filing versions", exact: true })).toHaveAttribute("aria-pressed", "true");
  await expect(tableChoice(comparison, historical)).toBeChecked();
  await expect(tableChoice(comparison, latest)).toBeChecked();
  await expect(comparison.getByRole("checkbox", { checked: true })).toHaveCount(2);
  await expect(comparison.getByRole("article", { name: `${historical.title} · ${historical.filing.accession}`, exact: true })).toBeVisible();
  await expect(comparison.getByRole("article", { name: `${latest.title} · ${latest.filing.accession}`, exact: true })).toBeVisible();
  await disclosures.getByRole("button", { name: "Reported disclosures", exact: true }).click();
  await expectHistoricalShare();
  await expect(counter(page)).toHaveText("Questions 0 / 40");
  expect(answerRequests).toBe(0);
});

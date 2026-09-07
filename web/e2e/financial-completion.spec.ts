import { expect, test } from "@playwright/test";
import type { OwnershipOut } from "../src/features/ownership/models";
import { answerCards, badge, counter, evidencePane, evidenceTab } from "./helpers";

test("demo balance and cash-flow statements show quarterly, annual and trailing source cells", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("tab", { name: "Financials", exact: true }).click();
  const workspace = page.getByRole("region", { name: "Financials workspace" });
  await expect(workspace).toContainText("DEMO · SYNTHETIC");

  for (const statement of [
    { button: "Balance sheet", title: "Balance sheet", line: "Cash and cash equivalents", trailing: "Latest" },
    { button: "Cash flow", title: "Cash flow statement", line: "Net cash from operating activities", trailing: "TTM" },
  ]) {
    await workspace.getByRole("group", { name: "Financial statement" }).getByRole("button", { name: statement.button, exact: true }).click();
    await workspace.getByRole("combobox", { name: "Period view" }).selectOption("quarter");
    const table = workspace.getByRole("region", { name: `${statement.title} table`, exact: true });
    // Populated columns verify that each statement is usable in the demo.
    await expect(table.getByRole("columnheader")).toHaveCount(9);
    const latest = table.getByRole("button", { name: new RegExp(`^${statement.line}, Q2 2026:`) });
    await expect(latest).toBeVisible();
    await latest.click();
    await expect(evidenceTab(page)).toHaveAttribute("aria-selected", "true");
    await expect(evidencePane(page).getByRole("cell", { name: statement.line, exact: true })).toBeVisible();
    await expect(evidencePane(page)).toContainText("AAPL");
    await expect(evidencePane(page)).toContainText("2026-06-30");
    await expect(evidencePane(page)).toContainText("SYNTHETIC");

    await workspace.getByRole("combobox", { name: "Period view" }).selectOption("annual");
    await expect(table.getByRole("columnheader", { name: /^FY/ })).toHaveCount(5);
    await expect(table.getByRole("button", { name: new RegExp(`^${statement.line}, FY2025:`) })).toBeVisible();

    await workspace.getByRole("combobox", { name: "Period view" }).selectOption("annual_ttm");
    await expect(table.getByRole("columnheader")).toHaveCount(7);
    await expect(table.getByRole("columnheader", { name: new RegExp(`^${statement.trailing} · Q2 2026`) })).toBeVisible();
    await expect(table.getByRole("button", { name: new RegExp(`^${statement.line}, ${statement.trailing} · Q2 2026:`) })).toBeVisible();
  }
  await expect(counter(page)).toHaveText("Questions 0 / 40");
});

test("a summarized holder opens and focuses its exact printed source row", async ({ page, request }) => {
  const response = await request.get("/api/companies/AAPL/ownership");
  expect(response.ok()).toBe(true);
  const ownership = await response.json() as OwnershipOut;
  const holder = (ownership.holders ?? []).find((row) => row.holder_name_as_printed.includes("Growth Partners"));
  expect(holder).toBeDefined();
  const disclosure = ownership.disclosures.find((table) => table.id === holder!.disclosure_id)!;
  const expectedCells = disclosure.rows[holder!.row_index];

  await page.goto("/");
  await page.getByRole("tab", { name: "Ownership", exact: true }).click();
  await page.getByRole("button", { name: "Expand company and research pane", exact: true }).click();
  const panel = page.getByRole("region", { name: "AAPL ownership and capital returns" });
  const summary = panel.getByRole("region", { name: "Disclosed beneficial holders" })
    .getByRole("article", { name: holder!.holder_name_as_printed, exact: true });
  await summary.getByRole("button", { name: "Show exact source row", exact: true }).click();
  const table = panel.getByRole("region", { name: `${disclosure.title} source table`, exact: true });
  const row = table.getByRole("row").filter({ has: page.getByRole("cell", { name: expectedCells[0], exact: true }) });
  await expect(row).toBeFocused();
  await expect(row).toHaveClass(/ownership-selected-row/);
  await expect(row.getByRole("cell")).toHaveText(expectedCells);
  await expect(table.getByRole("row").filter({ has: page.getByRole("cell", { name: "Example Index Fund (1)", exact: true }) })).not.toHaveClass(/ownership-selected-row/);
  await expect(counter(page)).toHaveText("Questions 0 / 40");
});

for (const statement of [
  { button: "Income", title: "Income statement", question: "Analyze AAPL's income statement" },
  { button: "Balance sheet", title: "Balance sheet", question: "How strong is AAPL's balance sheet?" },
  { button: "Cash flow", title: "Cash flow statement", question: "Analyze AAPL's cash flow statement" },
]) {
  test(`the Financials ${statement.button.toLowerCase()} report action returns its own statement report`, async ({ page }) => {
    await page.goto("/");
    await page.getByRole("tab", { name: "Financials", exact: true }).click();
    const workspace = page.getByRole("region", { name: "Financials workspace" });
    await workspace.getByRole("group", { name: "Financial statement" }).getByRole("button", { name: statement.button, exact: true }).click();
    const outbound = page.waitForRequest((request) => request.url().endsWith("/api/answers") && request.method() === "POST");
    await workspace.getByRole("button", { name: "Write the report", exact: true }).click();
    expect((await outbound).postDataJSON()).toMatchObject({ question: statement.question, context_ticker: "AAPL", charge: true });
    await expect(page.getByRole("tab", { name: "Ask", exact: true })).toHaveAttribute("aria-selected", "true");
    const card = answerCards(page).last();
    await expect(card.getByText(`${statement.title}:`, { exact: true })).toBeVisible();
    await expect(badge(card)).toHaveText(/STATEMENT ANALYSIS/);
    await expect(card.getByTestId("report")).toBeVisible();
    await expect(page.getByRole("status").filter({ hasText: /^Done$/ })).toHaveCount(1);
    await expect(counter(page)).toHaveText("Questions 1 / 40");
  });
}

for (const blueprint of [
  { name: "Analytical review", heading: "Analytical review:", detail: "Working-capital cycle:" },
  { name: "Peer comparison", heading: "Peer comparison:", detail: "Microsoft Corporation" },
  { name: "What changed", heading: "What changed:", detail: "Reworded wording:" },
]) {
  test(`the ${blueprint.name} blueprint returns its promised report with source evidence`, async ({ page }) => {
    await page.goto("/");
    await page.getByRole("tab", { name: "Report", exact: true }).click();
    await page.getByRole("button", { name: `Run ${blueprint.name}`, exact: true }).click();
    const card = answerCards(page).last();
    await expect(card.getByText(blueprint.heading, { exact: true })).toBeVisible();
    await expect(card).toContainText(blueprint.detail);
    await card.getByRole("button", { name: /^Go to source / }).first().click();
    await expect(evidencePane(page)).toContainText("AAPL");
    await expect(page.getByRole("status").filter({ hasText: /^Done$/ })).toHaveCount(1);
    await expect(counter(page)).toHaveText("Questions 1 / 40");
  });
}

// A statement analysis renders the report card: the headline table with a
// derived tag, the charts, the analysis badge, and cell chips that open the
// evidence pane at the cited cell.
import { expect, test } from "@playwright/test";

import { ANALYSIS_QUESTION, ask, badge, evidencePane, evidenceTab } from "./helpers";

test("a statement analysis shows the headline table, a derived tag and charts", async ({ page }) => {
  await page.goto("/");
  const card = await ask(page, ANALYSIS_QUESTION);
  await expect(badge(card)).toHaveText(/STATEMENT ANALYSIS/);

  // The headline table title, then the table itself by its first column.
  await expect(card.getByText(/^Headline · /)).toBeVisible();
  const table = card.getByRole("table").filter({ has: page.getByRole("columnheader", { name: "Line", exact: true }) });
  await expect(table).toBeVisible();
  await expect(table.getByText("derived", { exact: true }).first()).toBeVisible();

  const chart = card.getByRole("figure", { name: /Income statement/ });
  await expect(chart).toBeVisible();
  await expect(chart.locator("svg").first()).toBeVisible();

  await table.getByRole("button", { name: "Go to source F1", exact: true }).click();
  await expect(evidenceTab(page)).toHaveAttribute("aria-selected", "true");
  await expect(evidencePane(page)).toContainText("Binding · [F1]");
});

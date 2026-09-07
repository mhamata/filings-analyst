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

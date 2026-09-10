import { expect, test } from "@playwright/test";

test("insider chart events open exact transaction dates and complete filed details", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("tab", { name: "Chart", exact: true }).click();
  const chart = page.getByRole("tabpanel", { name: "Chart", exact: true });
  await chart.getByText("Compare & filed events", { exact: true }).click();
  await chart.getByRole("checkbox", { name: "Insider purchases / sales", exact: true }).check();
  await chart.getByText("2 filing and transaction events in this price window", { exact: true }).click();
  await chart.getByRole("button", { name: "Open purchase · 2026-09-01", exact: true }).click();
  const details = chart.getByRole("complementary", { name: "Selected filing event", exact: true });
  await expect(details).toContainText("Filed 2026-09-02");
  await details.getByText("Filing, ownership & footnotes", { exact: true }).click();
  await expect(details).toContainText("Synthetic example; no real Form 4 exists for this row.");
  await expect(details.getByRole("link")).toHaveCount(0);
  await expect(page.locator("footer.status")).toContainText("Questions 0 / 40");
});

test("calendar risk-heading context reopens its exact prior annual filing", async ({ page, request }) => {
  const pair = await (await request.get("/api/companies/AAPL/changes")).json();
  await page.addInitScript(() => localStorage.setItem("fa-web-v1", JSON.stringify({ state: { ticker: "AAPL", watchlist: ["AAPL"] }, version: 0 })));
  await page.goto("/");
  await page.getByRole("tab", { name: "Calendar", exact: true }).click();
  await page.getByText("Added risk-heading wording", { exact: true }).click();
  await expect(page.getByText(/^Added heading wording:/)).toContainText(String(pair.counts.added));
  await page.getByRole("button", { name: "Read prior Item 1A", exact: true }).click();
  await expect(page.getByRole("tabpanel", { name: "Document", exact: true })).toContainText(pair.prior.accession);
  await expect(page.locator("footer.status")).toContainText("Questions 0 / 40");
});

test("demo reset requires a reviewed confirmation and preserves personal notes", async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem("fa-web-v1", JSON.stringify({ state: { ticker: "F", watchlist: ["F"] }, version: 0 }));
    localStorage.setItem("fa-research-note-v2:AAPL", JSON.stringify({ version: 2, ticker: "AAPL", text: "Preserve this personal thesis", revision: "test-revision" }));
  });
  await page.goto("/");
  await page.getByRole("button", { name: "Settings", exact: true }).click();
  await page.getByRole("button", { name: "Reset demo data", exact: true }).click();
  await expect(page.getByText(/Personal notes, live saved research/)).toBeVisible();
  await page.getByRole("button", { name: "Confirm demo reset", exact: true }).click();
  await expect(page.getByRole("status").filter({ hasText: "Demo workspace reset" })).toBeVisible();
  await page.getByRole("button", { name: "Close settings", exact: true }).click();
  await page.getByRole("tab", { name: "Notes & pins", exact: true }).click();
  await expect(page.getByRole("textbox", { name: "Notes for AAPL", exact: true })).toHaveValue("Preserve this personal thesis");
  await expect(page.locator("footer.status")).toContainText("Questions 0 / 40");
});

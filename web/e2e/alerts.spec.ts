import { expect, test } from "@playwright/test";

test("alerts establish a quiet baseline then save a new exact source without charging a question", async ({ page, request }) => {
  const feed = await (await request.get("/api/companies/AAPL/filings")).json();
  const document = await (await request.get("/api/documents/AAPL/latest?form=10-K")).json();
  let includeNew = false;
  await page.route("**/api/companies/AAPL/filings", async (route) => {
    const filings = includeNew ? [{ form: "10-K", accession: document.filing.accession, filed: document.filing.filing_date, title: "New source for alert test", url: null }, ...feed.filings] : feed.filings;
    await route.fulfill({ json: { ...feed, filings } });
  });
  await page.goto("/");
  await page.getByRole("button", { name: "Manage alerts", exact: true }).click();
  const alerts = page.getByRole("region", { name: "Saved source alerts" });
  await alerts.getByRole("button", { name: "Save alert rule", exact: true }).click();
  await expect(alerts).toContainText("baseline saved");
  await expect(alerts.locator(".alert-notice")).toHaveCount(0);
  includeNew = true;
  await alerts.getByRole("button", { name: "Check now", exact: true }).click();
  await expect(alerts.locator(".alert-notice")).toHaveCount(1);
  await alerts.getByRole("button", { name: "Check now", exact: true }).click();
  await expect(alerts.locator(".alert-notice")).toHaveCount(1);
  await page.reload();
  await page.getByRole("button", { name: /Manage alerts/ }).click();
  await expect(alerts.locator(".alert-notice")).toHaveCount(1);
  await alerts.getByRole("button", { name: "Read exact filing source", exact: true }).click();
  await expect(page.getByRole("tabpanel", { name: "Document", exact: true })).toContainText(document.filing.accession);
  await expect(page.locator("footer.status")).toContainText("Questions 0 / 40");
  await expect(alerts.locator(".alert-notice.unread")).toHaveCount(0);
});

test("the company metrics panel preserves accessible sections and source evidence", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("tab", { name: "Metrics", exact: true }).click();
  await page.getByRole("button", { name: "Expand company and research pane", exact: true }).click();
  const metrics = page.getByRole("region", { name: "AAPL metrics and market context" });
  await expect(metrics.getByRole("region", { name: "Key metrics table" })).toBeVisible();
  await metrics.getByRole("button", { name: /Open AAPL Revenue .* source/ }).first().click();
  await expect(page.getByRole("tabpanel", { name: "Evidence", exact: true })).toContainText("Revenue");
  await page.getByRole("tab", { name: "Company", exact: true }).click();
  await page.getByRole("tab", { name: "Metrics", exact: true }).click();
  await metrics.getByRole("button", { name: "Performance", exact: true }).click();
  await expect(metrics).toContainText("SPY");
  await expect(metrics).toContainText(/dividends/i);
  await page.getByRole("tab", { name: "Metrics", exact: true }).focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("tab", { name: "Ownership", exact: true })).toHaveAttribute("aria-selected", "true");
});

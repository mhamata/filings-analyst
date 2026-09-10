import { expect, test } from "@playwright/test";

test("an older filing brief keeps its exact source after the console company changes", async ({ page }) => {
  const accession = "demo-AAPL-10-K-2024";
  await page.goto("/");
  await page.getByRole("tab", { name: "Search", exact: true }).click();
  const search = page.getByRole("tabpanel", { name: "Search", exact: true });
  await search.getByLabel("Words or phrase").fill("tariffs");
  await search.getByRole("button", { name: "Search filings" }).click();
  const older = search.getByRole("article").filter({ hasText: accession }).first();
  await older.getByRole("button", { name: "Read passage in filing" }).click();
  const document = page.getByRole("tabpanel", { name: "Document", exact: true });
  await expect(document).toContainText(accession);
  await page.getByRole("button", { name: "Show MSFT in the console" }).click();
  await document.locator(".filing-questions").first().locator("summary").click();
  const outbound = page.waitForRequest((request) => request.url().endsWith("/api/answers") && request.method() === "POST");
  await document.getByRole("button", { name: "Brief this filing", exact: true }).first().click();
  expect((await outbound).postDataJSON()).toMatchObject({ context_ticker: "AAPL", filing_scope: { ticker: "AAPL", accessions: [accession] }, enrich: false, charge: true });
  const answer = page.locator("article.answer").last();
  await expect(answer).toContainText("Selected filing scope · AAPL");
  await expect(answer).toContainText(accession);
  await expect(answer).toContainText(/synthetic/i);
  await expect(page.locator("footer.status")).toContainText("Questions 1 / 40");
});

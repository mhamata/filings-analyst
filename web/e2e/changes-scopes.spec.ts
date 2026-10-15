// Filing changes in three scopes (S5.3): 10-K risk factors, 10-K MD&A and a
// 10-Q's risk factors against its previous disclosure. The demo API serves
// real responses for each scope (its 10-Q pair is quarter against quarter and
// its MD&A has no sentence candidates). A 10-Q compared with a 10-K base, with
// a passed-over refer-back report, is routed from the demo's own selected-10-Q
// response so every cited heading still opens a real demo passage.
import { expect, test, type Page, type Route } from "@playwright/test";

import { openTerminal, pageTab, windowFor } from "./terminal-helpers";

const PASSED_OVER = "1 nearer periodic report without risk-heading candidates was passed over.";

/** Answer the latest-10-Q comparison with the demo's first-quarter 10-Q against
 *  its FY2025 10-K, one base heading not repeated in the 10-Q, and the live
 *  message for a passed-over report. */
async function quarterAgainstAnnual(page: Page): Promise<void> {
  await page.route((url) => /^\/api\/companies\/[^/]+\/changes$/.test(url.pathname) && url.searchParams.get("form") === "10-Q" && !url.searchParams.has("accession"),
    async (route: Route) => {
      const url = new URL(route.request().url());
      const ticker = decodeURIComponent(url.pathname.split("/")[3]);
      url.searchParams.set("accession", `demo-${ticker}-10-Q-2026-Q1`);
      const response = await route.fetch({ url: url.toString() });
      const pair = await response.json();
      const [first, ...rest] = pair.rows;
      await route.fulfill({ status: response.status(), json: {
        ...pair,
        message: `Compared the latest indexed 10-Q with the most recent earlier periodic report whose indexed risk factors contain heading candidates (the 10-K for the period ended ${pair.prior.report_date}). ${PASSED_OVER}`,
        counts: { ...pair.counts, removed: 1, unchanged: pair.counts.unchanged - 1, latest_headings: pair.counts.latest_headings - 1 },
        rows: [{ ...first, id: "not-repeated", status: "removed", latest: null, similarity: null }, ...rest],
      } });
    });
}

test("the Changes tab compares a 10-Q with its previous risk-factor disclosure and opens it at Part II Item 1A", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("tab", { name: "Changes", exact: true }).click();
  const changes = page.getByRole("region", { name: "Filing changes" });
  await changes.getByRole("radio", { name: "10-Q risk factors (Part II Item 1A)" }).check();
  const prior = changes.getByRole("region", { name: "Prior comparison filing" });
  await expect(prior.getByRole("heading")).toHaveText("Prior 10-Q");
  await expect(prior).toContainText("demo-AAPL-10-Q-2026-Q1");
  await expect(changes.getByRole("region", { name: "Latest comparison filing" })).toContainText("demo-AAPL-10-Q-2026-Q2");
  await expect(changes.getByRole("status").filter({ hasText: "No added, removed or reworded headings were detected." })).toBeVisible();

  await changes.getByRole("button", { name: "Read latest 10-Q Part II Item 1A", exact: true }).click();
  const reader = page.getByRole("tabpanel", { name: "Document", exact: true });
  await expect(reader).toContainText("demo-AAPL-10-Q-2026-Q2");
  await expect(reader.getByRole("combobox", { name: /^Section/ })).toHaveValue("PII-1A");
  const comparison = reader.getByRole("region", { name: "Selected filing comparison" });
  await comparison.getByRole("button", { name: "Compare with the previous risk-factor disclosure", exact: true }).click();
  await expect(comparison).toContainText("Prior 10-Q: 2026-03-31");
  await comparison.getByRole("button", { name: "Read prior 10-Q Part II Item 1A", exact: true }).click();
  await expect(reader).toContainText("demo-AAPL-10-Q-2026-Q1");
  // The first-quarter 10-Q's base is the annual report: a different form.
  await comparison.getByRole("button", { name: "Compare with the previous risk-factor disclosure", exact: true }).click();
  await expect(comparison).toContainText("Prior 10-K: 2025-12-31");
  await expect(page.locator("footer.status")).toContainText("Questions 0 / 40");
});

test("the MD&A comparison states why no sentence candidates were compared and opens Item 7", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("tab", { name: "Changes", exact: true }).click();
  const changes = page.getByRole("region", { name: "Filing changes" });
  await changes.getByRole("radio", { name: "10-K MD&A (Item 7)" }).check();
  await expect(changes.getByText("MD&A · Item 7 · Two latest indexed 10-K fiscal periods")).toBeVisible();
  await expect(changes.getByRole("note")).toContainText("could not identify comparable single-sentence MD&A candidates");
  await expect(changes.getByText("No comparison counts are available for this company.")).toBeVisible();
  await changes.getByRole("button", { name: "Read prior Item 7", exact: true }).click();
  const reader = page.getByRole("tabpanel", { name: "Document", exact: true });
  await expect(reader.getByRole("combobox", { name: /^Section/ })).toHaveValue("7");
  const comparison = reader.getByRole("region", { name: "Selected filing comparison" });
  await comparison.getByRole("button", { name: "Compare with prior indexed 10-K", exact: true }).click();
  await expect(comparison.getByRole("radio", { name: "10-K MD&A (Item 7)" })).toBeChecked();
});

test("a 10-Q compared with its 10-K base labels unrepeated headings and shows passed-over reports", async ({ page }) => {
  await quarterAgainstAnnual(page);
  await page.goto("/");
  await page.getByRole("tab", { name: "Changes", exact: true }).click();
  const changes = page.getByRole("region", { name: "Filing changes" });
  await changes.getByRole("radio", { name: "10-Q risk factors (Part II Item 1A)" }).check();
  await expect(changes.getByRole("region", { name: "Prior comparison filing" }).getByRole("heading")).toHaveText("Prior 10-K");
  await expect(changes.getByRole("note")).toContainText(PASSED_OVER);
  const row = changes.getByRole("article", { name: "Not repeated in this 10-Q" });
  await expect(row).toBeVisible();
  await expect(changes.getByRole("article", { name: "Removed wording" })).toHaveCount(0);
  await row.getByRole("button", { name: "Read prior source", exact: true }).click();
  const reader = page.getByRole("tabpanel", { name: "Document", exact: true });
  await expect(reader).toContainText("demo-AAPL-10-K-2025");
  await expect(reader.getByRole("combobox", { name: /^Section/ })).toHaveValue("1A");
});

test("the terminal CF window chooses a scope, labels a 10-Q's base from the response and drops the stale 10-Q statement", async ({ page }) => {
  await quarterAgainstAnnual(page);
  await openTerminal(page);
  await pageTab(page, /^Post-mortem/).click();
  const cf = windowFor(page, "CF");
  await cf.getByRole("group", { name: "Filings view" }).getByRole("button", { name: "Filing changes", exact: true }).click();
  const scopes = cf.getByRole("group", { name: "Comparison scope" });
  await expect(scopes.getByRole("button", { name: "10-K risk factors (Item 1A)", exact: true })).toHaveAttribute("aria-pressed", "true");
  await scopes.getByRole("button", { name: "10-Q risk factors (Part II Item 1A)", exact: true }).click();
  await expect(cf.getByRole("note")).not.toContainText("10-Q risk updates");
  await expect(cf.getByText("Prior 10-K", { exact: true })).toBeVisible();
  await expect(cf.getByText(PASSED_OVER, { exact: false })).toBeVisible();
  await expect(cf.getByRole("article", { name: "Not repeated in this 10-Q" })).toBeVisible();
  await scopes.getByRole("button", { name: "10-K MD&A (Item 7)", exact: true }).click();
  await expect(cf.getByText(/could not identify comparable single-sentence MD&A candidates/)).toBeVisible();
});

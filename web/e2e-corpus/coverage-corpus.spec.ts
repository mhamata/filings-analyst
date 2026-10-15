// S4.6 on the local corpus (uvicorn on :8532, read-only; see S4.6-REPORT): the
// DES coverage block shows the server's counts, gaps and dates for a real
// issuer, CF marks its filings, and the block is captured for the docs.
import { expect, test } from "@playwright/test";

import { openTerminal, pageTab, run, windowFor } from "../e2e/terminal-helpers";

const TICKER = process.env.COVERAGE_TICKER ?? "GPN";

test("DES and CF show the issuer's coverage from the corpus", async ({ page }) => {
  const api = await (await page.request.get(`/api/companies/${TICKER}/coverage`)).json();
  expect(api.availability).toBe("assessed");
  await openTerminal(page);
  await pageTab(page, /^Company/).click();
  await run(page, TICKER);
  const block = windowFor(page, "DES").getByRole("region", { name: `Source coverage for ${TICKER}` });
  await expect(block.getByRole("list", { name: /coverage cells by class/ })).toContainText(`${api.counts.supported} supported`);
  await expect(block.getByRole("list", { name: "Top coverage gaps" })).toContainText(api.gaps[0].reason);
  await expect(block).toContainText(`Corpus filings through ${api.as_of.corpus_max_filing_date}`);
  await windowFor(page, "DES").getByRole("button", { name: "Maximize DES" }).click();
  await block.scrollIntoViewIfNeeded();
  await block.screenshot({ path: "../docs/terminal/screenshots/des-coverage.png" });
  await windowFor(page, "DES").getByRole("button", { name: "Restore DES" }).click();
  await windowFor(page, "DES").locator(".tm-win-t").click();
  await run(page, process.env.COVERAGE_CF_TICKER ?? "AAPL");
  await run(page, "CF");
  const cf = windowFor(page, "CF");
  await cf.getByRole("group", { name: "Filings view" }).getByRole("button", { name: "Filing index" }).click();
  await expect(cf.getByText(/^Coverage states from the filing corpus/)).toBeVisible();
  await expect(cf.locator(".wa-cf-cov").first()).not.toHaveText("coverage loading…");
  await cf.getByRole("button", { name: "Maximize CF" }).click();
  await cf.screenshot({ path: "../docs/terminal/screenshots/cf-coverage.png" });
});

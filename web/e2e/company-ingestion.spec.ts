// Synthetic UI-only policy, key validation and SSE. The ingestion endpoint
// is always intercepted; neither the demo API nor a provider receives a run.
import { expect, test, type Page } from "@playwright/test";

const POLICY = { policy_id: "a".repeat(64), lookback_years: 5, since_date: "2021-09-09",
  supported_forms: ["10-K", "10-K/A", "10-Q", "10-Q/A", "8-K"], earnings_8k_only: true, requires_user_key: true,
  embedding_model: "text-embedding-3-small", max_input_tokens: 50_000_000, max_usd: "1.00", input_usd_per_million: "0.02",
  filing_limit: null, scope: "embedding_input_only", sdk_retries: 0 };
const KEY = "sk-proj-synthetic-ingestion-acceptance-only";
async function selectCompany(page: Page, ticker: string) {
  const search = page.getByRole("combobox", { name: "Search companies by ticker or name", exact: true });
  await search.fill(ticker); await expect(page.getByRole("option").filter({ hasText: ticker }).first()).toBeVisible(); await search.press("Enter");
  await expect(page.getByRole("region", { name: "Company ingestion", exact: true })).toContainText(`Company ${ticker}`);
}

for (const width of [1440, 320]) test(`lookup, cost review, pinned progress and partial result at ${width}px`, async ({ page }) => {
  let available = false;
  let starts = 0;
  let release!: () => void;
  const hold = new Promise<void>((resolve) => { release = resolve; });
  await page.route("**/api/runtime", (route) => route.fulfill({ json: {
    mode: "demo", requested_mode: "demo", availability: "healthy", label: "Synthetic acceptance runtime", detail: "UI fixture only",
    is_synthetic: true, live_ready: false, require_user_key: false, question_limit: 40,
    can_ingest: available, ingestion_policy: POLICY, ingest_unavailable_reason: available ? null : "Temporarily paused while existing filing data is copied.",
    web_enrich_default: false, watcher_enabled: false,
  } }));
  await page.route("**/api/keys/validate", (route) => route.fulfill({ json: { ok: true, masked: "sk-…only", message: "Synthetic key validation; no provider request." } }));
  await page.route("**/api/companies/*/ingest", async (route) => {
    starts += 1;
    expect(route.request().method()).toBe("POST");
    expect(route.request().postDataJSON()).toEqual({ policy_id: POLICY.policy_id });
    expect(route.request().headers()["x-openai-key"]).toBe(KEY);
    expect(new URL(route.request().url()).pathname).toBe("/api/companies/MSFT/ingest");
    await hold;
    const status = { label: "Ingesting MSFT", detail: "Filing 1 of 6: synthetic earnings release" };
    const done = { ticker: "MSFT", filings_registered: 6, filings_ingested: 2, failed: 1, chunks: 25, fact_rows: 420,
      readiness: {}, attempts: [{ accession: "0000789019-26-000001", state: "failed", chunks: 0, error: { error_type: "SyntheticSourceError", transient: false } }],
      label: "Indexed 2 filings; other filings still need review.", since_date: POLICY.since_date, scoped_filings: 6,
      indexed_filings: 2, scope_gaps: 4, remaining_filings: 3, stopped_reason: "embedding_budget", protected_filings: 0,
      embedding_budget: { reserved_usd: "1.00" } };
    await route.fulfill({ status: 200, contentType: "text/event-stream", body: `event: status\ndata: ${JSON.stringify(status)}\n\nevent: done\ndata: ${JSON.stringify(done)}\n\n` });
  });
  await page.setViewportSize({ width, height: 900 }); await page.goto("/?ticker=AAPL");
  await selectCompany(page, "MSFT");
  const action = page.getByRole("region", { name: "Company ingestion", exact: true }).getByRole("button", { name: "Ingest company", exact: true });
  await action.click(); const review = page.getByRole("dialog", { name: "Ingest company", exact: true });
  await expect(review).toContainText("Maximum US$1.00 per run"); await expect(review).toContainText("2021-09-09");
  await expect(review).toContainText("earnings-release HTML attachments");
  await expect(review.getByRole("button", { name: "Start ingestion", exact: true })).toBeDisabled();
  await expect(review).toContainText("Temporarily paused"); expect(starts).toBe(0);
  available = true;
  await review.getByRole("button", { name: "Open Settings for your key", exact: true }).click();
  await expect(page.getByRole("dialog")).toHaveCount(1);
  const settings = page.getByRole("dialog", { name: "Settings", exact: true });
  await settings.getByLabel("OpenAI API key", { exact: true }).fill(KEY);
  await settings.getByRole("button", { name: "Save key", exact: true }).click();
  await expect(settings).toContainText("Synthetic key validation");
  await settings.getByRole("button", { name: "Close settings", exact: true }).click();
  await action.click(); await expect(review.getByRole("button", { name: "Start ingestion", exact: true })).toBeEnabled();
  await expect(review).toContainText("Maximum US$1.00 per run"); expect(starts).toBe(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  expect(await review.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(true);
  await page.screenshot({ path: `/tmp/company-ingestion-ui-20260909/review-${width}.png` });
  await review.getByRole("button", { name: "Start ingestion", exact: true }).click();
  await expect.poll(() => starts).toBe(1);
  await expect(review.getByRole("button", { name: "Start ingestion", exact: true })).toBeDisabled();
  await review.getByRole("button", { name: "Close ingestion review", exact: true }).click();
  await selectCompany(page, "AAPL");
  await page.getByRole("button", { name: "MSFT · Ingesting · View progress", exact: true }).click();
  await expect(review.getByRole("region", { name: "Ingestion progress for MSFT", exact: true })).toBeVisible();
  await expect(review).toContainText("The selected company is now AAPL");
  release(); await expect(review).toContainText("Finished with gaps");
  await expect(review).toContainText("Remaining filings"); await expect(review).toContainText("Total scope gaps");
  await review.getByText("Per-filing results (1)", { exact: true }).click();
  await expect(review).toContainText("0000789019-26-000001"); await expect(review).toContainText("SyntheticSourceError");
  expect(starts).toBe(1);
  expect(await page.evaluate((key) => [...Object.values(localStorage), ...Object.values(sessionStorage)].some((value) => value.includes(key)), KEY)).toBe(false);
  expect(await review.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(true);
});

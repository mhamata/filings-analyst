import { expect, test } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { metricBatch, type PeerFixture } from "../tests/metric-comparison.fixture";
import { counter, evidencePane } from "./helpers";

// Page-local source-bearing fixtures exercise a watchlist larger than the
// eleven-company demo corpus. The actual SPA, request batching, source pane
// and question counter run normally; no company data is saved or replaced.
test("all watched companies contribute once to sourced medians with explicit pending coverage and retry", async ({ page }) => {
  expect(await (await page.request.get("/api/runtime")).json()).toMatchObject({ mode: "demo", is_synthetic: true });
  const peers = Array.from({ length: 45 }, (_, index) => `P${index + 1}`);
  await page.addInitScript((watchlist) => localStorage.setItem("fa-web-v1", JSON.stringify({ version: 0, state: { ticker: "AAPL", watchlist } })), ["AAPL", ...peers]);
  let answerRequests = 0;
  page.on("request", (request) => {
    if (new URL(request.url()).pathname === "/api/answers" && request.method() === "POST") answerRequests += 1;
  });
  const reads: string[][] = [];
  let finishSecond!: () => void;
  const secondReady = new Promise<void>((resolve) => { finishSecond = resolve; });
  await page.route("**/api/companies/AAPL/metrics?*", async (route) => {
    const url = new URL(route.request().url()), requested = url.searchParams.get("peers")!.split(",").filter(Boolean);
    reads.push(requested);
    if (requested[0] === "P21") await secondReady;
    const retried = requested.length === 1 && requested[0] === "P45";
    const values: PeerFixture[] = requested.map((ticker) => {
      const ordinal = Number(ticker.slice(1));
      if (ticker === "P45" && !retried) return { ticker, cik: 145, status: "unassessed", reason: "Synthetic reader is temporarily busy." };
      // P21 is another share class of P1, intentionally with a different raw
      // figure. Only the first available issuer in watchlist order may count.
      return { ticker, cik: ticker === "P21" ? 101 : 100 + ordinal, value: ticker === "P1" ? 0 : ticker === "P21" ? .99 : ordinal / 100 };
    });
    const data = metricBatch(values, "AAPL", url.searchParams.get("mode") as "quarterly" | "ttm");
    if (reads.length > 1) {
      data.snapshot_at = "2026-09-07T13:00:00Z";
      data.rows[0].latest.value = .9;
    }
    await route.fulfill({ json: data });
  });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/?ticker=AAPL");
  await page.getByRole("tab", { name: "Metrics", exact: true }).click();
  await page.getByRole("button", { name: "Expand company and research pane", exact: true }).click();
  const metrics = page.getByRole("region", { name: "AAPL metrics and market context", exact: true });
  const coverage = metrics.locator(".metric-scope");
  const margin = metrics.getByRole("row").filter({ has: page.getByText("Gross margin", { exact: true }) });
  const median = margin.locator("details.metric-peers");
  await expect(coverage.getByRole("status")).toContainText("20 of 45 other watched companies assessed. Comparison is partial.");
  await expect(median.locator("summary")).toHaveText("10.5% 20 peers");
  await expect(coverage.getByRole("status")).toContainText("Reading more companies");
  await expect(coverage.getByRole("button", { name: "Retry unassessed peers" })).toBeDisabled();
  expect(reads.map((read) => read.length)).toEqual([20, 20]);
  finishSecond();
  await expect(coverage.getByRole("status")).toContainText("44 of 45 other watched companies assessed. Comparison is partial.");
  await expect(median.locator("summary")).toHaveText("23% 43 peers");
  await expect(coverage.getByRole("button", { name: "Retry unassessed peers" })).toBeEnabled();
  expect(reads.map((read) => read.length)).toEqual([20, 20, 5]);
  expect(reads.flat()).toEqual(peers);
  await expect(metrics.getByRole("button", { name: "Open AAPL Gross margin Q2 2026 source", exact: true })).toHaveText("50%");
  await expect(coverage).toContainText("Company figures read Sep 7, 2026, 8:00:00 AM EDT");
  await coverage.getByText("Inspect comparison coverage", { exact: true }).click();
  await expect(coverage).toContainText("P21: Same company · Same verified issuer as P1; counted once.");
  await median.locator("summary").click();
  await expect(median.getByRole("button", { name: "Open P1 Gross margin peer source", exact: true })).toHaveText("P1: 0%");
  await expect(median.getByRole("button", { name: "Open P21 Gross margin peer source", exact: true })).toHaveCount(0);
  await expect(median).toContainText("P45: Synthetic reader is temporarily busy.");

  await coverage.getByRole("button", { name: "Retry unassessed peers", exact: true }).click();
  await expect(coverage.getByRole("status")).toContainText("45 of 45 other watched companies assessed. All watchlist peers have been assessed.");
  expect(reads.at(-1)).toEqual(["P45"]);
  await expect(median.locator("summary")).toHaveText("23.5% 44 peers");
  await expect(metrics.getByRole("button", { name: "Open AAPL Gross margin Q2 2026 source", exact: true })).toHaveText("50%");
  await expect(coverage).toContainText("Company figures read Sep 7, 2026, 8:00:00 AM EDT");
  await mkdir("/tmp/metric-peer-browser-20260907", { recursive: true });
  for (const width of [390, 320]) {
    await page.setViewportSize({ width, height: 844 });
    await page.getByRole("navigation", { name: "Panes", exact: true }).getByRole("button", { name: "Evidence", exact: true }).click();
    await expect(coverage.getByRole("status")).toContainText("45 of 45 other watched companies assessed.");
    await coverage.getByText("Inspect comparison coverage", { exact: true }).scrollIntoViewIfNeeded();
    await expect(coverage.getByText("Inspect comparison coverage", { exact: true })).toBeVisible();
    await expect(coverage).toContainText("P21: Same company · Same verified issuer as P1; counted once.");
    await coverage.getByRole("button", { name: "Reload comparison", exact: true }).scrollIntoViewIfNeeded();
    await expect(coverage.getByRole("button", { name: "Reload comparison", exact: true })).toBeEnabled();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    const tableRegion = metrics.getByRole("region", { name: "Key metrics table", exact: true });
    expect(await tableRegion.evaluate((element) => element.scrollWidth > element.clientWidth)).toBe(true);
    expect((await coverage.boundingBox())!.width).toBeLessThanOrEqual(width);
    await page.screenshot({ path: `/tmp/metric-peer-browser-20260907/watchlist-${width}.png` });
  }
  await page.setViewportSize({ width: 1440, height: 1000 });
  await median.getByRole("button", { name: "Open P45 Gross margin peer source", exact: true }).focus();
  await page.keyboard.press("Enter");
  await expect(evidencePane(page)).toContainText("Binding · [D-P45]");
  await expect(evidencePane(page)).toContainText("Gross profit ÷ revenue");
  await evidencePane(page).getByRole("button", { name: "Go to source F-profit-P45", exact: true }).first().click();
  await expect(evidencePane(page)).toContainText("Binding · [F-profit-P45]");
  await expect(evidencePane(page)).toContainText("demo-metric-P45");
  await expect(evidencePane(page)).toContainText("2026-06-30");
  await expect(evidencePane(page)).toContainText("45");
  await expect(page.getByRole("contentinfo")).toContainText("Context AAPL");
  await expect(counter(page)).toHaveText("Questions 0 / 40");
  expect(answerRequests).toBe(0);
});

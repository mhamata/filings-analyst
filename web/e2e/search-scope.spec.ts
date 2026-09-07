import { expect, test } from "@playwright/test";
import type { FilingSearchOut } from "../src/features/documents/models";

// The demo corpus has too few matching passages to exercise pagination. This
// page-local synthetic contract fixture adds two pages without changing saved
// filings, the backend demo fixtures, or the normal search request criteria.
function searchPage(url: URL): FilingSearchOut {
  const query = url.searchParams.get("q") ?? "";
  const tickers = url.searchParams.has("tickers") ? (url.searchParams.get("tickers")!.split(",").filter(Boolean)) : null;
  const form = url.searchParams.get("form"), item = url.searchParams.get("item");
  const offset = Number(url.searchParams.get("offset")), limit = Number(url.searchParams.get("limit"));
  const ticker = tickers?.[0] ?? "AAPL";
  const scope = tickers?.join(", ") ?? "All indexed companies";
  return { query, tickers, form, item, offset, limit, has_more: offset === 0,
    source: "Synthetic pagination contract fixture", is_synthetic: true, availability: "healthy",
    message: `Synthetic pagination only. Scope: ${scope}.`,
    results: Array.from({ length: limit }, (_, index) => {
      const ordinal = offset + index + 1;
      return { filing: { ticker, company: `${ticker} · synthetic pagination fixture`, cik: 1,
        accession: `demo-pagination-${ticker}`, form: form ?? "10-K", filing_date: "2026-01-01", report_date: "2025-12-31",
        document_id: 1, filename: "synthetic-pagination.htm", doc_type: "primary", source_url: null },
        section_label: item ?? "1A", section_title: "Risk factors", chunk_id: ordinal,
        anchor: `synthetic-pagination-${ordinal}`, snippet: `${scope} · synthetic tariffs passage ${ordinal}.`, score: 1 };
    }) };
}

test("changing the selected company or watchlist membership restarts search at page one with the submitted filters", async ({ page }) => {
  expect(await (await page.request.get("/api/runtime")).json()).toMatchObject({ mode: "demo", is_synthetic: true });
  const requests: URL[] = [];
  let answerRequests = 0;
  page.on("request", (request) => {
    if (new URL(request.url()).pathname === "/api/answers" && request.method() === "POST") answerRequests += 1;
  });
  await page.route("**/api/search?*", (route) => {
    const url = new URL(route.request().url());
    requests.push(url);
    return route.fulfill({ json: searchPage(url) });
  });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/?ticker=AAPL");
  await page.getByRole("tab", { name: "Search", exact: true }).click();
  const search = page.getByRole("tabpanel", { name: "Search", exact: true });
  await search.getByRole("combobox", { name: "Form", exact: true }).selectOption("10-K");
  await search.getByLabel("Search Item", { exact: true }).fill("1A");
  await search.getByLabel("Words or phrase", { exact: true }).fill("tariffs");
  await search.getByRole("button", { name: "Search filings", exact: true }).click();
  await expect(search.getByText("Results 1–20", { exact: true })).toBeVisible();
  await search.getByRole("button", { name: "Next results", exact: true }).click();
  await expect(search.getByText("Results 21–40", { exact: true })).toBeVisible();
  await expect(search.getByRole("article").first()).toContainText("AAPL · synthetic tariffs passage 21.");
  await search.getByLabel("Words or phrase", { exact: true }).fill("unsubmitted draft");

  const beforeCompanyChange = requests.length;
  await page.getByRole("button", { name: "Show MSFT in the console", exact: true }).click();
  await expect(search.getByText("Results 1–20", { exact: true })).toBeVisible();
  await expect(search.getByRole("article").first()).toContainText("MSFT · synthetic tariffs passage 1.");
  const companyRequests = requests.slice(beforeCompanyChange);
  expect(companyRequests.length).toBeGreaterThan(0);
  expect(companyRequests.every((url) => url.searchParams.get("tickers") === "MSFT" && url.searchParams.get("offset") === "0")).toBe(true);
  await expect(search.getByRole("article")).toHaveCount(20);
  await expect(search).not.toContainText("AAPL · synthetic tariffs passage");

  await search.getByRole("combobox", { name: "Companies", exact: true }).selectOption("watchlist");
  await expect(search.getByRole("status")).toContainText("Scope: AAPL, MSFT, NVDA, HOOD, TSLA.");
  await search.getByRole("button", { name: "Next results", exact: true }).click();
  await expect(search.getByText("Results 21–40", { exact: true })).toBeVisible();
  const beforeMembershipChange = requests.length;
  await page.getByRole("button", { name: "Remove TSLA from the watchlist", exact: true }).click();
  await expect(search.getByText("Results 1–20", { exact: true })).toBeVisible();
  await expect(search.getByRole("article").first()).toContainText("AAPL, MSFT, NVDA, HOOD · synthetic tariffs passage 1.");
  const watchlistRequests = requests.slice(beforeMembershipChange);
  expect(watchlistRequests.length).toBeGreaterThan(0);
  expect(watchlistRequests.every((url) => url.searchParams.get("tickers") === "AAPL,MSFT,NVDA,HOOD" && url.searchParams.get("offset") === "0")).toBe(true);
  await expect(search).not.toContainText("TSLA");
  await expect(search.getByRole("button", { name: "Previous results", exact: true })).toBeDisabled();
  await expect(search.getByLabel("Words or phrase", { exact: true })).toHaveValue("unsubmitted draft");
  await expect(search.getByRole("combobox", { name: "Form", exact: true })).toHaveValue("10-K");
  await expect(search.getByLabel("Search Item", { exact: true })).toHaveValue("1A");
  expect(requests.every((url) => url.searchParams.get("q") === "tariffs" && url.searchParams.get("form") === "10-K"
    && url.searchParams.get("item") === "1A" && url.searchParams.get("limit") === "20")).toBe(true);
  expect(answerRequests).toBe(0);
});

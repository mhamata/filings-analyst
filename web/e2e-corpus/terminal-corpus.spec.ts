// A2 and A13 on the local full corpus (uvicorn on :8532, APP_MODE=live, no
// paid paths; see playwright.corpus.config.ts). Four real issuers, each
// loaded into the red group: the Company and Prep pages settle with every
// window on data, an empty state or a "not available" reason, never another
// issuer's ticker; FA shows dated columns whose cells carry evidence ids (or
// says plainly that no statements exist); EVT's state follows the real
// calendar, releases and filings. Market-data windows may fail when the free
// quote source is unreachable; that must surface as an honest error.
import { expect, test, type Page } from "@playwright/test";

import { collectErrors, GLOBAL_FUNCTIONS, openTerminal, pageTab, run, setTheme, settledAudit, tickersIn, windowFor } from "../e2e/terminal-helpers";

/** Chosen 2026-10-15 by read-only queries of the corpus and the API. The
 *  corpus snapshot ends 2026-09-08 (ingestion off since the transfer), so no
 *  issuer reported within 30 days of today; AVGO is the latest release in it. */
const ISSUERS = [
  { ticker: "NFLX", role: "upcoming print (calendar: expected 2026-10-20)" },
  { ticker: "AVGO", role: "latest earnings release in the corpus (8-K Item 2.02, 2026-09-02)" },
  { ticker: "MDT", role: "10-Q filed 2026-09-03 after its 2026-09-01 release" },
  { ticker: "XEL", role: "no-fact company (APA, DTE, SYF, TFC, VMRK, XEL)" },
] as const;
const CHECKED_TICKERS = ["AAPL", "MSFT", "NVDA", "AMZN", ...ISSUERS.map((issuer) => issuer.ticker)];
/** Failures allowed only for market-data sources (free, may be unreachable). */
const MARKET_SOURCE = /quote|market|price|bars|chart|statistic|stats|short interest|multiples|valuation|performance/i;
const POST_PRINT_DAYS = 45; // help sheet: a release stays current for 45 days
const PRE_PRINT_DAYS = 14; //  a print within 14 days takes over

const nyDate = (value: Date) => new Intl.DateTimeFormat("en-CA", { timeZone: "America/New_York", year: "numeric", month: "2-digit", day: "2-digit" }).format(value);
const daysBetween = (from: string, to: string) => Math.round((Date.parse(`${to}T00:00:00Z`) - Date.parse(`${from}T00:00:00Z`)) / 86_400_000);

type Phase = "Upcoming" | "Released" | "10-Q filed" | "No event in the sources";

/** EVT's documented rules applied to the API's own data for this issuer. */
async function expectedPhase(page: Page, ticker: string): Promise<{ phase: Phase; basis: string }> {
  const today = nyDate(new Date());
  const calendar = await (await page.request.get(`/api/calendar?tickers=${ticker}`)).json();
  const reported = await (await page.request.get(`/api/calendar/earnings/reported?tickers=${ticker}`)).json();
  const feed = await (await page.request.get(`/api/filings/recent?ticker=${ticker}`)).json();
  const upcoming = (calendar.earnings ?? [])
    .filter((row: { ticker: string; status: string; date: string }) => row.ticker === ticker && row.status !== "reported" && row.date >= today)
    .sort((a: { date: string }, b: { date: string }) => a.date.localeCompare(b.date))[0] ?? null;
  const release = ((reported.events ?? reported.earnings ?? []) as { ticker: string; date: string; filing_date: string }[])
    .filter((row) => row.ticker === ticker && row.date <= today)
    .sort((a, b) => b.date.localeCompare(a.date) || b.filing_date.localeCompare(a.filing_date))[0] ?? null;
  const tenQ = release ? ((feed.filings ?? []) as { ticker: string; form: string; acceptance_datetime: string | null }[])
    .find((row) => row.ticker === ticker && /^10-Q/.test(row.form) && row.acceptance_datetime
      && nyDate(new Date(row.acceptance_datetime)) >= release.filing_date && nyDate(new Date(row.acceptance_datetime)) <= today) ?? null : null;
  const since = release ? daysBetween(release.date, today) : null;
  const until = upcoming ? daysBetween(today, upcoming.date) : null;
  const current = release !== null && since !== null && since <= POST_PRINT_DAYS && (until === null || until > PRE_PRINT_DAYS || since <= 1);
  const basis = `today ${today}; next print ${upcoming?.date ?? "none"}; release ${release?.date ?? "none"}; 10-Q after release ${tenQ?.acceptance_datetime ?? "none"}`;
  if (current) return { phase: tenQ ? "10-Q filed" : "Released", basis };
  if (upcoming) return { phase: "Upcoming", basis };
  if (release) return { phase: tenQ ? "10-Q filed" : "Released", basis };
  return { phase: "No event in the sources", basis };
}

/** Audits the visible page for one issuer; returns the market failures seen. */
async function auditPage(page: Page, ticker: string, where: string): Promise<string[]> {
  const audits = await settledAudit(page, 60_000);
  const market: string[] = [];
  for (const audit of audits) {
    const label = `${ticker} ${where} ${audit.label}`;
    expect(audit.renderFailed, `${label} failed to render`).toBe(false);
    for (const failure of audit.failures) {
      expect(failure, `${label}: only market-data sources may fail`).toMatch(MARKET_SOURCE);
      market.push(`${audit.fn}: ${failure.slice(0, 160)}`);
    }
    expect(audit.textLength > 60 || audit.empty + audit.notAvailable > 0, `${label} shows nothing`).toBe(true);
    expect(audit.bodyOverflow, `${label} overflows by ${audit.bodyOverflow}px`).toBeLessThanOrEqual(1);
    if (!GLOBAL_FUNCTIONS.has(audit.fn)) {
      expect(audit.issuer, label).toBe(ticker);
      expect(tickersIn(audit.issuerText, CHECKED_TICKERS.filter((other) => other !== ticker)), `${label} shows another issuer`).toEqual([]);
    }
  }
  return market;
}

test.beforeAll(async ({ request }) => {
  const runtime = await (await request.get("/api/runtime")).json();
  expect(runtime, "the corpus API must be live on real data").toMatchObject({ mode: "live", is_synthetic: false, live_ready: true, availability: "healthy" });
});

test("answers cannot spend: POST /api/answers refuses with 409 and the dock keeps the question", async ({ page, request }) => {
  const refusal = await request.post("/api/answers", {
    headers: { "X-Requested-With": "filings-analyst" },
    data: { question: "What was Apple's revenue in the most recent quarter?", context_ticker: "AAPL", conversation_id: "s35-corpus-refusal" },
  });
  expect(refusal.status()).toBe(409);
  expect((await refusal.json()).error.code).toBe("api_key_required");

  await openTerminal(page);
  await expect(page.getByText("Live · XBRL", { exact: true }).first()).toBeVisible();
  const dock = page.getByRole("complementary", { name: "AI research" });
  const composer = dock.getByRole("textbox", { name: "Ask a question" });
  await composer.fill("What are the main risk factors Apple lists in its latest 10-K?");
  const response = page.waitForResponse((candidate) => candidate.url().endsWith("/api/answers"));
  await composer.press("Enter");
  expect((await response).status()).toBe(409);
  const banner = dock.locator(".tm-ai-banner[role=status]");
  await expect(banner).toContainText("Add an OpenAI API key");
  await expect(banner).toContainText("Your question is kept in the box");
  await expect(composer).toHaveValue("What are the main risk factors Apple lists in its latest 10-K?");
});

test("directory symbols that are also function codes resolve per D3 on the real directory", async ({ page }) => {
  await openTerminal(page);
  await pageTab(page, /^Company/).click();
  await windowFor(page, "DES").locator(".tm-win-t").click();
  await run(page, "G");
  await expect(page.getByRole("region", { name: "G Price chart · AAPL" })).toBeVisible();
  await windowFor(page, "DES").locator(".tm-win-t").click();
  await run(page, "$FA DES");
  const des = page.getByRole("region", { name: "DES Company snapshot · FA" });
  await expect(des).toContainText("FA is not in the indexed corpus.");
  await expect(des).toContainText("Ingestion is operator-only on this deployment.");
});

for (const { ticker, role } of ISSUERS) {
  test(`${ticker} · ${role}: Company and Prep pages show honest windows on real data`, async ({ page }) => {
    const errors = collectErrors(page, [/Failed to load resource: the server responded with a status of (4|5)\d\d/]);
    const statements = await (await page.request.get(`/api/companies/${ticker}/financials`)).json();
    const hasStatements = (statements.statements ?? []).some((statement: { lines?: unknown[] }) => (statement.lines ?? []).length > 0);
    const expected = await expectedPhase(page, ticker);
    test.info().annotations.push({ type: "EVT", description: `${expected.phase} (${expected.basis})` }, { type: "FA", description: hasStatements ? "statements" : `no statements: ${statements.message ?? statements.availability}` });

    await openTerminal(page);
    await run(page, ticker);
    await expect(page.getByRole("status").filter({ hasText: `Red group → ${ticker}` })).toBeVisible();

    await pageTab(page, /^Company/).click();
    const market = await auditPage(page, ticker, "Company");
    const fa = page.getByRole("region", { name: `FA Financial statements · ${ticker}` });
    if (hasStatements) {
      // Dated columns: every period header carries its dates; cells carry evidence ids.
      const headers = fa.locator("thead th small");
      await expect(headers.first()).toContainText(/\d{4}/);
      expect(await headers.count()).toBeGreaterThan(1);
      const cells = fa.locator("button.wa-cell");
      expect(await cells.count()).toBeGreaterThan(0);
      await expect(cells.first()).toHaveAttribute("aria-label", /Evidence \S+/);
      await expect(fa.locator("caption").first()).toContainText("GAAP as reported");
    } else {
      await expect(fa).toContainText(/not available|unavailable|no .*statement|No XBRL|not filed/i);
      await expect(fa.locator("button.wa-cell")).toHaveCount(0);
    }
    if (ticker === "MDT") {
      for (const theme of ["dark", "light"] as const) {
        await setTheme(page, theme);
        await settledAudit(page, 60_000);
        await expect(page.locator(".tm-toast")).toHaveCount(0, { timeout: 15_000 });
        await page.evaluate(() => Promise.all(document.getAnimations().map((animation) => animation.finished)));
        await page.screenshot({ path: `../docs/terminal/screenshots/terminal-${theme}.png` });
      }
      await setTheme(page, "dark");
    }

    await pageTab(page, /^Prep/).click();
    market.push(...await auditPage(page, ticker, "Prep"));
    const evt = page.getByRole("region", { name: `EVT Earnings event · ${ticker}` });
    await expect(evt.getByRole("list", { name: `Event state: ${expected.phase}` })).toBeVisible();
    await expect(evt).toContainText("Consensus bar, frozen snapshot, implied move and live call: not available.");
    test.info().annotations.push({ type: "market-data failures", description: market.length ? market.join(" | ") : "none" });
    expect(errors).toEqual([]);
  });
}

test.describe("390px", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("the Company page on real data fits 390px", async ({ page }) => {
    await openTerminal(page);
    await run(page, "MDT");
    await pageTab(page, /^Company/).click();
    await expect(page.getByRole("region", { name: "DES Company snapshot · MDT" })).toBeVisible();
    await settledAudit(page, 60_000);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
    await expect(page.locator(".tm-toast")).toHaveCount(0, { timeout: 15_000 });
    await page.evaluate(() => Promise.all(document.getAnimations().map((animation) => animation.finished)));
    await page.screenshot({ path: "../docs/terminal/screenshots/terminal-390.png" });
  });
});

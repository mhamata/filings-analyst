import { expect, test } from "@playwright/test";
import type { components } from "../src/api/types";
import type { CalendarOut, EarningsEvent } from "../src/features/calendar/models";
import type { DocumentOut } from "../src/features/documents/models";
import type { ReportedEarningsEvent, ReportedEarningsOut } from "../src/features/reported-earnings/models";
import { counter } from "./helpers";

const COMPANIES = Array.from({ length: 45 }, (_, index) => `CO${String(index + 1).padStart(2, "0")}`);
const FIXTURE_SOURCE = "FICTIONAL BROWSER FIXTURE · no issuer or provider data";

function upcoming(ticker: string): EarningsEvent {
  return { id: `fictional-upcoming-${ticker}`, ticker, company: `${ticker} · fictional company`,
    date: "2026-09-10", time: "Time unannounced", fiscal_period: "Fictional quarter", status: "expected",
    context_period: null, revenue_b: null, revenue_yoy: null, eps: null, growth_streak: null,
    new_risks: null, expected_filings: null, source_url: null, source_name: FIXTURE_SOURCE,
    data_note: "Isolated interface fixture; not an actual earnings announcement." };
}

function reportedEvent(ticker: string): ReportedEarningsEvent {
  const ordinal = Number(ticker.slice(2));
  const company = `${ticker} · fictional company`;
  return { id: `fictional-reported-${ticker}`, ticker, company, title: `Fictional ${ticker} earnings exhibit`,
    date: "2026-08-12", date_basis: "release_date", release_date: "2026-08-12", filing_date: "2026-08-13",
    fiscal_period: "Fictional second quarter", release_time: null, chunk_id: 9000 + ordinal,
    source: { ticker, company, cik: 998000 + ordinal, accession: `0000998${String(ordinal).padStart(3, "0")}-26-000001`,
      form: "8-K", filing_date: "2026-08-13", report_date: "2026-08-12", document_id: 8000 + ordinal,
      filename: `fictional-${ticker.toLowerCase()}-ex99-1.htm`, doc_type: "EX-99.1", source_url: null },
    source_excerpt: `Fictional browser fixture: ${ticker} announced these example results on August 12, 2026. This is not an actual issuer release.`,
    date_note: "The printed date belongs only to this isolated fictional document.", can_read: true };
}

function calendar(tickers: string[]): CalendarOut {
  return { earnings: tickers.map(upcoming), economic: [{ id: "fictional-economic-event", date: "2026-09-10", time: null,
    title: "Fictional economic release", agency: "Interface fixture agency", importance: "high", previous: null,
    description: "An isolated schedule fixture, independent of the empty earnings company selection.", topic: "fixture",
    exposed_tickers: [], source_url: null }], source: FIXTURE_SOURCE, availability: "healthy", is_synthetic: false,
    message: "Fictional live-response contract for interface acceptance only.", as_of: "2026-09-07", timezone: "America/New_York" };
}

function reported(tickers: string[]): ReportedEarningsOut {
  return { tickers, events: tickers.map(reportedEvent), source: FIXTURE_SOURCE, is_synthetic: false, availability: "healthy",
    checked_at: "2026-09-07T12:00:00Z", coverage_note: "Only fictional selected-company exhibits exist in this browser fixture.",
    message: "No database or issuer source is read.", missing_tickers: [], more_available: false };
}

function exhibit(event: ReportedEarningsEvent): DocumentOut {
  const block = `fictional-block-${event.ticker}`;
  return { filing: event.source, documents: [{ id: event.source.document_id, filename: event.source.filename,
    doc_type: event.source.doc_type, source_url: null }], sections: [{ label: "EX-99.1", title: "Fictional earnings exhibit", block_count: 1 }],
    selected_section: "EX-99.1", blocks: [{ id: block, kind: "paragraph", text: event.source_excerpt,
      table_rows: [], chunk_ids: [event.chunk_id] }], coverage: { kind: "indexed_passages", source_verified: true,
      detail: "Isolated fictional indexed-document contract. No external source is claimed." }, source: FIXTURE_SOURCE,
    is_synthetic: false, availability: "healthy", message: "Fictional browser source.", offset: 0, limit: 100,
    total_blocks: 1, has_more: false, focus_anchor: block, focus_text: event.source_excerpt };
}

test("calendar company pages retain the exact last-company exhibit and empty scopes never expand earnings", async ({ page }, testInfo) => {
  const actualRuntime = await (await page.request.get("/api/runtime")).json() as components["schemas"]["RuntimeOut"];
  expect(actualRuntime).toMatchObject({ mode: "demo", is_synthetic: true });
  // Only the browser response uses the live contract so the actual reported-
  // exhibit branch runs. The server remains demo. All browser API requests
  // below are fulfilled locally; none can reach a source, database or model.
  const runtime = { ...actualRuntime, mode: "live", requested_mode: "live", is_synthetic: false,
    availability: "healthy", live_ready: true, can_ingest: false, label: FIXTURE_SOURCE,
    detail: "Isolated fictional interface contract; the server remains offline demo." };
  await page.addInitScript((watchlist) => {
    if (!localStorage.getItem("fa-web-v1")) localStorage.setItem("fa-web-v1",
      JSON.stringify({ version: 0, state: { ticker: "AAPL", watchlist } }));
  }, COMPANIES);
  const calendarReads: URL[] = [], reportedReads: URL[] = [], documentReads: URL[] = [];
  const writes: string[] = [], recordedViews: string[] = [];
  await page.route("**/api/**", async (route) => {
    const request = route.request(), url = new URL(request.url());
    // This deliberately live-shaped fixture enables the existing one-second
    // ticker-view telemetry. Handle only its exact public payload locally so
    // the no research/source/model writes assertion does not depend on speed.
    if (request.method() === "POST" && url.pathname === "/api/console/view") {
      expect(request.postDataJSON()).toEqual({ ticker: "AAPL" });
      recordedViews.push("AAPL");
      return route.fulfill({ json: { recorded: false } });
    }
    if (request.method() !== "GET") {
      writes.push(`${request.method()} ${url.pathname}`);
      return route.fulfill({ status: 405, json: { detail: "No writes are permitted in this fictional browser workflow." } });
    }
    if (url.pathname === "/api/runtime") return route.fulfill({ json: runtime });
    if (url.pathname === "/api/calendar" || url.pathname === "/api/calendar/earnings/reported") {
      const tickers = url.searchParams.get("tickers")?.split(",").filter(Boolean) ?? [];
      expect(tickers.length).toBeLessThanOrEqual(20);
      expect(tickers.every((ticker) => COMPANIES.includes(ticker))).toBe(true);
      if (url.pathname.endsWith("/reported")) {
        expect(tickers.length).toBeGreaterThan(0);
        reportedReads.push(url);
        return route.fulfill({ json: reported(tickers) });
      }
      if (!tickers.length) expect(url.searchParams.get("include_earnings")).toBe("false");
      calendarReads.push(url);
      return route.fulfill({ json: calendar(tickers) });
    }
    if (url.pathname.startsWith("/api/documents/")) {
      const selected = reportedEvent("CO45");
      expect(url.pathname).toBe(`/api/documents/CO45/${selected.source.accession}`);
      expect(url.searchParams.get("document_id")).toBe(String(selected.source.document_id));
      expect(url.searchParams.get("chunk_id")).toBe(String(selected.chunk_id));
      expect(url.searchParams.get("offset")).toBe("0");
      expect(url.searchParams.get("limit")).toBe("100");
      documentReads.push(url);
      return route.fulfill({ json: exhibit(selected) });
    }
    return route.fulfill({ status: 503, json: { detail: "This unrelated API is outside the isolated calendar fixture." } });
  });

  await page.setViewportSize({ width: 1440, height: 1000 });
  const firstView = page.waitForRequest((request) => request.method() === "POST" && new URL(request.url()).pathname === "/api/console/view");
  await page.goto("/?ticker=AAPL");
  await firstView;
  await page.getByRole("tab", { name: "Calendar", exact: true }).click();
  const workspace = page.getByRole("region", { name: "Calendar workspace", exact: true });
  const selection = workspace.getByRole("region", { name: "Earnings company selection", exact: true });
  await expect(workspace.getByRole("article", { name: "CO01 earnings on Sep 10, 2026", exact: true })).toBeVisible();
  await expect(selection).toContainText("Companies 1–20 of 45 watched");
  await expect(selection.getByRole("button", { name: "Previous companies", exact: true })).toBeDisabled();
  await selection.getByRole("button", { name: "Next companies", exact: true }).click();
  await expect(workspace.getByRole("article", { name: "CO21 earnings on Sep 10, 2026", exact: true })).toBeVisible();
  await expect(selection).toContainText("Companies 21–40 of 45 watched");
  await selection.getByRole("button", { name: "Next companies", exact: true }).click();
  await expect(workspace.getByRole("article", { name: "CO45 earnings on Sep 10, 2026", exact: true })).toBeVisible();
  await expect(selection).toContainText("Companies 41–45 of 45 watched");
  await expect(selection.getByRole("combobox", { name: "Earnings company page", exact: true })).toHaveValue("2");
  await expect(selection.getByRole("button", { name: "Next companies", exact: true })).toBeDisabled();
  const requestedPages = [...new Set(calendarReads.map((url) => url.searchParams.get("tickers")))];
  expect(requestedPages.map((value) => value?.split(","))).toEqual([
    COMPANIES.slice(0, 20), COMPANIES.slice(20, 40), COMPANIES.slice(40),
  ]);
  await expect(workspace.getByRole("article", { name: "CO01 earnings on Sep 10, 2026", exact: true })).toHaveCount(0);

  await workspace.getByRole("combobox", { name: "Earnings period", exact: true }).selectOption("reported");
  const history = workspace.getByRole("region", { name: "Reported earnings history", exact: true });
  const lastExhibit = history.getByRole("article", { name: "CO45 released 2026-08-12", exact: true });
  await expect(lastExhibit).toBeVisible();
  await expect(history.getByRole("article")).toHaveCount(5);
  expect(reportedReads.at(-1)?.searchParams.get("tickers")?.split(",")).toEqual(COMPANIES.slice(40));
  await expect(selection.getByRole("combobox", { name: "Earnings company page", exact: true })).toHaveValue("2");
  await lastExhibit.getByRole("button", { name: "Read exact exhibit", exact: true }).click();
  const reader = page.getByRole("tabpanel", { name: "Document", exact: true });
  await expect(reader.getByLabel("Filing content", { exact: true })).toContainText(reportedEvent("CO45").source_excerpt);
  await expect(reader.getByRole("region", { name: "Filing block fictional-block-CO45", exact: true })).toBeFocused();
  await expect(reader.locator(".document-meta .mono")).toHaveText(reportedEvent("CO45").source.accession);
  expect(documentReads.length).toBeGreaterThan(0);
  await expect(page.getByRole("contentinfo")).toContainText("Context AAPL");
  await page.getByRole("tab", { name: "Calendar", exact: true }).click();
  await expect(selection.getByRole("combobox", { name: "Earnings company page", exact: true })).toHaveValue("2");
  await expect(workspace.getByRole("combobox", { name: "Earnings period", exact: true })).toHaveValue("reported");
  await expect(lastExhibit).toBeVisible();

  for (const width of [390, 320]) {
    await page.setViewportSize({ width, height: 844 });
    await selection.scrollIntoViewIfNeeded();
    await expect(selection.getByRole("combobox", { name: "Earnings company page", exact: true })).toBeVisible();
    await expect(selection.getByRole("button", { name: "Previous companies", exact: true })).toBeEnabled();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    const bounds = await selection.boundingBox();
    expect(bounds).not.toBeNull();
    expect(bounds!.x).toBeGreaterThanOrEqual(0);
    expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(width + 1);
    await page.screenshot({ path: testInfo.outputPath(`calendar-company-pages-${width}.png`) });
  }
  expect(await page.evaluate(() => JSON.parse(localStorage.getItem("fa-web-v1")!).state.watchlist)).toEqual(COMPANIES);

  // Seed the second initial preference condition through the persisted public
  // preference format, not a production store hook. Reload resets session-only
  // calendar view state, so an empty watchlist must remain genuinely empty.
  await page.evaluate(() => localStorage.setItem("fa-web-v1", JSON.stringify({ version: 0, state: { ticker: "AAPL", watchlist: [] } })));
  const beforeEmpty = calendarReads.length, beforeReported = reportedReads.length;
  await page.reload();
  await page.getByRole("navigation", { name: "Panes", exact: true }).getByRole("button", { name: "Workbench", exact: true }).click();
  await page.getByRole("tab", { name: "Calendar", exact: true }).click();
  await expect(workspace).toContainText("Your watchlist is empty.");
  await workspace.getByRole("combobox", { name: "Earnings period", exact: true }).selectOption("reported");
  await expect(workspace).toContainText("Select companies to inspect their reported earnings.");
  await workspace.getByRole("button", { name: "Economic", exact: true }).click();
  await expect(workspace.getByRole("article", { name: /Fictional economic release/ })).toBeVisible();
  expect(calendarReads.slice(beforeEmpty).length).toBeGreaterThan(0);
  expect(calendarReads.slice(beforeEmpty).every((url) => !url.searchParams.has("tickers") && url.searchParams.get("include_earnings") === "false")).toBe(true);
  expect(reportedReads.length).toBe(beforeReported);
  await expect(page.getByRole("contentinfo")).toContainText("Context AAPL");
  await expect(counter(page)).toHaveText("Questions 0 / 40");
  expect(writes).toEqual([]);
  expect(recordedViews.length).toBeGreaterThan(0);
});

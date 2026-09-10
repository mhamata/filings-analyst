import { expect, test } from "@playwright/test";
import type { EconomicReading, EconomicRelease, EconomicReleasesOut } from "../src/features/economic-releases/models";

// Fictional UI contracts exercise precision independently of the separately
// verified official HTML. These values never enter production demo data.
function fixture(): EconomicReleasesOut {
  const readings: EconomicReading[] = [
    ["sentiment", "Synthetic consumer sentiment", 60, 50, 75, 20, -20],
    ["conditions", "Synthetic current conditions", 80, 64, 100, 25, -20],
    ["expectations", "Synthetic consumer expectations", 40, 50, 32, -20, 25],
  ].map(([id, label, value, prior, year, monthly, yearly]) => ({
    id: String(id), label: String(label), value: Number(value), unit: "index_points", change_basis: "index_level",
    seasonal_adjustment: "unspecified", prior_estimate: null, reason: null,
    prior_period: { value: Number(prior), period_label: "July 2026", estimate_stage: null, note: "Same fictional snapshot." },
    prior_year: { value: Number(year), period_label: "August 2025", estimate_stage: null, note: "Same fictional snapshot." },
    percent_change_from_prior_period: Number(monthly), percent_change_from_prior_year: Number(yearly),
    source_excerpt: "Fictional table with explicitly labelled index levels and separate monthly/yearly percentages.",
  }));
  const current: EconomicRelease = {
    id: "synthetic-michigan-current", family: "michigan_sentiment", title: "Synthetic final survey results",
    published_at: null, published_date: null, publication_precision: "unknown", publication_basis: "official_page_snapshot",
    reference_period_label: "August 2026", reference_period_basis: "reference_month",
    reference_period_start: null, reference_period_end: null, estimate_stage: "final", vintage: "page_snapshot",
    vintage_note: "Isolated synthetic snapshot; no unstated preliminary value is inferred.", is_latest_release: true,
    readings, source_url: "https://www.sca.isr.umich.edu/", source_sha256: "a".repeat(64),
    retrieved_at: "2026-09-07T16:00:00Z", source_updated_at: "Mon, 07 Sep 2026 13:58:02 GMT", notes: [],
  };
  const dated: EconomicRelease = { ...current, id: "synthetic-michigan-date-only", title: "Synthetic dated preliminary survey",
    publication_precision: "date", published_date: "2026-08-14", estimate_stage: "preliminary", is_latest_release: false };
  return { family: "michigan_sentiment", releases: [current, dated], source: "DEMO · ISOLATED SYNTHETIC SURVEY CONTRACT",
    source_url: current.source_url, is_synthetic: true, availability: "healthy", checked_at: current.retrieved_at,
    message: "Fictional browser acceptance data.", coverage_note: "No official values or publication dates are fetched by this test.",
    more_available: false, notes: [] };
}

test("sentiment index levels and publication precision remain clear on wide and phone screens", async ({ page }) => {
  await page.route("**/api/calendar/economic/releases?*", (route) => {
    return new URL(route.request().url()).searchParams.get("family") === "michigan_sentiment"
      ? route.fulfill({ json: fixture() }) : route.continue();
  });
  let answers = 0;
  page.on("request", (request) => { if (new URL(request.url()).pathname === "/api/answers" && request.method() === "POST") answers += 1; });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/");
  await page.getByRole("tab", { name: "Calendar", exact: true }).click();
  await page.getByRole("button", { name: "Economic", exact: true }).click();
  await page.getByRole("button", { name: "Published readings", exact: true }).click();
  const panel = page.getByRole("region", { name: "Published economic readings", exact: true });
  await panel.getByRole("button", { name: "Michigan sentiment", exact: true }).click();
  const detail = panel.getByRole("article", { name: "Selected published release", exact: true });
  const sentiment = detail.getByRole("article", { name: "Synthetic consumer sentiment Index level", exact: true });
  await expect(sentiment).toContainText("60.0 index points");
  await expect(sentiment).toContainText("Prior month · July 2026: 50.0 index points");
  await expect(sentiment).toContainText("Year ago · August 2025: 75.0 index points");
  await expect(sentiment).toContainText("Published change from prior month: 20.0%");
  await expect(sentiment).toContainText("Published change from year ago: -20.0%");
  await expect(detail).toContainText("Publication date/time not stated");
  await expect(detail).not.toContainText("1970");
  await expect(detail).not.toContainText("Invalid Date");
  await expect(detail).not.toContainText("2026-08-01 to 2026-08-31");
  await expect(detail).not.toContainText("Earlier estimate");
  await expect(detail.getByRole("link", { name: "Publisher's current homepage ↗", exact: true })).toHaveAttribute("href", "https://www.sca.isr.umich.edu/");
  await sentiment.getByText("Read the supporting release text", { exact: true }).click();
  await expect(sentiment.getByText(/Fictional table with explicitly labelled/)).toBeVisible();
  await detail.screenshot({ path: "/tmp/michigan-readings-wide-20260907.png" });

  const history = panel.getByRole("group", { name: "Release publication history", exact: true });
  await history.getByRole("button", { name: /Aug 14, 2026.*Preliminary results/ }).click();
  await expect(detail).toContainText("Aug 14, 2026 · publication time not stated");
  await expect(detail.getByRole("heading", { name: "Synthetic dated preliminary survey", exact: true })).toBeVisible();
  await panel.getByRole("button", { name: "GDP", exact: true }).click();
  await expect(panel).not.toContainText("Synthetic dated preliminary survey");
  await panel.getByRole("button", { name: "Michigan sentiment", exact: true }).click();
  await expect(detail.getByRole("heading", { name: "Synthetic dated preliminary survey", exact: true })).toBeVisible();
  await history.getByRole("button", { name: /Publication date\/time not stated.*Final results/ }).click();

  for (const width of [390, 320]) {
    await page.setViewportSize({ width, height: 844 });
    await panel.getByRole("button", { name: "Michigan sentiment", exact: true }).scrollIntoViewIfNeeded();
    await expect(panel.getByRole("button", { name: "Michigan sentiment", exact: true })).toBeVisible();
    await sentiment.scrollIntoViewIfNeeded();
    await expect(sentiment).toContainText("60.0 index points");
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    await page.screenshot({ path: `/tmp/michigan-readings-${width}-20260907.png` });
  }
  await expect(page.locator("footer.status")).toContainText("Questions 0 / 40");
  expect(answers).toBe(0);
});

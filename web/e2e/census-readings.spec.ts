import { expect, test } from "@playwright/test";
import type { EconomicReading, EconomicRelease, EconomicReleasesOut, ReleaseFamily } from "../src/features/economic-releases/models";

// Isolated synthetic UI contracts, never added to production demo releases.
// Actual Census values and parsing are accepted separately against source PDFs.
function fixture(family: ReleaseFamily): EconomicReleasesOut {
  const housing = family === "housing_starts";
  const reading: EconomicReading = { id: "fixture-level", label: housing ? "Synthetic housing starts" : "Synthetic durable-goods new orders",
    value: housing ? 1_200_000 : 321_123_000_000, unit: housing ? "housing_units" : "USD",
    change_basis: housing ? "annualized_monthly_level" : "monthly_total", seasonal_adjustment: "seasonally_adjusted",
    prior_period: { value: housing ? 1_300_000 : 320_001_000_000, period_label: "June 2026", estimate_stage: "revised", note: "Synthetic revised prior." },
    prior_estimate: null, source_excerpt: "Synthetic test source with explicit units and measurement basis.", reason: "Isolated fictional browser fixture." };
  const release: EconomicRelease = { id: `fixture-${family}`, family, title: housing ? "Synthetic housing release" : "Synthetic durable orders release",
    published_at: housing ? "2026-08-18T12:30:00Z" : "2026-08-26T12:30:00Z", reference_period_label: "July 2026",
    reference_period_basis: "reference_month", reference_period_start: null, reference_period_end: null,
    estimate_stage: housing ? "monthly_release" : "advance", vintage: "release_snapshot", vintage_note: "Synthetic test contract.", is_latest_release: true,
    readings: [reading, { ...reading, id: "fixture-change", label: "Synthetic monthly change", unit: "percent", change_basis: "mom", value: housing ? -7.7 : 0.4,
      prior_period: null, reason: housing ? "Synthetic 90% sampling margin: ±8.0 percentage points includes zero." : "Synthetic survey note: no sampling confidence interval is supplied." }],
    source_url: housing ? "https://www.census.gov/construction/nrc/pdf/newresconst.pdf" : "https://www.census.gov/manufacturing/m3/adv/pdf/durgd.pdf",
    retrieved_at: "2026-09-07T12:00:00Z", source_updated_at: null, notes: ["Fictional fixture; not an agency observation."] };
  return { family, releases: [release], source: "DEMO · ISOLATED SYNTHETIC CENSUS CONTRACT", source_url: release.source_url,
    is_synthetic: true, availability: "healthy", checked_at: release.retrieved_at, message: "Synthetic browser acceptance data.",
    coverage_note: "No real source is fetched in this test.", more_available: false, notes: [] };
}

test("housing and durable readings retain distinct units and dated sources on wide and phone screens", async ({ page }) => {
  await page.route("**/api/calendar/economic/releases?*", (route) => {
    const family = new URL(route.request().url()).searchParams.get("family");
    return family === "housing_starts" || family === "durable_goods" ? route.fulfill({ json: fixture(family) }) : route.continue();
  });
  let answers = 0;
  page.on("request", (request) => { if (new URL(request.url()).pathname === "/api/answers" && request.method() === "POST") answers += 1; });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/");
  await page.getByRole("tab", { name: "Calendar", exact: true }).click();
  await page.getByRole("button", { name: "Economic", exact: true }).click();
  await page.getByRole("button", { name: "Published readings", exact: true }).click();
  const readings = page.getByRole("region", { name: "Published economic readings", exact: true });
  await readings.getByRole("button", { name: "Housing starts", exact: true }).click();
  await expect(readings).toContainText("1,200,000 housing units/year");
  await expect(readings).toContainText("Annualized housing rate · seasonally adjusted");
  await expect(readings).toContainText("not the number of homes started during that month");
  await expect(readings).toContainText("±8.0 percentage points includes zero");
  await expect(readings.getByRole("link", { name: "Publisher's current PDF ↗", exact: true })).toHaveAttribute("href", fixture("housing_starts").source_url!);
  await readings.getByText("Read the supporting release text", { exact: true }).first().click();
  await expect(readings.getByText("Synthetic test source with explicit units and measurement basis.", { exact: true }).first()).toBeVisible();
  await page.screenshot({ path: "/tmp/census-readings-wide-20260907.png" });
  await readings.getByRole("button", { name: "Durable goods", exact: true }).click();
  await expect(readings).toContainText("$321.123B USD");
  await expect(readings).toContainText("$320.001B USD");
  await expect(readings).toContainText("Monthly total · not annualized · seasonally adjusted");
  await expect(readings).not.toContainText("housing units/year");
  await expect(readings).not.toContainText("Monthly sales total");
  await expect(readings.getByRole("link", { name: "Publisher's current PDF ↗", exact: true })).toHaveAttribute("href", fixture("durable_goods").source_url!);
  await page.setViewportSize({ width: 390, height: 844 });
  await readings.getByRole("button", { name: "Durable goods", exact: true }).scrollIntoViewIfNeeded();
  await expect(readings.getByRole("button", { name: "Durable goods", exact: true })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await readings.getByRole("article", { name: "Selected published release", exact: true }).scrollIntoViewIfNeeded();
  await page.screenshot({ path: "/tmp/census-readings-phone-20260907.png" });
  await expect(page.locator("footer.status")).toContainText("Questions 0 / 40");
  expect(answers).toBe(0);
});

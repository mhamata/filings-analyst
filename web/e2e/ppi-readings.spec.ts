import { expect, test } from "@playwright/test";
import type { EconomicReading, EconomicRelease, EconomicReleasesOut } from "../src/features/economic-releases/models";

// Fictional figures isolate the interface contract from mutable publisher data.
function fixture(): EconomicReleasesOut {
  const reading = (id: string, label: string, value: number, basis: "mom" | "yoy", prior?: number): EconomicReading => ({
    id, label, value, unit: "percent", change_basis: basis,
    seasonal_adjustment: basis === "mom" ? "seasonally_adjusted" : "not_seasonally_adjusted",
    prior_period: prior == null ? null : { value: prior, period_label: "June 2026", estimate_stage: null,
      note: "June's monthly change as printed in this fictional source snapshot; it remains preliminary." },
    prior_estimate: null, reason: "The most recent four months remain preliminary.",
    source_excerpt: `Fictional source table: ${label} | ${basis} | ${value}.`,
  });
  const release: EconomicRelease = {
    id: "synthetic-ppi-current", family: "ppi", title: "Synthetic Producer Price Indexes — July 2026",
    published_at: "2026-08-13T12:30:00Z", publication_precision: "timestamp", publication_basis: "official_release",
    reference_period_label: "July 2026", reference_period_basis: "reference_month", reference_period_start: null,
    reference_period_end: null, estimate_stage: "monthly_release", vintage: "release_snapshot", is_latest_release: true,
    vintage_note: "This fictional snapshot provides no earlier release or unrevised prior.",
    source_url: "https://www.bls.gov/news.release/pdf/ppi.pdf", source_sha256: "b".repeat(64),
    retrieved_at: "2026-09-07T22:00:00Z", source_updated_at: "Thu, 13 Aug 2026 11:04:53 GMT", notes: [],
    readings: [
      reading("ppi_final_demand_mom", "Final demand", 0, "mom", -0.2),
      reading("ppi_final_demand_yoy", "Final demand", 2.1, "yoy"),
      reading("ppi_ex_food_energy_trade_mom", "Final demand less foods, energy, and trade services", 0.6, "mom", 0.4),
      reading("ppi_ex_food_energy_trade_yoy", "Final demand less foods, energy, and trade services", 3.2, "yoy"),
    ],
  };
  return { family: "ppi", releases: [release], source: "DEMO · ISOLATED SYNTHETIC PPI CONTRACT",
    source_url: release.source_url, is_synthetic: true, availability: "healthy", checked_at: release.retrieved_at,
    message: "Fictional browser acceptance data.", coverage_note: "No external source or model call.", more_available: false, notes: [] };
}

test("producer-price baskets and monthly versus annual changes stay distinct on wide and phone screens", async ({ page }) => {
  await page.route("**/api/calendar/economic/releases?*", route => new URL(route.request().url()).searchParams.get("family") === "ppi"
    ? route.fulfill({ json: fixture() }) : route.continue());
  let questions = 0;
  page.on("request", request => { if (new URL(request.url()).pathname === "/api/answers" && request.method() === "POST") questions += 1; });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/");
  await page.getByRole("tab", { name: "Calendar", exact: true }).click();
  await page.getByRole("button", { name: "Economic", exact: true }).click();
  await page.getByRole("button", { name: "Published readings", exact: true }).click();
  const panel = page.getByRole("region", { name: "Published economic readings", exact: true });
  await panel.getByRole("button", { name: "PPI", exact: true }).click();
  const detail = panel.getByRole("article", { name: "Selected published release", exact: true });
  const monthly = detail.getByRole("article", { name: "Final demand Month over month · not annualized", exact: true });
  const annual = detail.getByRole("article", { name: "Final demand Year over year", exact: true });
  const exclusion = detail.getByRole("article", { name: "Final demand less foods, energy, and trade services Month over month · not annualized", exact: true });
  await expect(monthly).toContainText("0.0%");
  await expect(monthly).toContainText("Month over month · not annualized · seasonally adjusted");
  await expect(monthly).toContainText("Prior period · June 2026: -0.2%");
  await expect(annual).toContainText("2.1%");
  await expect(annual).toContainText("Year over year · not seasonally adjusted");
  await expect(annual).not.toContainText("Prior period");
  await expect(exclusion).toContainText("0.6%");
  await expect(exclusion).toContainText("Prior period · June 2026: 0.4%");
  await expect(detail).toContainText("Aug 13, 2026, 08:30 AM EDT");
  await expect(detail).toContainText("Reference monthJuly 2026");
  await expect(detail).not.toContainText("2026-07-01 to 2026-07-31");
  await expect(detail).not.toContainText("Earlier estimate");
  await expect(detail.getByRole("link", { name: "Publisher's current PDF ↗", exact: true })).toHaveAttribute("href", "https://www.bls.gov/news.release/pdf/ppi.pdf");
  await monthly.getByText("Read the supporting release text", { exact: true }).click();
  await expect(monthly.getByText("Fictional source table: Final demand | mom | 0.", { exact: true })).toBeVisible();
  await detail.screenshot({ path: "/tmp/ppi-stage23-20260907/browser-wide.png" });
  await panel.getByRole("button", { name: "CPI", exact: true }).click();
  await expect(panel).not.toContainText("Synthetic Producer Price Indexes");
  await panel.getByRole("button", { name: "PPI", exact: true }).click();
  await expect(detail).toContainText("Synthetic Producer Price Indexes");
  for (const width of [390, 320]) {
    await page.setViewportSize({ width, height: 844 });
    await exclusion.scrollIntoViewIfNeeded();
    await expect(exclusion.getByRole("heading")).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    await page.screenshot({ path: `/tmp/ppi-stage23-20260907/browser-${width}.png` });
  }
  expect(questions).toBe(0);
});

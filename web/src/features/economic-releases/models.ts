export type ReleaseFamily = "gdp" | "personal_income" | "cpi" | "jobless_claims" | "employment" | "retail_sales";
export type ChangeBasis = "annualized_qoq" | "mom" | "yoy" | "weekly_level" | "four_week_average" | "monthly_level" | "monthly_total";
export interface EconomicComparison {
  value: number; period_label: string; estimate_stage: string | null; note: string;
}
export interface EconomicReading {
  id: string; label: string; value: number | null; unit: "percent" | "claims" | "jobs" | "USD"; change_basis: ChangeBasis;
  seasonal_adjustment: "seasonally_adjusted" | "not_seasonally_adjusted" | "unspecified"; prior_period: EconomicComparison | null;
  prior_estimate: EconomicComparison | null; source_excerpt: string; reason: string | null;
  prior_period_unrevised?: EconomicComparison | null;
  change_from_prior_period?: number | null;
}
export interface EconomicRelease {
  id: string; family: ReleaseFamily; title: string; published_at: string;
  publication_basis?: "official_release" | "feed_entry";
  reference_period_label: string; reference_period_start: string | null; reference_period_end: string | null;
  reference_period_basis?: "calendar_interval" | "week_ending" | "reference_month";
  estimate_stage: "advance" | "second" | "third" | "monthly_release" | "weekly_release" | "other";
  vintage: "release_snapshot" | "feed_snapshot"; vintage_note: string; is_latest_release: boolean; readings: EconomicReading[];
  source_url: string; retrieved_at: string; source_updated_at: string | null; notes: string[];
  release_url?: string | null;
}
export interface EconomicReleasesOut {
  family: ReleaseFamily; releases: EconomicRelease[]; source: string; source_url: string | null;
  is_synthetic: boolean; availability: "healthy" | "degraded" | "unavailable"; checked_at: string;
  message: string; coverage_note: string; more_available: boolean; notes: string[];
}
export const BASIS_LABELS: Record<ChangeBasis, string> = {
  annualized_qoq: "Quarter over quarter · annualized", mom: "Month over month · not annualized", yoy: "Year over year",
  monthly_level: "Monthly rate", weekly_level: "Weekly count", four_week_average: "Four-week moving average",
  monthly_total: "Monthly sales total · not annualized",
};
// Counts keep their printed precision; monthly payroll changes also carry a
// sign and their own unit so they cannot be mistaken for a percentage rate.
export const readingValue = (value: number | null, unit: EconomicReading["unit"] = "percent", basis?: ChangeBasis) => {
  if (value === null || !Number.isFinite(value)) return "Unavailable";
  // The API sends full nominal dollars. Compact currency retains the
  // source's million-dollar precision without annualizing or scaling twice.
  if (unit === "USD") return `${new Intl.NumberFormat("en-US", {
    style: "currency", currency: "USD", notation: "compact", minimumFractionDigits: 1, maximumFractionDigits: 6,
  }).format(value)} USD`;
  const formatted = new Intl.NumberFormat("en-US", {
    minimumFractionDigits: unit === "percent" ? 1 : 0, maximumFractionDigits: 4,
    signDisplay: unit === "jobs" && basis === "mom" ? "exceptZero" : "auto",
  }).format(value);
  return `${formatted}${unit === "percent" ? "%" : unit === "jobs" ? " jobs" : ""}`;
};
export const stageLabel = (stage: string) => ({ advance: "Advance estimate", second: "Second estimate", third: "Third estimate", monthly_release: "Monthly release", weekly_release: "Weekly release", other: "Release" }[stage] ?? stage);
export const releaseTime = (value: string) => new Date(value).toLocaleString("en-US", { timeZone: "America/New_York", month: "short", day: "numeric", year: "numeric", hour: "2-digit", minute: "2-digit", timeZoneName: "short" });

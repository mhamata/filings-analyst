export type ReleaseFamily = "gdp" | "personal_income" | "cpi" | "jobless_claims";
export type ChangeBasis = "annualized_qoq" | "mom" | "yoy" | "weekly_level" | "four_week_average";
export interface EconomicComparison {
  value: number; period_label: string; estimate_stage: string | null; note: string;
}
export interface EconomicReading {
  id: string; label: string; value: number | null; unit: "percent" | "claims"; change_basis: ChangeBasis;
  seasonal_adjustment: "seasonally_adjusted" | "not_seasonally_adjusted" | "unspecified"; prior_period: EconomicComparison | null;
  prior_estimate: EconomicComparison | null; source_excerpt: string; reason: string | null;
  prior_period_unrevised?: EconomicComparison | null;
  change_from_prior_period?: number | null;
}
export interface EconomicRelease {
  id: string; family: ReleaseFamily; title: string; published_at: string;
  publication_basis?: "official_release" | "feed_entry";
  reference_period_label: string; reference_period_start: string | null; reference_period_end: string | null;
  reference_period_basis?: "calendar_interval" | "week_ending";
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
  weekly_level: "Weekly count", four_week_average: "Four-week moving average",
};
// Claims are counts. A moving average can contain fractions, but it must never
// inherit the percent sign or forced decimal used by the price/growth readings.
export const readingValue = (value: number | null, unit: EconomicReading["unit"] = "percent") => value === null || !Number.isFinite(value) ? "Unavailable" : `${new Intl.NumberFormat("en-US", { minimumFractionDigits: unit === "percent" ? 1 : 0, maximumFractionDigits: 4 }).format(value)}${unit === "percent" ? "%" : ""}`;
export const stageLabel = (stage: string) => ({ advance: "Advance estimate", second: "Second estimate", third: "Third estimate", monthly_release: "Monthly release", weekly_release: "Weekly release", other: "Release" }[stage] ?? stage);
export const releaseTime = (value: string) => new Date(value).toLocaleString("en-US", { timeZone: "America/New_York", month: "short", day: "numeric", year: "numeric", hour: "2-digit", minute: "2-digit", timeZoneName: "short" });

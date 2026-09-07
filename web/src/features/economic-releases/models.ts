export type ReleaseFamily = "gdp" | "personal_income" | "cpi";
export type ChangeBasis = "annualized_qoq" | "mom" | "yoy";
export interface EconomicComparison {
  value: number; period_label: string; estimate_stage: string | null; note: string;
}
export interface EconomicReading {
  id: string; label: string; value: number | null; unit: "percent"; change_basis: ChangeBasis;
  seasonal_adjustment: "seasonally_adjusted" | "not_seasonally_adjusted" | "unspecified"; prior_period: EconomicComparison | null;
  prior_estimate: EconomicComparison | null; source_excerpt: string; reason: string | null;
}
export interface EconomicRelease {
  id: string; family: ReleaseFamily; title: string; published_at: string;
  publication_basis?: "official_release" | "feed_entry";
  reference_period_label: string; reference_period_start: string | null; reference_period_end: string | null;
  estimate_stage: "advance" | "second" | "third" | "monthly_release" | "other";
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
};
export const readingValue = (value: number | null) => value === null || !Number.isFinite(value) ? "Unavailable" : `${new Intl.NumberFormat("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 4 }).format(value)}%`;
export const stageLabel = (stage: string) => ({ advance: "Advance estimate", second: "Second estimate", third: "Third estimate", monthly_release: "Monthly release", other: "Release" }[stage] ?? stage);
export const releaseTime = (value: string) => new Date(value).toLocaleString("en-US", { timeZone: "America/New_York", month: "short", day: "numeric", year: "numeric", hour: "2-digit", minute: "2-digit", timeZoneName: "short" });

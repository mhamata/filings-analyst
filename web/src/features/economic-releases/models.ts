import type { EconomicSourcePreservation } from "../research/economicSourceModels";

export type ReleaseFamily = "gdp" | "personal_income" | "cpi" | "ppi" | "jobless_claims" | "employment" | "retail_sales" | "fomc" | "housing_starts" | "durable_goods" | "michigan_sentiment";
export type ChangeBasis = "annualized_qoq" | "mom" | "yoy" | "weekly_level" | "four_week_average" | "monthly_level" | "monthly_total" | "target_range" | "annualized_monthly_level" | "index_level";
export interface EconomicComparison {
  value: number; period_label: string; estimate_stage: string | null; note: string;
  upper_value?: number | null; source_url?: string | null; published_at?: string | null;
}
export interface EconomicReading {
  id: string; label: string; value: number | null; unit: "percent" | "claims" | "jobs" | "USD" | "housing_units" | "index_points"; change_basis: ChangeBasis;
  seasonal_adjustment: "seasonally_adjusted" | "not_seasonally_adjusted" | "unspecified"; prior_period: EconomicComparison | null;
  prior_estimate: EconomicComparison | null; source_excerpt: string; reason: string | null;
  prior_period_unrevised?: EconomicComparison | null;
  change_from_prior_period?: number | null;
  prior_year?: EconomicComparison | null;
  percent_change_from_prior_period?: number | null;
  percent_change_from_prior_year?: number | null;
  upper_value?: number | null;
}
export interface EconomicRelease {
  id: string; family: ReleaseFamily; title: string; published_at: string | null;
  publication_basis?: "official_release" | "feed_entry" | "official_page_snapshot";
  publication_precision?: "timestamp" | "date" | "unknown";
  published_date?: string | null;
  reference_period_label: string; reference_period_start: string | null; reference_period_end: string | null;
  reference_period_basis?: "calendar_interval" | "week_ending" | "reference_month" | "policy_decision";
  estimate_stage: "advance" | "second" | "third" | "monthly_release" | "weekly_release" | "other" | "policy_decision" | "preliminary" | "final";
  decision_date?: string | null; effective_date?: string | null;
  vintage: "release_snapshot" | "feed_snapshot" | "page_snapshot"; vintage_note: string; is_latest_release: boolean; readings: EconomicReading[];
  source_url: string; retrieved_at: string; source_updated_at: string | null; notes: string[];
  release_url?: string | null;
  source_sha256?: string | null;
  original_sources?: EconomicSourcePreservation | null;
}
export interface EconomicReleasesOut {
  family: ReleaseFamily; releases: EconomicRelease[]; source: string; source_url: string | null;
  is_synthetic: boolean; availability: "healthy" | "degraded" | "unavailable"; checked_at: string;
  message: string; coverage_note: string; more_available: boolean; notes: string[];
}
export const BASIS_LABELS: Record<ChangeBasis, string> = {
  annualized_qoq: "Quarter over quarter · annualized", mom: "Month over month · not annualized", yoy: "Year over year",
  monthly_level: "Monthly rate", weekly_level: "Weekly count", four_week_average: "Four-week moving average",
  monthly_total: "Monthly total · not annualized",
  target_range: "Policy target range",
  annualized_monthly_level: "Annualized housing rate",
  index_level: "Index level",
};
// Counts keep their printed precision; monthly payroll changes also carry a
// sign and their own unit so they cannot be mistaken for a percentage rate.
export const readingValue = (value: number | null, unit: EconomicReading["unit"] = "percent", basis?: ChangeBasis, upperValue?: number | null) => {
  if (value === null || !Number.isFinite(value)) return "Unavailable";
  // A policy band is one reading. Never turn a missing endpoint into a
  // point rate, a midpoint or an observed effective federal funds rate.
  if (basis === "target_range") {
    if (unit !== "percent" || upperValue == null || !Number.isFinite(upperValue) || upperValue < value) return "Unavailable";
    const rate = new Intl.NumberFormat("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 4 });
    return `${rate.format(value)}–${rate.format(upperValue)}%`;
  }
  if (upperValue != null) return "Unavailable";
  if (unit === "index_points" || basis === "index_level") {
    if (unit !== "index_points" || basis != null && basis !== "index_level" || basis === "index_level" && value < 0) return "Unavailable";
    return `${new Intl.NumberFormat("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 4 }).format(value)} index points`;
  }
  // Housing levels are full annualized units already. Never multiply by
  // twelve or display this pace as homes actually started during the month.
  if (basis === "annualized_monthly_level" || unit === "housing_units") {
    if (basis !== "annualized_monthly_level" || unit !== "housing_units" || value < 0 || !Number.isSafeInteger(value)) return "Unavailable";
    return `${new Intl.NumberFormat("en-US").format(value)} housing units/year`;
  }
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
export const stageLabel = (stage: string) => ({ advance: "Advance estimate", second: "Second estimate", third: "Third estimate", monthly_release: "Monthly release", weekly_release: "Weekly release", policy_decision: "Policy decision", preliminary: "Preliminary results", final: "Final results", other: "Release" }[stage] ?? stage);

// A missing clock must never become JavaScript's epoch date. Date-only source
// labels have their own formatter so Eastern conversion cannot move the day.
const validCalendarDate = (value: string) => {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const date = new Date(`${value}T00:00:00Z`);
  return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === value;
};
const validTimestamp = (value: string | null | undefined): value is string => typeof value === "string"
  && /^\d{4}-\d{2}-\d{2}T(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})$/.test(value)
  && validCalendarDate(value.slice(0, 10))
  && Number.isFinite(Date.parse(value));
export const releaseTime = (value: string | null | undefined) => validTimestamp(value)
  ? new Date(value).toLocaleString("en-US", { timeZone: "America/New_York", month: "short", day: "numeric", year: "numeric", hour: "2-digit", minute: "2-digit", timeZoneName: "short" })
  : "Time not stated";
export const PUBLICATION_UNSTATED = "Publication date/time not stated";
export function releasePublication(release: EconomicRelease): { text: string; dateTime?: string } {
  const precision = release.publication_precision ?? "timestamp";
  if (precision === "timestamp" && release.published_date == null && validTimestamp(release.published_at)) {
    return { text: releaseTime(release.published_at), dateTime: release.published_at };
  }
  if (precision === "date" && release.published_at == null && typeof release.published_date === "string"
      && validCalendarDate(release.published_date)) {
    const value = new Date(`${release.published_date}T00:00:00Z`);
    if (Number.isFinite(value.getTime()) && value.toISOString().slice(0, 10) === release.published_date) {
      return { text: `${value.toLocaleDateString("en-US", { timeZone: "UTC", month: "short", day: "numeric", year: "numeric" })} · publication time not stated`, dateTime: release.published_date };
    }
  }
  return { text: PUBLICATION_UNSTATED };
}

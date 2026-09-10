import type { EconomicComparison, EconomicReading, EconomicRelease, EconomicReleasesOut } from "../economic-releases/models";
import { validEconomicSourcePreservation } from "./economicSourceModels";

/** An economic publisher owns this evidence. The investigation company owns
 * only the research question; this snapshot must never become a SEC citation. */
export interface EconomicSnapshot {
  schemaVersion: 1;
  id: string;
  savedAt: string;
  release: EconomicRelease;
  provenance: Omit<EconomicReleasesOut, "releases">;
}

const families = ["gdp", "personal_income", "cpi", "ppi", "jobless_claims", "employment", "retail_sales", "fomc", "housing_starts", "durable_goods", "michigan_sentiment"];
const stages = ["advance", "second", "third", "monthly_release", "weekly_release", "other", "policy_decision", "preliminary", "final"];
const bases = ["annualized_qoq", "mom", "yoy", "weekly_level", "four_week_average", "monthly_level", "monthly_total", "target_range", "annualized_monthly_level", "index_level"];
const object = (value: unknown): value is Record<string, unknown> => Boolean(value && typeof value === "object" && !Array.isArray(value));
const text = (value: unknown): value is string => typeof value === "string";
const finite = (value: unknown): value is number => typeof value === "number" && Number.isFinite(value);
const strings = (value: unknown): value is string[] => Array.isArray(value) && value.every(text);
const oneOf = (value: unknown, choices: readonly string[]) => text(value) && choices.includes(value);
const optional = (value: unknown, valid: (value: unknown) => boolean) => value == null || valid(value);
const date = (value: unknown): value is string => text(value) && /^\d{4}-\d{2}-\d{2}$/.test(value)
  && Number.isFinite(Date.parse(`${value}T00:00:00Z`)) && new Date(`${value}T00:00:00Z`).toISOString().slice(0, 10) === value;
const clock = (value: unknown): value is string => text(value)
  && /^\d{4}-\d{2}-\d{2}T(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d(?:\.\d+)?)?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)$/.test(value)
  && date(value.slice(0, 10)) && Number.isFinite(Date.parse(value));
const easternDate = (value: string) => new Intl.DateTimeFormat("en-CA", { timeZone: "America/New_York", year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date(value));
const id = (value: unknown) => text(value) && /^[A-Za-z0-9:_-]{1,160}$/.test(value)
  && value !== "prototype" && !Object.prototype.hasOwnProperty.call(Object.prototype, value);

// Validate the complete JSON tree before serializing. Invalid numbers,
// accessors, cycles and non-JSON objects must not become changed source data.
function plainJson(value: unknown, depth = 0): boolean {
  if (depth > 24) return false;
  if (value === null || text(value) || typeof value === "boolean") return true;
  if (typeof value === "number") return finite(value);
  if (Array.isArray(value)) {
    if (value.length > 4096 || Reflect.ownKeys(value).length !== value.length + 1) return false;
    const descriptors = Object.getOwnPropertyDescriptors(value);
    return Array.from({ length: value.length }, (_, index) => descriptors[String(index)])
      .every((descriptor) => descriptor && descriptor.enumerable && "value" in descriptor && plainJson(descriptor.value, depth + 1));
  }
  if (!object(value) || ![Object.prototype, null].includes(Object.getPrototypeOf(value))) return false;
  const descriptors = Object.getOwnPropertyDescriptors(value);
  return Reflect.ownKeys(value).length <= 256 && Reflect.ownKeys(value).every((key) => typeof key === "string"
    && descriptors[key].enumerable && "value" in descriptors[key] && plainJson(descriptors[key].value, depth + 1));
}

function comparison(value: unknown): value is EconomicComparison {
  if (!object(value) || !finite(value.value) || !text(value.period_label) || !optional(value.estimate_stage, text) || !text(value.note)
    || !optional(value.upper_value, finite) || !optional(value.source_url, text) || !optional(value.published_at, clock)) return false;
  return (value.upper_value == null || Number(value.upper_value) >= value.value)
    && (value.source_url == null) === (value.published_at == null);
}

function reading(value: unknown): value is EconomicReading {
  if (!object(value) || !text(value.id) || !value.id || !text(value.label) || !(value.value === null || finite(value.value))
    || !oneOf(value.unit, ["percent", "claims", "jobs", "USD", "housing_units", "index_points"]) || !oneOf(value.change_basis, bases)
    || !oneOf(value.seasonal_adjustment, ["seasonally_adjusted", "not_seasonally_adjusted", "unspecified"])
    || !text(value.source_excerpt) || !(value.reason === null || text(value.reason))
    || !["prior_period", "prior_estimate"].every((key) => value[key] === null || comparison(value[key]))
    || !["prior_period_unrevised", "prior_year"].every((key) => optional(value[key], comparison))
    || !["upper_value", "change_from_prior_period", "percent_change_from_prior_period", "percent_change_from_prior_year"].every((key) => optional(value[key], finite))) return false;
  const record = value as unknown as EconomicReading;
  const comparisons = [record.prior_period, record.prior_estimate, record.prior_period_unrevised, record.prior_year].filter((item): item is EconomicComparison => item != null);
  const values = [record.value, ...comparisons.map((item) => item.value)].filter((item): item is number => item != null);
  if (record.change_basis === "target_range") {
    if (record.unit !== "percent" || record.value === null || record.upper_value == null || record.upper_value < record.value
      || comparisons.some((item) => item.upper_value == null) || record.prior_estimate != null || record.prior_period_unrevised != null
      || record.change_from_prior_period != null || record.seasonal_adjustment !== "unspecified"
      || record.prior_period && (!record.prior_period.source_url || !record.prior_period.published_at)) return false;
  } else if (record.upper_value != null || comparisons.some((item) => item.upper_value != null)) return false;
  if (record.unit === "jobs" && (record.change_basis !== "mom" || [...values, record.change_from_prior_period].some((item) => item != null && !Number.isSafeInteger(item)))) return false;
  if (record.change_basis === "monthly_level" && record.unit !== "percent") return false;
  if ((record.change_basis === "monthly_total") !== (record.unit === "USD")) return false;
  if (record.unit === "USD" && values.some((item) => item < 0 || !Number.isSafeInteger(item))) return false;
  if ((record.change_basis === "annualized_monthly_level") !== (record.unit === "housing_units")) return false;
  if (record.unit === "housing_units" && (record.seasonal_adjustment !== "seasonally_adjusted" || record.change_from_prior_period != null || values.some((item) => item < 0 || !Number.isSafeInteger(item)))) return false;
  if ((record.change_basis === "index_level") !== (record.unit === "index_points")) return false;
  if (record.change_basis === "index_level") {
    if (record.change_from_prior_period != null || record.prior_estimate != null || record.prior_period_unrevised != null
      || record.seasonal_adjustment !== "unspecified" || values.some((item) => item < 0)) return false;
    if (record.percent_change_from_prior_period != null && (record.value == null || !record.prior_period || record.prior_period.value <= 0)) return false;
    if (record.percent_change_from_prior_year != null && (record.value == null || !record.prior_year || record.prior_year.value <= 0)) return false;
  } else if (record.prior_year != null || record.percent_change_from_prior_period != null || record.percent_change_from_prior_year != null) return false;
  return true;
}

/** These checks preserve the current published-release contract. They do not
 * infer missing dates, recalculate revisions or verify absent original bytes. */
function release(value: unknown): value is EconomicRelease {
  if (!object(value) || !text(value.id) || !value.id || !oneOf(value.family, families) || !text(value.title)
    || !text(value.reference_period_label) || !oneOf(value.estimate_stage, stages) || !oneOf(value.vintage, ["release_snapshot", "feed_snapshot", "page_snapshot"])
    || !text(value.vintage_note) || typeof value.is_latest_release !== "boolean" || !text(value.source_url) || !value.source_url
    || !clock(value.retrieved_at) || !(value.source_updated_at === null || text(value.source_updated_at)) || !strings(value.notes)
    || !["reference_period_start", "reference_period_end"].every((key) => value[key] === null || date(value[key]))
    || !["published_date", "decision_date", "effective_date"].every((key) => optional(value[key], date))
    || !(value.published_at === null || clock(value.published_at)) || !optional(value.release_url, text)
    || !optional(value.source_sha256, (item) => text(item) && /^[0-9a-f]{64}$/.test(item))
    || value.publication_precision !== undefined && !oneOf(value.publication_precision, ["timestamp", "date", "unknown"])
    || value.publication_basis !== undefined && !oneOf(value.publication_basis, ["official_release", "feed_entry", "official_page_snapshot"])
    || value.reference_period_basis !== undefined && !oneOf(value.reference_period_basis, ["calendar_interval", "week_ending", "reference_month", "policy_decision"])
    || !Array.isArray(value.readings) || !value.readings.every(reading) || new Set(value.readings.map((item) => item.id)).size !== value.readings.length) return false;
  const item = value as unknown as EconomicRelease;
  if (!validEconomicSourcePreservation(item.original_sources, item)) return false;
  const precision = item.publication_precision ?? "timestamp", publication = item.publication_basis ?? "official_release";
  const period = item.reference_period_basis ?? "calendar_interval";
  if (precision === "timestamp" && (!item.published_at || item.published_date != null || Date.parse(item.published_at) > Date.parse(item.retrieved_at))) return false;
  if (precision === "date" && (item.published_at != null || !item.published_date || item.published_date > easternDate(item.retrieved_at))) return false;
  if (precision === "unknown" && (item.published_at != null || item.published_date != null)) return false;
  const michigan = item.family === "michigan_sentiment", page = publication === "official_page_snapshot";
  if (page !== (item.vintage === "page_snapshot") || page !== michigan || (publication === "feed_entry") !== (item.vintage === "feed_snapshot")) return false;
  if (michigan) {
    if (!["preliminary", "final"].includes(item.estimate_stage) || period !== "reference_month" || !item.source_sha256
      || item.source_url !== "https://www.sca.isr.umich.edu/" || !item.readings.length || item.readings.some((entry) => entry.change_basis !== "index_level")) return false;
  } else if (precision !== "timestamp" || ["preliminary", "final"].includes(item.estimate_stage) || item.readings.some((entry) => entry.change_basis === "index_level")) return false;
  const policy = period === "policy_decision", weekly = period === "week_ending", month = period === "reference_month";
  if (policy || item.family === "fomc" || item.estimate_stage === "policy_decision") {
    if (!policy || item.family !== "fomc" || item.estimate_stage !== "policy_decision" || publication !== "official_release" || item.vintage !== "release_snapshot"
      || !item.decision_date || !item.published_at || item.decision_date !== easternDate(item.published_at) || item.reference_period_start != null || item.reference_period_end != null
      || item.effective_date != null && item.effective_date < item.decision_date || item.readings.length !== 1 || item.readings[0].change_basis !== "target_range") return false;
    const prior = item.readings[0].prior_period;
    if (prior?.published_at && Date.parse(prior.published_at) >= Date.parse(item.published_at)) return false;
  } else if (item.decision_date != null || item.effective_date != null || item.readings.some((entry) => entry.change_basis === "target_range")) return false;
  if (["housing_starts", "durable_goods"].includes(item.family) && (!month || publication !== "official_release" || item.estimate_stage !== (item.family === "housing_starts" ? "monthly_release" : "advance"))) return false;
  if (item.family !== "housing_starts" && item.readings.some((entry) => entry.unit === "housing_units")) return false;
  if (item.family === "ppi" && (publication !== "official_release" || item.vintage !== "release_snapshot" || !month || item.estimate_stage !== "monthly_release"
    || item.source_url !== "https://www.bls.gov/news.release/pdf/ppi.pdf" || !item.source_sha256 || !item.readings.length || item.readings.some((entry) => entry.unit !== "percent"
      || !["mom", "yoy"].includes(entry.change_basis) || entry.seasonal_adjustment !== (entry.change_basis === "mom" ? "seasonally_adjusted" : "not_seasonally_adjusted")
      || entry.prior_estimate != null || entry.prior_period_unrevised != null || entry.change_from_prior_period != null || entry.change_basis === "yoy" && entry.prior_period != null))) return false;
  const supportedMonth = ["employment", "cpi", "ppi", "housing_starts"].includes(item.family) && item.estimate_stage === "monthly_release"
    || ["retail_sales", "durable_goods"].includes(item.family) && item.estimate_stage === "advance" || michigan;
  if (month && (!supportedMonth || item.reference_period_start != null || item.reference_period_end != null)) return false;
  if (weekly && (item.reference_period_start != null || !item.reference_period_end || item.family !== "jobless_claims" || item.estimate_stage !== "weekly_release" || publication !== "official_release")) return false;
  if (!weekly && !month && !policy && publication === "official_release" && (!item.reference_period_start || !item.reference_period_end)) return false;
  if (!weekly && (item.reference_period_start == null) !== (item.reference_period_end == null)) return false;
  return !(item.reference_period_start && item.reference_period_end! < item.reference_period_start);
}

function provenance(value: unknown): value is EconomicSnapshot["provenance"] {
  return object(value) && !("releases" in value) && oneOf(value.family, families) && text(value.source)
    && (value.source_url === null || text(value.source_url)) && typeof value.is_synthetic === "boolean"
    && oneOf(value.availability, ["healthy", "degraded", "unavailable"]) && clock(value.checked_at)
    && text(value.message) && text(value.coverage_note) && typeof value.more_available === "boolean" && strings(value.notes);
}

export function normalizeEconomicSnapshot(value: unknown): EconomicSnapshot | null {
  try {
    if (!object(value) || !plainJson(value) || Object.keys(value).some((key) => !["schemaVersion", "id", "savedAt", "release", "provenance"].includes(key))
      || value.schemaVersion !== 1 || !id(value.id) || !clock(value.savedAt) || !release(value.release) || !provenance(value.provenance)
      || value.release.family !== value.provenance.family) return null;
    const raw = JSON.stringify(value);
    return raw.length <= 4_000_000 ? JSON.parse(raw) as EconomicSnapshot : null;
  } catch { return null; }
}

function sameJson(left: unknown, right: unknown): boolean {
  if (left === right) return true;
  if (Array.isArray(left)) return Array.isArray(right) && left.length === right.length && left.every((item, index) => sameJson(item, right[index]));
  if (!object(left) || !object(right)) return false;
  const keys = Object.keys(left);
  return keys.length === Object.keys(right).length && keys.every((key) => Object.prototype.hasOwnProperty.call(right, key) && sameJson(left[key], right[key]));
}

/** Capture exactly the selected response member, including response-level
 * coverage. A stale selection must not borrow a different response's owner. */
export function snapshotEconomicRelease(selected: EconomicRelease, data: EconomicReleasesOut): EconomicSnapshot | null {
  try {
    if (!plainJson(selected) || !object(data) || !Array.isArray(data.releases)) return null;
    const matches = data.releases.filter((item) => object(item) && item.id === selected.id);
    if (matches.length !== 1 || !sameJson(selected, matches[0])) return null;
    const { releases: _releases, ...owner } = data;
    return normalizeEconomicSnapshot({ schemaVersion: 1, id: `economic-${crypto.randomUUID()}`, savedAt: new Date().toISOString(), release: selected, provenance: owner });
  } catch { return null; }
}

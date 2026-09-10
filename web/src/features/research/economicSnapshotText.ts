import { BASIS_LABELS, readingValue, releasePublication, stageLabel, type EconomicComparison, type EconomicReading } from "../economic-releases/models";
import type { EconomicSnapshot } from "./economicSnapshot";

const stated = (value: string | null | undefined) => value || "Not stated";
const nativeValue = (value: number | null, upper?: number | null) => value === null ? "Unavailable"
  : upper == null ? String(value) : `${value} to ${upper}`;

function comparisonText(label: string, comparison: EconomicComparison | null | undefined, reading: EconomicReading): string[] {
  if (!comparison) return [];
  return [label,
    `Value: ${readingValue(comparison.value, reading.unit, reading.change_basis, comparison.upper_value)}`,
    `Saved numeric value: ${nativeValue(comparison.value, comparison.upper_value)} ${reading.unit}`,
    `Comparison period: ${comparison.period_label}`,
    `Comparison estimate stage: ${comparison.estimate_stage ? stageLabel(comparison.estimate_stage) : "Not stated"}`,
    `Comparison note: ${comparison.note || "None supplied"}`,
    ...(comparison.source_url ? [`Comparison source: ${comparison.source_url}`] : []),
    ...(comparison.published_at ? [`Comparison publication time as saved: ${comparison.published_at}`] : []),
  ];
}

/** Values retain the API's native units and original comparison ownership.
 * Published changes are copied, never recalculated from rounded observations. */
function readingText(reading: EconomicReading): string {
  return [reading.label, `Reading ID: ${reading.id}`,
    `Value: ${readingValue(reading.value, reading.unit, reading.change_basis, reading.upper_value)}`,
    `Saved numeric value: ${nativeValue(reading.value, reading.upper_value)} ${reading.unit}`,
    `Measurement basis: ${BASIS_LABELS[reading.change_basis]} (${reading.change_basis})`,
    `Seasonal adjustment: ${reading.seasonal_adjustment}`,
    ...(reading.change_basis === "annualized_monthly_level" ? ["This is an annualized pace, not the number of homes started during the month."] : []),
    ...(reading.change_basis === "target_range" ? ["Both endpoints describe the policy target range, not an observed effective rate."] : []),
    ...(reading.reason ? [`Availability limitation: ${reading.reason}`] : []),
    ...comparisonText("Prior period", reading.prior_period, reading),
    ...comparisonText("Prior period before revision", reading.prior_period_unrevised, reading),
    ...comparisonText("Earlier estimate", reading.prior_estimate, reading),
    ...comparisonText("Prior year", reading.prior_year, reading),
    ...(reading.change_from_prior_period != null ? [`Published change from prior period: ${reading.change_from_prior_period} ${reading.unit}`] : []),
    ...(reading.percent_change_from_prior_period != null ? [`Published percentage change from prior period: ${reading.percent_change_from_prior_period}%`] : []),
    ...(reading.percent_change_from_prior_year != null ? [`Published percentage change from prior year: ${reading.percent_change_from_prior_year}%`] : []),
    "Supporting release text:", reading.source_excerpt || "No excerpt supplied.",
  ].join("\n");
}

/** The same saved economic content feeds local search and readable exports.
 * No current query, source URL fetch, filing verifier or clock supplies data. */
export function economicSnapshotText(snapshot: EconomicSnapshot): string {
  const { release, provenance } = snapshot;
  return [
    provenance.is_synthetic ? "SYNTHETIC ECONOMIC SNAPSHOT" : "ECONOMIC PUBLISHER SNAPSHOT",
    "Economic context, separate from company filing evidence. The research company's identity does not change the source's publisher.",
    `Title: ${release.title}`, `Publisher/source: ${provenance.source}`, `Release family: ${release.family}`,
    `Saved snapshot ID: ${snapshot.id}`, `Snapshot captured: ${snapshot.savedAt}`, `Original release ID: ${release.id}`,
    `Publication: ${releasePublication(release).text}`,
    `Publication timestamp as saved: ${stated(release.published_at)}`,
    `Publication date as saved: ${stated(release.published_date)}`,
    `Publication precision as supplied: ${stated(release.publication_precision)}`,
    `Publication basis as supplied: ${stated(release.publication_basis)}`,
    ...(release.publication_basis === "feed_entry" ? ["A feed timestamp is not the release announcement time; the saved readings come from the publisher's feed summary."] : []),
    `Reference period: ${release.reference_period_label}`, `Reference period basis: ${stated(release.reference_period_basis)}`,
    `Reference start: ${stated(release.reference_period_start)}`, `Reference end: ${stated(release.reference_period_end)}`,
    ...(release.reference_period_basis === "policy_decision" ? [
      `Policy decision date: ${stated(release.decision_date)}`, `Policy effective date: ${stated(release.effective_date)}`,
    ] : []),
    `Estimate stage: ${stageLabel(release.estimate_stage)}`, `Vintage: ${release.vintage}`, `Vintage note: ${release.vintage_note}`,
    `Latest when captured: ${release.is_latest_release ? "Yes" : "No"}. Current freshness has not been rechecked.`,
    `Original source: ${release.source_url}`,
    ...(release.release_url ? [`Linked full release: ${release.release_url}`] : []),
    "A publisher's current PDF, homepage or feed may now show newer material. This snapshot retains the captured readings and excerpts; it is not an archive of the complete source document.",
    ...(release.original_sources ? [
      `Original file references at capture: ${release.original_sources.captures.length} of ${release.original_sources.required.length} required sources.`,
      "This text export includes source references, readings and excerpts. Separate original economic files and their extracted views are not embedded; their availability in this browser is checked separately.",
    ] : []),
    `Retrieved: ${release.retrieved_at}`, `Source Last-Modified as saved: ${stated(release.source_updated_at)}`,
    `Retrieved source fingerprint (SHA-256): ${release.source_sha256 || "Not supplied"}`,
    ...release.notes.map((note) => `Release note: ${note}`),
    "", ...release.readings.map(readingText), "",
    `Source status when captured: ${provenance.availability}`, `Sources checked: ${provenance.checked_at}`,
    `Status explanation: ${provenance.message}`, `Coverage: ${provenance.coverage_note}`,
    `Additional source history available when captured: ${provenance.more_available ? "Yes" : "No"}`,
    ...(provenance.source_url ? [`Coverage source: ${provenance.source_url}`] : []),
    ...provenance.notes.map((note) => `Coverage note: ${note}`),
  ].join("\n");
}

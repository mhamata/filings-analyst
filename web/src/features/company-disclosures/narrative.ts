import type { CompanyDisclosuresOut, DisclosureNarrativeMetric } from "./models";
import { hasMicrosoftContext, hasMicrosoftRoot, isMicrosoftMetric } from "./microsoft-narrative";

export const NARRATIVE_BASES: Record<DisclosureNarrativeMetric["period_basis"], string> = {
  monthly_average: "Monthly average · issuer estimate",
  quarterly_yoy: "Quarterly year-over-year change",
  annual_yoy: "Annual year-over-year change",
  quarterly_revenue: "Quarterly revenue",
  annual_revenue: "Annual revenue",
  instant: "Balance at the reported date",
  unknown: "Measurement basis unverified",
};

export function narrativeBelongsToResponse(data: CompanyDisclosuresOut, metric: DisclosureNarrativeMetric): boolean {
  return metric.filing.ticker === data.ticker && metric.bundle.ticker === data.ticker
    && metric.bundle.is_synthetic === data.is_synthetic
    && data.versions.some((version) => version.accession === metric.filing.accession);
}

/** An observation opens its own primary document, not another citation that
 * happens to reuse the same marker in a different company or filing. */
export function hasNarrativeSource(metric: DisclosureNarrativeMetric): boolean {
  const sources = metric.bundle.citations.filter((source) => String(source.n) === metric.evidence_id);
  if (sources.length !== 1) return false;
  const source = sources[0];
  const span = source.evidence_span;
  const quote = metric.source_quote;
  const chunkIds = (value: unknown): string | null => Array.isArray(value) && value.length > 0
    && value.every((id) => typeof id === "number" && Number.isSafeInteger(id) && id > 0)
    && new Set(value).size === value.length ? JSON.stringify([...value].sort((a, b) => a - b)) : null;
  const chunks = chunkIds(source.chunk_ids);
  if (!quote.trim() || !span || typeof span.text !== "string" || !span.text.includes(quote)
    || typeof source.snippet === "string" && !source.snippet.includes(quote)
    || !chunks || chunks !== chunkIds(span.chunk_ids)) return false;
  if (source.value !== undefined && source.value !== metric.value || source.unit !== undefined && source.unit !== metric.unit
    || source.period_label != null && source.period_label !== metric.period_label
    || span.period_label != null && span.period_label !== metric.period_label
    || span.period_basis != null && span.period_basis !== metric.period_basis) return false;
  return source.ticker === metric.filing.ticker && source.cik === metric.filing.cik
    && source.accession === metric.filing.accession && source.document_id === metric.filing.document_id
    && source.derived !== true && span.kind === "filing_text"
    && (!isMicrosoftMetric(metric) || hasMicrosoftRoot(metric, source));
}

/** Printed growth is already a percentage change. Preserve that unit instead
 * of treating it as a ratio, a level, or input to another growth calculation. */
export function narrativeValue(metric: DisclosureNarrativeMetric): number | null {
  if (metric.status !== "available" || metric.value === null || !Number.isFinite(metric.value) || !hasNarrativeSource(metric)) return null;
  if (isMicrosoftMetric(metric)) return hasMicrosoftContext(metric) ? metric.value : null;
  if (metric.period_basis === "monthly_average" && metric.unit === "people" && metric.value >= 0) return metric.value;
  if ((metric.period_basis === "quarterly_yoy" || metric.period_basis === "annual_yoy") && metric.unit === "percent") return metric.value;
  return null;
}

export function narrativeAmount(metric: DisclosureNarrativeMetric): string | null {
  const value = narrativeValue(metric);
  if (value === null) return null;
  if (metric.unit === "people") return `${new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 }).format(value)} people`;
  if (metric.unit === "USD") return `${new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 }).format(value)} USD · reported rounded amount`;
  return `${value > 0 ? "+" : ""}${new Intl.NumberFormat("en-US", { maximumFractionDigits: 4 }).format(value)}% year over year`;
}

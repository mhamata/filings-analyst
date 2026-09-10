import type { Citation } from "../../api/answers";
import type { DisclosureNarrativeMetric } from "./models";

const MICROSOFT_KEYS = new Set(["msft_cloud_revenue", "msft_azure_revenue_yoy", "msft_commercial_rpo"]);
const digest = (value: unknown): boolean => typeof value === "string" && /^[a-f0-9]{64}$/.test(value);
const positiveInteger = (value: unknown): value is number => typeof value === "number" && Number.isSafeInteger(value) && value > 0;

export function isMicrosoftMetric(metric: DisclosureNarrativeMetric): boolean {
  return MICROSOFT_KEYS.has(metric.metric_key);
}

/** Source ownership is checked independently for each supporting document.
 * Annual definitions may support an exhibit while retaining their own filing. */
function ownsMicrosoftSource(source: Citation): boolean {
  if (source.ticker !== "MSFT" || source.cik !== 789019 || !positiveInteger(source.document_id)
    || typeof source.accession !== "string" || !/^\d{10}-\d{2}-\d{6}$/.test(source.accession)
    || typeof source.source_url !== "string" || source.derived === true) return false;
  const prefix = `https://www.sec.gov/Archives/edgar/data/789019/${source.accession.replace(/-/g, "")}/`;
  return source.source_url.startsWith(prefix) && /^[A-Za-z0-9_.-]+\.html?$/.test(source.source_url.slice(prefix.length));
}

/** Offsets belong to an original indexed chunk and use Unicode code points.
 * Stored digests are provenance; the backend checks them against source bytes. */
function hasIndexedSlice(source: Citation): boolean {
  const span = source.evidence_span;
  if (!span || span.kind !== "filing_text" || span.offset_basis !== "indexed_chunk"
    || typeof span.chunk_content !== "string" || span.chunk_content.length > 40_000
    || !digest(span.chunk_content_sha256) || !digest(span.document_content_sha256)
    || typeof span.text !== "string" || !Number.isSafeInteger(span.start) || !Number.isSafeInteger(span.end)
    || span.start! < 0 || span.end! <= span.start! || source.snippet !== span.text
    || !Array.isArray(source.chunk_ids) || source.chunk_ids.length !== 1 || !positiveInteger(source.chunk_ids[0])
    || !Array.isArray(span.chunk_ids) || span.chunk_ids.length !== 1 || span.chunk_ids[0] !== source.chunk_ids[0]
    || source.chunk_id != null && source.chunk_id !== source.chunk_ids[0]) return false;
  const content = Array.from(span.chunk_content);
  return span.end! <= content.length && content.slice(span.start, span.end).join("") === span.text;
}

export function hasMicrosoftRoot(metric: DisclosureNarrativeMetric, source: Citation): boolean {
  if (metric.filing.ticker !== "MSFT" || metric.filing.cik !== 789019 || !ownsMicrosoftSource(source)
    || source.source_url !== metric.filing.source_url || source.form !== metric.filing.form
    || source.filed_date !== metric.filing.filing_date || !hasIndexedSlice(source)) return false;
  const span = source.evidence_span!;
  return ["period_end", "currency", "scale", "printed_precision"].every((key) =>
    (span[key] ?? null) === (metric[key as "period_end" | "currency" | "scale" | "printed_precision"] ?? null));
}

function hasSupportingSource(source: Citation, role: string): boolean {
  const span = source.evidence_span;
  if (!ownsMicrosoftSource(source) || !span || span.evidence_role !== role) return false;
  if (span.kind === "filing_text") return hasIndexedSlice(source);
  // Original inline metadata is an inspectable source extract, never an
  // invented indexed passage. Its byte verification belongs to the backend.
  return span.kind === "raw_filing_source" && span.offset_basis === "cached_document"
    && digest(span.source_sha256) && typeof span.text === "string" && span.text.length > 0
    && Number.isSafeInteger(span.start) && Number.isSafeInteger(span.end) && span.start! >= 0 && span.end! > span.start!
    && span.end! - span.start! === Array.from(span.text).length && source.snippet === span.text
    && !source.chunk_id && !(Array.isArray(source.chunk_ids) && source.chunk_ids.length) && !span.chunk_ids;
}

/** Bind the displayed scalar and resolution to the literal token. Matching
 * metadata alone cannot establish that a normalized value was not changed. */
function hasPrintedAmount(metric: DisclosureNarrativeMetric, source: Citation): boolean {
  const span = source.evidence_span;
  if (!span || typeof span.chunk_content !== "string" || !Number.isSafeInteger(span.value_start)
    || !Number.isSafeInteger(span.value_end)) return false;
  const start = span.value_start as number;
  const end = span.value_end as number;
  if (start < span.start! || end > span.end! || start >= end
    || Array.from(span.chunk_content).slice(start, end).join("") !== metric.printed) return false;
  const percent = metric.metric_key === "msft_azure_revenue_yoy";
  const match = (percent ? /^(-?\d+(?:\.\d+)?)%$/ : /^\$(\d+(?:\.\d+)?) billion$/).exec(metric.printed);
  if (!match) return false;
  const decimals = match[1].split(".")[1]?.length ?? 0;
  const scale = percent ? 1 : 1e9;
  return Number(match[1]) * scale === metric.value && scale / 10 ** decimals === metric.printed_precision;
}

function hasPeriodEnd(value: unknown): value is string {
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const date = new Date(`${value}T00:00:00Z`);
  return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === value;
}

/** A readable value clause can lack context. Only the normalized amount needs
 * the complete period, unit and definition graph, with no conflicting IDs. */
export function hasMicrosoftContext(metric: DisclosureNarrativeMetric): boolean {
  const root = metric.bundle.citations.find((source) => String(source.n) === metric.evidence_id);
  const refs = metric.supporting_evidence ?? [];
  const byId = new Map(metric.bundle.citations.map((source) => [String(source.n), source]));
  if (!root || !hasMicrosoftRoot(metric, root) || byId.size !== metric.bundle.citations.length
    || !hasPeriodEnd(metric.period_end) || !metric.period_label || !refs.length
    || !hasPeriodEnd(metric.filing.filing_date) || metric.period_end > metric.filing.filing_date
    || metric.bundle.citations.length !== refs.length + 1
    || refs.some((ref) => !["period", "unit", "definition"].includes(ref.role))
    || new Set(refs.map((ref) => ref.evidence_id)).size !== refs.length
    || !["period", "unit", "definition"].every((role) => refs.some((ref) => ref.role === role))) return false;
  const ids = refs.map((ref) => ref.evidence_id).sort();
  const sameInputs = (value: unknown): boolean => Array.isArray(value)
    && value.length === ids.length && [...value].sort().every((id, index) => id === ids[index]);
  if (!sameInputs(root.inputs) || !sameInputs(root.evidence_span?.inputs)
    || JSON.stringify(root.evidence_span?.supporting_evidence) !== JSON.stringify(refs)) return false;
  if (refs.some((ref) => ref.evidence_id === metric.evidence_id || !byId.has(ref.evidence_id)
    || !hasSupportingSource(byId.get(ref.evidence_id)!, ref.role))) return false;
  for (const ref of refs) {
    const source = byId.get(ref.evidence_id)!;
    const span = source.evidence_span!;
    if (span.metric_key !== metric.metric_key || (ref.role !== "definition" &&
      (source.document_id !== root.document_id || source.accession !== root.accession || source.source_url !== root.source_url
        || source.form !== root.form || source.filed_date !== root.filed_date
        || span.kind === "filing_text" && span.document_content_sha256 !== root.evidence_span?.document_content_sha256))) return false;
    if (ref.role === "definition" && (source.form !== "10-K" || source.filed_date !== root.filed_date || span.kind !== "filing_text")) return false;
    if (span.kind === "raw_filing_source" && !metric.bundle.citations.some((indexed) =>
      indexed.document_id === source.document_id && indexed.accession === source.accession
      && indexed.source_url === source.source_url && indexed.evidence_span?.document_content_sha256 === span.source_sha256)) return false;
  }
  const quarterly = ["quarterly_yoy", "quarterly_revenue"].includes(metric.period_basis);
  if (root.form !== (quarterly ? "8-K" : "10-K")) return false;
  const periodText = refs.filter((ref) => ref.role === "period").map((ref) => byId.get(ref.evidence_id)!.snippet ?? "");
  if (!periodText.some((text) => text.includes(metric.period_label))) return false;
  if (quarterly || metric.period_basis === "instant") {
    const prefix = quarterly ? "quarter ended " : "as of ";
    const date = new Date(`${metric.period_end}T00:00:00Z`);
    const literalDate = new Intl.DateTimeFormat("en-US", { timeZone: "UTC", month: "long", day: "numeric", year: "numeric" }).format(date);
    if (metric.period_label !== prefix + literalDate) return false;
  } else if (metric.period_label !== `fiscal year ${metric.period_end.slice(0, 4)}` || !metric.period_end.endsWith("-06-30")) return false;
  if (metric.value === null || !Number.isFinite(metric.value) || !positiveInteger(metric.printed_precision)
    || !hasPrintedAmount(metric, root)) return false;
  if (metric.metric_key === "msft_azure_revenue_yoy") return metric.unit === "percent" && metric.currency == null
    && metric.scale === 1 && metric.value >= -100 && ["quarterly_yoy", "annual_yoy"].includes(metric.period_basis);
  return metric.unit === "USD" && metric.currency === "USD" && metric.scale === 1e9
    && Number.isSafeInteger(metric.value) && metric.value >= 0
    && (metric.metric_key === "msft_cloud_revenue" ? ["quarterly_revenue", "annual_revenue"].includes(metric.period_basis)
      : metric.metric_key === "msft_commercial_rpo" && metric.period_basis === "instant");
}

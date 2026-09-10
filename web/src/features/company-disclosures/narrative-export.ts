import { safeSourceUrl } from "../documents/SourceLink";
import { csvCell } from "./export";
import type { CompanyDisclosuresOut, DisclosureNarrativeMetric } from "./models";
import { hasNarrativeSource, narrativeBelongsToResponse, narrativeValue } from "./narrative";

const COLUMNS = ["record_type", "ticker", "company", "cik", "accession", "form", "filed", "filing_report_date",
  "document_id", "document_filename", "filing_source_url", "data_mode", "coverage", "metric_id", "metric_key",
  "label", "printed_value", "normalized_value", "unit", "period_label", "period_basis", "status",
  "unavailable_reason", "source_quote", "evidence_id", "source_evidence", "notes",
  // Append context fields so existing consumers retain their column order.
  "period_end", "currency", "scale", "printed_precision", "supporting_evidence"] as const;
type RecordRow = Partial<Record<typeof COLUMNS[number], string | number | null>>;

/** Narrative observations have their own export. Do not create table columns,
 * dates, totals or calculated growth that the prose source did not supply. */
export function narrativeDisclosureCsv(data: CompanyDisclosuresOut, metrics: DisclosureNarrativeMetric[]): string {
  if (!metrics.length || metrics.some((metric) => !narrativeBelongsToResponse(data, metric)
    || metric.filing.accession !== metrics[0].filing.accession)) throw new Error("Choose metrics from one exact filing.");
  const rows: RecordRow[] = [];
  for (const metric of metrics) {
    const filing = metric.filing;
    const identity: RecordRow = { ticker: filing.ticker, company: filing.company, cik: filing.cik, accession: filing.accession,
      form: filing.form, filed: filing.filing_date, filing_report_date: filing.report_date, document_id: filing.document_id,
      document_filename: filing.filename, filing_source_url: safeSourceUrl(filing.source_url),
      data_mode: data.is_synthetic ? "synthetic demo" : "filed passages", coverage: data.coverage,
      metric_id: metric.id, metric_key: metric.metric_key, label: metric.label };
    const value = narrativeValue(metric);
    rows.push({ ...identity, record_type: "observation", printed_value: metric.printed, normalized_value: value,
      unit: metric.unit, period_label: metric.period_label, period_basis: metric.period_basis,
      period_end: metric.period_end, currency: metric.currency, scale: metric.scale, printed_precision: metric.printed_precision,
      supporting_evidence: JSON.stringify(metric.supporting_evidence ?? []),
      status: value === null ? "unavailable" : "available", unavailable_reason: metric.reason ?? (value === null ? "The reported value or measurement basis could not be verified." : null),
      source_quote: metric.source_quote, evidence_id: metric.evidence_id, notes: JSON.stringify([...data.notes, ...metric.notes]) });
    // Keep every supplied record, including conflicts, for inspection. A
    // missing or conflicting navigation source remains explicitly unavailable.
    for (const source of metric.bundle.citations) rows.push({ ...identity, record_type: "source",
      // Context may come from another filing. Source rows retain that owner;
      // the observation above retains the metric's primary document identity.
      ticker: source.ticker, company: source.company, cik: source.cik, accession: source.accession,
      form: source.form, filed: source.filed_date, filing_report_date: typeof source.report_date === "string" ? source.report_date : null,
      document_id: typeof source.document_id === "number" ? source.document_id : null,
      document_filename: typeof source.filename === "string" ? source.filename : null,
      filing_source_url: safeSourceUrl(source.source_url ?? source.url),
      evidence_id: String(source.n), source_evidence: JSON.stringify(source) });
    if (!hasNarrativeSource(metric)) rows.push({ ...identity, record_type: "source_status", evidence_id: metric.evidence_id,
      unavailable_reason: "The exact source record is missing or conflicts with this filing identity." });
  }
  return [COLUMNS.map(csvCell).join(","), ...rows.map((row) => COLUMNS.map((column) => csvCell(row[column])).join(","))].join("\r\n") + "\r\n";
}

export function downloadNarrativeDisclosure(data: CompanyDisclosuresOut, metrics: DisclosureNarrativeMetric[]): void {
  const csv = narrativeDisclosureCsv(data, metrics);
  const url = URL.createObjectURL(new Blob(["\uFEFF", csv], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  const identity = `${data.ticker}-${metrics[0].filing.accession}${data.is_synthetic ? "-demo" : ""}`.replace(/[^A-Za-z0-9_.-]/g, "_");
  link.download = `${identity}-reported-metrics.csv`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

import type { Citation } from "../../api/answers";
import { safeSourceUrl } from "../documents/SourceLink";
import type { CompanyDisclosuresOut, DisclosureTable } from "./models";

const COLUMNS = ["record_type", "ticker", "company", "cik", "accession", "form", "filed", "filing_report_date",
  "document_id", "document_filename", "document_type", "filing_source_url", "table_id", "table_title", "category",
  "layout_verified", "data_mode", "coverage", "table_evidence_id", "row_index", "row_label", "column_index",
  "printed_header", "period_kind", "period_end", "duration_months", "printed_value", "normalized_value", "unit",
  "unavailable_reason", "evidence_id", "calculation_kind", "formula", "input_ids", "source_links", "definition",
  "definition_evidence_id", "unit_text", "context", "raw_table_text", "notes", "source_evidence"] as const;
type CsvValue = string | number | null | undefined;
type CsvRecord = Partial<Record<typeof COLUMNS[number], CsvValue>>;

export function csvCell(value: CsvValue): string {
  if (typeof value === "number") return Number.isFinite(value) ? String(value) : "";
  const text = value ?? "";
  // Match Financials exports: spreadsheet formulas must stay literal text,
  // while real numeric cells (including negative numbers and zero) stay numeric.
  const literal = /^[\s]*[=+\-@]/.test(text) || /^[\t\r\n]/.test(text) ? `'${text}` : text;
  return `"${literal.replace(/"/g, '""')}"`;
}

const inputs = (source: Citation): string[] => [...new Set([
  ...(Array.isArray(source.inputs) ? source.inputs : []),
  ...(Array.isArray(source.evidence_span?.inputs) ? source.evidence_span.inputs : []),
].filter((id): id is string => typeof id === "string" && Boolean(id)))];

function sourceIndex(table: DisclosureTable) {
  const byId = new Map<string, Citation[]>();
  for (const source of table.bundle.citations) {
    const key = String(source.n);
    byId.set(key, [...(byId.get(key) ?? []), source]);
  }
  const links = (root: string | null | undefined): string[] => {
    const pending = root ? [root] : [], visited = new Set<string>(), urls = new Set<string>();
    while (pending.length) {
      const id = pending.pop()!;
      if (visited.has(id)) continue;
      visited.add(id);
      for (const source of byId.get(id) ?? []) {
        // Both original link fields remain useful when a record supplies them.
        for (const candidate of [source.source_url, source.url]) {
          const url = safeSourceUrl(candidate);
          if (url) urls.add(url);
        }
        pending.push(...inputs(source));
      }
    }
    return [...urls];
  };
  return { byId, links };
}

/** One uniform CSV keeps table metadata, cells, calculations and source rows.
 * Full raw text appears once, rather than being duplicated for every cell. */
export function disclosureCsv(data: CompanyDisclosuresOut, table: DisclosureTable): string {
  const filing = table.filing, sources = sourceIndex(table);
  const identity: CsvRecord = { ticker: filing.ticker, company: filing.company, cik: filing.cik,
    accession: filing.accession, form: filing.form, filed: filing.filing_date, filing_report_date: filing.report_date,
    document_id: filing.document_id, document_filename: filing.filename, document_type: filing.doc_type,
    filing_source_url: safeSourceUrl(filing.source_url), table_id: table.id, table_title: table.title, category: table.category,
    layout_verified: String(table.layout_verified), data_mode: data.is_synthetic ? "synthetic demo" : "filed passages",
    coverage: data.coverage, table_evidence_id: table.evidence_id };
  const rows: CsvRecord[] = [{ ...identity, record_type: "table", evidence_id: table.evidence_id,
    unit_text: table.unit_text, context: table.context, raw_table_text: table.raw_text,
    source_links: JSON.stringify(sources.links(table.evidence_id)), notes: JSON.stringify([...data.notes, ...table.notes]) }];
  const required = new Set([table.evidence_id]);
  const ambiguous = "Column alignment is ambiguous; inspect the original printed table. Normalized values and dates are unavailable.";
  table.rows.forEach((row, rowIndex) => {
    if (row.definition_evidence_id) required.add(row.definition_evidence_id);
    if (row.definition !== null || row.definition_evidence_id) rows.push({ ...identity, record_type: "definition",
      row_index: rowIndex + 1, row_label: row.label, definition: row.definition,
      definition_evidence_id: row.definition_evidence_id, evidence_id: row.definition_evidence_id,
      source_links: JSON.stringify(sources.links(row.definition_evidence_id)) });
    row.cells.forEach((cell, columnIndex) => {
      required.add(cell.evidence_id);
      const period = table.periods[columnIndex];
      const common: CsvRecord = { ...identity, row_index: rowIndex + 1, row_label: row.label,
        column_index: columnIndex + 1, printed_header: period?.header,
        period_kind: table.layout_verified ? cell.period_kind ?? period?.kind : "unknown",
        period_end: table.layout_verified ? period?.end : null,
        duration_months: table.layout_verified && (cell.period_kind ?? period?.kind) === "duration" ? period?.months : null };
      rows.push({ ...common, record_type: "cell", printed_value: cell.printed,
        normalized_value: table.layout_verified ? cell.value : null, unit: cell.unit,
        unavailable_reason: table.layout_verified ? cell.reason ?? period?.reason : ambiguous,
        evidence_id: cell.evidence_id, source_links: JSON.stringify(sources.links(cell.evidence_id)),
        definition: row.definition, definition_evidence_id: row.definition_evidence_id });
      for (const kind of ["share", "growth"] as const) {
        const calculation = cell[kind];
        if (calculation.evidence_id) required.add(calculation.evidence_id);
        const records = sources.byId.get(calculation.evidence_id ?? "") ?? [];
        const source = records.length === 1 ? records[0] : null;
        const formula = source?.evidence_span?.formula ?? source?.formula;
        const formulaConflict = source?.formula && source.evidence_span?.formula && source.formula !== source.evidence_span.formula;
        rows.push({ ...common, record_type: "calculation", calculation_kind: kind,
          normalized_value: table.layout_verified ? calculation.value : null, unit: calculation.unit,
          unavailable_reason: !table.layout_verified ? ambiguous : calculation.reason ?? (formulaConflict || records.length > 1
            ? "Conflicting formula source records; inspect the full source evidence." : !formula && calculation.value !== null ? "Formula unavailable in the supplied source records." : null),
          evidence_id: calculation.evidence_id, formula: formulaConflict ? null : formula,
          input_ids: source ? inputs(source).join("; ") : null,
          source_links: JSON.stringify(sources.links(calculation.evidence_id)) });
      }
    });
  });
  // Preserve every supplied source, including any duplicate identities. Missing
  // dependency records stay explicit, and cycles cannot recurse indefinitely.
  for (const source of table.bundle.citations) {
    inputs(source).forEach((id) => required.add(id));
    rows.push({ ...identity, record_type: "source", evidence_id: String(source.n),
      input_ids: inputs(source).join("; "), source_links: JSON.stringify(sources.links(String(source.n))),
      source_evidence: JSON.stringify(source) });
  }
  for (const id of required) {
    if (!sources.byId.has(id)) rows.push({ ...identity, record_type: "source", evidence_id: id,
      unavailable_reason: "Source record unavailable for this referenced evidence ID.",
      source_evidence: JSON.stringify({ n: id, unavailable: true }) });
  }
  return [COLUMNS.map(csvCell).join(","), ...rows.map((row) => COLUMNS.map((column) => csvCell(row[column])).join(","))].join("\r\n") + "\r\n";
}

export function downloadDisclosure(data: CompanyDisclosuresOut, table: DisclosureTable): void {
  const url = URL.createObjectURL(new Blob(["\uFEFF", disclosureCsv(data, table)], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  const filename = `${table.filing.ticker}-${table.filing.accession}-${table.id}${data.is_synthetic ? "-demo" : ""}`.replace(/[^A-Za-z0-9_.-]/g, "_");
  link.download = `${filename}-disclosures.csv`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

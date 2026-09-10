import { safeSourceUrl } from "../documents/SourceLink";
import type { GridOut } from "./models";

function csvCell(value: string | number | null | undefined): string {
  if (typeof value === "number") return Number.isFinite(value) ? String(value) : "";
  const text = value ?? "";
  // Only typed numbers are numeric cells. Source wording and metadata remain
  // literal text even when a spreadsheet recognizes their first character.
  const literal = /^[\s\u0000-\u001f]*[=+\-@]/.test(text) || /^[\t\r\n]/.test(text) ? `'${text}` : text;
  return `"${literal.replace(/"/g, '""')}"`;
}

export function gridCsv(data: GridOut): string {
  const rows: (string | number | null | undefined)[][] = [[
    "ticker", "company", "column", "label", "status", "kind", "value", "text", "unit", "period_label", "period_start", "period_end",
    "missing_reason", "note", "evidence_id", "accessions", "source_urls", "prior_accession", "prior_period_end", "source_bundle", "data_mode",
  ]];
  for (const row of data.rows) for (const cell of row.cells) {
    const citations = cell.bundle?.citations ?? [];
    const urls = citations.map((citation) => safeSourceUrl(citation.source_url ?? citation.url)).filter((url): url is string => Boolean(url));
    rows.push([row.ticker, row.company, cell.key, cell.label, cell.status, cell.kind, cell.value, cell.text, cell.unit,
      cell.period_label, cell.period_start, cell.period_end, cell.reason, cell.note, cell.evidence_id,
      [...new Set(citations.map((citation) => citation.accession).filter(Boolean))].join("; "), [...new Set(urls)].join("; "),
      cell.prior_filing?.accession, cell.prior_filing?.report_date, cell.bundle ? JSON.stringify(cell.bundle) : "",
      data.is_synthetic ? "synthetic demo" : "filed facts and indexed headings"]);
  }
  return rows.map((row) => row.map(csvCell).join(",")).join("\r\n") + "\r\n";
}

export function downloadGrid(data: GridOut): void {
  const url = URL.createObjectURL(new Blob(["\uFEFF", gridCsv(data)], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = `watchlist-grid${data.is_synthetic ? "-demo" : ""}.csv`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

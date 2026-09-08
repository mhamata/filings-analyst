import { visibleFinancialPeriods, type FinancialPeriodView, type FinancialStatement, type FinancialsOut } from "./models";
import { normalizeStatementCoverage, statementCoverageText } from "./statementCoverage";
import { earningsCitationResolver, earningsMeaning } from "./earningsMeaning";

function csvCell(value: string | number | null | undefined): string {
  if (typeof value === "number") return Number.isFinite(value) ? String(value) : "";
  const text = value ?? "";
  // Quoting alone does not prevent spreadsheet formula execution. Keep
  // untrusted labels as literal text; genuine numeric cells remain numbers.
  const literal = /^[\s]*[=+\-@]/.test(text) || /^[\t\r\n]/.test(text) ? `'${text}` : text;
  return `"${literal.replace(/"/g, '""')}"`;
}

function evidenceGraph(data: FinancialsOut, identifier: string): unknown[] {
  const sources = new Map(data.citations.map((source) => [String(source.n), source]));
  const seen = new Set<string>(), output: unknown[] = [];
  const visit = (id: string) => {
    if (seen.has(id)) return;
    seen.add(id);
    const source = sources.get(id);
    if (!source) { output.push({ n: id, unavailable: true }); return; }
    (source.inputs ?? []).forEach(visit);
    output.push(source);
  };
  visit(identifier); return output;
}

export function financialsCsv(data: FinancialsOut, statement: FinancialStatement, periodKind: FinancialPeriodView): string {
  const coverage = normalizeStatementCoverage(data.statement_coverage, data);
  const coverageNote = coverage ? statementCoverageText(coverage, statement.statement) : data.statement_coverage == null ? "" : "Financial period coverage could not be verified.";
  const resolve = earningsCitationResolver(data.citations);
  const rows: (string | number | null | undefined)[][] = [[
    "ticker", "company", "statement", "line", "period", "period_start", "period_end", "value", "unit",
    "status", "concept", "filed", "form", "accession", "source_url", "formula", "input_ids", "input_sources", "evidence_id", "source_evidence", "unavailable_reason", "data_mode", "statement_coverage", "coverage_note",
    "earnings_scope", "earnings_scope_basis", "earnings_context", "earnings_meaning",
  ]];
  for (const line of statement.lines) {
    for (const period of visibleFinancialPeriods(statement, periodKind)) {
      const cell = line.cells[period.key];
      rows.push([data.ticker, data.company, statement.label, line.label, period.label,
        cell?.start ?? period.start, cell?.end ?? period.end, cell?.value, line.unit,
        cell ? (cell.derived ? "derived" : "available") : "unavailable", cell?.concept,
        cell?.filed, cell?.form, cell?.accession, cell?.source_url, cell?.formula,
        cell?.inputs.join("; "), cell ? JSON.stringify(cell.derivation_sources) : "",
        cell?.evidence_id, cell ? JSON.stringify(evidenceGraph(data, cell.evidence_id)) : "", line.missing_reasons?.[period.key],
        data.is_synthetic ? "synthetic demo" : "filed facts",
        data.statement_coverage == null ? "" : JSON.stringify(data.statement_coverage), coverageNote,
        cell?.earnings_scope, cell?.earnings_scope_basis, cell?.earnings_context == null ? "" : JSON.stringify(cell.earnings_context), cell ? earningsMeaning(cell, resolve).text : ""]);
    }
  }
  return rows.map((row) => row.map(csvCell).join(",")).join("\r\n") + "\r\n";
}

export function downloadFinancials(data: FinancialsOut, statement: FinancialStatement, periodKind: FinancialPeriodView): void {
  const blob = new Blob(["\uFEFF", financialsCsv(data, statement, periodKind)], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `${data.ticker}-${statement.statement}-${periodKind}${data.is_synthetic ? "-demo" : ""}.csv`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

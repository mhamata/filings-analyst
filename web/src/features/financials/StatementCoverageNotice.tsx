import { openDocument } from "../documents/state";
import { normalizeStatementCoverage, statementCoverageText, type CoverageScope } from "./statementCoverage";
import "./statementCoverage.css";

export function StatementCoverageNotice({ value, ticker, cik, scope, saved = false }: {
  value: unknown; ticker?: string | null; cik?: number | null; scope?: CoverageScope; saved?: boolean;
}) {
  if (value == null) return null;
  const coverage = normalizeStatementCoverage(value, { ticker, cik });
  if (!coverage) return <p role="note" className="statement-coverage">Financial period coverage could not be verified. The original figures and sources remain available.</p>;
  const rows = coverage.periods.filter((row) => !scope || row.scope === scope);
  if (!rows.length) return null;
  const paragraphs = statementCoverageText(coverage, scope).split("\n");
  return <section className="statement-coverage" aria-label="Financial period coverage">
    <strong>{saved ? "Coverage recorded with this evidence" : rows.some((row) => row.newer_indexed_accessions.length) ? "Newer original filing periods are indexed" : "Financial period coverage"}</strong>
    {paragraphs.slice(1, -1).map((paragraph) => <p key={paragraph}>{paragraph}</p>)}
    <details><summary>Observation and indexed originals</summary><p>{paragraphs.at(-1)}</p>
      <ul>{coverage.indexed_originals.map((filing) => <li key={filing.accession}>{filing.form} · period ended {filing.report_date ?? "date unavailable"} · filed {filing.filed ?? "date unavailable"}<br />
        <span className="mono">{filing.accession}</span>{" "}<button type="button" onClick={() => openDocument({ ticker: coverage.ticker, accession: filing.accession })}>Inspect indexed {filing.form} · {filing.accession}</button></li>)}</ul>
    </details>
  </section>;
}

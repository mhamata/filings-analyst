import { useState } from "react";
import { openStandaloneEvidence } from "../evidence/open";
import { downloadDisclosure } from "./export";
import { buildDisclosureComparison, comparisonTableKey, MAX_COMPARISON_TABLES, type ComparedRow, type ComparedTable } from "./comparison";
import type { CompanyDisclosuresOut, DisclosureTable } from "./models";

interface Props {
  data: CompanyDisclosuresOut;
  selected: string[];
  onSelection: (keys: string[]) => void;
  onOpenOriginal: (table: DisclosureTable) => void;
}

function Definition({ source, row }: { source: ComparedTable; row: ComparedRow }) {
  if (!row.row.definition) return null;
  return <details className="disclosure-definition"><summary>Issuer's definition</summary><p>{row.row.definition}</p>
    {row.row.definition_evidence_id && <button type="button" className="disclosure-source" onClick={() => openStandaloneEvidence(source.table.bundle, row.row.definition_evidence_id!)}>Open definition source</button>}
  </details>;
}

export function DisclosureComparison({ data, selected, onSelection, onOpenOriginal }: Props) {
  const [exportNote, setExportNote] = useState<string | null>(null);
  // Only identities still present in this response count toward the selection.
  const chosen = data.tables.filter((table) => selected.includes(comparisonTableKey(table))).slice(0, MAX_COMPARISON_TABLES);
  const active = chosen.map(comparisonTableKey);
  const comparison = buildDisclosureComparison(chosen);
  const shown = new Set(comparison.groups.flatMap((group) => group.periods.map((period) => period.key)));
  const exportTable = (table: DisclosureTable) => {
    try { downloadDisclosure(data, table); setExportNote(`CSV downloaded for ${table.title} · ${table.filing.accession}.`); }
    catch { setExportNote("The table CSV could not be downloaded. Please retry."); }
  };
  return <section className="disclosure-comparison" aria-label="Compare filing versions">
    <p>Choose up to four tables to compare their reported values. Each filing keeps its own rows and source links.</p>
    <details className="disclosure-context"><summary>How periods and sources are compared</summary>
      <p>Printed rows keep their own units and definitions. Equal labels do not establish the same metric across filings. Only observed end dates and period lengths are aligned; fiscal quarters and starting dates are not inferred.</p>
      <p>Different reporting durations and point-in-time observations stay separate. No growth, shares of totals or combined history is calculated across sources.</p>
    </details>
    <fieldset className="disclosure-comparison-picker"><legend>Tables to compare · {chosen.length} of {MAX_COMPARISON_TABLES}</legend>
      {!data.tables.length && <p>No source tables are available to compare.</p>}
      {data.tables.map((table) => {
        const key = comparisonTableKey(table), checked = active.includes(key);
        return <label key={key}><input type="checkbox" checked={checked} disabled={!checked && chosen.length === MAX_COMPARISON_TABLES}
          onChange={() => onSelection(checked ? active.filter((value) => value !== key) : [...active, key])} />
          <span>{table.title}<small>{table.filing.form} · filed {table.filing.filing_date} · {table.filing.accession} · {table.filing.filename ?? "Document filename unavailable"}</small></span></label>;
      })}
    </fieldset>
    {!chosen.length && <p role="status">Select source tables to compare their printed columns.</p>}
    {chosen.length === MAX_COMPARISON_TABLES && <p role="note">Four tables selected. Deselect a table to choose another.</p>}
    {comparison.omittedPeriods > 0 && <p role="note">Showing the eight most recent observed periods. {comparison.omittedPeriods} older period{comparison.omittedPeriods === 1 ? " remains" : "s remain"} available in the original tables and their CSV exports.</p>}
    {exportNote && <p role="status">{exportNote}</p>}
    {comparison.sources.map((source) => <article className="disclosure-detail" key={source.key} aria-label={`${source.table.title} · ${source.table.filing.accession}`}>
      <header><h3>{source.table.title}</h3><p>{source.table.filing.form} · filed {source.table.filing.filing_date} · {source.table.filing.accession}</p>
        <p>{source.table.filing.filename} · {source.table.filing.doc_type}</p></header>
      <p className="disclosure-unit">Printed unit context: {source.table.unit_text ?? "Not supplied; units are not inferred."}</p>
      {source.reason ? <p role="note">{source.reason} Open the original table to inspect every printed column.</p>
        : !source.rows.some((row) => [...row.cells.keys()].some((key) => shown.has(key))) && <p role="note">This table's dated cells fall outside the eight displayed periods. They remain available in the original table.</p>}
      <div className="disclosure-source-actions"><button type="button" onClick={() => onOpenOriginal(source.table)}>Open original table</button>
        <button type="button" onClick={() => openStandaloneEvidence(source.table.bundle, source.table.evidence_id)}>Open table source</button>
        <button type="button" onClick={() => exportTable(source.table)}>Export table CSV</button></div>
      <details className="disclosure-context"><summary>Printed context and comparison notes</summary><pre>{source.table.context || "No complete heading was available in these passages."}</pre><ul>{source.table.notes.map((note, index) => <li key={index}>{note}</li>)}</ul></details>
    </article>)}
    {comparison.groups.map((group) => <section key={group.key} aria-label={group.label}>
      <h3>{group.label}</h3><div className="disclosure-scroll" role="region" aria-label={`${group.label} comparison table`} tabIndex={0}>
        <table><caption>Values as printed, grouped by their exact source. Dates are calendar end dates from the printed columns.</caption>
          <thead><tr><th scope="col">Filing, table and printed row</th>{group.periods.map((period) => <th key={period.key} scope="col">{period.end}</th>)}</tr></thead>
          {comparison.sources.map((source) => {
            const rows = source.rows.filter((row) => group.periods.some((period) => row.cells.has(period.key)));
            if (!rows.length) return null;
            return <tbody key={source.key}><tr className="disclosure-comparison-source"><th colSpan={group.periods.length + 1} scope="rowgroup">{source.table.title}<small>{source.table.filing.form} · filed {source.table.filing.filing_date} · {source.table.filing.accession}<br />{source.table.unit_text ?? "Printed table units unavailable"}</small></th></tr>
              {rows.map((row) => <tr key={row.index}><th scope="row">{row.row.label}<Definition source={source} row={row} /></th>
                {group.periods.map((period) => {
                  const value = row.cells.get(period.key);
                  if (!value) return <td key={period.key}><span className="disclosure-missing">Not in this table</span></td>;
                  const blank = value.cell.printed === null || value.cell.printed.trim() === "";
                  return <td key={period.key}><button type="button" className="disclosure-source disclosure-printed-value" title={value.header}
                    aria-label={`Open ${source.table.filing.accession} · ${source.table.title} · ${row.row.label} · ${value.header} source`}
                    onClick={() => openStandaloneEvidence(source.table.bundle, value.cell.evidence_id)}>{blank ? "Blank" : value.cell.printed}</button>
                    <small>{!value.cell.reason && value.cell.value !== null && Number.isFinite(value.cell.value) && value.cell.unit
                      ? `${new Intl.NumberFormat("en-US", { maximumFractionDigits: 20 }).format(value.cell.value)} ${value.cell.unit} normalized`
                      : "Normalized value unavailable"}</small>{value.cell.reason && <details className="disclosure-cell-note"><summary>Printed value note</summary><p>{value.cell.reason}</p></details>}</td>;
                })}</tr>)}
            </tbody>;
          })}
        </table>
      </div>
    </section>)}
  </section>;
}

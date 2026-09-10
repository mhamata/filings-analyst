// Read-only financial research. Cells open the evidence bundle without
// spending a question or inserting generated prose into the conversation.
import { useState } from "react";
import { formatValue } from "../../lib/report";
import { formatMultiple } from "../../lib/format";
import { useAppStore } from "../../state/store";
import { useChatStore } from "../../state/chat";
import { blueprintQuestion } from "../report-tab/ReportTab";
import { openCompanySection } from "../console/state";
import { CompanyDisclosures } from "../company-disclosures/CompanyDisclosures";
import { downloadFinancials } from "./export";
import { financialStatementForView, periodViewLabel, visibleFinancialPeriods, statementUnit, statementValue, type FinancialCalculation, type FinancialPeriodView, type FinancialScale, type FinancialStatement, type FinancialsOut, type StatementKind } from "./models";
import { useFinancials } from "./useFinancials";
import { useFinancialView } from "./state";
import { StatementCoverageNotice } from "./StatementCoverageNotice";
import { earningsCitationResolver, earningsMeaning, type EarningsResolver } from "./earningsMeaning";
import "./financials.css";

export interface FinancialsTabProps {
  onOpenEvidence?: (citationId: string, data: FinancialsOut) => void;
}

const labels: Record<StatementKind, string> = { income: "Income", balance: "Balance sheet", cash_flow: "Cash flow" };
const metricKeys: Record<StatementKind, string[]> = {
  income: ["revenue_yoy", "gross_margin", "operating_margin", "net_margin", "eps_diluted_yoy", "revenue_ttm", "net_income_ttm"],
  balance: ["current_ratio", "total_debt", "net_debt", "net_cash", "cash_to_debt", "cash_and_securities", "debt_to_equity", "debt_to_ebitda", "return_on_equity"],
  cash_flow: ["free_cash_flow", "cash_conversion", "capex_to_revenue", "operating_cash_flow_yoy", "operating_cash_flow_ttm", "free_cash_flow_ttm", "fcf_margin"],
};

function calculationValue(calculation: FinancialCalculation): string {
  if (calculation.display === "multiple" && calculation.unit === "ratio") return formatMultiple(calculation.value);
  return formatValue(calculation.value, calculation.unit);
}

function StatementTable({ statement, periodKind, scale, lineFilter, availableOnly, open, resolve }: {
  statement: FinancialStatement; periodKind: FinancialPeriodView; scale: FinancialScale;
  lineFilter: string; availableOnly: boolean; open: (id: string) => void;
  resolve: EarningsResolver;
}) {
  const periods = visibleFinancialPeriods(statement, periodKind).reverse();
  const lines = statement.lines.filter((line) => line.label.toLowerCase().includes(lineFilter.toLowerCase()) &&
    (!availableOnly || periods.some((period) => line.cells[period.key] !== null && line.cells[period.key] !== undefined)));
  if (!periods.length) return <p className="financials-empty" role="status">{periodViewLabel[periodKind]} {statement.label.toLowerCase()} values are unavailable for this company.</p>;
  if (!lines.length) return <p className="financials-empty" role="status">No line items match these filters.</p>;
  return <div className="financials-scroll" role="region" aria-label={`${statement.label} table`} tabIndex={0}>
    <table className="financials-table">
      <caption>{statement.label} · {periodViewLabel[periodKind]}. {scale === "millions" ? "USD amounts in millions; per-share values and share counts are unscaled." : "Exact amounts in the unit shown for each row."}</caption>
      <thead><tr><th scope="col">Line item</th>{periods.map((period) => <th scope="col" key={period.key}>{period.label}<small>{period.start ? `${period.start} to ` : period.kind === "ttm" && statement.statement !== "balance" ? "Ending " : "As of "}{period.end}</small></th>)}</tr></thead>
      <tbody>{lines.map((line) => <tr key={line.key}><th scope="row">{line.label}<small>{statementUnit(line.unit, scale)}</small></th>
        {periods.map((period) => {
          const cell = line.cells[period.key];
          if (!cell) return <td key={period.key}><span className="financials-missing">Unavailable</span>{line.missing_reasons?.[period.key] && <small>{line.missing_reasons[period.key]}</small>}</td>;
          const value = statementValue(cell.value, cell.unit, scale);
          const meaning = earningsMeaning(cell, resolve);
          return <td key={period.key}><button type="button" className="financials-value" onClick={() => open(cell.evidence_id)}
            aria-label={`${line.label}, ${period.label}: ${value}. Open source`}
            title={`${statementValue(cell.value, cell.unit, "raw")} ${cell.unit} · ${cell.start ? `${cell.start} to ` : "As of "}${cell.end}${cell.filed ? ` · Filed ${cell.filed}` : ""}`}>
            {value}{cell.derived && <small>Derived</small>}{meaning.summary && <small>{meaning.summary}</small>}
          </button></td>;
        })}</tr>)}</tbody>
    </table>
  </div>;
}

function FinancialWorkspace({ data, onOpenEvidence }: FinancialsTabProps & { data: FinancialsOut }) {
  const streaming = useChatStore((state) => state.streaming);
  const { kind, periodKind, scale } = useFinancialView();
  const setKind = (kind: StatementKind | "disclosures") => useFinancialView.setState({ kind });
  const setPeriodKind = (periodKind: FinancialPeriodView) => useFinancialView.setState({ periodKind });
  const setScale = (scale: FinancialScale) => useFinancialView.setState({ scale });
  const [lineFilter, setLineFilter] = useState("");
  const [availableOnly, setAvailableOnly] = useState(false);
  const [allCalculations, setAllCalculations] = useState(false);
  const [sourceId, setSourceId] = useState<string | null>(null);
  const [exportNote, setExportNote] = useState<string | null>(null);
  const statement = financialStatementForView(data, kind, periodKind);
  const selectedPeriods = new Set(statement ? visibleFinancialPeriods(statement, periodKind).map((period) => period.key) : []);
  const calculations = [...data.calculations, ...(periodKind === "annual_ttm" ? data.ttm_calculations ?? [] : [])].filter((calculation) => selectedPeriods.has(calculation.period_key) &&
    (allCalculations || (kind !== "disclosures" && metricKeys[kind].includes(calculation.key)))).slice().reverse();
  const selectedSource = data.citations.find((citation) => String(citation.n) === sourceId);
  const resolve = earningsCitationResolver(data.citations);
  const open = (id: string) => {
    if (onOpenEvidence) onOpenEvidence(id, data);
    else setSourceId(id);
  };
  const exportCsv = () => {
    if (!statement) return;
    try { downloadFinancials(data, statement, periodKind); setExportNote("CSV downloaded with exact values, units and source details."); }
    catch { setExportNote("The CSV could not be downloaded. Please retry."); }
  };
  const research = (question: string | null) => {
    if (!question || useChatStore.getState().streaming) return;
    useAppStore.getState().setTicker(data.ticker);
    useAppStore.getState().setWorkTab("ask");
    useChatStore.getState().setMobile("work");
    void useChatStore.getState().ask(question, { ticker: data.ticker });
  };
  return <>
    <div className="financials-toolbar">
      <div className="seg" role="group" aria-label="Financial statement">{(Object.keys(labels) as StatementKind[]).map((value) => <button key={value} type="button" aria-pressed={kind === value} onClick={() => setKind(value)}>{labels[value]}</button>)}
        <button type="button" aria-pressed={kind === "disclosures"} onClick={() => setKind("disclosures")}>Filing tables</button>
      </div>
      {statement && <>
        <label>Periods <select aria-label="Period view" value={periodKind} onChange={(event) => setPeriodKind(event.target.value as FinancialPeriodView)}><option value="quarter">Quarterly</option><option value="annual">Annual</option><option value="annual_ttm">Annual + TTM</option></select></label>
        <label>Amounts <select aria-label="Amount display" value={scale} onChange={(event) => setScale(event.target.value as FinancialScale)}><option value="millions">USD millions</option><option value="raw">Exact units</option></select></label>
        <button type="button" disabled={!selectedPeriods.size} onClick={exportCsv}>Export CSV</button>
      </>}
    </div>
    <div className="financials-research">
      {kind !== "disclosures" && <button type="button" disabled={streaming} title="Run the statement report blueprint using the latest available filed figures and the normal question allowance." onClick={() => research(blueprintQuestion(kind, data.ticker, null))}>Write the report</button>}
      <button type="button" disabled={streaming} onClick={() => research(`Where does ${data.ticker}'s revenue come from?`)}>Ask about mix</button>
      <button type="button" onClick={() => openCompanySection("disclosures", data.ticker)}>Historical segments & KPIs</button>
      <span className="financials-note">Reports and questions use your allowance and the latest available filing context.</span>
    </div>
    {statement && <StatementCoverageNotice value={data.statement_coverage} ticker={data.ticker} cik={data.cik} scope={statement.statement} />}
    {statement && <div className="financials-filters"><input aria-label="Filter line items" placeholder="Find a line item" value={lineFilter} onChange={(event) => setLineFilter(event.target.value)} /><label><input type="checkbox" checked={availableOnly} onChange={(event) => setAvailableOnly(event.target.checked)} /> Available rows only</label></div>}
    {statement && periodKind === "annual_ttm" && <p className="financials-note">{statement.statement === "balance" ? "The latest balance column is an as-of snapshot; balances are never added over time." : "TTM spans four contiguous quarters. EPS and weighted-average shares use only directly filed annual values matching that exact window; otherwise they are unavailable."}{!statement.periods.some((period) => period.kind === "ttm") && " The source did not supply a latest trailing column. Any available annual values are shown below."}</p>}
    {exportNote && <p role="status" className="financials-note">{exportNote}</p>}
    {statement && <StatementTable statement={statement} periodKind={periodKind} scale={scale} lineFilter={lineFilter} availableOnly={availableOnly} open={open} resolve={resolve} />}
    {statement && <details className="financials-calculations" open><summary>Calculated metrics and formulas</summary>
      <label><input type="checkbox" checked={allCalculations} onChange={(event) => setAllCalculations(event.target.checked)} /> Show all calculations</label>
      {!calculations.length ? <p className="financials-note">Calculated metrics are unavailable without the required source inputs.</p> : <div className="financials-metrics">{calculations.map((calculation) => <article key={calculation.evidence_id}>
        <span>{calculation.label}</span><small>{calculation.period_label}</small><small>{calculation.start ? `${calculation.start} to ` : "As of "}{calculation.end}</small>
        <button type="button" onClick={() => open(calculation.evidence_id)} aria-label={`Open ${calculation.label}, ${calculation.period_label} formula`}>{calculationValue(calculation)}</button>
        <code>{calculation.formula}</code>{calculation.note && <small>{calculation.note}</small>}
        {earningsMeaning(calculation, resolve).text && <details><summary>{earningsMeaning(calculation, resolve).summary ?? "Earnings basis"}</summary><p style={{ whiteSpace: "pre-line" }}>{earningsMeaning(calculation, resolve).text}</p></details>}
      </article>)}</div>}
    </details>}
    {/* The versioned source reader replaces the empty legacy-table placeholder
        when disclosures are available through the broader history endpoint. */}
    {kind === "disclosures" && !data.disclosed_tables.length && <CompanyDisclosures ticker={data.ticker} />}
    {kind === "disclosures" && data.disclosed_tables.length > 0 && <>
      <p className="financials-note">Original tables found in segment and operating-disclosure passages from the latest indexed annual and quarterly filings. Cells keep the filing’s printed text; periods and units are not guessed.</p>
      {data.disclosed_tables.map((table) => <section className="financials-disclosure" key={table.key}>
        <h2>{table.form} · Period ended {table.period_end}</h2><p className="financials-note">Filed {table.filed} · {table.accession} · Scale: {table.scale}</p>
        <button type="button" onClick={() => open(table.evidence_id)}>Open filing table source</button>
        <div className="financials-scroll" role="region" aria-label={`Filing table ${table.key}`} tabIndex={0}><table className="financials-table"><thead><tr><th scope="col">Line item</th>{table.columns.map((column, index) => <th scope="col" key={index}>{column}{table.column_periods[index] && <small>{table.column_periods[index]}</small>}</th>)}</tr></thead><tbody>{table.rows.map((row, index) => <tr key={index}><th scope="row">{row.label}</th>{row.cells.map((cell, column) => <td key={column}>{cell ?? "Unavailable"}</td>)}</tr>)}</tbody></table></div>
      </section>)}
    </>}
    {selectedSource && <aside className="financials-source" aria-label="Financial source"><button type="button" onClick={() => setSourceId(null)}>Close source</button><h2>{selectedSource.header}</h2><p>{selectedSource.snippet}</p>
      {earningsMeaning(selectedSource, resolve).text && <p style={{ whiteSpace: "pre-line" }}>{earningsMeaning(selectedSource, resolve).text}</p>}
      {selectedSource.formula && <code>{selectedSource.formula}</code>}<div>{selectedSource.inputs?.map((input) => <button key={input} type="button" onClick={() => open(input)}>Open input {input}</button>)}</div>
      <p>Exact value: {selectedSource.value ?? "Unavailable"} {selectedSource.unit} · Period ended {selectedSource.period_end}</p>
    </aside>}
    <details className="financials-notes"><summary>Coverage and data notes</summary><ul>{data.notes.map((note, index) => <li key={index}>{note}</li>)}</ul></details>
  </>;
}

export function FinancialsTab({ onOpenEvidence }: FinancialsTabProps) {
  const ticker = useAppStore((state) => state.ticker);
  const query = useFinancials(ticker);
  const data = query.data;
  return <section className="view financials-view" aria-label="Financials workspace">
    <header className="financials-header"><div><span className="financials-eyebrow">FINANCIAL STATEMENTS</span><h1>Financials <span className="mono">{ticker}</span></h1><p>{data?.ticker === ticker ? data.company : "Income, balance sheet and cash flow, with their sources."}</p></div><span className="badge">No question used</span></header>
    {query.isLoading ? <p className="financials-empty" role="status">Loading financial statements…</p> : query.isError ? <div className="financials-empty" role="alert"><h2>Financial statements unavailable</h2><p>{query.error instanceof Error ? query.error.message : "The filing data could not be loaded."}</p><button type="button" onClick={() => void query.refetch()}>Retry financials</button></div> : !data || data.ticker !== ticker ? <p className="financials-empty" role="status">Waiting for company financial data.</p> : <>
      <div className="financials-notice" role="note"><strong>{data.source}</strong><span>{data.message}</span></div>
      {data.availability === "unavailable" ? <p className="financials-empty" role="status">No structured financial statements are available for this company yet.</p> : <FinancialWorkspace key={`${data.ticker}-${data.is_synthetic}`} data={data} onOpenEvidence={onOpenEvidence} />}
    </>}
  </section>;
}

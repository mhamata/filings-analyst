import { useRef, useState } from "react";
import { useAppStore } from "../../state/store";
import { openStandaloneEvidence } from "../evidence/open";
import { downloadGrid } from "./export";
import { gridValue, type GridCell } from "./models";
import { useGrid } from "./useGrid";
import { GRID_COMPANY_LIMIT, GridCompanyPicker } from "./GridCompanyPicker";
import { useGridSelection } from "./state";
import "./grid.css";

function Cell({ cell, ticker }: { cell: GridCell; ticker: string }) {
  if (cell.status !== "available" || !cell.bundle || !cell.evidence_id) return <td className="grid-missing"><strong>Unavailable</strong><p>{cell.reason ?? "Complete source evidence is unavailable."}</p>{cell.period_end && <small>Period ended {cell.period_end}</small>}</td>;
  return <td>
    {cell.key === "net_cash_debt" && <span className="grid-position">{cell.label}</span>}
    <button type="button" className={`grid-source-value${cell.kind === "passage" ? " grid-passage" : ""}`}
      aria-label={`Open ${ticker} ${cell.label} source`}
      title={cell.value !== null && cell.value !== undefined ? `Exact value: ${cell.value} ${cell.unit ?? ""}` : "Read this exact heading source"}
      onClick={() => openStandaloneEvidence(cell.bundle!, cell.evidence_id!)}>{gridValue(cell)}</button>
    <small>{cell.kind === "derived" ? "Derived" : cell.kind === "passage" ? "Heading candidate" : "Filed fact"}{cell.unit && cell.unit !== "ratio" ? ` · ${cell.unit}` : ""}</small>
    <small>{cell.period_label}{cell.period_end ? ` · ${cell.period_start ? "Period ended" : "As of"} ${cell.period_end}` : ""}</small>
    {cell.period_start && <small>From {cell.period_start}</small>}
    {cell.prior_filing && <small>Compared with {cell.prior_filing.form}, period ended {cell.prior_filing.report_date}</small>}
    {cell.note && <p className="grid-cell-note">{cell.note}</p>}
  </td>;
}

export function GridTab() {
  const watchlist = useAppStore((state) => state.watchlist);
  const symbols = [...new Set(watchlist.map((ticker) => ticker.toUpperCase()))];
  // The original first-five preview remains the default, but any watched
  // company can now participate without changing the user's watchlist.
  const selection = useGridSelection((state) => state.selected);
  const [choosingCompanies, setChoosingCompanies] = useState(false);
  const pickerButton = useRef<HTMLButtonElement>(null);
  const tickers = symbols.filter((symbol) => (selection ?? symbols.slice(0, GRID_COMPANY_LIMIT)).includes(symbol)).slice(0, GRID_COMPANY_LIMIT);
  const query = useGrid(tickers);
  const data = query.data;
  const [notice, setNotice] = useState<string | null>(null);
  const currentData = data && data.tickers.join(",") === tickers.join(",") ? data : null;
  const exportCsv = () => {
    if (!currentData || query.isError) return;
    try { downloadGrid(currentData); setNotice("Grid downloaded with exact values, fiscal dates, formulas and source details."); }
    catch { setNotice("The grid could not be downloaded. Please retry."); }
  };
  const closePicker = () => { setChoosingCompanies(false); pickerButton.current?.focus(); };
  return <section className="view grid-view" aria-label="Verified Grid workspace">
    <header className="grid-heading"><div><span className="grid-eyebrow">WATCHLIST RESEARCH</span><h1>Verified Grid</h1><p>Four source-backed columns, with each company’s fiscal dates.</p></div>
      <button type="button" disabled={!currentData?.rows.length || query.isError || query.isLoading} onClick={exportCsv}>Export grid CSV</button></header>
    {symbols.length > 0 && <div className="grid-selection">
      <p className="grid-note">Comparing {tickers.length} of {symbols.length} watchlist companies{tickers.length ? `: ${tickers.join(", ")}` : ""}.</p>
      <button type="button" ref={pickerButton} aria-expanded={choosingCompanies} onClick={() => setChoosingCompanies(!choosingCompanies)}>Choose companies</button>
    </div>}
    {choosingCompanies && <GridCompanyPicker symbols={symbols} selected={tickers} onApply={(selected) => {
      useGridSelection.setState({ selected }); setNotice(null); closePicker();
    }} onCancel={closePicker} />}
    {notice && <p className="grid-note" role="status">{notice}</p>}
    {!tickers.length ? <p className="grid-empty" role="status">{symbols.length ? "No companies selected. Choose companies to compare their filing evidence." : "Your watchlist is empty. Add companies using the company navigator to compare their filing evidence here."}</p> : query.isLoading ?
      <p className="grid-empty" role="status">Loading watchlist filing evidence…</p> : query.isError ?
      <div className="grid-empty" role="alert"><h2>Grid unavailable</h2><p>{query.error instanceof Error ? query.error.message : "The filing evidence could not be loaded."}</p><button type="button" onClick={() => void query.refetch()}>Retry grid</button></div> : currentData ? <>
        <div className="grid-notice" role="note"><strong>{currentData.source}</strong><p>{currentData.message}</p></div>
        <div className="grid-scroll" role="region" aria-label="Watchlist comparison table" tabIndex={0}><table className="verified-grid">
          <caption>Watchlist comparison. Select an available value or heading to inspect its exact sources. Missing values are not zero.</caption>
          <thead><tr><th scope="col">Company</th>{currentData.columns.map((column) => <th scope="col" key={column.key}>{column.label}</th>)}</tr></thead>
          <tbody>{currentData.rows.map((row) => <tr key={row.ticker}><th scope="row"><span className="mono">{row.ticker}</span><small>{row.company}</small></th>
            {row.cells.map((cell) => <Cell key={cell.key} cell={cell} ticker={row.ticker} />)}</tr>)}</tbody>
        </table></div>
      </> : <p className="grid-empty" role="status">Waiting for this watchlist’s filing evidence.</p>}
  </section>;
}

import { useEffect, useId, useRef, useState } from "react";
import { openStandaloneEvidence } from "../evidence/open";
import { SourceLink } from "../documents/SourceLink";
import { calculatedValue, type CompanyDisclosuresOut, type DisclosureCell, type DisclosureTable, type DisclosureView } from "./models";
import { useCompanyDisclosures } from "./queries";
import { downloadDisclosure } from "./export";
import { DisclosureComparison } from "./DisclosureComparison";
import { comparisonTableKey } from "./comparison";
import { NarrativeMetrics } from "./NarrativeMetrics";
import { NarrativeHistory } from "./NarrativeHistory";
import { narrativeBelongsToResponse } from "./narrative";
import { disclosureScopeKey, disclosureTableChoice, emptyDisclosureNavigation, reconcileDisclosureNavigation, supportsDisclosureView, useDisclosureNavigation, type DisclosureNavigation } from "./state";
import "./company-disclosures.css";

function SourceCell({ cell, label, header, table, view }: { cell: DisclosureCell; label: string; header: string; table: DisclosureTable; view: DisclosureView }) {
  if (view !== "printed") {
    const calculation = cell[view];
    return calculation.value !== null && calculation.evidence_id ? <button type="button" className="disclosure-source" aria-label={`Open ${label} ${header} ${view} calculation`} onClick={() => openStandaloneEvidence(table.bundle, calculation.evidence_id!)}>{calculatedValue(calculation)}</button>
      : <span className="disclosure-missing" title={calculation.reason ?? "Calculation unavailable"}>Unavailable<small>{calculation.reason}</small></span>;
  }
  return <><button type="button" className="disclosure-source" aria-label={`Open ${label} ${header} disclosure source`} onClick={() => openStandaloneEvidence(table.bundle, cell.evidence_id)}>{cell.printed?.trim() || "Blank"}</button>
    {cell.reason ? <details className="disclosure-cell-note"><summary>As printed only</summary><p>{cell.reason}</p></details> : <small>{cell.value !== null ? `${new Intl.NumberFormat("en-US", { maximumFractionDigits: 20 }).format(cell.value)} ${cell.unit}${cell.period_kind === "instant" ? " · at period end" : ""}` : ""}</small>}</>;
}

function TableView({ table, data, view, setView }: { table: DisclosureTable; data: CompanyDisclosuresOut; view: DisclosureView; setView: (view: DisclosureView) => void }) {
  const [exportNote, setExportNote] = useState<string | null>(null);
  const exportTable = () => {
    try { downloadDisclosure(data, table); setExportNote("CSV downloaded with this filing's printed table, values and source records."); }
    catch { setExportNote("The table CSV could not be downloaded. Please retry."); }
  };
  const supported = (kind: "share" | "growth") => supportsDisclosureView(table, kind);
  const safeView = view === "printed" || supported(view) ? view : "printed";
  return <article className="disclosure-detail"><header><h3>{table.title}</h3><p>{table.filing.form} · Filed {table.filing.filing_date} · Filing report date {table.filing.report_date ?? "unavailable"}</p>
    <p className="disclosure-accession">Accession {table.filing.accession} · {table.filing.filename}</p>
    <div className="disclosure-source-actions"><button type="button" className="disclosure-source" onClick={() => openStandaloneEvidence(table.bundle, table.evidence_id)}>Open table and filing context</button><SourceLink url={table.filing.source_url} /><button type="button" onClick={exportTable}>Export table CSV</button></div></header>
    {exportNote && <p role="status">{exportNote}</p>}
    <div className="disclosure-controls" role="group" aria-label="Disclosure values"><button type="button" aria-pressed={safeView === "printed"} onClick={() => setView("printed")}>As reported</button>
      {supported("share") && <button type="button" aria-pressed={safeView === "share"} onClick={() => setView("share")}>Share of reported total</button>}
      {supported("growth") && <button type="button" aria-pressed={safeView === "growth"} onClick={() => setView("growth")}>Year over year</button>}</div>
    {!supported("share") && <p className="disclosure-method">Share is unavailable without an explicit compatible revenue total in this table.</p>}
    {!supported("growth") && <p className="disclosure-method">Growth is unavailable without compatible dated prior-year columns and units.</p>}
    {table.unit_text && <p className="disclosure-unit">Printed unit context: {table.unit_text}</p>}
    {!table.layout_verified ? <div className="disclosure-context"><p role="note">Column alignment is ambiguous in this excerpt. The original printed table is shown below; normalized comparisons are unavailable.</p><pre className="disclosure-raw" tabIndex={0}>{table.raw_text}</pre>{table.rows.filter((row) => row.definition).map((row, index) => <details key={`${row.label}-${index}`}><summary>{row.label} · issuer's definition</summary><p>{row.definition}</p>{row.definition_evidence_id && <button type="button" className="disclosure-source" onClick={() => openStandaloneEvidence(table.bundle, row.definition_evidence_id!)}>Open {row.label} definition source</button>}</details>)}</div> : <div className="disclosure-scroll" role="region" aria-label={`${table.title} historical table`} tabIndex={0}><table><caption>Historical columns as reported in this filing version. Select a cell to inspect its source{safeView === "growth" ? "; percentage metrics change in percentage points" : ""}.</caption>
      <thead><tr><th scope="col">Issuer's row label</th>{table.periods.map((period, index) => <th scope="col" key={`${period.header}-${index}`}>{period.header}<small>{period.end ? `${period.kind === "instant" ? "As of" : "Ended"} ${period.end}${period.months ? ` · ${period.months} months` : ""}` : "Exact date unavailable"}</small></th>)}</tr></thead>
      <tbody>{table.rows.map((row, rowIndex) => <tr key={`${row.label}-${rowIndex}`}><th scope="row">{row.label}{row.definition && <details className="disclosure-definition"><summary>Issuer's definition</summary><p>{row.definition}</p>{row.definition_evidence_id && <button type="button" className="disclosure-source" onClick={() => openStandaloneEvidence(table.bundle, row.definition_evidence_id!)}>Open {row.label} definition source</button>}</details>}</th>
        {row.cells.map((cell, index) => <td key={index}><SourceCell cell={cell} label={row.label} header={table.periods[index]?.header ?? `Column ${index + 1}`} table={table} view={safeView} /></td>)}</tr>)}</tbody>
    </table></div>}<details className="disclosure-context"><summary>Printed heading and comparison notes</summary><pre>{table.context || "No complete heading was available in these passages."}</pre><ul>{table.notes.map((note) => <li key={note}>{note}</li>)}</ul></details>
  </article>;
}

function DisclosuresView({ data }: { data: CompanyDisclosuresOut }) {
  const id = useId();
  // This component unmounts when its source opens in the same side pane.
  // Keep only checked view/source identities in bounded company/mode state.
  const scope = disclosureScopeKey(data);
  const stored = useDisclosureNavigation((state) => state.views[scope] ?? emptyDisclosureNavigation);
  const navigation = reconcileDisclosureNavigation(data, stored);
  const { accession, category, mode } = navigation;
  const update = (patch: Partial<DisclosureNavigation>) => useDisclosureNavigation.getState().save(scope,
    reconcileDisclosureNavigation(data, { ...navigation, notice: null, ...patch }));
  useEffect(() => { if (navigation !== stored) useDisclosureNavigation.getState().save(scope, navigation); }, [scope, navigation, stored]);
  const [originalFocus, setOriginalFocus] = useState(0);
  const original = useRef<HTMLDivElement>(null);
  useEffect(() => { if (originalFocus > 0 && mode === "original") original.current?.focus(); }, [originalFocus, mode]);
  const openOriginal = (selected: DisclosureTable) => {
    update({ accession: selected.filing.accession, category: "all", table: disclosureTableChoice(selected), mode: "original", needsTableChoice: false, valueView: "printed" });
    setOriginalFocus((value) => value + 1);
  };
  const version = data.versions.find((entry) => entry.accession === accession);
  const candidates = data.tables.filter((table) => table.filing.accession === version?.accession && (category === "all" || table.category === category));
  const table = candidates.find((candidate) => comparisonTableKey(candidate) === navigation.table?.key);
  const metrics = (data.narrative_metrics ?? []).filter((metric) => narrativeBelongsToResponse(data, metric)
    && metric.filing.accession === version?.accession && category !== "segments");
  return <><div className="disclosure-notice" role="note"><strong>{data.source}</strong><p>{data.message}</p><small>{data.versions.length} filing versions inspected · {data.tables.length} table candidates{data.narrative_metrics?.length ? ` · ${data.narrative_metrics.length} metrics from filing text` : ""} · {data.coverage === "synthetic" ? "Synthetic fixtures" : "Partial indexed-passage coverage"}</small></div>
    {navigation.notice && <p className="source-note" role="status">{navigation.notice}</p>}
    <div className="disclosure-controls" role="group" aria-label="Disclosure workspace view"><button type="button" aria-pressed={mode === "original"} onClick={() => update({ mode: "original" })}>Reported disclosures</button><button type="button" aria-pressed={mode === "comparison"} onClick={() => update({ mode: "comparison" })}>Compare filing versions</button></div>
    {mode === "comparison" ? <><NarrativeHistory data={data} /><DisclosureComparison data={data} selected={navigation.selectedTables.map((choice) => choice.key)} onSelection={(keys) => update({ selectedTables: keys.flatMap((key) => {
      const selected = data.tables.find((candidate) => comparisonTableKey(candidate) === key); return selected ? [disclosureTableChoice(selected)] : [];
    }) })} onOpenOriginal={openOriginal} /></> : <div ref={original} tabIndex={-1}>
    {data.versions.length > 0 && <div className="disclosure-selectors"><label htmlFor={`${id}-version`}>Filing version<select id={`${id}-version`} value={version?.accession ?? ""} onChange={(event) => update({ accession: event.target.value, table: null, needsTableChoice: false, valueView: "printed" })}>{!version && <option value="" disabled>Choose a filing version</option>}{data.versions.map((entry) => <option key={entry.accession} value={entry.accession}>{entry.form} · filed {entry.filing_date} · {entry.tables} table{entry.tables === 1 ? "" : "s"}{entry.narrative_metrics ? ` · ${entry.narrative_metrics} metric${entry.narrative_metrics === 1 ? "" : "s"} from text` : ""} · {entry.accession}</option>)}</select></label>
      <label htmlFor={`${id}-category`}>Disclosure type<select id={`${id}-category`} value={category} onChange={(event) => update({ category: event.target.value as DisclosureNavigation["category"], table: null, needsTableChoice: false, valueView: "printed" })}><option value="all">All disclosures</option><option value="segments">Segments and geography</option><option value="operating_metrics">Operating metrics</option></select></label>
      {candidates.length > 0 && <label htmlFor={`${id}-table`}>Table<select id={`${id}-table`} value={table?.id ?? ""} onChange={(event) => {
        const selected = candidates.find((candidate) => candidate.id === event.target.value);
        if (selected) update({ table: disclosureTableChoice(selected), needsTableChoice: false, valueView: "printed" });
      }}>{!table && <option value="" disabled>Choose a table</option>}{candidates.map((entry, index) => <option key={entry.id} value={entry.id}>{index + 1}. {entry.title} · {entry.rows.length} rows</option>)}</select></label>}</div>}
    <NarrativeMetrics key={JSON.stringify([accession, metrics.map((metric) => [metric.id, metric.evidence_id])])} data={data} metrics={metrics} />
    {table ? <TableView key={navigation.table!.key} table={table} data={data} view={navigation.valueView} setView={(valueView) => update({ valueView })} /> : metrics.length ? null : <p role="status">{navigation.needsTableChoice ? "Choose an available filing and table above." : version?.tables === 0 ? version.message : "No matching disclosure table was found in these bounded source passages."}</p>}
    </div>}
    <details className="disclosure-context"><summary>Coverage and methods</summary><ul>{data.notes.map((note) => <li key={note}>{note}</li>)}</ul></details></>;
}

export function CompanyDisclosures({ ticker }: { ticker: string }) {
  const query = useCompanyDisclosures(ticker);
  const data = query.data?.ticker === ticker ? query.data : null;
  return <section className="company-disclosures" aria-label={`${ticker} historical segments and operating metrics`}>
    {query.isLoading ? <p role="status">Loading disclosed filing history…</p> : query.isError || data?.availability === "unavailable" ? <div role="alert"><p>{query.error instanceof Error ? query.error.message : data?.message || "Filing disclosures are unavailable."}</p><button type="button" onClick={() => void query.refetch()}>Retry disclosures</button></div> : data ? <DisclosuresView key={`${ticker}-${data.is_synthetic}`} data={data} /> : <p role="status">Waiting for this company's filing sources.</p>}
  </section>;
}

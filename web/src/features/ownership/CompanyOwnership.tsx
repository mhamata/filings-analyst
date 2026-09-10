import { useEffect, useRef, useState } from "react";
import { openStandaloneEvidence } from "../evidence/open";
import { SourceLink } from "../documents/SourceLink";
import { openDocument } from "../documents/state";
import { ownershipBundle, ownershipValue, type DisclosedHolder, type OwnershipDisclosure, type OwnershipOut } from "./models";
import { DisclosedHolders } from "./DisclosedHolders";
import { useOwnership } from "./useOwnership";
import "./ownership.css";

function Disclosure({ disclosure, ticker, synthetic, selected }: { disclosure: OwnershipDisclosure; ticker: string; synthetic: boolean; selected: DisclosedHolder | null }) {
  const root = useRef<HTMLDetailsElement>(null);
  const selectedRow = selected?.disclosure_id === disclosure.id ? selected.row_index : null;
  useEffect(() => {
    if (selectedRow === null || !root.current) return;
    root.current.open = true;
    const row = root.current.querySelector<HTMLElement>(`[data-source-row="${selectedRow}"]`);
    row?.focus({ preventScroll: true }); row?.scrollIntoView?.({ block: "nearest" });
  }, [selected, selectedRow]);
  return <details ref={root} className="ownership-disclosure"><summary>{disclosure.title}<small>{synthetic ? "Synthetic filing example" : disclosure.form} · {synthetic ? "dated" : "filed"} {disclosure.filed}</small></summary>
    <p className="ownership-observation">{disclosure.as_of_text}</p>
    <p className="ownership-qualification">Holder-specific observation dates and share-class qualifications can differ. Read the context and footnotes with the table.</p>
    <div className="ownership-source-actions"><SourceLink url={disclosure.source_url} />
      {disclosure.can_read && <button type="button" onClick={() => openDocument({ ticker, accession: disclosure.accession, form: disclosure.form })}>Read exact {disclosure.form}</button>}
    </div>
    <details className="ownership-context"><summary>Source context excerpt</summary><p>{disclosure.context || "No surrounding context extracted; consult the original filing."}</p></details>
    {disclosure.limited && <p role="note">This table exceeds the display limits. Some rows are omitted; consult the complete original source.</p>}
    <div className="ownership-table-scroll" tabIndex={0} role="region" aria-label={`${disclosure.title} source table`}>
      <table className="ownership-source-table"><caption>{disclosure.title} · cells and column spans as printed</caption><tbody>
        {disclosure.rows.map((row, rowIndex) => <tr key={rowIndex} data-source-row={rowIndex} tabIndex={selectedRow === rowIndex ? -1 : undefined} className={selectedRow === rowIndex ? "ownership-selected-row" : undefined}>{row.map((cell, columnIndex) => {
          const Cell = disclosure.header_cells[rowIndex]?.[columnIndex] ? "th" : "td";
          return <Cell key={columnIndex} colSpan={disclosure.colspans[rowIndex]?.[columnIndex] ?? 1} rowSpan={disclosure.rowspans[rowIndex]?.[columnIndex] ?? 1}>{cell}</Cell>;
        })}</tr>)}
      </tbody></table>
    </div>
    <details className="ownership-context"><summary>Source footnotes and following text excerpt</summary><p>{disclosure.footnotes || "No following text extracted; consult the original filing."}</p></details>
    <small>{synthetic ? "Fixed synthetic example reference" : "Source retrieved"}: {disclosure.source_fetched_at} · {disclosure.accession}. {synthetic ? "No SEC or indexed document is represented by this example." : "Excerpts can end before the complete source text."}</small>
  </details>;
}

function OwnershipContent({ data }: { data: OwnershipOut }) {
  const bundle = ownershipBundle(data);
  const [selected, setSelected] = useState<DisclosedHolder | null>(null);
  return <><div className="ownership-source-notice" role="note"><strong>{data.source}</strong><p>{data.message}</p></div>
    <div className="ownership-metrics">{data.metrics.map((metric) => <article key={metric.id}>
      <h3>{metric.label}</h3>
      {metric.evidence_id && data.citations.some((citation) => String(citation.n) === metric.evidence_id) && (metric.value !== null || metric.display_value !== null)
        ? <button type="button" className="ownership-figure" aria-label={`Open ${metric.label} source`} title={metric.value === null ? undefined : `${metric.value} ${metric.unit}`}
            onClick={() => openStandaloneEvidence(bundle, metric.evidence_id!)}>{ownershipValue(metric)}</button>
        : <strong className="ownership-figure">{ownershipValue(metric)}</strong>}
      {metric.period_label && <small>{metric.period_label}</small>}
      {metric.period_end && !metric.period_label?.includes(metric.period_end) && <small>Period ended {metric.period_end}</small>}
      {metric.reason && <p>{metric.reason}</p>}
    </article>)}</div>
    {data.notes.length > 0 && <ul className="ownership-source-notes">{data.notes.map((note) => <li key={note}>{note}</li>)}</ul>}
    <DisclosedHolders data={data} openRow={(holder) => setSelected({ ...holder })} />
    {data.disclosures.map((disclosure) => <Disclosure key={disclosure.id} disclosure={disclosure} ticker={data.ticker} synthetic={data.is_synthetic} selected={selected} />)}
    <p className="ownership-check-time">{data.is_synthetic ? "Fixed synthetic reference" : "Sources checked"}: {data.checked_at}. {data.is_synthetic ? "All figures, holder names and source dates are fictional examples." : "Cash-return totals use filed fiscal periods; ownership and authorization amounts retain their separate observation dates."}</p>
  </>;
}

export function CompanyOwnership({ ticker }: { ticker: string }) {
  const query = useOwnership(ticker);
  const data = query.data?.ticker === ticker ? query.data : null;
  return <section className="company-ownership" aria-label={`${ticker} ownership and capital returns`}>
    <h2>Ownership & capital returns</h2>
    {query.isLoading ? <p role="status">Loading filed ownership and capital returns…</p> : query.isError ? <div role="alert"><p>{query.error instanceof Error ? query.error.message : "Ownership sources are unavailable."}</p><button type="button" onClick={() => void query.refetch()}>Retry ownership sources</button></div>
      : data ? <OwnershipContent key={`${data.ticker}-${data.is_synthetic}`} data={data} /> : <p role="status">Waiting for the selected company's sources.</p>}
  </section>;
}

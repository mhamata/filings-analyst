import { useState } from "react";
import type { ChangeHeading, ChangesOut } from "../changes/models";
import { useWorkspaceQuery } from "../documents/queries";
import { SourceLink, safeSourceUrl } from "../documents/SourceLink";
import { openDocument } from "../documents/state";
import "./calendar-context.css";

function validFiling(filing: ChangesOut["latest"], ticker: string, synthetic: boolean): boolean {
  return Boolean(filing && filing.ticker === ticker && filing.form === "10-K" && filing.accession
    && Number.isInteger(filing.document_id) && filing.document_id > 0
    && filing.report_date && Number.isFinite(Date.parse(filing.report_date))
    && Number.isFinite(Date.parse(filing.filing_date)) && filing.filing_date >= filing.report_date
    && (synthetic || safeSourceUrl(filing.source_url)));
}

// Counts are only useful when every added candidate belongs to the named pair.
// A missing or inconsistent source response must not become a reassuring zero.
export function addedHeadingContext(data: ChangesOut, ticker: string, synthetic: boolean): ChangeHeading[] | null {
  if (data.ticker !== ticker || data.is_synthetic !== synthetic || data.availability === "unavailable"
    || !data.comparison_available || !data.counts || data.form !== "10-K" || data.item !== "1A"
    || !validFiling(data.latest, ticker, synthetic) || !validFiling(data.prior, ticker, synthetic)
    || data.latest!.accession === data.prior!.accession || data.latest!.report_date! <= data.prior!.report_date!
    || !Number.isInteger(data.counts.added) || data.counts.added < 0 || data.counts.added > 800) return null;
  const added = data.rows.filter((row) => row.status === "added");
  if (added.length !== data.counts.added || new Set(added.map((row) => row.id)).size !== added.length
    || added.some((row) => !row.latest || row.prior || row.latest.accession !== data.latest!.accession
      || row.latest.document_id !== data.latest!.document_id || row.latest.item !== "1A"
      || !Number.isInteger(row.latest.chunk_id) || row.latest.chunk_id <= 0 || !row.latest.text.trim()
      || (!synthetic && safeSourceUrl(row.latest.source_url) !== safeSourceUrl(data.latest!.source_url)))) return null;
  return added.map((row) => row.latest!);
}

function FilingSources({ data, synthetic }: { data: ChangesOut; synthetic: boolean }) {
  return <div className="calendar-risk-pair">{(["latest", "prior"] as const).map((side) => {
    const filing = data[side];
    if (!filing || !validFiling(filing, data.ticker, synthetic)) return null;
    return <section key={side} aria-label={`${side} risk comparison filing`}>
      <strong>{side === "latest" ? "Latest" : "Prior"} 10-K · period ended {filing.report_date}</strong>
      <p>Filed {filing.filing_date} · {filing.accession}</p>
      <div className="calendar-actions"><button type="button" onClick={() => openDocument({ ticker: data.ticker,
        accession: filing.accession, documentId: filing.document_id, form: "10-K", item: "1A" })}>Read {side} Item 1A</button><SourceLink url={filing.source_url} /></div>
    </section>;
  })}</div>;
}

function RiskComparison({ ticker, synthetic }: { ticker: string; synthetic: boolean }) {
  const query = useWorkspaceQuery<ChangesOut>(`/api/companies/${encodeURIComponent(ticker)}/changes`);
  const retry = <button type="button" onClick={() => void query.refetch()}>Retry risk-heading context</button>;
  if (query.isLoading) return <p role="status">Comparing indexed annual risk headings…</p>;
  if (query.isError || query.data?.availability === "unavailable") return <div role="alert"><p>{query.error?.message ?? query.data?.message ?? "Risk-heading sources are unavailable."}</p>{retry}</div>;
  const data = query.data;
  if (!data || data.ticker !== ticker || data.is_synthetic !== synthetic) return <div role="alert"><p>Matching company and data-mode sources are unavailable.</p>{retry}</div>;
  const added = addedHeadingContext(data, ticker, synthetic);
  return <div className="calendar-risk-context">
    <p><strong>{data.source}</strong> · Compared annual filings, separate from the scheduled earnings event.</p>
    <p>Wording matches do not prove that business risks appeared or disappeared.</p>
    {!data.comparison_available ? <p role="status">Added-heading count unavailable. {data.message}</p>
      : added === null ? <div role="alert"><p>Added-heading count unavailable: the candidate sources do not match this filing comparison.</p>{retry}</div>
      : <><p className="calendar-risk-count"><strong>Added heading wording: {added.length} {added.length === 1 ? "candidate" : "candidates"}</strong></p>
        {!added.length ? <p>No added heading candidates were detected in this comparison. This does not establish that no new risks exist.</p>
          : <ul>{added.slice(0, 5).map((heading) => <li key={`${heading.chunk_id}-${heading.text}`}><p>{heading.text}</p><button type="button" onClick={() => openDocument({ ticker,
            accession: heading.accession, documentId: heading.document_id, chunkId: heading.chunk_id, form: "10-K", item: "1A" })}>Read heading source</button></li>)}</ul>}
        {added.length > 5 && <p>Showing the first 5 of {added.length} added candidates. Read the latest Item 1A for the surrounding source text.</p>}
      </>}
    <FilingSources data={data} synthetic={synthetic} />
    <details><summary>Comparison coverage & method</summary><p>{data.message}</p><p>{data.method}</p></details>
  </div>;
}

export function CalendarRiskContext({ ticker, synthetic }: { ticker: string; synthetic: boolean }) {
  const [expanded, setExpanded] = useState(false);
  return <details className="calendar-context-details" onToggle={(event) => setExpanded(event.currentTarget.open)}>
    <summary>Added risk-heading wording</summary>
    {expanded && <RiskComparison key={`${ticker}-${synthetic}`} ticker={ticker} synthetic={synthetic} />}
  </details>;
}

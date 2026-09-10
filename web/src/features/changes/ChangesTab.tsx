import { useAppStore } from "../../state/store";
import { useChatStore } from "../../state/chat";
import { openDocument } from "../documents/state";
import { askFilings } from "../documents/FilingQuestions";
import { changeLabels, type ChangeHeading, type ChangeRow, type ChangesOut, type ChangeStatus } from "./models";
import { useChangesView } from "./state";
import { useChanges } from "./useChanges";
import { changeQuestion, type ComparisonFilings } from "./questions";
import "./changes.css";

function SourceHeading({ heading, ticker, side }: { heading: ChangeHeading; ticker: string; side: "Latest" | "Selected" | "Prior" }) {
  return <div className="change-passage">
    <span className="change-side">{side} filing</span>
    <p>{heading.text}</p>
    <button type="button" onClick={() => openDocument({ ticker, accession: heading.accession,
      documentId: heading.document_id, item: heading.item, chunkId: heading.chunk_id })}>
      Read {side.toLowerCase()} source
    </button>
  </div>;
}

export function ChangeCard({ row, ticker, filings, latestLabel = "Latest" }: { row: ChangeRow; ticker: string; filings: ComparisonFilings | null; latestLabel?: "Latest" | "Selected" }) {
  const streaming = useChatStore((state) => state.streaming);
  const supported = useChatStore((state) => state.filingScopeSupported);
  const question = changeQuestion(ticker, row, filings, latestLabel);
  return <article className={`change-card change-${row.status}`} aria-label={changeLabels[row.status]}>
    <header><h3>{changeLabels[row.status]}</h3>{row.similarity !== null && row.similarity !== undefined &&
      <span className="change-overlap">{Math.round(row.similarity * 100)}% word overlap</span>}</header>
    <div className={`change-passages${row.prior && row.latest ? " change-pair" : ""}`}>
      {row.prior && <SourceHeading heading={row.prior} ticker={ticker} side="Prior" />}
      {row.latest && <SourceHeading heading={row.latest} ticker={ticker} side={latestLabel} />}
    </div>
    <div className="document-controls"><button type="button" disabled={streaming || !supported || !question} onClick={() => {
      if (question && filings) askFilings({ ticker, accessions: [filings.prior, filings.latest] }, question);
    }}>Ask about this wording</button></div>
    <p className="source-note">{!question ? "The two source filings could not be confirmed for this row." : !supported ? "Selected-filing questions require the updated server." : streaming ? "Available when the current answer finishes." : "Uses this wording and both exact filings, with the normal question allowance."}</p>
  </article>;
}

function FilingPair({ data }: { data: ChangesOut }) {
  return <div className="changes-filings">{(["prior", "latest"] as const).map((side) => {
    const filing = data[side];
    if (!filing) return null;
    return <section key={side} aria-label={`${side === "prior" ? "Prior" : "Latest"} comparison filing`}>
      <h2>{side === "prior" ? "Prior" : "Latest"} 10-K</h2>
      <p>Period ended <strong>{filing.report_date ?? "Unavailable"}</strong></p>
      <small>Filed {filing.filing_date} · <span className="mono">{filing.accession}</span></small>
      <button type="button" onClick={() => openDocument({ ticker: data.ticker, accession: filing.accession,
        documentId: filing.document_id, item: "1A" })}>Read {side} Item 1A</button>
    </section>;
  })}</div>;
}

function Comparison({ data }: { data: ChangesOut }) {
  const { showUnchanged, text } = useChangesView();
  const streaming = useChatStore((state) => state.streaming);
  const filingScopeSupported = useChatStore((state) => state.filingScopeSupported);
  const normalizedFilter = text.trim().toLowerCase();
  const visibleRows = data.rows.filter((row) => (showUnchanged || row.status !== "unchanged") &&
    (!normalizedFilter || `${row.latest?.text ?? ""} ${row.prior?.text ?? ""}`.toLowerCase().includes(normalizedFilter)));
  const askSummary = () => {
    // Use the standard answer path, including its normal allowance and key checks.
    useAppStore.getState().setTicker(data.ticker);
    useAppStore.getState().setWorkTab("ask");
    useChatStore.getState().setMobile("work");
    void useChatStore.getState().ask(`What changed in ${data.ticker}'s risk factors between its two latest 10-Ks? ` +
      `The comparison shows periods ended ${data.prior?.report_date} (${data.prior?.accession}) and ${data.latest?.report_date} (${data.latest?.accession}).`,
      { ticker: data.ticker, filingScope: { ticker: data.ticker, accessions: [data.prior!.accession, data.latest!.accession] } });
  };
  return <>
    <dl className="changes-counts" aria-label="Extracted heading counts">{(Object.keys(changeLabels) as ChangeStatus[]).map((status) =>
      <div key={status} className={`count-${status}`}><dt>{changeLabels[status]}</dt><dd>{data.counts?.[status] ?? "Unavailable"}</dd></div>)}</dl>
    <p className="changes-note">{data.counts?.latest_headings} heading candidates in the latest filing; {data.counts?.prior_headings} in the prior filing. These counts describe wording matches, not the number of business risks.</p>
    <div className="changes-tools">
      <label className="changes-filter">Find wording<input aria-label="Filter changed wording" value={text}
        placeholder="Search both filings’ headings" onChange={(event) => useChangesView.setState({ text: event.target.value })} /></label>
      <label className="changes-toggle"><input type="checkbox" checked={showUnchanged}
        onChange={(event) => useChangesView.setState({ showUnchanged: event.target.checked })} /> Show similar / unchanged</label>
    </div>
    <div className="changes-summary"><button type="button" disabled={streaming || !filingScopeSupported} onClick={askSummary}>Ask for a verified summary</button>
      <span>{!filingScopeSupported ? "Selected-filing summaries require the updated server." : streaming ? "Available when the current answer finishes." : "Uses the normal question allowance and these exact filing IDs."}</span></div>
    <p className="changes-note" role="status">Showing {visibleRows.length} of {data.rows.length} heading comparisons.</p>
    {!visibleRows.length ? <p className="changes-empty" role="status">{normalizedFilter ? "No headings match this wording filter." : "No added, removed or reworded headings were detected. Show similar / unchanged to inspect the matched wording."}</p> :
      <div className="changes-list">{visibleRows.map((row) => <ChangeCard key={row.id} row={row} ticker={data.ticker}
        filings={data.prior && data.latest ? { prior: data.prior.accession, latest: data.latest.accession } : null} />)}</div>}
  </>;
}

export function ChangesTab() {
  const ticker = useAppStore((state) => state.ticker);
  const query = useChanges(ticker);
  const data = query.data;
  return <section className="view changes-view" aria-label="Filing changes">
    <header className="changes-header"><div><span className="changes-eyebrow">FILING COMPARISON</span><h1>Changes <span className="mono">{ticker}</span></h1>
      <p>Risk factors · Item 1A · Two latest indexed 10-K fiscal periods</p></div><span className="badge">Browsing uses no question</span></header>
    {query.isLoading ? <p className="changes-empty" role="status">Comparing filing headings…</p> : query.isError ?
      <div className="changes-empty" role="alert"><h2>Filing comparison unavailable</h2><p>{query.error instanceof Error ? query.error.message : "The indexed filing data could not be loaded."}</p>
        <button type="button" onClick={() => void query.refetch()}>Retry comparison</button></div> : !data || data.ticker !== ticker ?
      <p className="changes-empty" role="status">Waiting for this company’s filing comparison.</p> : <>
        <div className="changes-notice" role="note"><strong>{data.source}</strong><p>{data.message}</p></div>
        <FilingPair data={data} />
        <p className="changes-method">{data.method}</p>
        {data.comparison_available ? <Comparison data={data} /> : <p className="changes-empty" role="status">No comparison counts are available for this company.</p>}
      </>}
  </section>;
}

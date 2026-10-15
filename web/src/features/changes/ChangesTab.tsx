import { useAppStore } from "../../state/store";
import { useChatStore } from "../../state/chat";
import { openDocument } from "../documents/state";
import { askFilings } from "../documents/FilingQuestions";
import {
  CHANGE_SCOPES, changeLabels, matchesScope, notRepeatedNote, rowLabels, sectionName, sectionOf,
  type ChangeHeading, type ChangeRow, type ChangeScopeId, type ChangesOut, type ChangeStatus,
} from "./models";
import { useChangesView } from "./state";
import { useChanges } from "./useChanges";
import { changeQuestion, type ComparisonFilings } from "./questions";
import "./changes.css";

/** Choose which comparison to read. Options are limited to the scopes valid for
 *  the caller (the reader offers only those its open filing's form supports). */
export function ChangeScopePicker({ value, options, onChange, name }: { value: ChangeScopeId; options: readonly ChangeScopeId[]; onChange: (scope: ChangeScopeId) => void; name: string }) {
  return <fieldset className="changes-scope">
    <legend>Comparison scope</legend>
    {options.map((id) => <label key={id}><input type="radio" name={name} value={id} checked={value === id}
      onChange={() => onChange(id)} /> {CHANGE_SCOPES[id].label}</label>)}
  </fieldset>;
}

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

export function ChangeCard({ row, ticker, filings, latestLabel = "Latest", labels = changeLabels, scope }: {
  row: ChangeRow; ticker: string; filings: ComparisonFilings | null; latestLabel?: "Latest" | "Selected";
  labels?: Record<ChangeStatus, string>; scope?: ChangeScopeId;
}) {
  const streaming = useChatStore((state) => state.streaming);
  const supported = useChatStore((state) => state.filingScopeSupported);
  const label = labels[row.status];
  const question = changeQuestion(ticker, row, filings, latestLabel, { scope, label });
  return <article className={`change-card change-${row.status}`} aria-label={label}>
    <header><h3>{label}</h3>{row.similarity !== null && row.similarity !== undefined &&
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

/** "Read prior Item 1A", or with the form when a 10-Q's base may be either
 *  form: "Read prior 10-K Item 1A", "Read latest 10-Q Part II Item 1A". */
export function readSectionLabel(side: string, scope: ChangeScopeId, form: string): string {
  const prefix = CHANGE_SCOPES[scope].form === "10-Q" ? `${form} ` : "";
  return `Read ${side} ${prefix}${sectionName(sectionOf(scope, form))}`;
}

function FilingPair({ data, scope }: { data: ChangesOut; scope: ChangeScopeId }) {
  return <div className="changes-filings">{(["prior", "latest"] as const).map((side) => {
    const filing = data[side];
    if (!filing) return null;
    const title = side === "prior" ? "Prior" : "Latest";
    return <section key={side} aria-label={`${title} comparison filing`}>
      <h2>{title} {filing.form}</h2>
      <p>Period ended <strong>{filing.report_date ?? "Unavailable"}</strong></p>
      <small>Filed {filing.filing_date} · <span className="mono">{filing.accession}</span></small>
      <button type="button" onClick={() => openDocument({ ticker: data.ticker, accession: filing.accession,
        documentId: filing.document_id, item: sectionOf(scope, filing.form) })}>{readSectionLabel(side, scope, filing.form)}</button>
    </section>;
  })}</div>;
}

/** The standard Ask question for a verified summary of this comparison. */
export function summaryQuestion(data: ChangesOut, scope: ChangeScopeId): string {
  const subject = data.form === "10-Q"
    ? `What changed in ${data.ticker}'s risk factors between its latest 10-Q and its previous ${data.prior?.form ?? "periodic report"} risk-factor disclosure? `
    : `What changed in ${data.ticker}'s ${CHANGE_SCOPES[scope].subject} between its two latest 10-Ks? `;
  return subject + `The comparison shows periods ended ${data.prior?.report_date} (${data.prior?.accession}) and ${data.latest?.report_date} (${data.latest?.accession}).`;
}

function Comparison({ data, scope }: { data: ChangesOut; scope: ChangeScopeId }) {
  const { showUnchanged, text } = useChangesView();
  const streaming = useChatStore((state) => state.streaming);
  const filingScopeSupported = useChatStore((state) => state.filingScopeSupported);
  const wording = CHANGE_SCOPES[scope];
  const labels = rowLabels(data);
  const relabelled = notRepeatedNote(data);
  const normalizedFilter = text.trim().toLowerCase();
  const visibleRows = data.rows.filter((row) => (showUnchanged || row.status !== "unchanged") &&
    (!normalizedFilter || `${row.latest?.text ?? ""} ${row.prior?.text ?? ""}`.toLowerCase().includes(normalizedFilter)));
  const askSummary = () => {
    // Use the standard answer path, including its normal allowance and key checks.
    useAppStore.getState().setTicker(data.ticker);
    useAppStore.getState().setWorkTab("ask");
    useChatStore.getState().setMobile("work");
    void useChatStore.getState().ask(summaryQuestion(data, scope),
      { ticker: data.ticker, filingScope: { ticker: data.ticker, accessions: [data.prior!.accession, data.latest!.accession] } });
  };
  return <>
    <dl className="changes-counts" aria-label={`Extracted ${wording.unit} counts`}>{(Object.keys(changeLabels) as ChangeStatus[]).map((status) =>
      <div key={status} className={`count-${status}`}><dt>{labels[status]}</dt><dd>{data.counts?.[status] ?? "Unavailable"}</dd></div>)}</dl>
    <p className="changes-note">{data.counts?.latest_headings} {wording.candidates} in the latest filing; {data.counts?.prior_headings} in the prior filing. {wording.countsCaveat}</p>
    {relabelled && <p className="changes-note changes-relabel">{relabelled}</p>}
    <div className="changes-tools">
      <label className="changes-filter">Find wording<input aria-label="Filter changed wording" value={text}
        placeholder={`Search both filings’ ${wording.units}`} onChange={(event) => useChangesView.setState({ text: event.target.value })} /></label>
      <label className="changes-toggle"><input type="checkbox" checked={showUnchanged}
        onChange={(event) => useChangesView.setState({ showUnchanged: event.target.checked })} /> Show similar / unchanged</label>
    </div>
    <div className="changes-summary"><button type="button" disabled={streaming || !filingScopeSupported} onClick={askSummary}>Ask for a verified summary</button>
      <span>{!filingScopeSupported ? "Selected-filing summaries require the updated server." : streaming ? "Available when the current answer finishes." : "Uses the normal question allowance and these exact filing IDs."}</span></div>
    <p className="changes-note" role="status">Showing {visibleRows.length} of {data.rows.length} {wording.unit} comparisons.</p>
    {!visibleRows.length ? <p className="changes-empty" role="status">{normalizedFilter ? `No ${wording.units} match this wording filter.` : `No added, removed or reworded ${wording.units} were detected. Show similar / unchanged to inspect the matched wording.`}</p> :
      <div className="changes-list">{visibleRows.map((row) => <ChangeCard key={row.id} row={row} ticker={data.ticker} labels={labels} scope={scope}
        filings={data.prior && data.latest ? { prior: data.prior.accession, latest: data.latest.accession } : null} />)}</div>}
  </>;
}

const TAB_SCOPES: readonly ChangeScopeId[] = ["10-K-1A", "10-K-7", "10-Q-1A"];

export function ChangesTab() {
  const ticker = useAppStore((state) => state.ticker);
  const scope = useChangesView((state) => state.scope);
  const query = useChanges(ticker, undefined, scope);
  const data = query.data;
  const wording = CHANGE_SCOPES[scope];
  return <section className="view changes-view" aria-label="Filing changes">
    <header className="changes-header"><div><span className="changes-eyebrow">FILING COMPARISON</span><h1>Changes <span className="mono">{ticker}</span></h1>
      <p>{wording.header}</p></div><span className="badge">Browsing uses no question</span></header>
    <ChangeScopePicker name="changes-scope" value={scope} options={TAB_SCOPES} onChange={(next) => useChangesView.setState({ scope: next })} />
    {query.isLoading ? <p className="changes-empty" role="status">Comparing filing {wording.units}…</p> : query.isError ?
      <div className="changes-empty" role="alert"><h2>Filing comparison unavailable</h2><p>{query.error instanceof Error ? query.error.message : "The indexed filing data could not be loaded."}</p>
        <button type="button" onClick={() => void query.refetch()}>Retry comparison</button></div> : !data || data.ticker !== ticker ?
      <p className="changes-empty" role="status">Waiting for this company’s filing comparison.</p> : !matchesScope(data, scope) ?
      <p className="changes-empty" role="status">The server did not return the {wording.label} comparison. No other comparison has been substituted.</p> : <>
        <div className="changes-notice" role="note"><strong>{data.source}</strong><p>{data.message}</p></div>
        <FilingPair data={data} scope={scope} />
        <p className="changes-method">{data.method}</p>
        {data.comparison_available ? <Comparison data={data} scope={scope} /> : <p className="changes-empty" role="status">No comparison counts are available for this company.</p>}
      </>}
  </section>;
}

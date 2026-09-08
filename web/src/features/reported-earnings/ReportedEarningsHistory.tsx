import { useId, useState } from "react";
import { useAppStore } from "../../state/store";
import { useChatStore } from "../../state/chat";
import { dateLabel } from "../calendar/models";
import { openDocument } from "../documents/state";
import { SourceLink } from "../documents/SourceLink";
import type { ReportedEarningsEvent, ReportedEarningsOut } from "./models";
import { useReportedEarnings } from "./useReportedEarnings";
import { CalendarResearchAction } from "../research/CalendarResearchAction";
import "./reported-earnings.css";

function ReportedEvent({ event, questionScopeId, data }: { event: ReportedEarningsEvent; questionScopeId: string; data: ReportedEarningsOut }) {
  const streaming = useChatStore((state) => state.streaming);
  const scopeSupported = useChatStore((state) => state.filingScopeSupported);
  function askRelease() {
    useAppStore.getState().setTicker(event.ticker);
    useAppStore.getState().setWorkTab("ask");
    useChatStore.getState().setMobile("work");
    void useChatStore.getState().ask(`What financial results did ${event.ticker} report in the selected filing containing this earnings exhibit? Use the indexed passages in this filing.`, {
      ticker: event.ticker, filingScope: { ticker: event.ticker, accessions: [event.source.accession] },
    });
  }
  return <article className="reported-earnings-event" aria-label={`${event.ticker} ${event.date_basis === "release_date" ? "released" : "SEC filed"} ${event.date}`}>
    <header><strong className="mono">{event.ticker}</strong><span className="badge">{event.source.form}</span><span>{event.date_basis === "release_date" ? "Released" : "SEC filed"} <time dateTime={event.date}>{dateLabel(event.date)}</time></span></header>
    <h3>{event.title}</h3><p>{event.company}{event.fiscal_period ? ` · ${event.fiscal_period}` : " · Reported period not identified"}</p>
    {event.release_date && <p>SEC filed {dateLabel(event.filing_date)} · Release time unverified</p>}
    {!event.release_date && <p className="reported-date-note">Release date unverified · shown on the SEC filing date</p>}
    <div className="reported-earnings-actions" role="group" aria-label={`${event.ticker} exhibit actions`} aria-describedby={questionScopeId}>{event.can_read && <button type="button" onClick={() => openDocument({ ticker: event.ticker, accession: event.source.accession, documentId: event.source.document_id, chunkId: event.chunk_id, form: event.source.form })}>Read exact exhibit</button>}
      {event.can_read && <button type="button" disabled={streaming || !scopeSupported} onClick={askRelease}>Ask about this filing</button>}<SourceLink url={event.source.source_url} /></div>
    {/* The shared question-scope description above the results applies to every action group. */}
    <details><summary>Source text and date basis</summary><p>{event.date_note}</p><pre>{event.source_excerpt}</pre><p>Accession {event.source.accession} · {event.source.filename}</p></details>
    <CalendarResearchAction source={{ kind: "earnings", event, data }} />
  </article>;
}

export function ReportedEarningsHistory({ tickers }: { tickers: string[] }) {
  const questionScopeId = useId();
  const [month, setMonth] = useState("all");
  const query = useReportedEarnings(tickers);
  const identity = [...new Set(tickers)].sort().join(",");
  const data = !query.isError && query.data?.tickers.join(",") === identity ? query.data : null;
  const months = [...new Set(data?.events.map((event) => event.date.slice(0, 7)) ?? [])].sort().reverse();
  const selectedMonth = months.includes(month) ? month : "all";
  const events = data?.events.filter((event) => selectedMonth === "all" || event.date.startsWith(selectedMonth)) ?? [];
  return <section className="reported-earnings" aria-label="Reported earnings history"><header className="reported-earnings-heading"><div><h2>Reported earnings</h2><p>Inspect indexed earnings exhibits and their printed dates.</p></div>{months.length > 1 && <label>Month <select value={selectedMonth} onChange={(event) => setMonth(event.target.value)}><option value="all">All available</option>{months.map((value) => <option key={value} value={value}>{value}</option>)}</select></label>}</header>
    {!tickers.length ? <p>Select companies to inspect their reported earnings.</p> : query.isLoading ? <p role="status">Loading indexed earnings exhibits…</p> : query.isError ? <div role="alert"><p>{query.error instanceof Error ? query.error.message : "Reported earnings are unavailable."}</p><button type="button" onClick={() => void query.refetch()}>Retry reported earnings</button></div> : !data ? <p role="status">Waiting for the selected companies’ sources.</p> : <>
      <p className="reported-earnings-source">{data.source} · {data.events.length} exhibits{data.is_synthetic ? " · Synthetic mode" : ""}</p>
      {data.events.length > 0 && <p id={questionScopeId} className="reported-question-scope">Questions use indexed passages in the full selected filing, including its indexed exhibits.</p>}
      {data.availability === "degraded" && <p role="status">{data.message}</p>}
      {data.availability === "unavailable" ? <div role="alert"><p>{data.message}</p><button type="button" onClick={() => void query.refetch()}>Retry reported earnings</button></div>
        : events.length ? <div className="reported-earnings-list">{events.map((event) => <ReportedEvent key={event.id} event={event} questionScopeId={questionScopeId} data={data} />)}</div> : <p role="status">No qualifying indexed earnings exhibits were found for this selection.</p>}
      {data.missing_tickers.length > 0 && <p className="reported-earnings-missing">No qualifying source found in this bounded view: {data.missing_tickers.join(", ")}</p>}
      <details className="reported-earnings-coverage"><summary>Coverage and date policy</summary><p>{data.message}</p><p>{data.coverage_note}</p>{data.more_available && <p>Additional indexed filings exist beyond this four-filing-per-company view.</p>}<p>Sources checked {data.checked_at}. Indexed passages may omit parts of a release.</p></details>
    </>}
  </section>;
}

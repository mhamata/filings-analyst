import { formPillClass } from "../../lib/format";
import { SourceLink } from "../documents/SourceLink";
import { openDocument } from "../documents/state";
import { useWatchlistFeed } from "./useWatchlist";
import { quoteTimestamp } from "./models";
import "./watchlist.css";

export function WatchlistFeed({ symbols }: { symbols: string[] }) {
  const query = useWatchlistFeed(symbols);
  const data = query.isError ? undefined : query.data;
  if (!symbols.length) return <div className="empty">Add a company to see your watchlist's registered filings.</div>;
  return <div className="watchlist-feed feed">
    {symbols.length > 20 && <p className="watchlist-caption" role="note">This feed covers the first 20 saved companies.</p>}
    {query.isLoading ? <p role="status">Loading selected-company filings…</p> : query.isError ? <p role="alert">Registered filings unavailable. Please retry.</p>
      : data?.availability === "unavailable" ? <p role="status">{data.message}</p>
      : data ? <><p className="watchlist-caption">{data.source}</p>{data.filings.length === 0 && <p role="status">{data.message}</p>}
        {data.filings.map((filing) => <div className="row" key={filing.accession}>
          <span className={`fpill ${formPillClass(filing.form)}`}>{filing.form}</span><span><b className="mono">{filing.tickers.join(" / ")}</b> {filing.title}</span>
          <time className="faint mono" dateTime={filing.filing_date}>{filing.filing_date}</time>
          <span className="fresh">{filing.freshness || "Freshness unmeasured"}</span>
          <details className="watchlist-filing-detail"><summary>{filing.indexed ? "Indexed passages" : "Not indexed"} · Filing details</summary>
            <p>{filing.company} · Accession {filing.accession}</p><p>SEC filing date: {filing.filing_date}{filing.report_date ? ` · Filing report date: ${filing.report_date}` : ""}</p><p>Indexing status: {filing.status}</p>
            <p>SEC accepted: {quoteTimestamp(filing.acceptance_datetime)}</p><p>Indexed at: {quoteTimestamp(filing.ingested_at)}</p>
            {filing.indexed && <button type="button" aria-label={`Read ${filing.ticker} ${filing.form} filed ${filing.filing_date}`} onClick={() => openDocument({ ticker: filing.ticker, accession: filing.accession })}>Read exact filing</button>}<SourceLink url={filing.source_url} />
          </details></div>)}
        {data.unknown_symbols.length > 0 && <p className="watchlist-caption">No registered issuer identity: {data.unknown_symbols.join(", ")}.</p>}
        {data.more_available && <p className="watchlist-caption">Showing the latest 40 registered filings; older entries remain outside this feed.</p>}
        <details className="watchlist-feed-coverage"><summary>Feed coverage</summary><p>{data.message}</p><p>{data.coverage_note}</p><p>Checked: {quoteTimestamp(data.checked_at)}</p></details>
      </> : <p role="status">Waiting for the selected-company filing source.</p>}
    <button type="button" disabled={query.isFetching} onClick={() => void query.refetch()}>Refresh watchlist filings</button>
  </div>;
}

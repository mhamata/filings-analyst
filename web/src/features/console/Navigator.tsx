// The left rail: watchlist, the console symbol's filings, the what's-new feed.
import type { ReactNode } from "react";
import { useCompany, useFeed, useFilings, useIngested } from "../../api/queries";
import { formPillClass, shortCompanyName } from "../../lib/format";
import { useAppStore } from "../../state/store";
import { openDocument } from "../documents/state";
import { askFilingBrief } from "../documents/FilingQuestions";
import { useChatStore } from "../../state/chat";

export const FRESHNESS_UNMEASURED = "Freshness unmeasured";

export function Navigator({ calendarPreview, alertPreview }: { calendarPreview?: ReactNode; alertPreview?: ReactNode } = {}) {
  const { ticker, watchlist, setTicker, unwatch } = useAppStore();
  const ingested = useIngested();
  const company = useCompany(ticker);
  const filings = useFilings(ticker);
  const feed = useFeed(ticker);
  const streaming = useChatStore((state) => state.streaming);
  const scopeSupported = useChatStore((state) => state.filingScopeSupported);
  const indexed = new Set(ingested.data ?? []);

  return (
    <nav className="pane nav" aria-label="Navigator">
      <div className="sec">
        <div className="sec-h">Watchlist <span className="faint">{watchlist.length}</span></div>
        <div className="wl">
          {/* Two real buttons side by side: the pick fills the row, the remove
              sits beside it, so neither control nests inside the other. */}
          {watchlist.map((symbol) => (
            <div key={symbol} className={`row ${symbol === ticker ? "active" : ""}`}>
              <button type="button" className="pick" aria-label={`Show ${symbol} in the console`} aria-current={symbol === ticker ? "true" : undefined} onClick={() => setTicker(symbol)}>
                <span className={`dot ${indexed.has(symbol) ? "" : "off"}`} title={indexed.has(symbol) ? "Indexed" : "Not indexed"} />
                <span className="t">{symbol}</span>
                <span className="n">{symbol === ticker && company.data ? shortCompanyName(company.data.name) : ""}</span>
              </button>
              <button type="button" className="x" aria-label={`Remove ${symbol} from the watchlist`} onClick={() => unwatch(symbol)}>×</button>
            </div>
          ))}
          {!watchlist.length && <div className="empty">Search a company and choose Watch.</div>}
        </div>
      </div>
      {calendarPreview}
      {alertPreview}
      <div className="sec">
        <div className="sec-h">Filings · {ticker}</div>
        <div className="document-controls"><button type="button" onClick={() => openDocument({ ticker, form: "10-K" })}>Read latest 10-K</button><button type="button" onClick={() => openDocument({ ticker, form: "10-Q" })}>10-Q</button></div>
        <div className="document-controls">{[["1", "Business"], ["1A", "Risk factors"], ["7", "MD&A"], ["8", "Statements"]].map(([item, label]) => <button key={item} type="button" title={`Latest 10-K Item ${item}`} onClick={() => openDocument({ ticker, form: "10-K", item })}>{label}</button>)}</div>
        <div className="fl">
          {filings.data?.filings.slice(0, 5).map((filing, index) => (
            <div className="row" key={`${filing.form}-${filing.filed ?? index}`}>
              <span className={`fpill ${formPillClass(filing.form)}`}>{filing.form}</span>
              <span className="what">{filing.title?.split(" ·")[0] ?? "Filing"}</span>
              {/* Keep the source year; older filings must not look like this year's filings. */}
              <span className="when">{filing.date ?? filing.filed ?? ""}</span>
              {filing.accession && <div className="acts"><button type="button" aria-label={`Read ${ticker} ${filing.form} filed ${filing.filed ?? filing.date}`} onClick={() => openDocument({ ticker, accession: filing.accession })}>Read</button>
                <button type="button" disabled={streaming || !scopeSupported || !indexed.has(ticker)} title="Ask for a sourced brief of this exact filing using your normal question allowance. Requires its indexed passages." aria-label={`Brief ${ticker} ${filing.form} filed ${filing.filed ?? filing.date}`} onClick={() => askFilingBrief({ ticker, accessions: [filing.accession!] })}>Brief</button></div>}
            </div>
          )) ?? <div className="empty">Loading filings…</div>}
          {filings.data && !filings.data.filings.length && <div className="empty">{filings.data.message || "No filings available."}</div>}
        </div>
      </div>
      <div className="sec">
        <div className="sec-h">What's new on EDGAR</div>
        <div className="feed">
          {feed.data?.filings.slice(0, 6).map((row, index) => (
            <div className="row" key={`${row.ticker}-${row.form}-${index}`}>
              <span className={`fpill ${formPillClass(row.form)}`}>{row.form}</span>
              <span><b className="mono">{row.ticker}</b> {row.what}</span>
              <span className="faint mono">{row.when}</span>
              <span className="fresh">{row.freshness || FRESHNESS_UNMEASURED}</span>
            </div>
          ))}
          {feed.data && !feed.data.filings.length && <div className="empty">{feed.data.message || "No recent filings."}</div>}
          {feed.data && <div className="empty">Feed source: {feed.data.source}. Quotes are delayed and display-only.</div>}
        </div>
      </div>
    </nav>
  );
}

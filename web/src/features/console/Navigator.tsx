// The left rail: watchlist, the console symbol's filings, the what's-new feed.
import type { ReactNode } from "react";
import { useFilings, useIngested } from "../../api/queries";
import { formPillClass } from "../../lib/format";
import { useAppStore } from "../../state/store";
import { openDocument } from "../documents/state";
import { askFilingBrief } from "../documents/FilingQuestions";
import { useChatStore } from "../../state/chat";
import { WatchlistRows } from "../watchlist/WatchlistRows";
import { WatchlistFeed } from "../watchlist/WatchlistFeed";
import { SavedPinIndex } from "../research/SavedPinIndex";
import { InvestigationIndex } from "../research/InvestigationIndex";

export const FRESHNESS_UNMEASURED = "Freshness unmeasured";

export function Navigator({ calendarPreview, alertPreview }: { calendarPreview?: ReactNode; alertPreview?: ReactNode } = {}) {
  const { ticker, watchlist, setTicker, unwatch } = useAppStore();
  const ingested = useIngested();
  const filings = useFilings(ticker);
  const streaming = useChatStore((state) => state.streaming);
  const scopeSupported = useChatStore((state) => state.filingScopeSupported);
  const indexed = new Set(ingested.data ?? []);

  return (
    <nav className="pane nav" aria-label="Navigator">
      <div className="sec">
        <div className="sec-h">Watchlist <span className="faint">{watchlist.length}</span><button type="button" aria-label="Add a company to the watchlist" onClick={() => {
          const search = document.querySelector<HTMLInputElement>('input[role="combobox"]');
          search?.focus(); search?.select();
        }}>+ Add</button></div>
        {/* Every row now receives its own name and dated quote; the previous active-company-only name left the rest blank. */}
        <WatchlistRows symbols={watchlist} ticker={ticker} onSelect={setTicker} onRemove={unwatch} indexed={indexed} />
      </div>
      {calendarPreview}
      {alertPreview}
      <SavedPinIndex />
      <InvestigationIndex />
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
        <div className="sec-h">What's new on EDGAR · Watchlist</div>
        {/* The registered-filings feed follows the watchlist independently of the selected console symbol. */}
        <WatchlistFeed symbols={watchlist} />
      </div>
    </nav>
  );
}

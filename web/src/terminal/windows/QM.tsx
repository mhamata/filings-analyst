// QM · Watchlist monitor (global). Rows are the existing watchlist (the
// classic workspace's store), or the four link-group issuers when it is
// empty. Delayed quotes come from /api/watchlist; print dates from the
// calendar and the indexed releases; revenue YoY and P/E only where the
// server supplies them for that issuer. Surprise has no source. Alerts are the
// existing browser-local rules. Clicking a row loads that issuer into this
// window's link group.
import { useRuntime } from "../../api/queries";
import { useServerUnread } from "../../features/alerts/server";
import { useAlertStore } from "../../features/alerts/store";
import type { EarningsEvent } from "../../features/calendar/models";
import type { ReportedEarningsEvent } from "../../features/reported-earnings/models";
import { quoteChange, quoteTimestamp, selectedWatchlistSymbols, type WatchlistRow } from "../../features/watchlist/models";
import { useAppStore } from "../../state/store";
import { GROUP_NAME } from "../catalog";
import { useTerminalStore } from "../store";
import { useWindowScope } from "../WindowScope";
import { useEarningsCalendar, useIssuerMetrics, useIssuerValuation, useReported, useWatchlistQuotes } from "./dataB";
import { inputsProvenance, observedText } from "./provenance";
import { Empty, Evidence, Pill, SourceState, change, daysBetween, multiple, newYorkDate, perShare } from "./sharedB";

type SortKey = "tk" | "px" | "ch" | "print";
const SORT_LABEL: Record<SortKey, string> = { tk: "Issuer", px: "Last", ch: "Chg", print: "Next print" };

interface Line {
  ticker: string;
  quote: WatchlistRow | undefined;
  next: EarningsEvent | undefined;
  last: ReportedEarningsEvent | undefined;
}

function RevenueYoy({ ticker }: { ticker: string }) {
  const query = useIssuerMetrics(ticker, "quarterly");
  if (query.isLoading) return <span className="wb-note">…</span>;
  const row = query.data?.rows.find((entry) => entry.key === "revenue");
  if (query.isError || !row || row.yoy.value === null || row.yoy.value === undefined) {
    return <span className="wb-note" title={query.isError ? "Filed metrics could not be read" : row?.yoy.reason ?? "Not supplied"}>—</span>;
  }
  // The compared quarters and the change's evidence id, visible (A12).
  return <span>{change(row.yoy.value, row.yoy.unit)}
    <small className="wb-src">{row.latest.period_label ?? row.latest.period_end ?? "latest"} vs {row.prior?.period_label ?? row.prior?.period_end ?? "year-ago quarter"}</small>
    <Evidence id={row.yoy.evidence_id} bundle={query.data?.bundle} /></span>;
}

function PriceEarnings({ ticker }: { ticker: string }) {
  const query = useIssuerValuation(ticker);
  if (query.isLoading) return <span className="wb-note">…</span>;
  const figure = query.data?.valuations.find((entry) => entry.key === "pe");
  if (query.isError || !figure || figure.value === null || figure.value === undefined) {
    return <span className="wb-note" title={query.isError ? "Valuation could not be read" : figure?.reason ?? "Not supplied"}>—</span>;
  }
  // Every input's source and date: the quote time and the filed EPS evidence id and period (A12).
  return <span title={figure.formula}>{multiple(figure.value)}<small className="wb-src">{inputsProvenance(figure.inputs)}</small></span>;
}

function Status({ line, today }: { line: Line; today: string }) {
  if (line.last && line.last.date === today) return <Pill tone="live">Released today</Pill>;
  if (line.next) {
    const days = daysBetween(today, line.next.date);
    return <Pill tone={days !== null && days <= 7 ? "live" : undefined}>{days === 0 ? "Prints today" : `In ${days}d`}{line.next.status === "confirmed" ? "" : " · expected"}</Pill>;
  }
  if (line.last) return <Pill>Reported {line.last.date}</Pill>;
  return <span className="wb-note">no date in sources</span>;
}

/** Browser-local rules ("N on · M unread") and, when an owner is linked, the
 *  research account inbox's unread events ("Account: K unread"). */
function Alerts({ ticker, synthetic, serverUnread }: { ticker: string; synthetic: boolean | undefined; serverUnread: number }) {
  const rules = useAlertStore((state) => state.rules);
  const mine = rules.filter((rule) => rule.ticker === ticker && rule.synthetic === synthetic);
  const account = serverUnread ? <span title="Unread events in your research account's server inbox">Account: <b className="wb-up">{serverUnread} unread</b></span> : null;
  if (!mine.length) return account ?? <span className="wb-note">—</span>;
  const on = mine.filter((rule) => rule.enabled).length;
  const unread = mine.reduce((total, rule) => total + rule.notices.filter((notice) => !notice.read).length, 0);
  const browser = <span title={`Browser rules: ${mine.map((rule) => rule.kind).join(", ")}`}>{on} on{unread ? <> · <b className="wb-up">{unread} unread</b></> : ""}</span>;
  return account ? <>{browser} · {account}</> : browser;
}

function sortValue(line: Line, key: SortKey): string | number {
  if (key === "tk") return line.ticker;
  if (key === "px") return line.quote?.quote.price ?? Number.NEGATIVE_INFINITY;
  if (key === "ch") return line.quote?.quote.change_pct ?? Number.NEGATIVE_INFINITY;
  return line.next?.date ?? "9999-12-31";
}

export function QMWindow() {
  const scope = useWindowScope();
  const groups = useTerminalStore((state) => state.groups);
  const watchlist = useAppStore((state) => state.watchlist);
  const runtime = useRuntime();
  const server = useServerUnread();
  const fromWatchlist = watchlist.length > 0;
  const tickers = selectedWatchlistSymbols(fromWatchlist ? watchlist : Object.values(groups));
  const quotes = useWatchlistQuotes(tickers);
  const calendar = useEarningsCalendar(tickers);
  const reported = useReported(tickers);
  const today = newYorkDate(new Date());
  const groupIssuer = groups[scope.link];
  const sort: SortKey = scope.st.sort === "px" || scope.st.sort === "ch" || scope.st.sort === "print" ? scope.st.sort : "tk";
  const dir = scope.st.dir === -1 ? -1 : 1;

  const lines: Line[] = tickers.map((ticker) => ({
    ticker,
    quote: quotes.data?.rows.find((row) => row.ticker.toUpperCase() === ticker),
    next: calendar.data?.earnings.filter((event) => event.ticker.toUpperCase() === ticker && event.status !== "reported" && event.date >= today)
      .sort((a, b) => a.date.localeCompare(b.date))[0],
    last: reported.data?.events.filter((event) => event.ticker.toUpperCase() === ticker && event.date <= today)
      .sort((a, b) => b.date.localeCompare(a.date))[0],
  }));
  lines.sort((a, b) => {
    const x = sortValue(a, sort);
    const y = sortValue(b, sort);
    return (x > y ? 1 : x < y ? -1 : 0) * dir;
  });
  const setSort = (key: SortKey) => scope.setSt({ sort: key, dir: sort === key ? -dir : 1 });
  const load = (ticker: string) => useTerminalStore.getState().loadTicker(ticker, scope.uid);
  const header = (key: SortKey) => (
    <th scope="col" className="sortable" aria-sort={sort === key ? (dir > 0 ? "ascending" : "descending") : "none"}>
      <button type="button" onClick={() => setSort(key)}>{SORT_LABEL[key]}{sort === key ? (dir > 0 ? " ▲" : " ▼") : ""}</button>
    </th>
  );

  return (
    <div className="wb">
      <div className="wb-row wb-between">
        <span className="wb-sub">{fromWatchlist ? `Watchlist · ${tickers.length} issuers` : "Watchlist is empty · showing the four link-group issuers"}
          {quotes.data && <span className="wb-pv">Quotes: {quotes.data.source} · checked {observedText(quotes.data.checked_at)}</span>}</span>
        <span className="wb-note">Row click loads the issuer into the {GROUP_NAME[scope.link]} group</span>
      </div>
      {!tickers.length ? <Empty>No issuers to monitor. Add companies to the watchlist in the classic workspace.</Empty> : (
        <>
          <SourceState query={quotes} what="watchlist quotes" />
          <div className="wb-tw">
            <table className="wb-t" aria-label="Watchlist monitor">
              <thead>
                <tr>{header("tk")}{header("px")}{header("ch")}{header("print")}<th scope="col" className="l">Status</th>
                  <th scope="col">Rev YoY</th><th scope="col">P/E</th><th scope="col">Alerts</th></tr>
              </thead>
              <tbody>
                {lines.map((line) => {
                  const quote = line.quote?.quote;
                  const moved = quote ? quoteChange(quote) : null;
                  return (
                    <tr key={line.ticker} className={`click${line.ticker === groupIssuer ? " sel" : ""}`} onClick={() => load(line.ticker)}>
                      <td>
                        <button type="button" className="wb-linkbtn" aria-label={`Load ${line.ticker} into the ${GROUP_NAME[scope.link]} group`}
                          onClick={(event) => { event.stopPropagation(); load(line.ticker); }}><b className="wb-mono">{line.ticker}</b></button>
                        {line.quote?.company && <small>{line.quote.company}</small>}
                      </td>
                      <td title={quote ? `observed ${quoteTimestamp(quote.observed_at)} · ${quote.message}` : undefined}>
                        {quote && quote.availability === "available" && quote.price !== null ? <>{perShare(quote.price)}
                          <small className="wb-src">observed {observedText(quote.observed_at)}</small></> : <span className="wb-note">{quotes.isLoading ? "…" : "unavailable"}</span>}</td>
                      <td className={quote?.change_pct === null || quote?.change_pct === undefined ? undefined : quote.change_pct >= 0 ? "wb-up" : "wb-down"}>{moved ?? "—"}
                        {moved && quote && <small className="wb-src">vs prior close {perShare(quote.previous_close)}, same quote</small>}</td>
                      <td>{line.next ? <>{line.next.date}<small>{line.next.time}</small><small className="wb-src">{line.next.source_name ? `Schedule: ${line.next.source_name}` : "schedule source unnamed"}</small></>
                        : line.last ? <>{line.last.date}<small>last release</small><small className="wb-src">{line.last.source.form} filed {line.last.filing_date}</small></> : "—"}</td>
                      <td className="l"><Status line={line} today={today} /></td>
                      <td><RevenueYoy ticker={line.ticker} /></td>
                      <td><PriceEarnings ticker={line.ticker} /></td>
                      <td><Alerts ticker={line.ticker} synthetic={runtime.data?.is_synthetic} serverUnread={server.byTicker.get(line.ticker) ?? 0} /></td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {calendar.isError && <SourceState query={calendar} what="watchlist earnings calendar" />}
          {reported.isError && <SourceState query={reported} what="watchlist earnings releases" />}
        </>
      )}
      <p className="wb-note">
        Delayed quotes; Chg is versus the prior close. Rev YoY is the latest filed quarter vs its year-ago quarter; P/E is the server&apos;s observed
        price ÷ filed annual diluted EPS. EPS surprise is not available (no estimates source; rule pending). Watched issuers are interests, not holdings.
      </p>
      <p className="wb-note">
        Alerts: &quot;N on&quot; counts the browser-local rules from the classic workspace; their checks run only while the classic workspace is open (no server push).{" "}
        {server.ready && <>&quot;Account: N unread&quot; counts unread events in your research account&apos;s server inbox (every unseen event plus the newest 50), refreshed with the inbox every 60 s; open ALRT to read them.{" "}</>}
        <a href="/">Manage alerts in the classic workspace</a>
      </p>
    </div>
  );
}

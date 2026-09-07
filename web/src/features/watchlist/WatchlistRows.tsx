import { useSymbols } from "../../api/queries";
import { shortCompanyName } from "../../lib/format";
import { SourceLink } from "../documents/SourceLink";
import { quoteChange, quoteTimestamp } from "./models";
import { useWatchlist } from "./useWatchlist";
import "./watchlist.css";

export function WatchlistRows({ symbols, ticker, onSelect, onRemove, indexed }: {
  symbols: string[]; ticker: string; onSelect: (symbol: string) => void; onRemove: (symbol: string) => void; indexed?: ReadonlySet<string>;
}) {
  const query = useWatchlist(symbols);
  const directory = useSymbols(symbols.length > 0);
  const names = new Map(directory.data ?? []);
  const data = query.isError ? undefined : query.data;
  const rows = new Map(data?.rows.map((row) => [row.ticker, row]) ?? []);
  return <div className="watchlist-overview">
    {symbols.length > 0 && <p className="watchlist-caption">{data?.is_synthetic ? "Synthetic demo quotes" : "Delayed quotes · change vs previous close"}</p>}
    {symbols.length > 20 && <p className="watchlist-caption" role="note">Quotes cover the first 20 saved companies. Every saved company remains below.</p>}
    {query.isError && symbols.length > 0 && <p className="watchlist-caption" role="alert">Quotes unavailable. <button type="button" onClick={() => void query.refetch()}>Retry watchlist quotes</button></p>}
    <div className="wl">{symbols.map((symbol) => {
      const row = rows.get(symbol), company = row?.company ?? names.get(symbol), quote = row?.quote;
      const change = quoteChange(quote), inScope = query.selected.includes(symbol);
      return <div className="watchlist-company" key={symbol}><div className={`row ${symbol === ticker ? "active" : ""}`}>
        <button type="button" className="pick" aria-label={`Show ${symbol} in the console`} aria-current={symbol === ticker ? "true" : undefined} onClick={() => onSelect(symbol)}>
          {indexed && <span className={`dot ${indexed.has(symbol) ? "" : "off"}`} title={indexed.has(symbol) ? "Some filing passages indexed" : "Indexed passages unavailable"} />}
          <span className="watchlist-name"><span className="t">{symbol}</span><span className="n" title={company ?? undefined}>{company ? shortCompanyName(company) : "Name unavailable"}</span></span>
          <span className={`watchlist-change ${change && quote?.change_pct ? quote.change_pct > 0 ? "up" : "down" : ""}`}>{change ?? (query.isLoading && inScope ? "Loading" : "Unavailable")}</span>
        </button><button type="button" className="x" aria-label={`Remove ${symbol} from the watchlist`} onClick={() => onRemove(symbol)}>×</button>
      </div><details className="watchlist-quote-detail"><summary>Quote details for {symbol}</summary>
        {change && quote ? <><p>{data?.is_synthetic ? "Synthetic price" : "Price"}: {quote.price} {quote.currency} · Change: {quote.change} {quote.currency} ({change})</p>
          <p>Previous close: {quote.previous_close} {quote.currency}</p><p>Observed: {quoteTimestamp(quote.observed_at)}</p><p>Retrieved: {quoteTimestamp(quote.retrieved_at)}</p><p>{quote.message}</p><SourceLink url={quote.source_url} /></>
          : <p>{!inScope ? "This company is outside the current 20-company quote scope." : query.isError ? "Quote refresh failed. Retry to read the current source." : quote?.message ?? "Price change unavailable."}</p>}
      </details></div>;
    })}{!symbols.length && <div className="empty">Search a company and choose Watch.</div>}</div>
    {symbols.length > 0 && <button type="button" className="watchlist-refresh" disabled={query.isFetching} onClick={() => void query.refetch()}>Refresh watchlist quotes</button>}
  </div>;
}

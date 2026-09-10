export interface WatchlistQuote {
  availability: "available" | "unavailable";
  price: number | null; previous_close: number | null; change: number | null; change_pct: number | null;
  currency: string | null; observed_at: string | null; retrieved_at: string | null; source_url: string | null; message: string;
}
export interface WatchlistRow { ticker: string; company: string | null; cik: number | null; quote: WatchlistQuote }
interface SourceState { tickers: string[]; source: string; is_synthetic: boolean; availability: "healthy" | "degraded" | "unavailable"; checked_at: string; message: string }
export interface WatchlistOut extends SourceState { rows: WatchlistRow[] }
export interface WatchlistFiling {
  ticker: string; tickers: string[]; company: string; cik: number; accession: string; form: string; title: string;
  filing_date: string; report_date: string | null; status: string; indexed: boolean; source_url: string | null;
  acceptance_datetime: string | null; ingested_at: string | null;
  freshness_state: "unmeasured" | "within_target" | "breached"; freshness: string;
}
export interface WatchlistFeedOut extends SourceState { filings: WatchlistFiling[]; unknown_symbols: string[]; more_available: boolean; coverage_note: string }

export const MAX_WATCHLIST_SYMBOLS = 20;
export function selectedWatchlistSymbols(symbols: string[]): string[] {
  return [...new Set(symbols.map((symbol) => symbol.trim().toUpperCase()))].filter((symbol) => /^[A-Z0-9][A-Z0-9.-]{0,11}$/.test(symbol)).slice(0, MAX_WATCHLIST_SYMBOLS);
}
export function quoteTimestamp(value: string | null): string {
  if (!value || !Number.isFinite(Date.parse(value))) return "Unavailable";
  return new Date(value).toISOString().replace("T", " ").replace(/\.000Z$/, " UTC");
}
export function quoteChange(quote: WatchlistQuote | undefined): string | null {
  if (!quote || quote.availability !== "available" || [quote.price, quote.previous_close, quote.change, quote.change_pct].some((value) => value === null || !Number.isFinite(value))
    || !quote.currency || !quote.observed_at || !quote.retrieved_at || !Number.isFinite(Date.parse(quote.observed_at)) || !Number.isFinite(Date.parse(quote.retrieved_at))) return null;
  const percentage = quote.change_pct;
  return percentage === null ? null : `${percentage >= 0 ? "+" : ""}${percentage.toFixed(2)}%`;
}

import { useEffect } from "react";
import { useWorkspaceQuery } from "../documents/queries";
import { selectedWatchlistSymbols, type WatchlistFeedOut, type WatchlistOut } from "./models";

function useSelectedWatchlist<T extends WatchlistOut | WatchlistFeedOut>(symbols: string[], feed: boolean) {
  const selected = selectedWatchlistSymbols(symbols);
  const scope = selected.join(",");
  const query = useWorkspaceQuery<T>(`/api/watchlist${feed ? "/feed" : ""}?${new URLSearchParams({ tickers: scope })}`, selected.length > 0);
  const refetch = query.refetch;
  useEffect(() => {
    if (!scope) return;
    const timer = setInterval(() => { if (document.visibilityState !== "hidden") void refetch(); }, 120_000);
    return () => clearInterval(timer);
  }, [scope, refetch]);
  const data = query.data;
  const matches = data && data.tickers.join(",") === scope && ("rows" in data
    ? data.rows.length === selected.length && data.rows.every((row, index) => row.ticker === selected[index])
    : new Set(data.filings.map((filing) => filing.accession)).size === data.filings.length && data.unknown_symbols.every((ticker) => selected.includes(ticker))
      && data.filings.every((filing) => filing.tickers.length > 0 && filing.tickers.includes(filing.ticker) && filing.tickers.every((ticker) => selected.includes(ticker))));
  const mismatch = Boolean(data && !matches);
  const isError = query.isError || mismatch;
  return { ...query, selected, data: !scope || isError ? undefined : data, isError,
    error: mismatch ? new Error("The returned sources do not match the selected watchlist. Please refresh.") : query.error };
}

export const useWatchlist = (symbols: string[]) => useSelectedWatchlist<WatchlistOut>(symbols, false);
export const useWatchlistFeed = (symbols: string[]) => useSelectedWatchlist<WatchlistFeedOut>(symbols, true);

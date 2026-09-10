import { useCallback, useEffect, useRef, useState } from "react";
import { useIsFetching } from "@tanstack/react-query";
import { useRuntime } from "../../api/queries";
import { useAppStore } from "../../state/store";
import { useWorkspaceQuery } from "../documents/queries";
import { selectedWatchlistSymbols, type WatchlistFeedOut, type WatchlistOut } from "./models";

function useSelectedWatchlist<T extends WatchlistOut | WatchlistFeedOut>(symbols: string[], feed: boolean) {
  const selected = selectedWatchlistSymbols(symbols);
  const scope = selected.join(",");
  const ticker = useAppStore((state) => state.ticker);
  const runtime = useRuntime();
  const epoch = JSON.stringify([scope, ticker, runtime.data?.mode, runtime.data?.is_synthetic, runtime.data?.availability]);
  const [armedFor, setArmedFor] = useState<string | null>(null);
  const [pendingRefresh, setPendingRefresh] = useState<string | null>(null);
  const marketFetching = useIsFetching({ predicate: (query) => {
    if (feed || query.getObserversCount() === 0) return false;
    const [family, target] = query.queryKey;
    if (family === "quote" || family === "stats" || family === "history") return target === ticker;
    // Mounted chart comparisons are interactive too. Unobserved old requests
    // and unrelated filing/news queries cannot keep the watchlist waiting.
    return family === "workspace" && typeof target === "string" && /^\/api\/market\/[^/]+\/bars\?/.test(target);
  } });
  // Wait one committed render after runtime/selection changes so sibling
  // market queries can register before this lower-priority batch is enabled.
  useEffect(() => { setArmedFor(epoch); }, [epoch]);
  // refetch() bypasses React Query's enabled flag, so the same runtime guard
  // must protect manual refresh, polling and the deferred-refresh flush too.
  const ready = Boolean(runtime.data) && !runtime.isError && (feed || (armedFor === epoch && marketFetching === 0));
  const query = useWorkspaceQuery<T>(`/api/watchlist${feed ? "/feed" : ""}?${new URLSearchParams({ tickers: scope })}`, selected.length > 0 && ready);
  const queryRefetch = query.refetch;
  const refetch = useCallback(() => {
    if (!scope) return;
    if (!ready) { setPendingRefresh(epoch); return; }
    return queryRefetch();
  }, [scope, ready, epoch, queryRefetch]);
  useEffect(() => {
    if (pendingRefresh !== epoch || !ready) return;
    setPendingRefresh(null);
    // Enabling a stale query already starts one fetch; don't cancel/restart it.
    if (!query.isFetching) void queryRefetch();
  }, [pendingRefresh, epoch, ready, query.isFetching, queryRefetch]);
  const currentRefetch = useRef(refetch);
  useEffect(() => { currentRefetch.current = refetch; }, [refetch]);
  useEffect(() => {
    if (!scope) return;
    // Quote polling in the selected pane must not repeatedly restart this
    // longer watchlist timer; the callback still sees the latest priority gate.
    const timer = setInterval(() => { if (document.visibilityState !== "hidden") void currentRefetch.current(); }, 120_000);
    return () => clearInterval(timer);
  }, [scope]);
  const data = query.data;
  const matches = data && data.tickers.join(",") === scope && ("rows" in data
    ? data.rows.length === selected.length && data.rows.every((row, index) => row.ticker === selected[index])
    : new Set(data.filings.map((filing) => filing.accession)).size === data.filings.length && data.unknown_symbols.every((ticker) => selected.includes(ticker))
      && data.filings.every((filing) => filing.tickers.length > 0 && filing.tickers.includes(filing.ticker) && filing.tickers.every((ticker) => selected.includes(ticker))));
  const mismatch = Boolean(data && !matches);
  const isError = query.isError || mismatch;
  return { ...query, refetch, selected, data: !scope || isError ? undefined : data, isError,
    isFetching: query.isFetching || pendingRefresh === epoch,
    isLoading: query.isLoading || (!feed && Boolean(scope) && !data && !isError && !ready),
    error: mismatch ? new Error("The returned sources do not match the selected watchlist. Please refresh.") : query.error };
}

export const useWatchlist = (symbols: string[]) => useSelectedWatchlist<WatchlistOut>(symbols, false);
export const useWatchlistFeed = (symbols: string[]) => useSelectedWatchlist<WatchlistFeedOut>(symbols, true);

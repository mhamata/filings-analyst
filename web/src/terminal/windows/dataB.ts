// Data hooks for the S3.3 windows. Every hook takes the window's issuer (or
// issuer list) explicitly (D9) and reuses an existing feature hook or the
// shared workspace query, so the runtime mode stays part of each cache key.
// Each hook refuses a response that names another issuer: a window shows its
// own issuer's data, an explicit error, or nothing.
import type { FilingsOut, StatsOut } from "../../api/models";
import { useActivity } from "../../features/activity/useActivity";
import type { CalendarOut } from "../../features/calendar/models";
import { useChanges } from "../../features/changes/useChanges";
import { useCharts } from "../../features/charts/useCharts";
import { useCompanyDisclosures } from "../../features/company-disclosures/queries";
import { useCompanyMetricRows, useValuationPerformance } from "../../features/company-metrics/queries";
import type { DocumentOut, FilingSearchOut } from "../../features/documents/models";
import { useWorkspaceQuery } from "../../features/documents/queries";
import { useOwnership } from "../../features/ownership/useOwnership";
import { useReportedEarnings } from "../../features/reported-earnings/useReportedEarnings";
import { selectedWatchlistSymbols, type WatchlistOut } from "../../features/watchlist/models";

interface Guardable { data?: unknown; isError: boolean; error: unknown }

/** Hide a response that does not belong to the requested scope. */
function guarded<Q extends Guardable>(query: Q, belongs: (data: NonNullable<Q["data"]>) => boolean, message: string): Q {
  const mismatch = query.data !== undefined && query.data !== null && !belongs(query.data as NonNullable<Q["data"]>);
  if (!mismatch && !query.isError) return query;
  return { ...query, data: undefined, isError: true, error: mismatch ? new Error(message) : query.error } as Q;
}

const other = (issuer: string, what: string) => `The ${what} response names another company than ${issuer}; it is not shown.`;
const enc = encodeURIComponent;

/** The latest filing of a form, one item (10-K Item 1, 10-Q MD&A). */
export function useLatestDocument(issuer: string, form: "10-K" | "10-Q" | "8-K", item: string, limit = 12) {
  const params = new URLSearchParams({ offset: "0", limit: String(limit), form, item });
  const query = useWorkspaceQuery<DocumentOut>(`/api/documents/${enc(issuer)}/latest?${params}`);
  return guarded(query, (data) => data.filing.ticker.toUpperCase() === issuer, other(issuer, "document"));
}

export function useIssuerDisclosures(issuer: string) {
  return guarded(useCompanyDisclosures(issuer), (data) => data.ticker.toUpperCase() === issuer, other(issuer, "disclosure"));
}

export function useRiskChanges(issuer: string) {
  return guarded(useChanges(issuer), (data) => data.ticker.toUpperCase() === issuer, other(issuer, "risk-factor change"));
}

export function useIssuerValuation(issuer: string) {
  return guarded(useValuationPerformance(issuer, true), (data) => data.ticker.toUpperCase() === issuer, other(issuer, "valuation"));
}

export function useIssuerMetrics(issuer: string, mode: "quarterly" | "ttm", peers: string[] = [], enabled = true) {
  return guarded(useCompanyMetricRows(issuer, mode, peers, enabled), (data) => data.ticker.toUpperCase() === issuer && data.mode === mode,
    other(issuer, "metrics"));
}

export function useIssuerOwnership(issuer: string) {
  return guarded(useOwnership(issuer), (data) => data.ticker.toUpperCase() === issuer, other(issuer, "ownership"));
}

export function useInsiders(issuer: string) {
  return useActivity(issuer, "insiders");
}

export function useIssuerStats(issuer: string) {
  const query = useWorkspaceQuery<StatsOut>(`/api/market/${enc(issuer)}/stats`);
  return guarded(query, (data) => data.ticker.toUpperCase() === issuer, other(issuer, "market statistics"));
}

export function useReported(tickers: string[]) {
  const scope = new Set(tickers);
  return guarded(useReportedEarnings(tickers), (data) => data.events.every((event) => scope.has(event.ticker.toUpperCase())),
    "The earnings-release response includes companies outside this window; it is not shown.");
}

/** Earnings schedule rows for 1-20 issuers (economic rows are ignored here). */
export function useEarningsCalendar(tickers: string[]) {
  const symbols = selectedWatchlistSymbols(tickers).sort();
  const query = useWorkspaceQuery<CalendarOut>(`/api/calendar?${new URLSearchParams({ tickers: symbols.join(",") })}`, symbols.length > 0);
  const scope = new Set(symbols);
  return guarded(query, (data) => data.earnings.every((event) => scope.has(event.ticker.toUpperCase())),
    "The calendar response includes companies outside this window; it is not shown.");
}

export interface RecentFiling {
  ticker: string;
  form: string;
  what: string | null;
  when: string | null;
  acceptance_datetime: string | null;
  accession: string | null;
}

/** The indexed recent-filings feed for one issuer. The demo feed is global,
 *  so rows are kept only when they name this issuer. */
export function useRecentFilings(issuer: string) {
  const query = useWorkspaceQuery<FilingsOut>(`/api/filings/recent?${new URLSearchParams({ ticker: issuer })}`);
  const rows: RecentFiling[] | undefined = query.isError || !query.data ? undefined : query.data.filings
    .map((row) => row as unknown as Record<string, unknown>)
    .filter((row) => typeof row.ticker === "string" && row.ticker.toUpperCase() === issuer && typeof row.form === "string")
    .map((row) => ({
      ticker: issuer, form: String(row.form),
      what: typeof row.what === "string" ? row.what : typeof row.title === "string" ? row.title : null,
      when: typeof row.when === "string" ? row.when : typeof row.filed === "string" ? row.filed : null,
      acceptance_datetime: typeof row.acceptance_datetime === "string" ? row.acceptance_datetime : null,
      accession: typeof row.accession === "string" ? row.accession : null,
    }));
  return { ...query, rows };
}

/** Filed guidance passages: a full-text search limited to 8-K earnings-release exhibits. */
export function useGuidanceSearch(issuer: string) {
  const params = new URLSearchParams({ q: "guidance", tickers: issuer, form: "8-K", offset: "0", limit: "50" });
  const query = useWorkspaceQuery<FilingSearchOut>(`/api/search?${params}`);
  const guardedQuery = guarded(query, (data) => data.results.every((hit) => hit.filing.ticker.toUpperCase() === issuer), other(issuer, "search"));
  const hits = guardedQuery.data?.results.filter((hit) => hit.filing.form.startsWith("8-K") && hit.filing.doc_type === "ex99");
  return { ...guardedQuery, hits };
}

/** Daily split-adjusted bars, used only to show a dated close-to-close move. */
export function useDailyBars(issuer: string, enabled: boolean) {
  return useCharts(issuer, "5Y", "1d", "splits", enabled);
}

export function useWatchlistQuotes(tickers: string[]) {
  const symbols = selectedWatchlistSymbols(tickers);
  const query = useWorkspaceQuery<WatchlistOut>(`/api/watchlist?${new URLSearchParams({ tickers: symbols.join(",") })}`, symbols.length > 0);
  return guarded(query, (data) => data.rows.every((row) => symbols.includes(row.ticker.toUpperCase())),
    "The watchlist response includes companies outside the selection; it is not shown.");
}

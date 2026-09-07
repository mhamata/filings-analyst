import type { FilingSearchOut } from "./models";
import type { SearchScope } from "./state";

const companies = (tickers: string[] | null) => tickers === null ? null : [...new Set(tickers.map((ticker) => ticker.trim().toUpperCase()))].sort();

/** Membership, not watchlist order or an unrelated active company, owns a page. */
export function searchScopeIdentity(scope: SearchScope, tickers: string[] | null): string {
  return JSON.stringify([scope, companies(tickers)]);
}

/** A response may only supply actions under the criteria that requested it. */
export function searchResponseMatches(data: FilingSearchOut, query: string, tickers: string[] | null, form: string, item: string, offset: number): boolean {
  return data.query === query.trim() && JSON.stringify(companies(data.tickers ?? null)) === JSON.stringify(companies(tickers))
    && (data.form || "") === form && (data.item || "") === item && data.offset === offset && data.limit === 20;
}

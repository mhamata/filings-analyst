// Symbol ranking, a line-for-line port of fa/symbols.py. The shared fixture at
// tests/fixtures/symbol_ranking.json pins both implementations to the same
// orders and scores; change the scoring in both places together.

export const SCORE_EXACT_TICKER = 100;
export const SCORE_TICKER_PREFIX = 88;
export const SCORE_NAME_PREFIX = 72;
export const SCORE_WORD_PREFIX = 62;
export const SCORE_TICKER_CONTAINS = 55;
export const SCORE_NAME_CONTAINS = 45;
export const INGESTED_BOOST = 12;

export interface SymbolMatch {
  ticker: string;
  name: string;
  score: number;
  ingested: boolean;
}

export function rankSymbols(query: string, rows: readonly (readonly [string, string])[], ingested: ReadonlySet<string>, limit = 7): SymbolMatch[] {
  const q = query.trim().toUpperCase();
  if (!q) return [];
  const results: SymbolMatch[] = [];
  for (const [ticker, rawName] of rows) {
    const name = rawName || ticker;
    const nameUpper = name.toUpperCase();
    let score: number;
    if (ticker === q) score = SCORE_EXACT_TICKER;
    else if (ticker.startsWith(q)) score = SCORE_TICKER_PREFIX;
    else if (nameUpper.startsWith(q)) score = SCORE_NAME_PREFIX;
    else if (nameUpper.split(/\s+/).some((word) => word.startsWith(q))) score = SCORE_WORD_PREFIX;
    else if (ticker.includes(q)) score = SCORE_TICKER_CONTAINS;
    else if (q.length >= 3 && nameUpper.includes(q)) score = SCORE_NAME_CONTAINS;
    else continue;
    const isIngested = ingested.has(ticker);
    if (isIngested) score += INGESTED_BOOST;
    results.push({ ticker, name, score, ingested: isIngested });
  }
  results.sort((a, b) => b.score - a.score || a.ticker.length - b.ticker.length || (a.ticker < b.ticker ? -1 : a.ticker > b.ticker ? 1 : 0));
  return results.slice(0, limit);
}

export function topIsConfident(matches: readonly SymbolMatch[]): boolean {
  if (!matches.length) return false;
  const top = matches[0];
  if (top.score >= SCORE_EXACT_TICKER) return true;
  if (matches.length === 1) return true;
  return top.score >= SCORE_TICKER_PREFIX && matches[1].score <= top.score - 20;
}

"""Symbol search ranking: the way a trading terminal matches a query.

The selectbox's fuzzy matcher treated "NVDA" and "Badger Meter" as neighbors.
A terminal ranks: exact ticker, then ticker prefix, then company-name prefix,
then word starts, then substrings, with companies already in the facts store
boosted. Pure functions, no Streamlit, fully unit-tested.

This module is the reference implementation and the tested spec; the live
keystroke path runs a line-for-line TypeScript mirror in
web/src/features/symbols/rank.ts so results appear without a server round
trip. tests/fixtures/symbol_ranking.json pins both; change the scoring in
both places together and regenerate the fixture.
"""
from __future__ import annotations

SCORE_EXACT_TICKER = 100
SCORE_TICKER_PREFIX = 88
SCORE_NAME_PREFIX = 72
SCORE_WORD_PREFIX = 62
SCORE_TICKER_CONTAINS = 55
SCORE_NAME_CONTAINS = 45
INGESTED_BOOST = 12


def rank_symbols(query: str, directory: dict[str, dict], ingested: set[str],
                 limit: int = 7) -> list[dict]:
    """Ranked matches for a query over {ticker: {name, ...}}."""
    q = query.strip().upper()
    if not q:
        return []
    results = []
    for ticker, meta in directory.items():
        name_upper = (meta.get("name") or "").upper()
        if ticker == q:
            score = SCORE_EXACT_TICKER
        elif ticker.startswith(q):
            score = SCORE_TICKER_PREFIX
        elif name_upper.startswith(q):
            score = SCORE_NAME_PREFIX
        elif any(word.startswith(q) for word in name_upper.split()):
            score = SCORE_WORD_PREFIX
        elif q in ticker:
            score = SCORE_TICKER_CONTAINS
        elif len(q) >= 3 and q in name_upper:
            score = SCORE_NAME_CONTAINS
        else:
            continue
        if ticker in ingested:
            score += INGESTED_BOOST
        results.append({"ticker": ticker, "name": meta.get("name") or ticker,
                        "score": score, "ingested": ticker in ingested})
    results.sort(key=lambda r: (-r["score"], len(r["ticker"]), r["ticker"]))
    return results[:limit]


def top_is_confident(matches: list[dict]) -> bool:
    """Should Enter jump straight to the top match, terminal-style?

    Yes for an exact ticker, a lone match, or a clear leader (a ticker-prefix
    hit well ahead of the runner-up). Otherwise show the ranked list.
    """
    if not matches:
        return False
    top = matches[0]
    if top["score"] >= SCORE_EXACT_TICKER:
        return True
    if len(matches) == 1:
        return True
    return (top["score"] >= SCORE_TICKER_PREFIX
            and matches[1]["score"] <= top["score"] - 20)

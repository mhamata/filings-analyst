"""Resolve the current S&P 500 membership to SEC EDGAR identities."""
from __future__ import annotations

import io
from dataclasses import dataclass

import pandas as pd
import requests

from fa.edgar_client import EdgarClient
from fa.facts import normalize_ticker

SP500_CONSTITUENTS_URL = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"


@dataclass(frozen=True)
class SP500Company:
    index_symbol: str
    sec_ticker: str | None
    cik: int | None
    name: str

    @property
    def resolved(self) -> bool:
        return self.sec_ticker is not None and self.cik is not None


def _ticker_candidates(symbol: str) -> list[str]:
    normalized = normalize_ticker(symbol)
    candidates = [normalized]
    dashed = normalized.replace(".", "-")
    if dashed not in candidates:
        candidates.append(dashed)
    dotted = normalized.replace("-", ".")
    if dotted not in candidates:
        candidates.append(dotted)
    return candidates


def current_membership(*, session: requests.Session | None = None) -> list[dict[str, str]]:
    """Fetch the current membership table and return its symbols and names."""
    http = session or requests.Session()
    response = http.get(
        SP500_CONSTITUENTS_URL,
        headers={"User-Agent": "Filings Analyst S&P 500 loader"},
        timeout=60,
    )
    response.raise_for_status()
    tables = pd.read_html(io.StringIO(response.text))
    if not tables or "Symbol" not in tables[0].columns:
        raise ValueError("S&P 500 membership table was not found")
    table = tables[0]
    return [
        {"symbol": str(row.Symbol).strip(), "name": str(row.Security).strip()}
        for row in table.itertuples(index=False)
    ]


def resolve_current_members(*, client: EdgarClient | None = None,
                            session: requests.Session | None = None) -> list[SP500Company]:
    """Map every current constituent to the SEC's canonical ticker and CIK."""
    edgar = client or EdgarClient()
    ticker_map = edgar.ticker_map()
    by_alias: dict[str, dict] = {}
    for ticker, company in ticker_map.items():
        by_alias.setdefault(normalize_ticker(ticker), {"ticker": ticker, **company})

    resolved: list[SP500Company] = []
    seen_ciks: set[int] = set()
    for member in current_membership(session=session):
        company = next(
            (by_alias.get(candidate) for candidate in _ticker_candidates(member["symbol"])
             if by_alias.get(candidate)),
            None,
        )
        resolved_company = SP500Company(
            index_symbol=member["symbol"],
            sec_ticker=company["ticker"] if company else None,
            cik=company["cik"] if company else None,
            name=company["name"] if company else member["name"],
        )
        if resolved_company.cik is not None and resolved_company.cik in seen_ciks:
            continue
        if resolved_company.cik is not None:
            seen_ciks.add(resolved_company.cik)
        resolved.append(resolved_company)
    if len(resolved) != 500:
        raise ValueError(f"expected 500 S&P 500 companies, found {len(resolved)}")
    return resolved

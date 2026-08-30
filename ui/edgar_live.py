"""Live, LLM-free reads from SEC EDGAR: the full filer directory and per-company
recent filings. These are cheap JSON endpoints (no API key, no tokens spent) —
the only etiquette is a descriptive User-Agent and staying under 10 req/s,
which single cached UI requests never approach.

Caching: the ~10k-entry ticker directory is cached for a day; per-company
submissions for 30 minutes. Set SEC_USER_AGENT in the environment to override
the contact string (the SEC requires one with an email).
"""
from __future__ import annotations

import os
from datetime import datetime

import requests
import streamlit as st

SEC_USER_AGENT = os.environ.get(
    "SEC_USER_AGENT", "FilingsAnalyst class project hamata.mike@gmail.com")
_HEADERS = {"User-Agent": SEC_USER_AGENT, "Accept-Encoding": "gzip, deflate"}

_INTERESTING_FORMS = {"10-K", "10-Q", "8-K", "10-K/A", "10-Q/A", "DEF 14A", "20-F", "6-K"}
_FORM_TITLES = {
    "10-K": "Annual report", "10-Q": "Quarterly report", "8-K": "Current report",
    "10-K/A": "Annual report (amended)", "10-Q/A": "Quarterly report (amended)",
    "DEF 14A": "Proxy statement", "20-F": "Annual report (foreign)", "6-K": "Foreign issuer report",
}


@st.cache_data(ttl=86400, show_spinner=False)
def ticker_directory() -> dict[str, dict]:
    """Every listed ticker EDGAR knows: {ticker: {cik, name}}. Empty if offline."""
    try:
        response = requests.get("https://www.sec.gov/files/company_tickers.json",
                                headers=_HEADERS, timeout=10)
        response.raise_for_status()
        rows = response.json().values()
    except Exception:
        return {}
    return {row["ticker"].upper(): {"cik": int(row["cik_str"]), "name": row["title"]}
            for row in rows}


def _pretty_date(iso_date: str) -> str:
    try:
        return datetime.strptime(iso_date, "%Y-%m-%d").strftime("%b %-d, %Y")
    except ValueError:
        return iso_date


@st.cache_data(ttl=1800, show_spinner=False)
def recent_filings(cik: int, limit: int = 6) -> list[dict] | None:
    """Latest interesting filings for one company, or None if EDGAR unreachable."""
    try:
        response = requests.get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json",
                                headers=_HEADERS, timeout=10)
        response.raise_for_status()
        recent = response.json().get("filings", {}).get("recent", {})
    except Exception:
        return None

    filings = []
    rows = zip(recent.get("form", []), recent.get("filingDate", []),
               recent.get("accessionNumber", []), recent.get("primaryDocument", []),
               recent.get("reportDate", []))
    for form, filed, accession, primary_doc, report_date in rows:
        if form not in _INTERESTING_FORMS:
            continue
        folder = accession.replace("-", "")
        url = (f"https://www.sec.gov/Archives/edgar/data/{cik}/{folder}/{primary_doc}"
               if primary_doc else f"https://www.sec.gov/Archives/edgar/data/{cik}/{folder}/")
        title = _FORM_TITLES.get(form, form)
        if report_date:
            title += f" · period {report_date}"
        filings.append({"form": form, "title": title,
                        "date": _pretty_date(filed), "url": url})
        if len(filings) >= limit:
            break
    return filings

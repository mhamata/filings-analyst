"""Live, model-free reads from SEC EDGAR: the filer directory and per-company
recent filings. Cheap JSON endpoints (no key, no tokens); the etiquette is a
descriptive User-Agent and the shared rate limiter in ``fa.edgar_client``.

The directory is cached for a day; per-company submissions for 30 minutes.
"""
from __future__ import annotations

from datetime import datetime

from api.cache import cached
from fa.edgar_client import EdgarClient

_INTERESTING_FORMS = {"10-K", "10-Q", "8-K", "10-K/A", "10-Q/A", "DEF 14A", "20-F", "6-K"}
_FORM_TITLES = {
    "10-K": "Annual report", "10-Q": "Quarterly report", "8-K": "Current report",
    "10-K/A": "Annual report (amended)", "10-Q/A": "Quarterly report (amended)",
    "DEF 14A": "Proxy statement", "20-F": "Annual report (foreign)", "6-K": "Foreign issuer report",
}


@cached(ttl=86400, maxsize=1)
def _fetch_directory() -> dict[str, dict]:
    # Raises when EDGAR is unreachable so the failure is never cached for a day.
    return EdgarClient().ticker_map()


def ticker_directory() -> dict[str, dict]:
    """Every listed ticker EDGAR knows: {ticker: {cik, name}}. Empty if offline,
    and retried on the next call rather than remembered."""
    try:
        return _fetch_directory()
    except Exception:
        return {}


ticker_directory.clear = _fetch_directory.clear  # type: ignore[attr-defined]


def _pretty_date(iso_date: str) -> str:
    try:
        return datetime.strptime(iso_date, "%Y-%m-%d").strftime("%b %-d, %Y")
    except ValueError:
        return iso_date


@cached(ttl=1800)
def recent_filings(cik: int, limit: int = 6) -> list[dict] | None:
    """Latest interesting filings for one company, or None if EDGAR is unreachable."""
    try:
        recent = EdgarClient().submissions(cik).get("filings", {}).get("recent", {})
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
        filings.append({"form": form, "title": title, "date": _pretty_date(filed),
                        "filed": filed, "accession": accession, "url": url})
        if len(filings) >= limit:
            break
    return filings

"""Lazy, read-only feeds for company headlines, filed events and ownership reports."""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

from api import runtime
from api.activity_schemas import ActivityEvent, ActivityKind, ActivityOut, FilingItem, InsiderOwner, InsiderTransaction, NewsItem
from api.services import activity_sources as sources, documents
from api.services.calendar_cache import cached_calendar_read
from fa import demo_data
from fa.edgar_client import EdgarClient

ITEM_LABELS = {
    "1.01": "Entry into a Material Definitive Agreement", "1.02": "Termination of a Material Definitive Agreement",
    "1.03": "Bankruptcy or Receivership", "1.04": "Mine Safety Reporting", "1.05": "Material Cybersecurity Incidents",
    "2.01": "Completion of Acquisition or Disposition of Assets", "2.02": "Results of Operations and Financial Condition",
    "2.03": "Creation of a Direct Financial Obligation", "2.04": "Triggering Events That Accelerate Financial Obligations",
    "2.05": "Costs Associated with Exit or Disposal Activities", "2.06": "Material Impairments",
    "3.01": "Delisting Notice or Listing Standards", "3.02": "Unregistered Sales of Equity Securities",
    "3.03": "Material Modification to Rights of Security Holders", "4.01": "Changes in Certifying Accountant",
    "4.02": "Non-Reliance on Previously Issued Financial Statements", "5.01": "Changes in Control",
    "5.02": "Directors, Officers and Compensation Arrangements", "5.03": "Amendments to Charter or Bylaws",
    "5.04": "Temporary Suspension of Trading Under Employee Benefit Plans", "5.05": "Code of Ethics Changes or Waivers",
    "5.06": "Change in Shell Company Status", "5.07": "Submission of Matters to a Vote of Security Holders",
    "5.08": "Shareholder Director Nominations", "6.01": "ABS Informational and Computational Material",
    "6.02": "Change of Servicer or Trustee", "6.03": "Change in Credit Enhancement or Other External Support",
    "6.04": "Failure to Make a Required Distribution", "6.05": "Securities Act Updating Disclosure",
    "7.01": "Regulation FD Disclosure", "8.01": "Other Events", "9.01": "Financial Statements and Exhibits",
}
MAX_FORM4_FILINGS = 5
_HEALTHY = runtime.Availability.HEALTHY


def _company(ticker: str) -> dict | None:
    with documents._connection() as connection:
        rows = documents._query(connection, f"select cik, name from companies where cik={documents._COMPANY_CIK}", (ticker, ticker))
    return rows[0] if rows else None


def _unavailable(ticker: str, kind: ActivityKind, message: str, source: str, source_url: str | None) -> ActivityOut:
    return ActivityOut(ticker=ticker, kind=kind, source=source, source_url=source_url,
                       availability=runtime.Availability.UNAVAILABLE, is_synthetic=False, message=message,
                       checked_at=datetime.now(timezone.utc), coverage_note="No synthetic replacement is used for an unavailable live source.")


@cached_calendar_read(lambda data: data.availability is _HEALTHY, maxsize=64)
def _news(ticker: str) -> ActivityOut:
    url = f"https://finance.yahoo.com/quote/{ticker}/news/"
    try:
        payload, checked_at = sources.news_read(ticker)
        items, omitted = sources.parse_news(payload, ticker, checked_at)
    except Exception:
        return _unavailable(ticker, "news", "The headline provider could not be read. Please retry.", "Yahoo Finance headline metadata", url)
    return ActivityOut(ticker=ticker, kind="news", news=items, source="Yahoo Finance headline metadata", source_url=url,
                       availability=runtime.Availability.DEGRADED if omitted else _HEALTHY, is_synthetic=False,
                       checked_at=checked_at, more_available=len(items) >= 20,
                       message="External headlines are display context, not verified filing evidence. Article bodies are not downloaded."
                               + (f" {omitted} records with missing or inconsistent source metadata were omitted." if omitted else ""),
                       coverage_note="Up to 20 provider-ranked headlines explicitly tagged with this ticker. This is not a complete news archive; community sources may be absent.")


@cached_calendar_read(lambda data: data.availability is _HEALTHY, maxsize=64)
def _events(ticker: str) -> ActivityOut:
    try:
        with documents._connection() as connection:
            rows = documents._query(connection, f"""
                select f.accession,f.form,f.filing_date,f.primary_doc,f.cik,f.items,
                       (f.status='ingested' and exists(select 1 from documents d where d.accession=f.accession)) as can_read
                from filings f where f.cik={documents._COMPANY_CIK}
                    and f.form in ('8-K','8-K/A','DEF 14A')
                order by f.filing_date desc,f.accession desc limit 41
            """, (ticker, ticker))
    except runtime.DataUnavailable:
        return _unavailable(ticker, "events", "Registered filing events could not be read. Please retry.", "SEC EDGAR · registered filings", None)
    events = []
    for row in rows[:40]:
        codes = list(dict.fromkeys(re.findall(r"\b\d\.\d{2}\b", str(row.get("items") or ""))))
        items = [FilingItem(code=code, label=ITEM_LABELS.get(code, "Item label unavailable")) for code in codes]
        title = "Proxy statement" if row["form"] == "DEF 14A" else "; ".join(item.label for item in items[:2]) if items else "Current report · Item metadata unavailable"
        events.append(ActivityEvent(id=row["accession"], accession=row["accession"], filing_date=row["filing_date"],
                                    form=row["form"], title=title, items=items, can_read=bool(row["can_read"]),
                                    source_url=EdgarClient.document_url(row["cik"], row["accession"], row["primary_doc"]) if row.get("primary_doc") else None))
    return ActivityOut(ticker=ticker, kind="events", events=events, source="SEC EDGAR · registered filings", source_url=None,
                       availability=_HEALTHY, is_synthetic=False, checked_at=datetime.now(timezone.utc),
                       message="Dates are SEC filing dates. Item labels describe the filed categories; no announcement date or event narrative is inferred.",
                       coverage_note="The 40 latest registered 8-K, 8-K/A and proxy filings. Registration may be incomplete; reader links require the exact filing to be indexed.", more_available=len(rows) > 40)


def form4_candidates(payload: dict, cik: int) -> list[dict]:
    if int(payload.get("cik") or 0) != cik:
        raise ValueError("SEC issuer identity did not match.")
    recent = payload.get("filings", {}).get("recent")
    if not isinstance(recent, dict) or not isinstance(recent.get("form"), list):
        raise ValueError("The SEC recent filing list was unavailable.")
    rows = []
    for index, form in enumerate(recent["form"][:2000]):
        if form not in {"4", "4/A"}: continue
        try:
            accession = recent["accessionNumber"][index]
            filed = date.fromisoformat(recent["filingDate"][index])
            primary = recent["primaryDocument"][index]
            if not re.fullmatch(r"\d{10}-\d{2}-\d{6}", accession) or not re.fullmatch(r"(?:xsl[A-Za-z0-9_-]+/)?[A-Za-z0-9_.-]+\.xml", primary): continue
            filename = primary.split("/")[-1]
            rows.append({"accession": accession, "filing_date": filed,
                         "xml_url": EdgarClient.document_url(cik, accession, filename),
                         "source_url": EdgarClient.document_url(cik, accession, primary)})
        except (KeyError, IndexError, ValueError, TypeError): continue
    return sorted(rows, key=lambda row: (row["filing_date"], row["accession"]), reverse=True)


def _ownership_file(cik: int, filing: dict) -> list[InsiderTransaction] | None:
    try:
        content, fetched_at = sources.sec_read(filing["xml_url"], immutable=True)
        return sources.parse_form4(content, issuer_cik=cik, accession=filing["accession"], filing_date=filing["filing_date"], source_url=filing["source_url"], fetched_at=fetched_at)
    except Exception:
        return None


@cached_calendar_read(lambda data: data.availability is _HEALTHY, maxsize=64)
def _insiders(ticker: str) -> ActivityOut:
    source_url = None
    try:
        company = _company(ticker)
        if company is None:
            return _unavailable(ticker, "insiders", "This ticker has no registered SEC issuer identity.", "SEC EDGAR · Form 4 XML", None)
        cik = int(company["cik"])
        source_url = f"https://www.sec.gov/edgar/browse/?CIK={cik}&owner=only"
        content, checked_at = sources.sec_read(f"https://data.sec.gov/submissions/CIK{cik:010d}.json", immutable=False)
        candidates = form4_candidates(json.loads(content), cik)
        with ThreadPoolExecutor(max_workers=3) as executor:
            results = list(executor.map(lambda filing: _ownership_file(cik, filing), candidates[:MAX_FORM4_FILINGS]))
    except Exception:
        return _unavailable(ticker, "insiders", "SEC ownership reports could not be read. Please retry.", "SEC EDGAR · Form 4 XML", source_url)
    failed = sum(result is None for result in results)
    transactions = [row for result in results if result is not None for row in result]
    transactions.sort(key=lambda row: (row.transaction_date or date.min, row.filing_date, row.id), reverse=True)
    return ActivityOut(ticker=ticker, kind="insiders", transactions=transactions[:300], source="SEC EDGAR · Form 4 XML", source_url=source_url,
                       availability=runtime.Availability.UNAVAILABLE if results and failed == len(results) else runtime.Availability.DEGRADED if failed or len(transactions) > 300 else _HEALTHY,
                       is_synthetic=False, checked_at=checked_at, filings_read=len(results) - failed,
                       more_available=len(candidates) > MAX_FORM4_FILINGS or len(transactions) > 300,
                       message="Transactions retain their filed codes, dates, owners and footnotes. Awards, exercises and withholding are not open-market purchases or sales."
                               + (f" {failed} selected filing(s) could not be read." if failed else ""),
                       coverage_note="Up to 300 transactions from the five most recent Form 4/4-A filings in the current SEC issuer index. This is not a complete 90-day history. Amendments and joint owners are not added into a net-buying or selling total.")


def _demo(ticker: str, kind: ActivityKind) -> ActivityOut:
    company = demo_data.COMPANIES.get(ticker)
    name = company.name if company else ticker
    checked_at = datetime(2026, 9, 6, 12, tzinfo=timezone.utc)
    result = ActivityOut(ticker=ticker, kind=kind, source="DEMO · SYNTHETIC", source_url=None,
                         availability=_HEALTHY, is_synthetic=True, checked_at=checked_at,
                         message="Synthetic example activity, people, dates and values; not live articles or filed transactions.", coverage_note="Fixed synthetic examples for the prototype workspace.")
    if kind == "news":
        result.news = [NewsItem(id=f"demo-news-{ticker}-{index}", ticker=ticker, title=title, publisher=publisher,
                               published_at=checked_at.replace(day=6-index), url=None, source_tier=tier,
                               category=category, classification_note="Synthetic headline and classification.", related_tickers=[ticker])
                       for index, (title, publisher, tier, category) in enumerate([
                           (f"{name} prepares its next business update", "Demo company IR", "official", "company"),
                           (f"Regulatory developments affecting {name}", "Demo press", "press", "regulatory"),
                           (f"Readers discuss {name}'s annual filing", "Demo community", "community", "community")])]
    elif kind == "events":
        result.events = [ActivityEvent(id=filing["accession"], accession=filing["accession"],
                                      filing_date=filing["filing_date"], form=filing["form"],
                                      title="Synthetic earnings release", items=[FilingItem(code="2.02", label=ITEM_LABELS["2.02"])],
                                      source_url=None, can_read=True)
                         for filing, _document, _text, _chunks in documents._demo_sources()
                         if filing["ticker"] == ticker and filing["form"] == "8-K"]
    else:
        owner = InsiderOwner(name="A. Patel · synthetic person", cik=None, roles=["Officer"], officer_title="Chief Financial Officer")
        result.transactions = [InsiderTransaction(id=f"demo-insider-{ticker}-{index}", accession=f"DEMO-{ticker}-FORM4-{index}", form="4",
                                                 filing_date=date(2026, 9, 3)-timedelta(days=index), transaction_date=date(2026, 9, 2)-timedelta(days=index),
                                                 owners=[owner], security_type="non_derivative", security_title="Synthetic common shares",
                                                 code=code, transaction_type=sources.CODE_LABELS[code], shares=1000*(index+1),
                                                 price=price, value=1000*(index+1)*price if price is not None else None, price_currency="USD",
                                                 acquired_disposed="D" if code == "S" else "A", ownership="D", shares_after=None,
                                                 exercise_price=None, underlying_security=None, underlying_shares=None,
                                                 footnotes=["Synthetic example; no real Form 4 exists for this row."], source_url=None,
                                                 source_fetched_at=None, data_note="Synthetic values; no filing evidence.")
                               for index, (code, price) in enumerate([("S", 100), ("P", 99), ("A", None)])]
        result.filings_read = 3
    return result


def activity_view(ticker: str, kind: ActivityKind) -> ActivityOut:
    if runtime.runtime_status().effective_mode is runtime.AppMode.DEMO:
        return _demo(ticker, kind)
    return {"news": _news, "events": _events, "insiders": _insiders}[kind](ticker)

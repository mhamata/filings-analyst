"""Only explicit indexed earnings text can establish a historical release date.

Item 2.02 alone is insufficient: delivery updates and notices of future earnings
also use it. Printed fiscal period ends, conference dates and filenames are not
release dates. A missing dateline leaves a separately labelled SEC filing event.
"""
from __future__ import annotations

import calendar
import re
from collections import defaultdict
from datetime import date, datetime, timezone

from api import runtime
from api.reported_earnings_schemas import ReportedEarningsEvent, ReportedEarningsOut
from api.services import documents
from api.services.calendar_cache import cached_calendar_read

MAX_FILINGS = 4
MAX_DOCUMENTS = 2
MAX_CHUNKS = 3
MONTHS = {name.lower(): index for index, name in enumerate(calendar.month_name) if name}
MONTHS.update({name.lower(): index for index, name in enumerate(calendar.month_abbr) if name})
MONTHS["sept"] = 9
_DATE = re.compile(r"\b(" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")\.?\s+(\d{1,2}),?\s+(20\d{2})\b", re.I)
_QUARTER = r"(?:first|second|third|fourth|[1-4](?:st|nd|rd|th))[- ]quarter"
_RESULT = re.compile(rf"\b(?:reports|announces|reported|announced)\s+(?:(?:record|financial)\s+)?(?:results|{_QUARTER}\s+(?:20\d{{2}}\s+)?(?:financial\s+)?results)\b", re.I)
_CURRENT = re.compile(rf"\btoday\s+(?:announced|reported)\s+(?:(?:its|the following|record|financial)\s+)*(?:results|revenue|{_QUARTER}\s+(?:20\d{{2}}\s+)?financial results)\b", re.I)


def _read_sources(tickers: tuple[str, ...]) -> tuple[list[dict], list[str], bool]:
    with documents._connection() as connection:
        companies = documents._query(connection, """select requested.ticker, co.cik, co.name
            from unnest(%s::text[]) requested(ticker) join companies co on co.cik = coalesce(
                (select ct.cik from company_tickers ct where ct.ticker=requested.ticker limit 1),
                (select c.cik from companies c where c.ticker=requested.ticker limit 1))""", (list(tickers),))
        if not companies:
            return [], list(tickers), False
        versions = documents._query(connection, """select company.cik, f.* from unnest(%s::bigint[]) company(cik)
            join lateral(select accession, form, filing_date, report_date from filings
                where cik=company.cik and status='ingested' and form in ('8-K','8-K/A')
                  and items ~ '(^|[^0-9])2[.]02([^0-9]|$)'
                  and filing_date >= current_date - interval '400 days'
                order by filing_date desc, accession desc limit %s) f on true""", (list({company["cik"] for company in companies}), MAX_FILINGS+1))
        selected, counts = [], defaultdict(int)
        for version in versions:
            counts[version["cik"]] += 1
            if counts[version["cik"]] <= MAX_FILINGS:
                selected.append(version)
        rows = documents._query(connection, """select d.accession,d.id as document_id,d.filename,d.doc_type,d.url,
                ch.id as chunk_id,ch.ordinal,left(ch.content,8000) as content
            from unnest(%s::text[]) selected(accession)
            join lateral(select * from documents where accession=selected.accession and doc_type='ex99'
                order by id limit %s) d on true
            join lateral(select id,ordinal,content from chunks where document_id=d.id
                order by ordinal,id limit %s) ch on true
            order by d.accession,d.id,ch.ordinal""", ([version["accession"] for version in selected], MAX_DOCUMENTS, MAX_CHUNKS)) if selected else []
        by_accession = {version["accession"]: version for version in selected}
        company_by_cik = defaultdict(list)
        for company in companies:
            company_by_cik[company["cik"]].append(company)
        output = []
        for row in rows:
            version = by_accession[row["accession"]]
            for company in company_by_cik[version["cik"]]:
                output.append({**row, **version, "ticker": company["ticker"], "company": company["name"]})
        return output, sorted(set(tickers) - {company["ticker"] for company in companies}), any(count > MAX_FILINGS for count in counts.values())


def _joined(blocks: list[dict]) -> str:
    result = ""
    for block in blocks:
        text = block["content"]
        overlap = next((length for length in range(min(len(result), len(text), 1500), 0, -1) if result.endswith(text[:length])), 0)
        result += ("\n\n" if result and not overlap else "") + text[overlap:]
    return result


def _qualifies(text: str) -> bool:
    flat = re.sub(r"\s+", " ", text)
    def is_results(match) -> bool:
        # “Announces financial results conference call” announces a call, not
        # completed results. Qualifiers after the matching phrase matter.
        return bool(match and not re.search(r"\b(?:conference call|webcast|release date|announcement date|schedule|call details)\b",
            flat[match.start():match.end()+80], re.I))
    current = bool(is_results(_CURRENT.search(flat)) and re.search(r"\bquarter\b", flat, re.I))
    titled_results = bool(is_results(_RESULT.search(flat[:2200])) and re.search(_QUARTER, flat[:2200], re.I))
    # Dated shareholder letters and quarterly results decks need their own
    # explicit current financial content; a delivery count is insufficient.
    letter = bool(re.search(r"Fellow shareholders", flat[:1000], re.I) and re.search(r"\bQ[1-4] revenue (?:grew|increased|declined|decreased)\b", flat[:2400], re.I))
    deck = bool(re.search(r"\bQ[1-4] 20\d{2} Update\b", flat[:600], re.I)
                and "Financial Summary" in flat[:1000] and re.search(r"\bGAAP net income\b", flat[:6000], re.I))
    return current or titled_results or letter or deck


def _release_date(blocks: list[dict], filing_date: date, today: date) -> tuple[date | None, dict | None, str]:
    candidates = []
    for block in blocks:
        text = block["content"]
        for match in _DATE.finditer(text):
            before, after = text[max(0, match.start()-130):match.start()], text[match.end():match.end()+260]
            # A dateline precedes today's announcement, or is a standalone date
            # directly introducing a shareholder letter. A call date never does.
            dateline = bool(re.search(r"(?:[–—―-]|,)\s*$", before) or re.search(r"\(BUSINESS WIRE\)\s*$", before, re.I))
            announcement = bool(re.match(r"\s*[–—―-]\s*.{1,180}?\btoday\s+(?:announced|reported)\b", after, re.I))
            letter = bool(re.match(r"\s*Fellow shareholders\s*,", after, re.I) and (not before.strip() or before.endswith("\n\n")))
            if not (dateline and announcement or letter):
                continue
            try:
                value = date(int(match[3]), MONTHS[match[1].lower()], int(match[2]))
            except ValueError:
                continue
            if value > filing_date or value > today:
                continue
            excerpt = text[max(0, match.start()-130):match.end()+260].strip()
            candidates.append((value, block, excerpt))
    dates = {candidate[0] for candidate in candidates}
    return candidates[0] if len(dates) == 1 else (None, None, "")


def _period(text: str) -> str | None:
    flat = re.sub(r"\s+", " ", text)
    announcement = _CURRENT.search(flat)
    # Comparatives later in a release are not the reported period. Restrict the
    # search to its heading and explicit opening results sentence.
    opening = flat[:announcement.start()] if announcement else flat[:600]
    if announcement:
        statement = flat[announcement.start():announcement.start()+380]
        ended = re.search(r"\bended\s+" + _DATE.pattern, statement, re.I)
        opening += " " + (statement[:ended.end()] if ended else re.split(r"\b(?:compared|versus|year.over.year)\b", statement, flags=re.I)[0])
        duration = re.search(r"\b((?:fiscal\s+)?year|(?:three|six|nine|twelve|3|6|9|12)\s+months|(?:first|second)\s+half(?:[- ]year)?)\s+ended\s+" + _DATE.pattern,
            statement[:ended.end()] if ended else statement, re.I)
        if duration:
            return duration[0]
    patterns = [rf"(?:fiscal\s+)?20\d{{2}}\s+{_QUARTER}", rf"{_QUARTER}\s+(?:of\s+)?(?:fiscal\s+)?20\d{{2}}",
                rf"{_QUARTER}\s+and\s+(?:fiscal\s+|full year\s+)?20\d{{2}}",
                r"\bQ[1-4]\s+(?:FY\s*)?20\d{2}\b"]
    for pattern in patterns:
        match = re.search(pattern, opening, re.I)
        if match:
            return match[0]
    # A generic “ended” date is not enough to invent a quarter duration.
    if announcement and ended and re.search(r"\bquarter\b.{0,100}\bended\b", statement[:ended.end()], re.I):
        return "Quarter " + ended[0]
    return None


def parse_event(blocks: list[dict], today: date) -> ReportedEarningsEvent | None:
    blocks = sorted(blocks, key=lambda block: (block["ordinal"], block["chunk_id"]))
    text = _joined(blocks)
    if not _qualifies(text):
        return None
    first = blocks[0]
    published, date_block, excerpt = _release_date(blocks, first["filing_date"], today)
    source_block = date_block or next((block for block in blocks if _qualifies(block["content"])), first)
    filing = {key: first[key] for key in ("ticker", "company", "cik", "accession", "form", "filing_date", "report_date")}
    identity = documents._identity(filing, {"id": first["document_id"], "filename": first["filename"],
                                           "doc_type": first["doc_type"], "url": first["url"]}, synthetic=False)
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.split("\n") if line.strip()]
    title = next((line for line in lines if len(line) <= 220 and _RESULT.search(line)), None)
    title = title or ("Quarterly shareholder letter" if "Fellow shareholders" in text else "Quarterly financial results")
    return ReportedEarningsEvent(id=f"reported-{first['ticker']}-{first['accession']}-{first['document_id']}",
        ticker=first["ticker"], company=first["company"], title=title, date=published or first["filing_date"],
        date_basis="release_date" if published else "filing_date", release_date=published, filing_date=first["filing_date"],
        fiscal_period=_period(text), source=identity, chunk_id=source_block["chunk_id"],
        source_excerpt=excerpt if published else source_block["content"][:1200],
        date_note=("Release date is explicitly printed in the indexed exhibit; release time is not verified."
                   if published else "Release date was not verified in the inspected exhibit passages. This row is placed on its SEC filing date; conference dates and fiscal period ends are not substituted."))


@cached_calendar_read(lambda result: result.availability is runtime.Availability.HEALTHY, maxsize=32)
def _live(tickers: tuple[str, ...]) -> ReportedEarningsOut:
    checked = datetime.now(timezone.utc)
    try:
        rows, missing, more = _read_sources(tickers)
    except runtime.DataUnavailable:
        return ReportedEarningsOut(tickers=list(tickers), source="SEC · indexed earnings exhibits", is_synthetic=False,
            availability=runtime.Availability.UNAVAILABLE, checked_at=checked,
            coverage_note="No synthetic replacement is used when indexed releases are unavailable.", message="Indexed earnings releases could not be read. Please retry.")
    grouped = defaultdict(list)
    for row in rows:
        grouped[(row["ticker"], row["accession"], row["document_id"])].append(row)
    events = [event for blocks in grouped.values() if (event := parse_event(blocks, checked.date()))]
    events.sort(key=lambda event: (event.date, event.filing_date, event.id), reverse=True)
    no_events = sorted(set(tickers) - {event.ticker for event in events})
    return ReportedEarningsOut(tickers=list(tickers), events=events, source="SEC · indexed earnings exhibits", is_synthetic=False,
        availability=runtime.Availability.DEGRADED if missing else runtime.Availability.HEALTHY,
        checked_at=checked, missing_tickers=no_events, more_available=more,
        message="Historical earnings sources only. Release dates and SEC filing dates are labelled separately; no current financial figures are copied onto older releases.",
        coverage_note="Latest 4 indexed Item 2.02 8-K/8-K/A filings per selected company within 400 days, up to 2 earnings exhibits and their first 3 passages each. Production updates and future announcements are excluded. Missing companies or dates do not establish that no announcement occurred.")


def reported_earnings_view(tickers: tuple[str, ...]) -> ReportedEarningsOut:
    if runtime.runtime_status().effective_mode is runtime.AppMode.DEMO:
        return ReportedEarningsOut(tickers=list(tickers), source="DEMO · SYNTHETIC", is_synthetic=True,
            availability=runtime.Availability.UNAVAILABLE, checked_at=datetime(2026, 9, 6, 12, tzinfo=timezone.utc),
            coverage_note="The original demo calendar retains synthetic reported rows; indexed historical exhibits are a live-only source.",
            message="The demo has no verified dated earnings-exhibit history.")
    return _live(tickers)

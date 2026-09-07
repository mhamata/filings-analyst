"""Bounded indexed company announcements can corroborate upcoming release dates.

No model or external provider is used. A conference-call date, report-period end,
filing date, or Item 2.02 label never establishes a results release date. The
limited indexed corpus cannot establish that no company announcement exists.
"""
from __future__ import annotations

import calendar
import hashlib
import re
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from urllib.parse import unquote, urlsplit

from api import runtime
from api.calendar_schemas import CalendarFeedStatus, EarningsAnnouncement, EarningsDateEstimate, EarningsEvent
from api.services import documents
from api.services.calendar_cache import cached_calendar_read
from fa.present.safety import SEC_HOSTS, safe_https_url

MAX_FILINGS = 8
MAX_DOCUMENTS = 3
MAX_CHUNKS = 3
MAX_CHARS = 8000
LOOKBACK_DAYS = 180
HORIZON_DAYS = 90
MONTHS = {name.lower(): number for number, name in enumerate(calendar.month_name) if name}
MONTHS.update({name.lower(): number for number, name in enumerate(calendar.month_abbr) if name})
MONTHS["sept"] = 9
_DATE = re.compile(r"\bon\s+(?:(?P<weekday>Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),?\s+)?(?P<month>"
    + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")\.?\s+(?P<day>\d{1,2}),?\s+(?P<year>20\d{2})\b", re.I)
_OTHER_DATE = re.compile(r"\b(?:" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")\.?\s+\d{1,2},?\s+20\d{2}\b", re.I)
_INTENT = re.compile(r"\b(?:will|plans?\s+to|is\s+scheduled\s+to|expects?\s+to)\s+(?:publicly\s+)?(?:post|publish|release|report|announce)\b", re.I)
_RESULTS = re.compile(r"\b(?:financial\s+)?(?:results|earnings)\b", re.I)
_CALL = re.compile(r"\b(?:conference\s+call|webcast|(?:and\s+)?(?:will\s+)?(?:host|hold)\s+(?:a\s+|an\s+|its\s+)?)\b", re.I)
_CHANGE = re.compile(r"\b(?:cancel\w*|postpon\w*|reschedul\w*|delay\w*|mov(?:e(?:s|d)?|ing)|shift(?:s|ed|ing)?|withdraw\w*|withdrew|chang(?:e(?:s|d)?|ing)|no\s+longer|not\s+(?:be\s+)?(?:report|release|publish|announce)|previously\s+(?:announced|scheduled))\b", re.I)
_UNCERTAIN = re.compile(r"\b(?:not|no|may|might|if|unless|subject\s+to|tentative\w*)\b", re.I)
_CORPORATE = re.compile(r"\b(?:incorporated|inc|corporation|corp|company|co|limited|ltd|plc)\b", re.I)
_QUARTERS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "1st": 1, "2nd": 2, "3rd": 3, "4th": 4}
_Q = r"(?:Q([1-4])|(" + "|".join(_QUARTERS) + r")[ -]quarter)"
_PERIOD = re.compile(r"\b(?:fiscal\s+(?:year\s+)?(20\d{2})\s+)?" + _Q + r"(?:\s+(?:of\s+)?(fiscal\s+(?:year\s+)?|FY\s*)?(20\d{2}))?\b", re.I)


def _read_sources(tickers: tuple[str, ...], today: date) -> tuple[list[dict], list[str], bool]:
    """Three bounded read-only queries, including one-row truncation sentinels."""
    with documents._connection() as connection:
        companies = documents._query(connection, """select requested.ticker,co.cik,co.name
            from unnest(%s::text[]) requested(ticker) join companies co on co.cik=coalesce(
                (select ct.cik from company_tickers ct where ct.ticker=requested.ticker limit 1),
                (select c.cik from companies c where c.ticker=requested.ticker limit 1))""", (list(tickers),))
        if not companies:
            return [], list(tickers), False
        versions = documents._query(connection, """select company.cik,f.* from unnest(%s::bigint[]) company(cik)
            join lateral(select accession,form,filing_date,report_date from filings
                where cik=company.cik and status='ingested' and form in ('8-K','8-K/A')
                    and filing_date between %s and %s
                order by filing_date desc,accession desc limit %s) f on true""",
            (sorted({company["cik"] for company in companies}), today-timedelta(days=LOOKBACK_DAYS), today, MAX_FILINGS+1))
        selected, counts = [], defaultdict(int)
        for version in versions:
            counts[version["cik"]] += 1
            if counts[version["cik"]] <= MAX_FILINGS:
                selected.append(version)
        rows = documents._query(connection, """select d.accession,d.id as document_id,d.filename,d.doc_type,d.url,
                ch.id as chunk_id,ch.ordinal,left(ch.content,%s) as content,length(ch.content) as content_length
            from unnest(%s::text[]) selected(accession)
            join lateral(select * from documents where accession=selected.accession and doc_type in ('primary','ex99')
                order by case when doc_type='ex99' then 0 else 1 end,id limit %s) d on true
            join lateral(select id,ordinal,content from chunks where document_id=d.id
                order by ordinal,id limit %s) ch on true
            order by d.accession,case when d.doc_type='ex99' then 0 else 1 end,d.id,ch.ordinal,ch.id""",
            (MAX_CHARS, [version["accession"] for version in selected], MAX_DOCUMENTS+1, MAX_CHUNKS+1)) if selected else []
        by_accession = {version["accession"]: version for version in selected}
        by_cik = defaultdict(list)
        for company in companies:
            by_cik[company["cik"]].append(company)
        document_ids, chunk_counts = defaultdict(list), defaultdict(int)
        output, more = [], any(count > MAX_FILINGS for count in counts.values())
        for row in rows:
            ids = document_ids[row["accession"]]
            if row["document_id"] not in ids:
                ids.append(row["document_id"])
            chunk_counts[row["document_id"]] += 1
            if len(ids) > MAX_DOCUMENTS or chunk_counts[row["document_id"]] > MAX_CHUNKS:
                more = True
                continue
            if row["content_length"] > MAX_CHARS:
                # A truncated passage cannot have the advertised full-passage digest.
                more = True
                continue
            version = by_accession[row["accession"]]
            for company in by_cik[version["cik"]]:
                output.append({**row, **version, "ticker": company["ticker"], "company": company["name"]})
        missing = sorted(set(tickers) - {company["ticker"] for company in companies})
        return output, missing, more


def _normalize_company(value: str) -> str:
    return re.sub(r"\s+", " ", _CORPORATE.sub(" ", re.sub(r"[^\w\s]", " ", value))).strip().lower()


def _issuer_subject(text: str, position: int, company: str) -> bool:
    name = _normalize_company(company)
    if not name:
        return False
    prefix = text[max(0, position-250):position]
    subject = re.split(r"\n|(?<=[.!?])\s+(?=[A-Z])|[—–]|--", prefix)[-1]
    subject = re.sub(r"\([^)]{0,100}\)\s*$", "", subject)
    # The old suffix/pronoun shortcut confused subsidiaries and quoted peers
    # with the issuer. This bounded parser requires the complete issuer subject.
    return _normalize_company(subject) == name


def _period(clause: str) -> str | None:
    readings = set()
    for match in _PERIOD.finditer(clause):
        before_year, numeric, word, fiscal, after_year = match.groups()
        quarter = int(numeric) if numeric else _QUARTERS[word.lower()]
        year = before_year or after_year
        readings.add(f"Q{quarter}" + (f" {'FY' if before_year or fiscal else ''}{year}" if year else " (year unannounced)"))
    return next(iter(readings)) if len(readings) == 1 else None


def _financial_results(text: str) -> bool:
    """The same results object qualifies both release and changed-date notices."""
    return bool(re.search(r"\b(?:financial\s+results|earnings)\b", text, re.I)
                or _RESULTS.search(text) and _period(text) is not None)


def _source_identity(row: dict, today: date):
    if (not documents.valid_ticker(row["ticker"]) or row["form"] not in {"8-K", "8-K/A"}
            or not re.fullmatch(r"\d{10}-\d{2}-\d{6}", row["accession"])
            or not today-timedelta(days=LOOKBACK_DAYS) <= row["filing_date"] <= today
            or row["doc_type"] not in {"primary", "ex99"}
            or row["document_id"] <= 0 or row["chunk_id"] <= 0):
        return None
    url = safe_https_url(row.get("url"), expected_hosts=SEC_HOSTS)
    expected = f"/Archives/edgar/data/{row['cik']}/{row['accession'].replace('-', '')}/{row['filename']}"
    if not url or unquote(urlsplit(url).path) != expected:
        return None
    return documents._identity({key: row[key] for key in ("ticker", "company", "cik", "accession", "form", "filing_date", "report_date")},
        {"id": row["document_id"], "filename": row["filename"], "doc_type": row["doc_type"], "url": url}, synthetic=False)


def parse_announcements(row: dict, today: date, checked: datetime) -> list[EarningsAnnouncement]:
    """Only an explicit issuer results-release sentence can confirm a date."""
    try:
        identity = _source_identity(row, today)
        text = row["content"]
    except (KeyError, TypeError, ValueError):
        return []
    if identity is None or len(text) > MAX_CHARS:
        return []
    found = []
    for intent in _INTENT.finditer(text):
        if not _issuer_subject(text, intent.start(), row["company"]):
            continue
        # Stay in one statement. Adjacent sentences about calls or prior dates
        # do not donate dates, sessions, or fiscal periods to this announcement.
        clause = re.split(r"\n\s*\n|(?<=[.!?])\s+(?=[A-Z])", text[intent.start():intent.start()+700], maxsplit=1)[0]
        call = _CALL.search(clause)
        if call:
            clause = clause[:call.start()]
        result = _RESULTS.search(clause)
        if (not result or result.start() > 220 or _UNCERTAIN.search(clause)
                or _CHANGE.search(text[max(0, intent.start()-90):intent.start()+len(clause)])):
            continue
        if not _financial_results(clause):
            continue
        if re.search(r"\b(?:calendar|schedule|guidance|forecasts?|estimates?|(?:release|announcement|reporting)\s+date)\b", clause, re.I):
            continue
        candidates = []
        for match in _DATE.finditer(clause, result.end()):
            if re.search(r"\b(?:ended|ending|ends)\s*$", clause[:match.start()], re.I):
                continue
            # A date range or alternative date is not one confirmed day. Dates
            # before this clause (such as quarter ends) cannot donate a year.
            if (_OTHER_DATE.search(clause[match.end():])
                    or re.match(r"\s*(?:,\s*)?(?:or|through|to|until|and)\b", clause[match.end():], re.I)):
                candidates = []
                break
            try:
                value = date(int(match["year"]), MONTHS[match["month"].lower()], int(match["day"]))
            except ValueError:
                continue
            if match["weekday"] and value.strftime("%A").lower() != match["weekday"].lower():
                continue
            if row["filing_date"] <= value and today <= value <= today+timedelta(days=HORIZON_DAYS):
                candidates.append(value)
        if len(set(candidates)) != 1:
            continue
        before = bool(re.search(r"\b(?:before|prior to)\s+(?:the\s+)?(?:market\s+open|opening\s+of\s+(?:the\s+)?market)\b", clause, re.I))
        after = bool(re.search(r"\bafter\s+(?:the\s+)?(?:market\s+close|close\s+of\s+(?:the\s+)?market)\b", clause, re.I))
        if before and after:
            continue
        session = "Before open" if before else "After close" if after else "Time unannounced"
        excerpt = text[max(0, intent.start()-min(180, intent.start())):intent.start()+len(clause)].strip()
        found.append(EarningsAnnouncement(source=identity, chunk_id=row["chunk_id"], source_excerpt=excerpt,
            source_sha256=hashlib.sha256(text.encode()).hexdigest(), release_date=candidates[0], release_session=session,
            fiscal_period=_period(clause), checked_at=checked,
            date_note="The company explicitly schedules results in this indexed passage. SEC filing date is separate; conference-call times and fiscal period ends are not release dates. Exact release clock time is not extracted."))
    return found


def _cancelled(rows: list[dict]) -> bool:
    # Ambiguous corrections require source review; do not silently keep the old
    # confirmed date because an unparsed cancellation was encountered later.
    return any(_financial_results(row["content"][max(0, match.start()-160):match.end()+160])
        for row in rows for match in _CHANGE.finditer(row["content"]))


def _events(rows: list[dict], today: date, checked: datetime) -> tuple[list[EarningsEvent], list[str]]:
    by_ticker = defaultdict(list)
    for row in rows:
        by_ticker[row["ticker"]].append(row)
    output, conflicts = [], []
    for ticker, blocks in by_ticker.items():
        valid_blocks = []
        for row in blocks:
            try:
                if _source_identity(row, today) is not None:
                    valid_blocks.append(row)
            except (KeyError, TypeError, ValueError):
                continue
        blocks = valid_blocks
        found = [item for row in blocks for item in parse_announcements(row, today, checked)]
        if not found:
            # A cancellation may be the only indexed passage. Keep its review
            # flag so an older positive from another source cannot revive it.
            if _cancelled(blocks):
                conflicts.append(ticker)
            continue
        newest = max(item.source.filing_date for item in found)
        relevant = [row for row in blocks if row["filing_date"] >= newest]
        signatures = {(item.release_date, item.fiscal_period) for item in found}
        sessions = {item.release_session for item in found} - {"Time unannounced"}
        if len(signatures) != 1 or len(sessions) > 1 or _cancelled(relevant):
            conflicts.append(ticker)
            continue
        found.sort(key=lambda item: (item.release_session != "Time unannounced", item.source.filing_date, item.source.accession, -item.chunk_id), reverse=True)
        announcement = found[0]
        output.append(EarningsEvent(id=f"announced-{ticker}-{announcement.source.accession}-{announcement.source.document_id}",
            ticker=ticker, company=announcement.source.company, date=announcement.release_date, time=announcement.release_session,
            fiscal_period=announcement.fiscal_period or "Period unannounced", status="confirmed", announcement=announcement,
            context_period=None, revenue_b=None, revenue_yoy=None, eps=None, growth_streak=None, new_risks=None,
            expected_filings=None, source_url=announcement.source.source_url, source_name="Company announcement · indexed SEC exhibit",
            retrieved_at=checked, data_note="Company-announced results date from limited indexed filing coverage. Financial context, if available, describes a separately sourced historical quarter; no filing deadline is inferred."))
    return output, conflicts


@cached_calendar_read(lambda result: result[1].availability is runtime.Availability.HEALTHY, maxsize=32)
def _live(tickers: tuple[str, ...], today: date) -> tuple[list[EarningsEvent], CalendarFeedStatus]:
    checked = datetime.now(timezone.utc)
    try:
        rows, missing, more = _read_sources(tickers, today)
    except runtime.DataUnavailable:
        return [], CalendarFeedStatus(id="indexed-earnings-announcements", name="Indexed company announcements", source_url="https://www.sec.gov/edgar/search/",
            availability=runtime.Availability.UNAVAILABLE, event_count=0, checked_at=checked,
            message="Indexed company announcements could not be read. Provider estimates remain unconfirmed.")
    events, conflicts = _events(rows, today, checked)
    count = len({(row["accession"], row["document_id"]) for row in rows})
    message = (f"Inspected {count} indexed documents for {len(tickers)} selected symbols; {len(events)} upcoming company-confirmed dates. "
        "Limited coverage: latest 8 indexed 8-K/8-K/A filings within 180 days, up to 3 primary/exhibit documents and their first 3 passages (8,000 characters each). "
        "Item 7.01-only announcements may not be indexed. No match does not establish that no announcement exists.")
    if missing:
        message += f" Company directory unavailable for {', '.join(missing)}."
    if more:
        message += " Additional source material is outside this bounded read."
    if conflicts:
        message += f" Conflicting or changed announcement dates require source review for {', '.join(sorted(conflicts))}; confirmation withheld."
    return events, CalendarFeedStatus(id="indexed-earnings-announcements", name="Indexed company announcements", source_url="https://www.sec.gov/edgar/search/",
        availability=runtime.Availability.DEGRADED if missing or conflicts else runtime.Availability.HEALTHY,
        event_count=len(events), checked_at=checked, message=message, confirmation_conflicts=conflicts)


def confirmed_earnings(tickers: tuple[str, ...], today: date) -> tuple[list[EarningsEvent], CalendarFeedStatus]:
    if not tickers or len(tickers) > 20 or any(not documents.valid_ticker(ticker) for ticker in tickers):
        raise ValueError("Announcements require 1 to 20 valid selected symbols.")
    if not runtime.runtime_status().live_ready:
        return [], CalendarFeedStatus(id="indexed-earnings-announcements", name="Indexed company announcements", source_url="https://www.sec.gov/edgar/search/",
            availability=runtime.Availability.UNAVAILABLE, event_count=0, checked_at=datetime.now(timezone.utc),
            message="A live indexed filing corpus is required for company confirmation. Provider estimates remain unconfirmed.")
    return _live(tuple(sorted(set(tickers))), today)


def merge_upcoming(estimated: list[EarningsEvent], confirmed: list[EarningsEvent]) -> list[EarningsEvent]:
    """Reuse already loaded financial context; never multiply company reads."""
    by_ticker = {event.ticker: event for event in estimated if event.status == "expected"}
    merged = []
    confirmed_tickers = {event.ticker for event in confirmed}
    context_keys = ("context_period", "revenue_b", "revenue_yoy", "eps", "growth_streak", "new_risks", "context_source_url",
        "context_source_name", "context_evidence", "growth_streak_basis", "growth_streak_note")
    for event in confirmed:
        provider = by_ticker.get(event.ticker)
        if provider is None:
            merged.append(event)
            continue
        estimate = EarningsDateEstimate(date=provider.date, date_end=provider.date_end, source_url=provider.source_url,
            source_name=provider.source_name, retrieved_at=provider.retrieved_at)
        update = {key: getattr(provider, key) for key in context_keys}
        update["provider_estimate"] = estimate
        update["data_note"] = (event.data_note or "") + " The provider estimate is retained separately; its fiscal period is unverified."
        if not provider.date <= event.date <= (provider.date_end or provider.date):
            update["data_note"] += " The provider date differs from the company announcement."
        merged.append(event.model_copy(update=update))
    return sorted([event for event in estimated if event.ticker not in confirmed_tickers or event.status != "expected"] + merged,
                  key=lambda event: (event.date, event.ticker, event.id))

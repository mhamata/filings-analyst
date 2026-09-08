"""Bounded, cached reads of published economic release schedules.

Official schedules prove dates and times, not previous/actual readings or
company exposure. Importance/topic are editorial navigation categories.
Parsers use source-specific markup and reject a changed/empty source instead
of silently declaring its calendar complete.
"""
from __future__ import annotations

import hashlib
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Callable
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

from api.calendar_schemas import CalendarFeedStatus, EconomicEvent
from api.runtime import Availability
from api.services.calendar_cache import cached_calendar_read

EASTERN = ZoneInfo("America/New_York")
BEA_URL = "https://www.bea.gov/news/schedule"
CENSUS_URL = "https://www.census.gov/economic-indicators/calendar-listview.html"
BLS_URL = "https://www.bls.gov/schedule/news_release/bls.ics"
MAX_RESPONSE_BYTES = 2_000_000
FETCH_TIMEOUT_SECONDS = 8


@dataclass(frozen=True)
class ScheduleDocument:
    text: str | None
    checked_at: datetime
    updated_at: str | None
    error: str | None
    source_bytes: bytes | None = None
    source_content_type: str | None = None


@cached_calendar_read(lambda document: document.error is None, maxsize=16)
def fetch_schedule(url: str) -> ScheduleDocument:
    """Cache successful reads for 15 minutes and retry failures after one minute."""
    checked_at = datetime.now(timezone.utc)
    started = time.monotonic()
    try:
        with requests.get(url, timeout=(3, FETCH_TIMEOUT_SECONDS), stream=True,
                          allow_redirects=False,
                          headers={"User-Agent": "FilingsAnalyst/0.1 economic-calendar reader",
                                   "Accept": "text/html,text/calendar"}) as response:
            if response.status_code != 200:
                return ScheduleDocument(None, checked_at, None,
                                        f"Schedule unavailable (HTTP {response.status_code}).")
            chunks = []
            size = 0
            for chunk in response.iter_content(16_384):
                size += len(chunk)
                if size > MAX_RESPONSE_BYTES or time.monotonic() - started > FETCH_TIMEOUT_SECONDS:
                    return ScheduleDocument(None, checked_at, None, "Schedule exceeded the download limit.")
                chunks.append(chunk)
            content = b"".join(chunks)
            text = content.decode("utf-8-sig", errors="replace")
            return ScheduleDocument(text, checked_at, response.headers.get("Last-Modified"), None,
                                    content, response.headers.get("Content-Type"))
    except requests.RequestException:
        return ScheduleDocument(None, checked_at, None, "Schedule could not be reached; retry after the cache refresh.")


def _category(title: str) -> tuple[str, str]:
    title = title.casefold()
    if any(word in title for word in ("fomc", "beige book")):
        return "rates", "high" if "fomc" in title else "medium"
    if any(word in title for word in ("consumer price", "producer price", "income and outlays")):
        return "inflation", "medium" if "producer" in title else "high"
    if any(word in title for word in ("employment situation", "job openings", "employment cost")):
        return "employment", "high" if "situation" in title else "medium"
    if any(word in title for word in ("gdp", "gross domestic product")):
        return "gdp", "high"
    if "retail" in title:
        return "consumer", "high"
    if any(word in title for word in ("manufactur", "durable", "industrial production")):
        return "manufacturing", "medium"
    return "other", "low"


def _event(agency: str, title: str, moment: datetime, url: str, description: str = "") -> EconomicEvent:
    title = re.sub(r"\s+", " ", title).strip()
    local = moment.astimezone(EASTERN)
    topic, importance = _category(title)
    identifier = hashlib.sha256(f"{agency}|{title}|{local.isoformat()}".encode()).hexdigest()[:16]
    return EconomicEvent(
        id=f"economic-{agency.lower().replace(' ', '-')}-{identifier}",
        date=local.date(), time=local.strftime("%H:%M"), title=title,
        agency=agency, importance=importance, previous=None,
        description=re.sub(r"\s+", " ", description).strip() or f"Scheduled release published by {agency}.",
        topic=topic, exposed_tickers=[], source_url=url, source_name=agency,
        data_note="Published schedule; dates may change. Importance is an editorial category. Company exposure has not been assessed.",
        previous_reason="This schedule does not provide previous readings.",
        actual_reason="Actual readings are not supplied by this schedule.",
    )


def _clock(value: str) -> str:
    normalized = re.sub(r"\s+", " ", value.strip().replace("a.m.", "AM").replace("p.m.", "PM"))
    return datetime.strptime(normalized, "%I:%M %p").strftime("%H:%M")


def parse_bea(text: str, url: str = BEA_URL) -> list[EconomicEvent]:
    soup = BeautifulSoup(text, "html.parser")
    events = []
    for table in soup.select("table"):
        header = table.find("th")
        year = re.search(r"\b(20\d{2})\b", header.get_text() if header else "")
        if not year:
            continue
        for row in table.select("tr"):
            day, clock, title = row.select_one(".release-date"), row.select_one(".scheduled-date small"), row.select_one(".release-title")
            if not all((day, clock, title)):
                continue  # The source also lists releases whose date is to be announced.
            moment = datetime.strptime(f"{day.get_text(' ', strip=True)} {year[1]} {_clock(clock.get_text())}",
                                       "%B %d %Y %H:%M").replace(tzinfo=EASTERN)
            events.append(_event("BEA", title.get_text(" ", strip=True), moment, url))
    return events


def parse_census(text: str, url: str = CENSUS_URL) -> list[EconomicEvent]:
    events = []
    for row in BeautifulSoup(text, "html.parser").select("tr"):
        cells = row.find_all("td", recursive=False)
        if len(cells) < 4 or not cells[0].find("a"):
            continue
        day = cells[1].get_text(" ", strip=True)
        if not re.fullmatch(r"[A-Za-z]+ \d{1,2}, 20\d{2}", day):
            continue  # Suspended releases remain absent instead of using hidden sort keys.
        moment = datetime.strptime(f"{day} {_clock(cells[2].get_text())}",
                                   "%B %d, %Y %H:%M").replace(tzinfo=EASTERN)
        title = cells[0].get_text(" ", strip=True)
        period = cells[3].get_text(" ", strip=True)
        events.append(_event("Census", f"{title} · {period}", moment, url))
    return events


def parse_fed(text: str, url: str) -> list[EconomicEvent]:
    soup = BeautifulSoup(text, "html.parser")
    heading = soup.select_one(".row-title h4")
    if heading is None:
        return []
    month = datetime.strptime(heading.get_text(strip=True), "%B %Y")
    events = []
    for row in soup.select(".panel-body > .row"):
        clock, content, dates = (row.select_one(f".col-xs-{size}") for size in (2, 7, 3))
        if not all((clock, content, dates)) or not clock.get_text(strip=True):
            continue
        title_node = content.find("p")
        title = title_node.get_text(" ", strip=True) if title_node else ""
        if not any(term in title for term in ("FOMC", "Beige Book", "G.17", "G.19", "Z.1")):
            continue
        for day in re.findall(r"\b\d{1,2}\b", dates.get_text()):
            moment = datetime.strptime(f"{month.year}-{month.month}-{day} {_clock(clock.get_text())}",
                                       "%Y-%m-%d %H:%M").replace(tzinfo=EASTERN)
            events.append(_event("Federal Reserve", title, moment, url,
                                 content.get_text(" ", strip=True)))
    return events


def parse_bls(text: str, url: str = BLS_URL) -> list[EconomicEvent]:
    """Read the BLS iCalendar subset, including folded lines and UTC/DST times."""
    text = re.sub(r"\r?\n[ \t]", "", text)
    revisions = {}
    for index, block in enumerate(re.findall(r"BEGIN:VEVENT\s*(.*?)END:VEVENT", text, flags=re.S)):
        fields = {}
        for line in block.splitlines():
            if ":" in line:
                key, value = line.split(":", 1)
                fields[key] = value
        if any(key.split(";")[0] in {"RRULE", "RDATE", "EXDATE", "RECURRENCE-ID"} for key in fields):
            raise ValueError("Recurring schedule entries need a recurrence-aware adapter.")
        identity = fields.get("UID") or str(index)
        revision = (int(fields.get("SEQUENCE", "0")), fields.get("LAST-MODIFIED") or fields.get("DTSTAMP", ""))
        if identity not in revisions or revision >= revisions[identity][0]:
            revisions[identity] = (revision, fields)
    events = []
    for _revision, fields in revisions.values():
        if fields.get("STATUS") == "CANCELLED":
            continue
        start_key = next((key for key in fields if key.split(";")[0] == "DTSTART"), None)
        if start_key is None or not fields.get("SUMMARY"):
            continue
        stamp = fields[start_key]
        if not re.fullmatch(r"\d{8}T\d{6}Z?", stamp):
            continue  # No invented clock time for a date-only event.
        zone = timezone.utc if stamp.endswith("Z") else EASTERN
        if "TZID=" in start_key and not stamp.endswith("Z"):
            zone_name = start_key.split("TZID=", 1)[1].strip('"')
            zone = EASTERN if zone_name in {"US-Eastern", "Eastern Standard Time"} else ZoneInfo(zone_name)
        moment = datetime.strptime(stamp.rstrip("Z"), "%Y%m%dT%H%M%S").replace(tzinfo=zone)
        title = re.sub(r"\\([,;\\])", r"\1", fields["SUMMARY"]).replace("\\n", " ")
        events.append(_event("BLS", title, moment, url))
    return events


def _read_source(source: tuple[str, str, str, Callable], start: date, end: date, *, today: date | None = None) -> tuple[list[EconomicEvent], CalendarFeedStatus]:
    identifier, name, url, parser = source
    document = fetch_schedule(url)
    if identifier == "treasury-refunding":
        # The next refunding date needs the index and its one linked statement;
        # neither historical publication clock establishes the future time.
        from api.services.calendar_extra_sources import read_treasury_refunding
        return read_treasury_refunding(document, start, end, today=today or document.checked_at.astimezone(EASTERN).date())
    events = []
    error = document.error
    if document.text is not None:
        try:
            parsed = parser(document.text, url)
            if not parsed:
                error = "No recognizable dated releases in the source; schedule format may have changed."
            events = [event.model_copy(update={"retrieved_at": document.checked_at})
                      for event in parsed if start <= event.date <= end]
        except (ValueError, KeyError, TypeError):
            error = "Schedule format could not be read; no dates were inferred."
    status = CalendarFeedStatus(
        id=identifier, name=name, source_url=url,
        availability=Availability.UNAVAILABLE if error else Availability.HEALTHY,
        event_count=len(events), checked_at=document.checked_at, source_updated_at=document.updated_at,
        message=error or ("Published next-release notice only; later releases are outside this feed's coverage."
                         if identifier == "michigan" else "Published schedule retrieved. Release dates may change."),
    )
    if identifier == "dol-exceptions":
        from api.services.calendar_extra_sources import DOL_EXCEPTIONS_COVERAGE
        status = status.model_copy(update={
            "message": f"{error} {DOL_EXCEPTIONS_COVERAGE}" if error else DOL_EXCEPTIONS_COVERAGE,
        })
    return events, status


def economic_calendar(today: date) -> tuple[list[EconomicEvent], list[CalendarFeedStatus]]:
    # Import the additional source readers after the shared parser primitives
    # are initialized; each retains its published schedule's coverage limits.
    from api.services.calendar_extra_sources import (
        DOL_EXCEPTIONS_URL, ISM_URL, MICHIGAN_URL, TREASURY_REFUNDING_URL,
        parse_dol_exceptions, parse_ism, parse_michigan_next, treasury_refunding_notice,
    )
    start, end = today - timedelta(days=7), today + timedelta(days=90)
    sources = [("bea", "BEA", BEA_URL, parse_bea),
               ("census", "Census", CENSUS_URL, parse_census),
               ("bls", "BLS", BLS_URL, parse_bls),
               ("michigan", "University of Michigan", MICHIGAN_URL, parse_michigan_next),
               ("ism", "ISM", ISM_URL, parse_ism),
               ("dol-exceptions", "DOL / ETA · dated exceptions", DOL_EXCEPTIONS_URL, parse_dol_exceptions),
               ("treasury-refunding", "U.S. Treasury · next refunding announcement", TREASURY_REFUNDING_URL, treasury_refunding_notice)]
    month = start.replace(day=1)
    while month <= end:
        url = f"https://www.federalreserve.gov/newsevents/{month.year}-{month.strftime('%B').lower()}.htm"
        sources.append((f"fed-{month:%Y-%m}", f"Federal Reserve · {month:%B %Y}", url, parse_fed))
        month = (month.replace(day=28) + timedelta(days=4)).replace(day=1)
    with ThreadPoolExecutor(max_workers=4, thread_name_prefix="economic-calendar") as pool:
        results = list(pool.map(lambda source: _read_source(source, start, end, today=today), sources))
    events = {event.id: event for rows, _status in results for event in rows}
    # Joint trade releases remain available from Census if BEA fails. Prefer
    # BEA only when the same actual release is present from both agencies.
    trade_title = "U.S. International Trade in Goods and Services"
    bea_trade_dates = {(event.date, event.time) for event in events.values()
                      if event.agency == "BEA" and event.title.startswith(trade_title)}
    distinct = [event for event in events.values() if not (
        event.agency == "Census" and event.title.startswith(trade_title)
        and (event.date, event.time) in bea_trade_dates)]
    statuses = [status.model_copy(update={"event_count": sum(event.source_url == status.source_url for event in distinct)})
                for _rows, status in results]
    return sorted(distinct, key=lambda event: (event.date, event.time or "99:99", event.title)), statuses

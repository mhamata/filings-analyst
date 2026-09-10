"""Micron-only official announcement discovery, with bounded public reads.

The reviewed company news widget exposes a public 20-row index. The selected
article, never a hard-coded reporting date or guessed article URL, must agree
with its index title and publication date. A call time is not a release time.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlencode, urljoin, urlsplit

from bs4 import BeautifulSoup

from api import runtime
from api.calendar_schemas import CalendarFeedStatus, CompanyAnnouncementSource, CompanyEarningsAnnouncement, EarningsEvent
from api.services import calendar_announcements as indexed
from api.services.calendar_cache import cached_calendar_read
from api.services.calendar_sources import ScheduleDocument, fetch_schedule

ORIGIN = "https://investors.micron.com"
NEWS_URL = ORIGIN + "/news/default.aspx"
INDEX_ENDPOINT = ORIGIN + "/feed/PressRelease.svc/GetPressReleaseList"
MAX_INDEX_ITEMS = 20
MAX_ARTICLES = 2
READ_DEADLINE_SECONDS = 12
_READ_SLOTS = threading.BoundedSemaphore(4)
_READ_WORKERS = ThreadPoolExecutor(max_workers=4, thread_name_prefix="company-announcements")
_HEADLINE = re.compile(r"^Micron Technology to Report (?:Fiscal )?(First|Second|Third|Fourth) Quarter Results on (.+?)[.]?$", re.I)
_PLAIN_DATE = re.compile(r"^(" + "|".join(sorted(indexed.MONTHS, key=len, reverse=True)) + r")\.?\s+(\d{1,2}),?\s+(20\d{2})$", re.I)
_BODY_DATE = re.compile(r"\b(" + "|".join(sorted(indexed.MONTHS, key=len, reverse=True)) + r")\.?\s+(\d{1,2}),?\s+(20\d{2})\b", re.I)


class AnnouncementConflict(ValueError):
    """An observed changed/contradictory announcement can veto another old source."""


def index_url(today: date) -> str:
    return INDEX_ENDPOINT + "?" + urlencode({"LanguageId": 1, "bodyType": 0, "pressReleaseDateFilter": 1,
        "categoryId": "00000000-0000-0000-0000-000000000000", "pageSize": MAX_INDEX_ITEMS,
        "pageNumber": 0, "tagList": "", "includeTags": "true", "year": today.year, "excludeSelection": 1})


def _article_url(value: str) -> str:
    url = urljoin(ORIGIN, value)
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or parsed.netloc != "investors.micron.com" or parsed.query or parsed.fragment
            or not re.fullmatch(r"/news/press-release/20\d{2}/[A-Za-z0-9-]+/default[.]aspx", parsed.path)):
        raise ValueError("The company article link is outside the reviewed official news path.")
    return url


def _fetch_job(url: str, deadline: float) -> ScheduleDocument:
    try:
        if time.monotonic() >= deadline:
            raise ValueError("The company announcement read deadline was reached.")
        return fetch_schedule(url)
    finally:
        _READ_SLOTS.release()


def _fetch(url: str, deadline: float) -> ScheduleDocument:
    if time.monotonic() >= deadline or not _READ_SLOTS.acquire(blocking=False):
        raise ValueError("Company announcement sources are busy or exceeded their deadline.")
    try:
        future = _READ_WORKERS.submit(_fetch_job, url, deadline)
    except RuntimeError:
        _READ_SLOTS.release()
        raise
    try:
        document = future.result(timeout=max(0, deadline-time.monotonic()))
    except TimeoutError as error:
        # The bounded HTTP worker retains its slot until it finishes. Returning
        # early never creates room for an unbounded queue of abandoned reads.
        raise ValueError("The company announcement read deadline was reached.") from error
    if document.error or document.text is None:
        raise ValueError("The official company announcement source is unavailable.")
    return document


def _date(value: str) -> date:
    match = _PLAIN_DATE.fullmatch(value.strip())
    if match is None:
        raise ValueError("The printed company date is ambiguous.")
    return date(int(match[3]), indexed.MONTHS[match[1].lower()], int(match[2]))


def _headline(value: str) -> tuple[date, str]:
    match = _HEADLINE.fullmatch(value)
    if match is None:
        raise ValueError("The company headline does not explicitly schedule financial results.")
    return _date(match[2]), f"Q{indexed._QUARTERS[match[1].lower()]} (year unannounced)"


def parse_index(document: ScheduleDocument, today: date) -> list[dict]:
    if document.text is None or len(document.text) > 100_000:
        raise ValueError("The company news index exceeded the bounded format.")
    body = json.loads(document.text)
    rows = body.get("GetPressReleaseListResult") if isinstance(body, dict) else None
    if not isinstance(rows, list) or len(rows) > MAX_INDEX_ITEMS:
        raise ValueError("The company news index format changed.")
    matches, identities, notices = [], {}, []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("A company index entry is malformed.")
        headline = row.get("Headline")
        if (isinstance(headline, str) and re.match(r"^Micron(?: Technology)?\b", headline, re.I)
                and indexed._CHANGE.search(headline) and indexed._financial_results(headline)):
            raw_notice_time = row.get("PressReleaseDate")
            if not isinstance(raw_notice_time, str):
                raise ValueError("A changed company announcement has no verified publication date.")
            notice_date = datetime.strptime(raw_notice_time, "%m/%d/%Y %H:%M:%S").date()
            if notice_date > today:
                raise ValueError("A changed company announcement has a future publication date.")
            if notice_date >= today-timedelta(days=indexed.LOOKBACK_DAYS):
                notices.append((notice_date, indexed._period(headline)))
        if not isinstance(headline, str) or not _HEADLINE.fullmatch(headline):
            continue
        release_date, period = _headline(headline)
        if not today <= release_date <= today+timedelta(days=indexed.HORIZON_DAYS):
            continue
        raw_time = row.get("PressReleaseDate")
        if not isinstance(raw_time, str):
            raise ValueError("The company index publication date is missing.")
        published = datetime.strptime(raw_time, "%m/%d/%Y %H:%M:%S").date()
        if not today-timedelta(days=indexed.LOOKBACK_DAYS) <= published <= today or published > release_date:
            raise ValueError("The company index publication chronology is inconsistent.")
        identifier = row.get("PressReleaseId")
        if isinstance(identifier, bool) or not isinstance(identifier, (int, str)) or not 0 < len(str(identifier)) <= 128:
            raise ValueError("The company index release identity is missing.")
        link = row.get("LinkToDetailPage")
        if not isinstance(link, str):
            raise ValueError("The official company article link is missing.")
        candidate = {"id": str(identifier), "headline": headline, "url": _article_url(link), "published": published,
            "raw_time": raw_time, "date": release_date, "period": period}
        for identity in (str(identifier), candidate["url"]):
            if identity in identities and identities[identity] != candidate:
                raise AnnouncementConflict("Conflicting company index entries require source review.")
            identities[identity] = candidate
        if candidate not in matches:
            matches.append(candidate)
    matches.sort(key=lambda item: (item["published"], item["id"]), reverse=True)
    if (not matches and notices) or any(notice_date >= candidate["published"]
            and (notice_period is None or notice_period.split()[0] == candidate["period"].split()[0])
            for notice_date, notice_period in notices for candidate in matches):
        raise AnnouncementConflict("A newer changed or cancelled company announcement requires source review; the older date is withheld.")
    if len(matches) > MAX_ARTICLES:
        raise ValueError("More future company announcements matched than the two-article verification limit.")
    return matches


def _text(node) -> str:
    return re.sub(r"\s+", " ", node.get_text(" ", strip=True)).strip()


def parse_article(document: ScheduleDocument, candidate: dict, index: ScheduleDocument, today: date) -> EarningsEvent:
    if document.text is None or len(document.text) > 750_000:
        raise ValueError("The company article exceeded its bounded format.")
    soup = BeautifulSoup(document.text, "html.parser")
    titles = soup.select("h3.evergreen-news-title")
    dates = soup.select("span.evergreen-news-date-text")
    bodies = soup.select("div.evergreen-news-body")
    if len(titles) != 1 or len(dates) != 1 or len(bodies) != 1:
        raise ValueError("The company article layout changed or is ambiguous.")
    headline, published_text, body = _text(titles[0]), _text(dates[0]), _text(bodies[0])
    if headline != candidate["headline"] or _date(published_text) != candidate["published"]:
        raise AnnouncementConflict("The article title or publication date conflicts with its index entry.")
    release_date, period = _headline(headline)
    if (release_date, period) != (candidate["date"], candidate["period"]):
        raise ValueError("The article does not describe the selected results announcement.")
    # Verification scans the complete bounded announcement body. Only the
    # display excerpt is shortened, so a later cancellation cannot disappear.
    opening = re.split(r"\bAbout Micron\b", body, maxsplit=1, flags=re.I)[0]
    dateline = _BODY_DATE.search(opening[:300])
    if not dateline or _date(dateline[0]) != candidate["published"]:
        raise ValueError("The article dateline does not confirm its publication date.")
    if not re.search(r"\bMicron Technology(?:,?\s+Inc[.]?)?(?:\s*\([^)]{0,100}\))?\s+announced today\b", opening[:700], re.I):
        raise ValueError("The article body does not identify Micron as the announcing company.")
    body_period = indexed._period(opening)
    if body_period is None or body_period.split()[0] != period.split()[0]:
        raise AnnouncementConflict("The article body and headline do not identify the same fiscal quarter.")
    if indexed._CHANGE.search(opening) or indexed._UNCERTAIN.search(opening):
        raise AnnouncementConflict("A changed or conditional company announcement needs source review.")
    # The reviewed Micron format gives a release date in the headline and a
    # call in the body. Neither the call's date nor its clock time is copied
    # into the release session. Contradictory explicit release wording fails.
    for match in indexed._INTENT.finditer(opening):
        clause = re.split(r"(?<=[.!?])\s+(?=[A-Z])", opening[match.start():], maxsplit=1)[0]
        call = indexed._CALL.search(clause)
        clause = clause[:call.start()] if call else clause
        if not indexed._financial_results(clause):
            continue
        for when in indexed._DATE.finditer(clause):
            if date(int(when["year"]), indexed.MONTHS[when["month"].lower()], int(when["day"])) != release_date:
                raise AnnouncementConflict("The article's explicit results date conflicts with its headline.")
    checked = document.checked_at
    source = CompanyAnnouncementSource(ticker="MU", company="Micron Technology, Inc.", article_url=candidate["url"],
        index_url=index_url(today), press_release_id=candidate["id"], headline=headline, published_date=candidate["published"],
        raw_publication_time=candidate["raw_time"], publication_timezone_note="The company index does not specify a timezone for its publication timestamp; no UTC time is inferred.",
        source_sha256=hashlib.sha256(document.text.encode()).hexdigest(), index_sha256=hashlib.sha256(index.text.encode()).hexdigest(),
        source_excerpt=f"{headline}\n{published_text}\n{opening[:1800]}")
    announcement = CompanyEarningsAnnouncement(source=source, release_date=release_date, release_session="Time unannounced",
        fiscal_period=period, checked_at=checked,
        date_note="The official company headline explicitly schedules results. The body supplies conference-call details; a call time is not a verified results-release time. Fiscal year is unannounced in this headline.")
    return EarningsEvent(id=f"company-announced-MU-{candidate['id']}", ticker="MU", company=source.company,
        date=release_date, time="Time unannounced", fiscal_period=period, status="confirmed", announcement=announcement,
        context_period=None, revenue_b=None, revenue_yoy=None, eps=None, growth_streak=None, new_risks=None, expected_filings=None,
        source_url=source.article_url, source_name="Micron · official company announcement", retrieved_at=checked,
        data_note="Company-announced results date verified against the current official news index and article. Release clock time/session and fiscal year are not inferred from the call or publication date.")


def _feed(availability: runtime.Availability, message: str, count: int = 0, checked: datetime | None = None,
          *, conflicts: list[str] | None = None) -> CalendarFeedStatus:
    return CalendarFeedStatus(id="micron-company-announcements", name="Micron · official announcements", source_url=NEWS_URL,
        availability=availability, event_count=count, checked_at=checked or datetime.now(timezone.utc), message=message,
        confirmation_conflicts=conflicts or [])


@cached_calendar_read(lambda result: result[1].availability is runtime.Availability.HEALTHY, maxsize=8)
def _live(today: date) -> tuple[list[EarningsEvent], CalendarFeedStatus]:
    deadline = time.monotonic()+READ_DEADLINE_SECONDS
    try:
        index = _fetch(index_url(today), deadline)
        candidates = parse_index(index, today)
        events = [parse_article(_fetch(candidate["url"], deadline), candidate, index, today) for candidate in candidates]
        if len({(event.date, event.fiscal_period) for event in events}) > 1:
            raise AnnouncementConflict("Conflicting upcoming Micron announcements require source review.")
        events = events[:1]
    except AnnouncementConflict as error:
        return [], _feed(runtime.Availability.UNAVAILABLE, "Official Micron confirmation withheld: " + str(error), conflicts=["MU"])
    except (KeyError, TypeError, ValueError, RuntimeError) as error:
        return [], _feed(runtime.Availability.UNAVAILABLE, "Official Micron confirmation unavailable: " + str(error))
    return events, _feed(runtime.Availability.HEALTHY,
        f"Micron only: latest 20 company press releases in {today.year}, up to 2 matching articles. Verified upcoming results dates: {len(events)}. "
        "Other companies are outside this official-source adapter. No match within this bounded index does not establish that no announcement exists. "
        "Company publication timestamps have no specified timezone; conference-call times are not release times.", len(events), index.checked_at)


def official_earnings(tickers: tuple[str, ...], today: date) -> tuple[list[EarningsEvent], CalendarFeedStatus]:
    if not tickers or len(tickers) > 20 or any(not indexed.documents.valid_ticker(ticker) for ticker in tickers):
        raise ValueError("Official announcements require 1 to 20 valid selected symbols.")
    if runtime.runtime_status().effective_mode is runtime.AppMode.DEMO:
        return [], _feed(runtime.Availability.UNAVAILABLE, "Demo mode does not fetch official company announcements.")
    if "MU" not in tickers:
        return [], _feed(runtime.Availability.HEALTHY, "Micron-only official source is outside the current company selection; no external read was made.")
    return _live(today)


def reconcile_confirmations(events: list[EarningsEvent], blocked_tickers: list[str] | None = None) -> tuple[list[EarningsEvent], list[str]]:
    """Conflicting official sources never win by fetch order or source priority."""
    accepted, conflicts = [], list(dict.fromkeys(blocked_tickers or []))
    for ticker in sorted({event.ticker for event in events}):
        if ticker in conflicts:
            continue
        rows = [event for event in events if event.ticker == ticker]
        quarters = {match[0] for event in rows if (match := re.search(r"\bQ[1-4]\b", event.fiscal_period))}
        years = {match[0] for event in rows if (match := re.search(r"20\d{2}", event.fiscal_period))}
        sessions = {event.time for event in rows} - {"Time unannounced"}
        if len({event.date for event in rows}) != 1 or len(quarters) > 1 or len(years) > 1 or len(sessions) > 1:
            conflicts.append(ticker)
            continue
        # Retain one complete source object, rather than mixing an IR date with
        # an unrelated SEC chunk or borrowing a session from another document.
        rows.sort(key=lambda event: (event.announcement is not None and event.announcement.source_kind == "indexed_sec", event.id), reverse=True)
        accepted.append(rows[0])
    return accepted, conflicts

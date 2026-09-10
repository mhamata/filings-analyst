"""Explicit Michigan, ISM, DOL and Treasury release dates; never extrapolate recurrences.

Michigan's HTML gives only its next release. ISM's public calendar publishes
an annual table, but its host may instead return a verification page; that is
an unavailable source, not a successful empty schedule or a synthetic feed.
DOL's archive supplies dated holiday exceptions only, not every weekly date.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import date, datetime
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from bs4.element import Comment, Tag

from api.calendar_schemas import CalendarFeedStatus, EconomicEvent
from api.runtime import Availability
from api.services.calendar_sources import EASTERN, MAX_RESPONSE_BYTES, ScheduleDocument, _event

MICHIGAN_URL = "https://www.sca.isr.umich.edu/"
ISM_URL = "https://www.ismworld.org/supply-management-news-and-reports/reports/rob-report-calendar/"
DOL_EXCEPTIONS_URL = "https://oui.doleta.gov/unemploy/archive.asp"
DOL_EXCEPTIONS_COVERAGE = "Dated weekly-claims exceptions only; regular weekly release dates are not included."
MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
WEEKDAYS = "Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday"


def _text(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def _soup(text: str) -> BeautifulSoup:
    if len(text) > MAX_RESPONSE_BYTES:
        raise ValueError("Schedule exceeded the parser limit.")
    soup = BeautifulSoup(text, "html.parser")
    for node in soup.select("script, style, template, [hidden]"):
        node.decompose()
    return soup


def _clock(hour: str, minute: str | None, meridiem: str) -> tuple[int, int]:
    moment = datetime.strptime(f"{hour}:{minute or '00'} {meridiem.upper()}", "%I:%M %p")
    return moment.hour, moment.minute


def _withdrawn(node: Tag) -> bool:
    return bool(node.find(["del", "s", "strike"])) or any(parent.name in {"del", "s", "strike"} for parent in (node, *node.parents))


def parse_dol_exceptions(text: str, url: str = DOL_EXCEPTIONS_URL) -> list[EconomicEvent]:
    """Read only the table explicitly attached to DOL's exception notice.

    The adjacent calendar contains archived releases. The Thursday prose is
    context for this table and must never generate additional event dates.
    """
    if url != DOL_EXCEPTIONS_URL:
        raise ValueError("DOL exceptions require the official weekly-claims archive URL.")
    contents = _soup(text).select("#content")
    if len(contents) != 1:
        return []
    content = contents[0]
    notices = [node for node in content.find_all("p", recursive=False)
               if _text(node.get_text(" ", strip=True)).startswith("Publication Schedule:")]
    if len(notices) != 1:
        return []
    notice = notices[0]
    context = _text(notice.get_text(" ", strip=True))
    if not re.fullmatch(
        r"Publication Schedule: The UI Weekly Claims News Release is published each week on Thursday morning "
        r"at \d{1,2}:\d{2}(?:am|pm) (?:EST|EDT|ET)\. Exceptions to this schedule occur when a Thursday falls "
        r"on a Federal Holiday\. The following is a list of dates when the weekly news release will be "
        r"published on a day other than Thursday:", context,
    ):
        return []
    # A corrected or withdrawn notice needs fresh interpretation. Do not keep
    # the old table merely because it still contains recognizable date cells.
    if _withdrawn(content) or content.find("ins") or re.search(
        r"\b(?:cancel\w*|postpon\w*|reschedul\w*|withdraw\w*|correct\w*|"
        r"revis\w*|instead|mov(?:e[ds]?|ing)|chang(?:e[ds]?|ing)|shift\w*|delay\w*|suspend\w*)\b",
        _text(content.get_text(" ", strip=True)), re.I,
    ):
        raise ValueError("DOL exception notice contains withdrawn or corrected schedule details.")
    table = notice.find_next_sibling()
    if table is None or table.name != "table":
        return []
    # A newly added notice can qualify the old table without using predictable
    # cancellation words. Keep only the observed source blocks; unknown visible
    # commentary must not silently leave an earlier clock confirmed.
    for block in content.children:
        if isinstance(block, Comment) or not _text(block.get_text(" ", strip=True) if isinstance(block, Tag) else str(block)):
            continue
        if block is notice or block is table or isinstance(block, Tag) and block.name == "table" and "calendar" in block.get("class", []):
            continue
        if isinstance(block, Tag) and block.name == "p" and re.fullmatch(
            r"The most recent UI Weekly Claims News Release will always be available at the following URL:\s*"
            r"https://www\.dol\.gov/ui/data\.pdf\s*\."
            r"(?: Prior versions of the News Release are available through the application tool below\.)?",
            _text(block.get_text(" ", strip=True)),
        ):
            continue
        raise ValueError("DOL archive contains additional schedule text requiring review.")
    if table.find_parent("table") or table.find("table") or any(
        cell.get(attribute) not in (None, "1")
        for cell in table.find_all(["td", "th"]) for attribute in ("colspan", "rowspan")
    ):
        raise ValueError("DOL exception table has unsupported column geometry.")
    rows = table.find_all("tr")
    if not rows:
        return []
    cell_text = " ".join(_text(cell.get_text(" ", strip=True))
                         for row in rows for cell in row.find_all(["td", "th"], recursive=False))
    if _text(table.get_text(" ", strip=True)) != cell_text:
        raise ValueError("DOL exception table contains unsupported notes outside its cells.")
    headers = [_text(cell.get_text(" ", strip=True))
               for cell in rows[0].find_all(["td", "th"], recursive=False)]
    if headers != ["Release Date", "Release Time"]:
        return []
    tables = content.find_all("table", limit=101)
    if len(tables) > 100:
        raise ValueError("DOL archive exceeded its table limit.")
    for other in tables:
        if other is table:
            continue
        first_row = other.find("tr")
        other_headers = [_text(cell.get_text(" ", strip=True))
                         for cell in first_row.find_all(["td", "th"], recursive=False)] if first_row else []
        if other_headers == headers:
            raise ValueError("DOL archive contains multiple exception tables.")
    if len(rows) > 17:
        raise ValueError("DOL exception schedule exceeded its row limit.")
    events, seen_dates = [], set()
    for row in rows[1:]:
        cells = row.find_all(["td", "th"], recursive=False)
        if len(cells) != 2:
            raise ValueError("DOL exception row has an ambiguous date or clock layout.")
        day, clock = (_text(cell.get_text(" ", strip=True)) for cell in cells)
        dated = re.fullmatch(rf"({WEEKDAYS}), ({MONTHS}) (\d{{1,2}}), (20\d{{2}})", day)
        timed = re.fullmatch(r"(\d{1,2}):(\d{2}) (AM|PM) (EST|EDT|ET)", clock)
        if not dated or not timed:
            raise ValueError("DOL exception lacks one explicit release date, year and timezone.")
        moment = datetime.strptime(f"{dated[2]} {dated[3]} {dated[4]}", "%B %d %Y")
        if moment.strftime("%A") != dated[1]:
            raise ValueError("DOL exception weekday conflicts with its printed date.")
        hour, minute = _clock(timed[1], timed[2], timed[3])
        moment = moment.replace(hour=hour, minute=minute, tzinfo=EASTERN)
        if timed[4] != "ET" and timed[4] != moment.tzname():
            raise ValueError("DOL exception timezone conflicts with its printed date.")
        if moment.date() in seen_dates:
            raise ValueError("DOL exception table repeats a release date.")
        seen_dates.add(moment.date())
        event = _event("DOL", "Initial jobless claims · weekly", moment, url,
                       f"Published holiday exception: {day}, {clock}. The measured week is not stated in this schedule.")
        events.append(event.model_copy(update={
            "topic": "employment", "importance": "low", "source_name": "U.S. Department of Labor / ETA",
            "data_note": f"{DOL_EXCEPTIONS_COVERAGE} Dates may change. Importance is editorial; company exposure has not been assessed.",
        }))
    return sorted(events, key=lambda event: event.date)


def parse_michigan_next(text: str, url: str = MICHIGAN_URL) -> list[EconomicEvent]:
    """Keep the full printed release year, stage and clock in one source node."""
    notices = _soup(text).select(".next_release_note")
    if len(notices) != 1 or _withdrawn(notices[0]):
        return []
    notice = _text(notices[0].get_text(" ", strip=True))
    match = re.fullmatch(
        rf"Next data release: (?P<weekday>{WEEKDAYS}), (?P<month>{MONTHS}) (?P<day>\d{{1,2}}), "
        rf"(?P<year>20\d{{2}}) for (?P<stage>Preliminary|Final) (?P<period>{MONTHS}) "
        r"data at (?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?\s*(?P<meridiem>am|pm) (?P<zone>ET|EST|EDT)",
        notice,
    )
    if match is None:
        return []
    parts = match.groupdict()
    moment = datetime.strptime(f"{parts['month']} {parts['day']} {parts['year']}", "%B %d %Y")
    if moment.strftime("%A") != parts["weekday"]:
        raise ValueError("Michigan release weekday conflicts with its printed date.")
    hour, minute = _clock(parts["hour"], parts["minute"], parts["meridiem"])
    moment = moment.replace(hour=hour, minute=minute, tzinfo=EASTERN)
    if parts["zone"] != "ET" and parts["zone"] != moment.tzname():
        raise ValueError("Michigan release timezone conflicts with the printed date.")
    event = _event("University of Michigan", f"Consumer sentiment · {parts['period']} {parts['stage'].lower()}", moment, url, notice)
    return [event.model_copy(update={
        "topic": "consumer", "importance": "medium",
        "data_note": "Published next-release notice only; later release dates are not covered by this source. Dates may change. Importance is editorial; company exposure has not been assessed.",
    })]


def _ism_clock(soup: BeautifulSoup, series: str) -> tuple[int, int, str] | None:
    # Keep the printed qualifier. A dated notice for one release does not
    # establish whether the annual calendar meant EST or seasonal ET elsewhere.
    clocks = set()
    for paragraph in soup.select("p"):
        value = _text(paragraph.get_text(" ", strip=True)).replace("®", "")
        match = re.fullmatch(
            rf"The ISM {series} PMI\s*Report is released on the (?:first|third) business day of the month "
            r"at (\d{1,2}):(\d{2})\s*([ap])\.m\. \((EST|EDT|ET)\)\.", value)
        if match:
            if _withdrawn(paragraph):
                raise ValueError("ISM release clock is withdrawn.")
            clocks.add((*_clock(match[1], match[2], f"{match[3]}m"), match[4]))
    if len(clocks) > 1:
        raise ValueError("ISM schedule contains conflicting release clocks.")
    return next(iter(clocks), None)


def _ism_footnotes(soup: BeautifulSoup) -> dict[str, str]:
    notes = {}
    for paragraph in soup.select("p"):
        match = re.fullmatch(r"(\*{1,3})(?!\*)\s*(.+)", _text(paragraph.get_text(" ", strip=True)))
        if match:
            if _withdrawn(paragraph) or match[1] in notes and notes[match[1]] != match[2]:
                raise ValueError("ISM schedule footnote is withdrawn or conflicting.")
            notes[match[1]] = match[2]
    return notes


def _check_ism_footnote(marker: str | None, notes: dict[str, str], series: str, moment: datetime) -> None:
    if not marker:
        return
    note = notes.get(marker, "")
    # Only source-observed holiday explanations are supported. A new clock,
    # cancellation, date override or missing note cannot silently lose meaning.
    if series == "Services" and re.fullmatch(r"Services PMI moved due to 4th of July holiday observed on July 3, 20\d{2}\.", note):
        year = int(re.search(r"20\d{2}", note)[0])
        if moment.year == year and moment.month == 7:
            return
    match = re.fullmatch(rf"The Manufacturing report will be released on ({MONTHS}) (\d{{1,2}})(?:st|nd|rd|th) due to ISM holiday\.", note)
    if series == "Manufacturing" and match and moment.strftime("%B") == match[1] and moment.day == int(match[2]):
        return
    raise ValueError("ISM schedule footnote requires an unsupported release exception.")


def parse_ism(text: str, url: str = ISM_URL) -> list[EconomicEvent]:
    """Read explicit calendar rows, not the first/third-business-day prose."""
    soup = _soup(text)
    clocks = {series: _ism_clock(soup, series) for series in ("Manufacturing", "Services")}
    if any(clock is None for clock in clocks.values()):
        return []
    notes = _ism_footnotes(soup)
    releases: dict[tuple[str, str], EconomicEvent] = {}
    for table in soup.select("table"):
        rows = table.select("tr")
        if not rows:
            continue
        headers = [_text(cell.get_text(" ", strip=True)).replace("®", "").strip() for cell in rows[0].find_all(["th", "td"], recursive=False)]
        if headers != ["Month", "Manufacturing PMI", "Services PMI"]:
            continue
        if _withdrawn(table) or table.find_parent("table") or table.find("table") or any(
            cell.get(attribute) not in (None, "1")
            for cell in table.find_all(["td", "th"]) for attribute in ("colspan", "rowspan")
        ):
            raise ValueError("ISM table has withdrawn cells or unsupported column geometry.")
        heading = table.find_previous(["h2", "h3", "h4"])
        if heading is not None and _withdrawn(heading):
            raise ValueError("ISM schedule year is withdrawn.")
        year = re.fullmatch(r"(20\d{2}) ISM PMI\s*Reports Release Dates", _text(heading.get_text(" ", strip=True)).replace("®", "") if heading else "")
        if year is None:
            raise ValueError("ISM table has no unambiguous printed schedule year.")
        if len(rows) > 30:
            raise ValueError("ISM schedule exceeded its row limit.")
        for row in rows[1:]:
            cells = row.find_all(["th", "td"], recursive=False)
            values = [_text(cell.get_text(" ", strip=True)) for cell in cells]
            if not values or values[0] == "ISM Supply Chain Planning Forecast":
                continue
            month = re.fullmatch(rf"({MONTHS}) (20\d{{2}})", values[0])
            if len(cells) != 3 or month is None or month[2] != year[1]:
                raise ValueError("ISM calendar row has an ambiguous month, year or layout.")
            for index, series in enumerate(("Manufacturing", "Services"), 1):
                day = re.fullmatch(r"(\d{1,2})\s*(\*{1,3})?", values[index])
                if day is None:
                    raise ValueError("ISM calendar day is missing or ambiguous.")
                moment = datetime.strptime(f"{month[1]} {day[1]} {month[2]}", "%B %d %Y")
                _check_ism_footnote(day[2], notes, series, moment)
                hour, minute, zone = clocks[series]
                moment = moment.replace(hour=hour, minute=minute, tzinfo=EASTERN)
                event = _event("ISM", f"ISM {series} PMI", moment, url,
                               f"Published release in the {values[0]} calendar. This table does not state the reporting period.")
                event = event.model_copy(update={"topic": "manufacturing" if series == "Manufacturing" else "consumer", "importance": "medium"})
                if zone != "ET" and zone != moment.tzname():
                    event = event.model_copy(update={
                        "time": None,
                        "data_note": f"The schedule prints {hour:02d}:{minute:02d} {zone}, whose offset conflicts with Eastern Time on this date. Release time is unavailable; the printed release date is retained. Importance is editorial; company exposure has not been assessed.",
                    })
                key = (series, values[0])
                if key in releases and releases[key] != event:
                    raise ValueError("ISM calendar contains conflicting dates for one release.")
                releases[key] = event
                if len(releases) > 48:
                    raise ValueError("ISM schedule exceeded its release limit.")
    return sorted(releases.values(), key=lambda event: (event.date, event.title))


TREASURY_REFUNDING_URL = "https://home.treasury.gov/policy-issues/financing-the-government/quarterly-refunding/most-recent-quarterly-refunding-documents"
TREASURY_REFUNDING_COVERAGE = (
    "Only the next explicitly announced quarterly refunding date is covered. "
    "Its release time and later quarterly dates are not supplied."
)
_TREASURY_CHANGE = re.compile(
    r"\b(?:cancel\w*|postpon\w*|reschedul\w*|withdraw\w*|correct\w*|revis\w*|"
    r"instead|mov(?:e[ds]?|ing)|chang(?:e[ds]?|ing)|shift\w*|delay\w*|suspend\w*)\b", re.I,
)


@dataclass(frozen=True)
class TreasuryNotice:
    date: date
    published_date: date
    statement_url: str


def _treasury_text(node: Tag) -> str:
    # Inline punctuation (the observed comma is inside <strong>) is not a
    # boundary between independent dates. Preserve it while normalizing spaces.
    return re.sub(r"\s+([,.])", r"\1", _text(node.get_text(" ", strip=True)))


def _treasury_date(value: str, weekday: str | None = None) -> date:
    result = datetime.strptime(value, "%B %d, %Y").date()
    if not 2000 <= result.year <= 2100 or weekday and result.strftime("%A").casefold() != weekday.casefold():
        raise ValueError("Treasury printed date and weekday disagree.")
    return result


def _treasury_article_url(value: str) -> str:
    # Only the link discovered in the current Policy Statement section is read.
    # Disallow redirects, query strings, fragments, credentials and other hosts.
    absolute = urljoin("https://home.treasury.gov", value)
    if not re.fullmatch(r"https://home\.treasury\.gov/news/press-releases/[a-zA-Z0-9]+/?", absolute):
        raise ValueError("Treasury statement link is not an allowed official article.")
    return absolute.rstrip("/")


def treasury_refunding_notice(text: str, url: str = TREASURY_REFUNDING_URL) -> TreasuryNotice:
    """Bind one next date to its owning Policy Statement section, never its clock."""
    if url != TREASURY_REFUNDING_URL:
        raise ValueError("Treasury refunding requires the official current-document index.")
    soup = _soup(text)
    bodies = soup.select(".field--name-field-page-body")
    titles = soup.select("#block-hamilton-page-title .uswds-page-title")
    if len(bodies) != 1 or len(titles) != 1 or _treasury_text(titles[0]) != "Most Recent Quarterly Refunding Documents":
        raise ValueError("Treasury current-document source identity is unavailable.")
    body = bodies[0]
    if _withdrawn(body) or _withdrawn(titles[0]) or body.find("ins"):
        raise ValueError("Treasury index contains withdrawn schedule information.")
    if any(not isinstance(node, (Tag, Comment)) and _text(str(node)) for node in body.children):
        raise ValueError("Treasury index contains an unsupported unstructured notice.")
    blocks = list(body.find_all(recursive=False))
    if len(blocks) > 64 or body.find(["table", "iframe"]):
        raise ValueError("Treasury index exceeded the supported section geometry.")
    for block in blocks:
        wording = _treasury_text(block)
        if re.search(r"\brefunding\b", wording, re.I) and _TREASURY_CHANGE.search(wording):
            raise ValueError("Treasury refunding date has a change notice requiring review.")
    links = [link for link in body.find_all("a")
             if re.match(r"Policy Statement\b", _treasury_text(link), re.I)]
    if len(links) != 1 or not re.fullmatch(r"Policy Statement: \d{4} - [1-4](?:st|nd|rd|th) Quarter", _treasury_text(links[0])):
        raise ValueError("Treasury Policy Statement link is not unambiguous.")
    link = links[0]
    owner = next((block for block in blocks if link is block or link in block.descendants), None)
    if owner is None:
        raise ValueError("Treasury Policy Statement section is missing.")
    owner_index = blocks.index(owner)
    headings = [index for index, block in enumerate(blocks[:owner_index]) if block.name == "h3"]
    if not headings:
        raise ValueError("Treasury Policy Statement publication heading is missing.")
    heading_index = headings[-1]
    heading = re.fullmatch(
        rf"DOCUMENTS RELEASED at (\d{{1,2}}:\d{{2}}) (AM|PM) ({WEEKDAYS}), ((?:{MONTHS}) \d{{1,2}}, \d{{4}})",
        _treasury_text(blocks[heading_index]), re.I,
    )
    if heading is None:
        raise ValueError("Treasury Policy Statement publication date is ambiguous.")
    datetime.strptime(f"{heading[1]} {heading[2].upper()}", "%I:%M %p")
    published = _treasury_date(heading[4], heading[3])
    end = next((index for index in range(owner_index + 1, len(blocks)) if blocks[index].name == "h3"), len(blocks))
    section = blocks[heading_index + 1:end]
    notices = []
    for block in section:
        wording = _treasury_text(block)
        if not wording:
            continue
        match = re.fullmatch(rf"\(The next release is scheduled for ((?:{MONTHS}) \d{{1,2}}, \d{{4}})\)", wording)
        if match is not None and block.name == "p":
            notices.append(_treasury_date(match[1]))
        elif block.name == "p" and block.find("a") and not re.search(r"\b(?:next|announcement|release|cancel\w*|postpon\w*)\b", wording, re.I):
            continue
        elif block.name == "h4" and wording == "TBAC Discussion Charts:":
            continue
        else:
            raise ValueError("Treasury Policy Statement section contains unsupported schedule qualifications.")
    if len(notices) != 1 or notices[0] <= published:
        raise ValueError("Treasury next refunding date is missing, duplicated or not after publication.")
    return TreasuryNotice(notices[0], published, _treasury_article_url(str(link.get("href", ""))))


def parse_treasury_refunding(notice: TreasuryNotice, text: str, *, today: date) -> list[EconomicEvent]:
    """Require the linked current statement to corroborate the exact index date."""
    soup = _soup(text)
    bodies = soup.select(".field--name-field-news-body")
    titles = soup.select("#block-hamilton-page-title .uswds-page-title")
    if len(bodies) != 1 or len(titles) != 1 or not re.fullmatch(
        r"Quarterly Refunding Statement of [A-Za-z ,.'’–-]+", _treasury_text(titles[0]),
    ):
        raise ValueError("Treasury linked statement has an unsupported source identity.")
    body = bodies[0]
    article = body.find_parent("article")
    if article is None or _treasury_article_url(str(article.get("about", ""))) != notice.statement_url:
        raise ValueError("Treasury linked statement identity disagrees with the index.")
    publications = article.select(".field--name-field-news-publication-date time")
    if len(publications) != 1 or _withdrawn(article) or _withdrawn(titles[0]) or article.find("ins"):
        raise ValueError("Treasury statement publication is ambiguous or withdrawn.")
    publication = publications[0]
    stamp = datetime.fromisoformat(str(publication.get("datetime", "")))
    if stamp.tzinfo is None or stamp.date() != notice.published_date or _treasury_date(_treasury_text(publication)) != stamp.date() or article.get("data-news-date") != stamp.date().isoformat():
        raise ValueError("Treasury statement publication disagrees with its own index section.")
    if stamp.date() > today:
        raise ValueError("Treasury statement publication is in the future.")
    if len(_treasury_text(body)) > 100_000 or len(body.find_all("p")) > 256:
        raise ValueError("Treasury statement exceeded the supported text limit.")
    candidates = [node for node in body.find_all("p") if re.search(r"\bnext quarterly refunding announcement\b", _treasury_text(node), re.I)]
    if len(candidates) != 1:
        raise ValueError("Treasury next-announcement statement is missing or duplicated.")
    candidate = candidates[0]
    if candidate.parent is not body or candidate.find(["blockquote", "table", "p", "div", "aside", "section", "q"]):
        raise ValueError("Treasury next-announcement text is not its direct closing statement.")
    # The observed announcement closes the statement. Any later visible text
    # other than its end marker can qualify that date, even via a pronoun.
    for following in candidate.next_siblings:
        if isinstance(following, Comment):
            continue
        wording = _treasury_text(following) if isinstance(following, Tag) else _text(str(following))
        if wording and not (isinstance(following, Tag) and following.name == "p" and wording == "###"):
            raise ValueError("Treasury announcement has a later postscript requiring review.")
    statement = _treasury_text(candidate)
    match = re.fullmatch(
        rf"The next quarterly refunding announcement will take place on ({WEEKDAYS}), ((?:{MONTHS}) \d{{1,2}}, \d{{4}})\.", statement,
    )
    if match is None or _treasury_date(match[2], match[1]) != notice.date:
        raise ValueError("Treasury announcement date disagrees with the index or has unsupported qualifications.")
    # Scan the entire bounded body, including late paragraphs. A later notice
    # must not leave an earlier date confirmed simply because it follows it.
    remainder = _treasury_text(body).replace(statement, "", 1)
    changed_refunding = any(
        re.search(r"\brefunding\b", _treasury_text(node), re.I) and _TREASURY_CHANGE.search(_treasury_text(node))
        for node in body.find_all(["p", "h3", "h4"]) if node is not candidate
    )
    if re.search(r"\b(?:announcement|release)\b", remainder, re.I) or changed_refunding:
        raise ValueError("Treasury statement contains another announcement or a changed refunding notice.")
    if notice.date < today:
        return []
    identifier = hashlib.sha256(f"Treasury|quarterly-refunding|{notice.date.isoformat()}".encode()).hexdigest()[:16]
    return [EconomicEvent(
        id=f"economic-treasury-{identifier}", date=notice.date, time=None,
        title="Treasury Quarterly Refunding Announcement", agency="Treasury", topic="rates", importance="medium",
        description=statement, source_url=TREASURY_REFUNDING_URL, source_name="U.S. Treasury",
        previous=None, exposed_tickers=[],
        data_note=f"{TREASURY_REFUNDING_COVERAGE} Corroborating Policy Statement: {notice.statement_url} "
                  f"(published {notice.published_date.isoformat()}). {statement} "
                  "The earlier documents' publication clock is not the next announcement's release time. "
                  "Importance is an editorial category; company exposure has not been assessed.",
        previous_reason="This announcement schedule does not supply previous readings.",
        actual_reason="This announcement schedule does not supply actual readings.",
    )]


def read_treasury_refunding(document: ScheduleDocument, start: date, end: date, *, today: date) -> tuple[list[EconomicEvent], CalendarFeedStatus]:
    """One current index plus one discovered article; both use the cached reader."""
    from api.services.calendar_sources import fetch_schedule

    error = document.error
    events = []
    checked_at = document.checked_at
    if document.text is not None and not error:
        try:
            notice = treasury_refunding_notice(document.text)
            statement = fetch_schedule(notice.statement_url)
            checked_at = max(checked_at, statement.checked_at)
            if statement.error or statement.text is None:
                error = "The linked Treasury Policy Statement is unavailable; the next date was not confirmed."
            else:
                parsed = parse_treasury_refunding(notice, statement.text, today=today)
                events = [event.model_copy(update={
                    "retrieved_at": checked_at,
                    "data_note": f"{event.data_note} Index checked {document.checked_at.isoformat()}; statement checked {statement.checked_at.isoformat()}.",
                }) for event in parsed if start <= event.date <= end]
        except (ValueError, KeyError, TypeError):
            error = "Treasury's paired schedule sources could not be verified; no date or time was inferred."
    return events, CalendarFeedStatus(
        id="treasury-refunding", name="U.S. Treasury · next refunding announcement", source_url=TREASURY_REFUNDING_URL,
        availability=Availability.UNAVAILABLE if error else Availability.HEALTHY,
        event_count=len(events), checked_at=checked_at, source_updated_at=document.updated_at,
        message=f"{error} {TREASURY_REFUNDING_COVERAGE}" if error else TREASURY_REFUNDING_COVERAGE,
    )

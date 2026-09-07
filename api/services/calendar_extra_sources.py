"""Explicit Michigan, ISM and DOL release dates; never extrapolate recurrences.

Michigan's HTML gives only its next release. ISM's public calendar publishes
an annual table, but its host may instead return a verification page; that is
an unavailable source, not a successful empty schedule or a synthetic feed.
DOL's archive supplies dated holiday exceptions only, not every weekly date.
"""
from __future__ import annotations

import re
from datetime import datetime

from bs4 import BeautifulSoup
from bs4.element import Comment, Tag

from api.calendar_schemas import EconomicEvent
from api.services.calendar_sources import EASTERN, MAX_RESPONSE_BYTES, _event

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

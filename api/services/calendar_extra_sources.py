"""Explicit Michigan and ISM release dates; never extrapolate recurrences.

Michigan's HTML gives only its next release. ISM's public calendar publishes
an annual table, but its host may instead return a verification page; that is
an unavailable source, not a successful empty schedule or a synthetic feed.
"""
from __future__ import annotations

import re
from datetime import datetime

from bs4 import BeautifulSoup
from bs4.element import Tag

from api.calendar_schemas import EconomicEvent
from api.services.calendar_sources import EASTERN, MAX_RESPONSE_BYTES, _event

MICHIGAN_URL = "https://www.sca.isr.umich.edu/"
ISM_URL = "https://www.ismworld.org/supply-management-news-and-reports/reports/rob-report-calendar/"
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

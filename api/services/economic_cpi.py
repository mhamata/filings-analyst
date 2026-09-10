"""The official CPI Atom summary is a feed snapshot, not the full release vintage.

Its publication clock can precede the release embargo and its reference month
can omit a year. Preserve both limitations instead of borrowing calendar dates.
"""
from __future__ import annotations

import calendar
import hashlib
import re
from datetime import date, datetime, timezone
from xml.etree import ElementTree
from zoneinfo import ZoneInfo

from api.economic_release_schemas import EconomicReading, EconomicRelease
from api.services.calendar_sources import fetch_schedule
from api.services.economic_release_sources import MAX_BYTES, MONTHS, ReleaseDocument

CPI_FEED_URL = "https://www.bls.gov/feed/cpi.rss"
ATOM = "{http://www.w3.org/2005/Atom}"
EASTERN = ZoneInfo("America/New_York")
MAX_ENTRIES = 24
MONTH_PATTERN = "(?:" + "|".join(calendar.month_name[1:]) + ")"
PERIOD_PATTERN = rf"(?P<month>{MONTH_PATTERN})(?: (?P<year>20\d{{2}}))?"
CHANGE_PATTERN = r"(?:(?P<verb>rose|increased|fell|decreased|declined|up|down) (?P<value>\d+(?:\.\d+)?) percent|(?P<zero>was unchanged))"


def read_cpi_feed() -> ReleaseDocument:
    """Use the published syndication endpoint with the existing bounded reader."""
    document = fetch_schedule(CPI_FEED_URL)
    if document.error or document.text is None:
        raise ValueError("The official BLS CPI feed is unavailable.")
    return ReleaseDocument(document.text, document.checked_at, document.updated_at,
                           getattr(document, "source_bytes", None), getattr(document, "source_content_type", None))


def _fields(parent, name: str) -> list:
    nodes = [node for node in parent if node.tag.rsplit("}", 1)[-1].lower() == name]
    if any(node.tag != ATOM + name for node in nodes):
        raise ValueError("The CPI feed contains a source field with an unsupported namespace.")
    return nodes


def _one(parent, name: str, maximum: int = 300) -> str:
    nodes = _fields(parent, name)
    if len(nodes) != 1 or list(nodes[0]):
        raise ValueError("The CPI feed contains missing, duplicate or embedded source fields.")
    if nodes[0].get("type", "text") != "text" or "src" in nodes[0].attrib:
        raise ValueError("Only plain-text CPI feed fields are supported.")
    value = re.sub(r"\s+", " ", nodes[0].text or "").strip()
    if not value or len(value) > maximum or re.search(r"[<>]", value):
        raise ValueError("The CPI feed source field is empty or unsupported.")
    return value


def _timestamp(text: str, now: datetime) -> datetime:
    if not re.fullmatch(r"20\d{2}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)", text):
        raise ValueError("The CPI feed timestamp must include an explicit timezone.")
    value = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if value > now:
        raise ValueError("The CPI feed contains a future publication or update.")
    return value


def _entry(node, now: datetime) -> dict:
    published = _timestamp(_one(node, "published"), now)
    updated = _timestamp(_one(node, "updated"), now)
    if updated < published:
        raise ValueError("The CPI entry update precedes its publication.")
    links = _fields(node, "link")
    if len(links) != 1 or links[0].get("rel", "alternate") != "alternate":
        raise ValueError("The CPI feed entry needs one exact release link.")
    url = links[0].get("href", "")
    archive = re.fullmatch(r"https://www\.bls\.gov/news\.release/archives/cpi_(\d{2})(\d{2})(20\d{2})\.htm", url)
    if not archive:
        raise ValueError("The CPI entry source is not an official dated CPI release.")
    release_date = date(int(archive[3]), int(archive[1]), int(archive[2]))
    local = published.astimezone(EASTERN)
    identifier = _one(node, "id")
    if release_date != local.date() or identifier != local.strftime("cpi-%Y_%m_%d__%H_%M_%S"):
        raise ValueError("The CPI feed publication, entry identity and dated release disagree.")
    if _one(node, "category") != "News Release":
        raise ValueError("The CPI entry is not identified as a news release.")
    return {"id": identifier, "url": url, "published": published, "updated": updated,
            "title": _one(node, "title"), "content": _one(node, "content", 2400)}


def _change(match) -> float:
    if match["zero"]:
        return 0.0
    value = float(match["value"])
    if not value < float("inf"):
        raise ValueError("The CPI reading is not finite.")
    return -value if match["verb"] in {"fell", "decreased", "declined", "down"} else value


def _reading(key: str, match, content: str) -> EconomicReading:
    return EconomicReading(id=key, label="CPI-U · all items" if "all_items" in key else "CPI-U · all items less food and energy",
        value=_change(match), change_basis="mom" if key.endswith("mom") else "yoy",
        seasonal_adjustment="seasonally_adjusted" if key.endswith("mom") else "not_seasonally_adjusted",
        source_excerpt=content)


def _readings(content: str) -> tuple[list[EconomicReading], list[tuple[int, int | None]]]:
    # Match the complete supported summary, so extra contradictory statements
    # cannot be discarded while an earlier attractive number survives.
    opening = re.fullmatch(rf"In {PERIOD_PATTERN}, the Consumer Price Index for All Urban Consumers (.+)", content)
    if not opening:
        raise ValueError("The CPI summary does not identify the supported national CPI-U measure and month.")
    periods = [(MONTHS[opening["month"].lower()], int(opening["year"]) if opening["year"] else None)]
    parts = opening[3].split(". The index for all items less food and energy ")
    if len(parts) > 2 or not parts[-1].endswith("."):
        raise ValueError("The CPI summary contains an unsupported or duplicate measure.")
    main = parts[0] if len(parts) == 2 else parts[0][:-1]
    readings = []
    for clause in main.split(", and "):
        monthly = re.fullmatch(CHANGE_PATTERN + r", seasonally adjusted(?: \(SA\))?", clause)
        annual = re.fullmatch(CHANGE_PATTERN + r" over the last 12 months, not seasonally adjusted(?: \(NSA\))?", clause)
        if monthly:
            readings.append(_reading("cpi_all_items_mom", monthly, content))
        elif annual:
            readings.append(_reading("cpi_all_items_yoy", annual, content))
        else:
            raise ValueError("A CPI headline change or its adjustment basis is unsupported.")
    if len(parts) == 2:
        for clause in parts[1][:-1].split("; "):
            monthly = re.fullmatch(CHANGE_PATTERN + rf" in {PERIOD_PATTERN} \(SA\)", clause)
            annual = re.fullmatch(CHANGE_PATTERN + r" over the year \(NSA\)", clause)
            if monthly:
                periods.append((MONTHS[monthly["month"].lower()], int(monthly["year"]) if monthly["year"] else None))
                readings.append(_reading("cpi_core_mom", monthly, content))
            elif annual:
                readings.append(_reading("cpi_core_yoy", annual, content))
            else:
                raise ValueError("A core CPI change or its adjustment basis is unsupported.")
    if len({reading.id for reading in readings}) != len(readings) or len(readings) > 4:
        raise ValueError("The CPI summary contains duplicate readings.")
    return readings, periods


def _title_period(title: str, readings: list[EconomicReading]) -> tuple[int, int | None]:
    match = re.fullmatch(rf"CPI for all items (?P<verb>increases|rises|falls|declines|decreases) (?P<value>\d+(?:\.\d+)?)% (?P<basis>in|over 12 months ending in) {PERIOD_PATTERN}(?:; [^.;<>]{{1,160}})?", title)
    if not match:
        raise ValueError("The CPI feed headline identity is unsupported.")
    key = "cpi_all_items_mom" if match["basis"] == "in" else "cpi_all_items_yoy"
    expected = float(match["value"]) * (-1 if match["verb"] in {"falls", "declines", "decreases"} else 1)
    reading = next((reading for reading in readings if reading.id == key), None)
    if reading is None or reading.value != expected:
        raise ValueError("The CPI feed headline and summary readings disagree.")
    return MONTHS[match["month"].lower()], int(match["year"]) if match["year"] else None


def parse_cpi_feed(document: ReleaseDocument, *, now: datetime) -> EconomicRelease:
    if len(document.content.encode("utf-8")) > MAX_BYTES or re.search(r"<!\s*(?:DOCTYPE|ENTITY)", document.content, re.I):
        raise ValueError("The CPI feed exceeds the XML limits or contains declarations.")
    root = ElementTree.fromstring(document.content)
    if root.tag != ATOM + "feed" or _one(root, "id") != "bls.gov:feed:cpi" or _one(root, "title") != "Consumer Price Index":
        raise ValueError("The source is not the official CPI Atom feed.")
    authors = _fields(root, "author")
    if len(authors) != 1 or _one(authors[0], "name") != "Bureau of Labor Statistics Publications" or _one(authors[0], "uri") != "https://www.bls.gov":
        raise ValueError("The CPI feed publisher identity is inconsistent.")
    feed_updated = _timestamp(_one(root, "updated"), now)
    nodes = _fields(root, "entry")
    # A changed container/namespace cannot hide a newer entry and make an old
    # summary appear latest. The view supports direct Atom entries only.
    if any(node.tag.rsplit("}", 1)[-1].lower() == "entry" and node not in nodes for node in root.iter()):
        raise ValueError("The CPI feed contains a misplaced or unsupported release entry.")
    if not 1 <= len(nodes) <= MAX_ENTRIES:
        raise ValueError("The CPI feed entry count exceeds this bounded view.")
    entries = [_entry(node, now) for node in nodes]
    if len({entry["id"] for entry in entries}) != len(entries) or len({entry["url"] for entry in entries}) != len(entries):
        raise ValueError("The CPI feed contains duplicate release identities.")
    if any(entry["updated"] > feed_updated for entry in entries):
        raise ValueError("The CPI feed update precedes an entry update.")
    latest = max(entries, key=lambda entry: entry["published"])
    if re.search(r"\b(?:correct(?:ed|ion)?|withdraw\w*|cancel\w*|supersed\w*|errat\w*)\b", latest["title"] + " " + latest["content"], re.I):
        raise ValueError("A qualified or withdrawn CPI feed summary needs the full source release.")
    readings, periods = _readings(latest["content"])
    periods.append(_title_period(latest["title"], readings))
    months = {month for month, _ in periods}
    years = {year for _, year in periods if year is not None}
    if len(months) != 1 or len(years) > 1:
        raise ValueError("The CPI headline and summary reference periods disagree.")
    month = next(iter(months))
    year = next(iter(years)) if years else None
    start = date(year, month, 1) if year else None
    end = date(year, month, calendar.monthrange(year, month)[1]) if year else None
    if end and end > latest["published"].astimezone(EASTERN).date():
        raise ValueError("The CPI summary describes a future complete reference period.")
    label = f"{calendar.month_name[month]} {year}" if year else f"{calendar.month_name[month]} (year not stated)"
    notes = ["The feed timestamp is not a verified release embargo time. The linked full release was not fetched.",
             f"Feed entry updated: {latest['updated'].isoformat()} (Atom metadata; separate from the HTTP source update header).",
             "No prior-period or earlier-vintage readings are supplied by this summary."]
    if year is None:
        notes.append("The summary does not state the measured year; no period dates have been inferred from the publication date or release URL.")
    if len(readings) < 4:
        notes.append("Only explicitly printed, supported headline/core CPI changes are shown; other readings are unavailable.")
    return EconomicRelease(id="bls-cpi-feed-" + hashlib.sha256(latest["id"].encode()).hexdigest()[:16], family="cpi",
        title=latest["title"], published_at=latest["published"].astimezone(timezone.utc), publication_basis="feed_entry",
        reference_period_label=label, reference_period_start=start, reference_period_end=end, estimate_stage="monthly_release",
        vintage="feed_snapshot", vintage_note="Values are printed in the latest available official BLS CPI feed summary when retrieved. This feed snapshot may differ from the full release or later corrections; it is not a verified original release vintage or the latest revised time series.",
        is_latest_release=True, readings=readings, source_url=CPI_FEED_URL, release_url=latest["url"],
        retrieved_at=document.retrieved_at, source_updated_at=document.source_updated_at, notes=notes)

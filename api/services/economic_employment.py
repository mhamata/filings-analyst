"""Bounded official Employment Situation Atom snapshots, without inferred years.

The feed does not establish release embargo time, seasonal adjustment, or a
revision-consistent history. Its dated archive link is navigation, not evidence
that the full release was read. Only matching printed headline/summary figures
are emitted; older entries never supply prior readings.
"""
from __future__ import annotations

import calendar
import hashlib
import re
from datetime import date, datetime, timezone
from xml.etree import ElementTree

from api.economic_release_schemas import EconomicReading, EconomicRelease
from api.services import economic_cpi as atom
from api.services.calendar_sources import fetch_schedule
from api.services.economic_release_sources import MAX_BYTES, MONTHS, ReleaseDocument

EMPLOYMENT_FEED_URL = "https://www.bls.gov/feed/empsit.rss"
MAX_ENTRIES = 24
PERIOD = rf"(?P<month>{atom.MONTH_PATTERN})(?: (?P<year>20\d{{2}}))?"
COUNT = r"(?:0|[1-9]\d{0,2}(?:,\d{3})+|[1-9]\d*)"
SIGNED_COUNT = rf"[+-]?{COUNT}"
RATE = r"(?:0|[1-9]\d*)(?:\.\d+)?"
_BAD_QUALIFICATION = re.compile(
    r"\b(?:correct(?:ed|ion)?|withdraw\w*|cancel\w*|supersed\w*|errat\w*|revis(?:ed|ion))\b", re.I)
_AGGREGATE_MENTION = re.compile(r"\b(?:nonfarm payroll|payroll employment|unemployment rate)\b", re.I)


def read_employment_feed() -> ReleaseDocument:
    """Read only the fixed official feed with existing size/time/cache bounds."""
    document = fetch_schedule(EMPLOYMENT_FEED_URL)
    if document.error or document.text is None:
        raise ValueError("The official BLS Employment Situation feed is unavailable.")
    return ReleaseDocument(document.text, document.checked_at, document.updated_at,
                           getattr(document, "source_bytes", None), getattr(document, "source_content_type", None))


def _entry(node, now: datetime) -> dict:
    # Reuse the existing strict plain-text Atom fields and explicit-zone clock
    # checks; this adapter independently binds its Employment release identity.
    published = atom._timestamp(atom._one(node, "published"), now)
    updated = atom._timestamp(atom._one(node, "updated"), now)
    if updated < published:
        raise ValueError("The Employment entry update precedes its publication.")
    links = atom._fields(node, "link")
    if len(links) != 1 or links[0].get("rel", "alternate") != "alternate":
        raise ValueError("The Employment entry needs one exact dated release link.")
    url = links[0].get("href", "")
    archive = re.fullmatch(r"https://www\.bls\.gov/news\.release/archives/empsit_(\d{2})(\d{2})(20\d{2})\.htm", url)
    if not archive:
        raise ValueError("The entry is not an official dated Employment Situation release.")
    release_date = date(int(archive[3]), int(archive[1]), int(archive[2]))
    local = published.astimezone(atom.EASTERN)
    identifier = atom._one(node, "id")
    if release_date != local.date() or identifier != local.strftime("empsit-%Y_%m_%d__%H_%M_%S"):
        raise ValueError("The Employment entry publication, identity and archive date disagree.")
    if atom._one(node, "category") != "News Release":
        raise ValueError("The Employment entry is not a news release.")
    return {"id": identifier, "url": url, "published": published, "updated": updated,
            "title": atom._one(node, "title"), "content": atom._one(node, "content", 2400)}


def _number(value: str) -> int:
    # Job changes are counts as printed, never values multiplied from a unit
    # guessed from magnitude. The source field cap bounds parsing work.
    parsed = int(value.replace(",", ""))
    if abs(parsed) > 1_000_000_000:
        raise ValueError("The Employment payroll count exceeds this supported range.")
    return parsed


def _values(match) -> dict:
    value = _number(match["jobs"])
    verb = match.groupdict().get("verb") or ""
    down = verb in {"decreases", "declines", "falls", "edges down", "decreased", "declined", "fell", "edged down"}
    if verb and ((down and match["jobs"].startswith("+")) or (not down and value < 0)):
        raise ValueError("The Employment payroll direction and printed sign disagree.")
    if down:
        value = -abs(value)
    rate = float(match["rate"])
    if not 0 <= rate <= 100:
        raise ValueError("The Employment unemployment rate is outside a percentage level.")
    return {"jobs": value, "rate": rate,
            "month": MONTHS[match["month"].lower()],
            "year": int(match["year"]) if match["year"] else None}


def _headline(title: str) -> dict:
    patterns = [
        rf"Payroll employment (?P<verb>increases|rises|decreases|declines|falls|edges up|edges down)(?: by)? (?P<jobs>{COUNT}) in {PERIOD}; unemployment rate (?:unchanged at|changes little at|rises to|increases to|falls to|declines to|decreases to|edges up to|edges down to) (?P<rate>{RATE})%",
        rf"Both payroll employment \((?P<jobs>{SIGNED_COUNT})\) and unemployment rate \((?P<rate>{RATE})%\) change little in {PERIOD}",
    ]
    for pattern in patterns:
        if match := re.fullmatch(pattern, title):
            return _values(match)
    raise ValueError("The Employment feed headline is unsupported or qualified.")


def _summary(content: str) -> dict:
    # The first complete sentence binds both measures to one printed month.
    # Sector context can follow, but cannot add another aggregate reading.
    patterns = [
        rf"Total nonfarm payroll employment (?P<verb>increased|rose|decreased|declined|fell|edged up|edged down) by (?P<jobs>{COUNT}) in {PERIOD}, and the unemployment rate (?:was unchanged at|changed little at|rose to|increased to|fell to|declined to|decreased to|edged up to|edged down to) (?P<rate>{RATE}) percent\.",
        rf"Both (?:total )?nonfarm payroll employment \((?P<jobs>{SIGNED_COUNT})\) and the unemployment rate \((?P<rate>{RATE}) percent\) changed little in {PERIOD}\.",
        rf"Total nonfarm payroll employment (?P<verb>edged up|edged down|rose|fell) in {PERIOD} \((?P<jobs>{SIGNED_COUNT})\), and the unemployment rate (?:was unchanged at|changed little at|rose to|fell to) (?P<rate>{RATE}) percent\.",
    ]
    for pattern in patterns:
        match = re.match(pattern, content)
        if match:
            remainder = content[match.end():].strip()
            if remainder and (not remainder.endswith(".") or _AGGREGATE_MENTION.search(remainder)):
                raise ValueError("The Employment summary contains an additional or incomplete aggregate claim.")
            return _values(match)
    raise ValueError("The Employment summary does not bind both supported readings to a month.")


def _parse(document: ReleaseDocument, now: datetime) -> EconomicRelease:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Employment snapshot validation requires an explicit current timezone.")
    if len(document.content.encode("utf-8")) > MAX_BYTES or re.search(r"<!\s*(?:DOCTYPE|ENTITY)", document.content, re.I):
        raise ValueError("The Employment feed exceeds XML limits or contains declarations.")
    root = ElementTree.fromstring(document.content)
    if (root.tag != atom.ATOM + "feed" or atom._one(root, "id") != "bls.gov:feed:empsit"
            or atom._one(root, "title") != "Employment Situation"):
        raise ValueError("The source is not the official Employment Situation Atom feed.")
    authors = atom._fields(root, "author")
    if (len(authors) != 1 or atom._one(authors[0], "name") != "Bureau of Labor Statistics Publications"
            or atom._one(authors[0], "uri") != "https://www.bls.gov"):
        raise ValueError("The Employment feed publisher identity is inconsistent.")
    feed_updated = atom._timestamp(atom._one(root, "updated"), now)
    nodes = atom._fields(root, "entry")
    if (not 1 <= len(nodes) <= MAX_ENTRIES or any(
            node.tag.rsplit("}", 1)[-1].lower() == "entry" and node not in nodes for node in root.iter())):
        raise ValueError("The Employment feed entry count or container exceeds this bounded view.")
    entries = [_entry(node, now) for node in nodes]
    if (len({entry["id"] for entry in entries}) != len(entries)
            or len({entry["url"] for entry in entries}) != len(entries)):
        raise ValueError("The Employment feed contains duplicate release identities.")
    if any(entry["updated"] > feed_updated for entry in entries):
        raise ValueError("The Employment feed update precedes an entry update.")
    latest = max(entries, key=lambda entry: entry["published"])
    if _BAD_QUALIFICATION.search(latest["title"] + " " + latest["content"]):
        raise ValueError("A revised, corrected or withdrawn Employment summary needs the full release.")
    title, summary = _headline(latest["title"]), _summary(latest["content"])
    if any(title[key] != summary[key] for key in ("jobs", "rate", "month")):
        raise ValueError("The Employment headline and summary readings or months disagree.")
    years = {values["year"] for values in (title, summary) if values["year"] is not None}
    if len(years) > 1:
        raise ValueError("The Employment headline and summary reference years disagree.")
    year, month = next(iter(years)) if years else None, title["month"]
    end = date(year, month, calendar.monthrange(year, month)[1]) if year else None
    if end and end > latest["published"].astimezone(atom.EASTERN).date():
        raise ValueError("The Employment summary describes a future complete reference month.")
    label = f"{calendar.month_name[month]} {year}" if year else f"{calendar.month_name[month]} (year not stated)"
    notes = ["The feed timestamp is not a verified release embargo time. The linked full release was not fetched.",
             "Seasonal adjustment is not stated in this feed summary and is left unspecified for both readings.",
             "No prior-period, prior-estimate or revision comparisons are supplied; older feed entries are not used as revised history.",
             "The stated month is a reference month, not an exact calendar-month measurement interval; no interval boundaries are assigned.",
             f"Feed entry updated: {latest['updated'].isoformat()} (Atom metadata; separate from the HTTP source update header).",
             f"Retrieved feed SHA-256: {hashlib.sha256(document.content.encode('utf-8')).hexdigest()}."]
    if year is None:
        notes.append("The measured year is not stated; publication time and the archive URL are not used to infer it.")
    return EconomicRelease(
        id="bls-employment-feed-" + hashlib.sha256(latest["id"].encode()).hexdigest()[:16], family="employment",
        title=latest["title"], published_at=latest["published"].astimezone(timezone.utc), publication_basis="feed_entry",
        reference_period_label=label, reference_period_basis="reference_month",
        reference_period_start=None, reference_period_end=None,
        estimate_stage="monthly_release", vintage="feed_snapshot", is_latest_release=True,
        vintage_note="Values are printed in the latest available official BLS Employment Situation feed summary when retrieved. This snapshot may differ from the full release or later corrections; it is not a verified original release vintage or a revised time series.",
        readings=[EconomicReading(id="nonfarm_payroll_change", label="Total nonfarm payroll employment · monthly change",
                    value=summary["jobs"], unit="jobs", change_basis="mom", source_excerpt=latest["content"]),
                  EconomicReading(id="unemployment_rate", label="Unemployment rate", value=summary["rate"],
                    unit="percent", change_basis="monthly_level", source_excerpt=latest["content"])],
        source_url=EMPLOYMENT_FEED_URL, release_url=latest["url"], retrieved_at=document.retrieved_at,
        source_updated_at=document.source_updated_at, notes=notes)


def parse_employment_feed(document: ReleaseDocument, *, now: datetime) -> EconomicRelease:
    """Parse the latest exact feed entry; source failure never selects an older one."""
    try:
        return _parse(document, now)
    except ElementTree.ParseError as error:
        raise ValueError("The Employment feed XML is malformed.") from error
    except ValueError as error:
        # Shared Atom helper diagnostics must still identify this source.
        raise ValueError(str(error).replace("CPI", "Employment Situation")) from error

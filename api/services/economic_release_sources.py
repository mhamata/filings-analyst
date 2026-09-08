"""Bounded BEA release reads preserve dates, estimate stages and printed comparisons."""
from __future__ import annotations

import calendar
import hashlib
import math
import re
import threading
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urljoin, urlparse
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

from api.economic_release_schemas import EconomicComparison, EconomicReading, EconomicRelease

CURRENT_URL = "https://www.bea.gov/news/current-releases"
ARCHIVE_URL = "https://www.bea.gov/news/archive"
EASTERN = ZoneInfo("America/New_York")
MAX_BYTES = 1_500_000
_READ_SLOTS = threading.BoundedSemaphore(4)
MONTHS = {name.lower(): index for index, name in enumerate(calendar.month_name) if name}
QUARTERS = {"first": 1, "second": 2, "third": 3, "fourth": 4}


@dataclass(frozen=True)
class ReleaseDocument:
    content: str
    retrieved_at: datetime
    source_updated_at: str | None
    source_bytes: bytes | None = None
    source_content_type: str | None = None


def read_bea(url: str, params: dict | None = None) -> ReleaseDocument:
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.netloc != "www.bea.gov" or not parsed.path.startswith("/news/") or parsed.username or parsed.password:
        raise ValueError("Economic release reads require an official BEA news URL.")
    if not _READ_SLOTS.acquire(blocking=False):
        raise RuntimeError("Economic release sources are busy. Retry shortly.")
    started = time.monotonic()
    try:
        with requests.get(url, params=params, timeout=(3, 8), stream=True, allow_redirects=False,
                          headers={"User-Agent": "FilingsAnalyst/0.1 published economic release reader"}) as response:
            if response.status_code != 200:
                raise ValueError(f"BEA release source unavailable (HTTP {response.status_code}).")
            chunks, size = [], 0
            for chunk in response.iter_content(16_384):
                size += len(chunk)
                if size > MAX_BYTES or time.monotonic() - started > 10:
                    raise ValueError("BEA release source exceeded the read limits.")
                chunks.append(chunk)
            content = b"".join(chunks)
            return ReleaseDocument(content.decode("utf-8"), datetime.now(timezone.utc),
                                   (response.headers.get("Last-Modified") or "")[:200] or None,
                                   content, response.headers.get("Content-Type"))
    finally:
        _READ_SLOTS.release()


def _text(element) -> str:
    return re.sub(r"\s+", " ", element.get_text(" ", strip=True)).strip()


def family_matches(title: str, family: str) -> bool:
    if family == "personal_income":
        return bool(re.match(r"Personal Income and Outlays,", title, re.I))
    return bool(re.match(r"(?:GDP|Gross Domestic Product)\s*\(", title, re.I)
                and re.search(r"[1-4](?:st|nd|rd|th) Quarter(?: and Year)? 20\d{2}", title, re.I))


def release_links(html: str, family: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    output, seen = [], set()
    for anchor in soup.select("a[href]")[:3000]:
        title = _text(anchor)
        if not family_matches(title, family):
            continue
        url = urljoin(CURRENT_URL, anchor["href"])
        parsed = urlparse(url)
        if parsed.scheme != "https" or parsed.netloc != "www.bea.gov" or parsed.query or parsed.fragment or not re.fullmatch(r"/news/20\d{2}/[a-z0-9-]+", parsed.path):
            continue
        if url in seen:
            continue
        seen.add(url)
        output.append({"url": url, "title": title})
        if len(output) >= 30:
            break
    return output


def _published(soup, now: datetime) -> datetime:
    node = soup.select_one(".field--name-field-release-date")
    text = _text(node) if node else ""
    match = re.search(r"RELEASE AT (\d{1,2}:\d{2})\s*(a\.?m\.?|p\.?m\.?)\s+(EDT|EST),?\s*(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),\s*([A-Za-z]+ \d{1,2}, \d{4})", text, re.I)
    if not match:
        raise ValueError("The release publication date and time were not identified.")
    moment = datetime.strptime(f"{match[5]} {match[1]} {match[2].replace('.', '').upper()}", "%B %d, %Y %I:%M %p").replace(tzinfo=EASTERN)
    if moment.strftime("%A").lower() != match[4].lower() or moment.tzname() != match[3].upper():
        raise ValueError("The release's printed timezone or weekday is inconsistent.")
    if moment > now:
        raise ValueError("The source publication time has not arrived yet.")
    return moment.astimezone(timezone.utc)


def _period(title: str, family: str) -> tuple[str, date, date]:
    if family == "gdp":
        match = re.search(r"([1-4])(?:st|nd|rd|th) Quarter(?: and Year)? (20\d{2})", title, re.I)
        if not match:
            raise ValueError("The GDP reference quarter is ambiguous.")
        quarter, year = int(match[1]), int(match[2])
        month = quarter * 3
        return f"Q{quarter} {year}", date(year, month-2, 1), date(year, month, calendar.monthrange(year, month)[1])
    match = re.search(r"Personal Income and Outlays, ([A-Za-z]+) (20\d{2})(?:$|\s*\()", title, re.I)
    if not match or match[1].lower() not in MONTHS:
        raise ValueError("The monthly release does not identify one unambiguous reference month.")
    month, year = MONTHS[match[1].lower()], int(match[2])
    return f"{calendar.month_name[month]} {year}", date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])


def _stage(title: str, family: str) -> str:
    if family == "personal_income":
        return "monthly_release"
    for stage in ("advance", "second", "third"):
        if re.search(rf"\b{stage} estimate\b", title, re.I):
            return stage
    return "other"


def _number(text: str) -> float | None:
    if not re.fullmatch(r"[+-]?\d+(?:\.\d+)?", text.strip()):
        return None
    number = float(text)
    return number if math.isfinite(number) else None


def _signed(verb: str, value: str) -> float:
    return float(value) * (-1 if verb.lower() in {"decreased", "declined", "fell"} else 1)


def _gdp_readings(body, label: str, start: date, stage: str) -> list[EconomicReading]:
    paragraphs = [_text(node) for node in body.select("p")]
    headlines, previous_values, estimates, table_values = [], [], [], []
    prior_end = start - timedelta(days=1)
    quarter, prior_quarter = (start.month+2)//3, (prior_end.month+2)//3
    prior_label = f"Q{prior_quarter} {prior_end.year}"
    for paragraph in paragraphs:
        match = re.search(r"Real gross domestic product\s*\(GDP\)\s+(increased|decreased|declined) at an annual rate of (\d+(?:\.\d+)?) percent in the (first|second|third|fourth) quarter of (20\d{2})", paragraph, re.I)
        if match and QUARTERS[match[3].lower()] == quarter and int(match[4]) == start.year:
            headlines.append((_signed(match[1], match[2]), paragraph[:900]))
    for paragraph in paragraphs[:8]:
        match = re.search(r"In the (first|second|third|fourth) quarter(?: of (20\d{2}))?, real GDP (increased|decreased|declined) (\d+(?:\.\d+)?) percent", paragraph, re.I)
        if match and QUARTERS[match[1].lower()] == prior_quarter and (match[2] is None or int(match[2]) == prior_end.year):
            previous_values.append(_signed(match[3], match[4]))
    for table in body.select("table"):
        # The annualized change must END at this quarter, not merely mention it.
        basis = rf"Percent Change\s*\(SAAR\)\s*from\s*{prior_end.year}\s*:\s*Q{prior_quarter}\s+to\s+{start.year}\s*:\s*Q{quarter}\b"
        if not re.search(basis, _text(table), re.I):
            continue
        rows = [[_text(cell) for cell in row.find_all(["td", "th"], recursive=False)] for row in table.select("tr")]
        for index, row in enumerate(rows):
            if not row or row[0].lower() != "real gdp" or len(row) != 3 or index == 0:
                continue
            header = [cell for cell in rows[index-1] if cell]
            if len(header) != 2 or not all(re.fullmatch(r"(?:Advance|Second|Third) Estimate", cell, re.I) for cell in header):
                continue
            stages = [cell.split()[0].lower() for cell in header]
            if stages[1] != stage or ["advance", "second", "third"].index(stages[0]) >= ["advance", "second", "third"].index(stages[1]):
                continue
            value, earlier = _number(row[2]), _number(row[1])
            table_values.append(value)
            estimates.append((earlier, stages[0]))
    values = {value for value, _ in headlines}
    values.update(table_values)
    current = next(iter(values)) if headlines and len(values) == 1 and None not in values else None
    previous = (EconomicComparison(value=previous_values[0], period_label=prior_label,
        note="Prior quarter as stated in this release; it can incorporate revisions.")
        if previous_values and len(set(previous_values)) == 1 else None)
    earlier = (EconomicComparison(value=estimates[0][0], period_label=label, estimate_stage=estimates[0][1],
        note="Earlier estimate for the same quarter, printed in this release; it is not the prior quarter.")
        if current is not None and estimates and len(set(estimates)) == 1 and estimates[0][0] is not None else None)
    excerpt = "\n".join(dict.fromkeys(text for _, text in headlines))[:1800]
    if estimates:
        excerpt += "\nSame-quarter table estimates: " + "; ".join(f"{name}: {value}" for value, name in estimates)
    reason = None if current is not None else "The reference quarter's annualized GDP change could not be identified without ambiguity."
    if len(set(previous_values)) > 1 or len(set(estimates)) > 1:
        reason = "Conflicting comparison values were withheld; consult the original release."
    return [EconomicReading(id="real_gdp_qoq_annualized", label="Real GDP", value=current, change_basis="annualized_qoq",
        seasonal_adjustment="seasonally_adjusted", prior_period=previous, prior_estimate=earlier,
        source_excerpt=excerpt, reason=reason)]


def _consistent_reading(candidates: list[EconomicReading]) -> EconomicReading:
    """Repeated source text may agree; conflicting current values or priors cannot win by order."""
    signatures = {candidate.model_dump_json(exclude={"source_excerpt", "reason"}) for candidate in candidates}
    if len(signatures) == 1:
        return candidates[0]
    return candidates[0].model_copy(update={"value": None, "prior_period": None, "prior_estimate": None,
        "source_excerpt": "\n\n".join(dict.fromkeys(item.source_excerpt for item in candidates))[:2400],
        "reason": "Conflicting matching release readings or comparisons were found; the value is withheld."})


def _personal_readings(body, label: str, start: date) -> list[EconomicReading]:
    definitions = {"Current-dollar personal income": ("personal_income_mom", "Personal income"),
                   "Current-dollar PCE": ("personal_spending_mom", "Personal consumption expenditures"),
                   "PCE price index": ("pce_price_mom", "PCE price index"),
                   "PCE price index excluding food and energy": ("core_pce_price_mom", "Core PCE price index")}
    prior_end = start - timedelta(days=1)
    expected = [calendar.month_name[prior_end.month], calendar.month_name[start.month]]
    readings = {}
    for table in body.select("table"):
        if "Percent change from preceding month" not in _text(table):
            continue
        rows = [[_text(cell) for cell in row.find_all(["td", "th"], recursive=False)] for row in table.select("tr")]
        header_index = next((index for index, row in enumerate(rows) if [cell for cell in row if cell] == expected), None)
        if header_index is None:
            continue
        for row in rows[header_index+1:]:
            if len(row) != 3 or row[0] not in definitions:
                continue
            key, name = definitions[row[0]]
            value, previous = _number(row[2]), _number(row[1])
            readings.setdefault(key, []).append(EconomicReading(id=key, label=name, value=value, change_basis="mom",
                prior_period=EconomicComparison(value=previous, period_label=f"{calendar.month_name[prior_end.month]} {prior_end.year}",
                    note="Prior month as printed in this release; it can include revisions.") if previous is not None else None,
                source_excerpt=f"Percent change from preceding month\n{' | '.join(expected)}\n{' | '.join(row)}",
                reason=None if value is not None else "The table did not provide an unqualified numeric reading."))
    for node in body.select("p"):
        text = _text(node)
        if (not re.search(r"From the same month one year ago", text, re.I)
                or not re.search(rf"PCE price index for {calendar.month_name[start.month]} (?:increased|decreased|declined) \d", text, re.I)):
            continue
        patterns = {
            "pce_price_yoy": ("PCE price index", rf"PCE price index for {calendar.month_name[start.month]} (increased|decreased|declined) (\d+(?:\.\d+)?) percent"),
            "core_pce_price_yoy": ("Core PCE price index", r"Excluding food and energy, the PCE price index (increased|decreased|declined) (\d+(?:\.\d+)?) percent"),
        }
        for key, (name, pattern) in patterns.items():
            match = re.search(pattern, text, re.I)
            if match:
                readings.setdefault(key, []).append(EconomicReading(id=key, label=name, value=_signed(match[1], match[2]), change_basis="yoy", source_excerpt=text[:900]))
    required = [(key, name, "mom") for key, name in definitions.values()] + [("pce_price_yoy", "PCE price index", "yoy"), ("core_pce_price_yoy", "Core PCE price index", "yoy")]
    return [_consistent_reading(readings[key]) if key in readings else EconomicReading(id=key, label=name, change_basis=basis, source_excerpt="",
            reason="This release's comparable reading was not identified without ambiguity.") for key, name, basis in required]


def release_identity(title: str, family: str) -> tuple:
    if not family_matches(title, family):
        raise ValueError("The release index family is inconsistent.")
    _, start, end = _period(title, family)
    return start, end, _stage(title, family)


def parse_release(document: ReleaseDocument, url: str, family: str, *, latest: bool, now: datetime,
                  expected_title: str | None = None) -> EconomicRelease:
    soup = BeautifulSoup(document.content, "html.parser")
    for node in soup.select("script, style"):
        node.decompose()
    titles = [_text(node) for node in soup.select("h1") if family_matches(_text(node), family)]
    if len(titles) != 1:
        raise ValueError("The source release family or title is ambiguous.")
    title = titles[0]
    if expected_title is not None and release_identity(title, family) != release_identity(expected_title, family):
        raise ValueError("The release body does not match the index reference period and estimate stage.")
    label, start, end = _period(title, family)
    published = _published(soup, now)
    if end > published.astimezone(EASTERN).date():
        raise ValueError("A release cannot report a future complete reference period.")
    body = soup.select_one("article .field--name-body")
    if body is None:
        raise ValueError("The release body could not be identified.")
    stage = _stage(title, family)
    readings = _gdp_readings(body, label, start, stage) if family == "gdp" else _personal_readings(body, label, start)
    notes = []
    if any(reading.value is None or reading.reason for reading in readings):
        notes.append("Some release readings were not parsed; consult the original source for the complete table.")
    if family == "personal_income":
        notes.append("Changes are printed at the release's precision. Month-over-month figures are not annualized; 0.0 can reflect rounding. A separate seasonal-adjustment label is not supplied in this view.")
    return EconomicRelease(id="bea-release-" + hashlib.sha256(url.encode()).hexdigest()[:16], family=family, title=title,
        published_at=published, reference_period_label=label, reference_period_start=start, reference_period_end=end,
        estimate_stage=stage, is_latest_release=latest, readings=readings, source_url=url, retrieved_at=document.retrieved_at,
        source_updated_at=document.source_updated_at, notes=notes,
        vintage_note="Values are as printed on this dated release page when retrieved. They may be superseded by later estimates or corrections; this is not the latest revised time series. Advance estimates are identified explicitly, and monthly releases are not labelled verified first releases.")

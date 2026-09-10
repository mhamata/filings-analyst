"""One official Michigan page snapshot, with unknown publication precision.

The front table owns the month, year, three index levels and printed changes.
Upcoming release notices, interview dates and HTTP modification headers cannot
supply this snapshot's publication date or a preliminary estimate.
"""
from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
import re
import time
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup, Comment, NavigableString, Tag

from api.economic_release_schemas import EconomicComparison, EconomicReading, EconomicRelease, EconomicReleasesOut
from api.runtime import Availability
from api.services.calendar_cache import cached_calendar_read

MICHIGAN_URL = "https://www.sca.isr.umich.edu/"
MAX_RESPONSE_BYTES = 128_000
FETCH_TIMEOUT_SECONDS = 8
SERIES = (
    ("consumer_sentiment", "Index of Consumer Sentiment"),
    ("current_conditions", "Current Economic Conditions"),
    ("consumer_expectations", "Index of Consumer Expectations"),
)
SOURCE_NOTE = ("Current official page snapshot; the page does not establish the publication date or time. "
               "The next-release clock and interview dates are not this snapshot's publication metadata. "
               "This mutable page is identified by its retrieval time and SHA-256 hash.")


@dataclass(frozen=True)
class MichiganDocument:
    text: str
    sha256: str
    retrieved_at: datetime
    source_updated_at: str | None = None
    source_bytes: bytes | None = None
    source_content_type: str | None = None


def read_michigan_page() -> MichiganDocument:
    """Read only the fixed public page; no alternate host or redirect follows."""
    started = time.monotonic()
    with requests.get(MICHIGAN_URL, timeout=(3, FETCH_TIMEOUT_SECONDS), stream=True,
                      allow_redirects=False,
                      headers={"User-Agent": "FilingsAnalyst/0.1 economic-readings reader",
                               "Accept": "text/html"}) as response:
        if response.status_code != 200:
            raise ValueError("The official Michigan page is unavailable.")
        if response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower() != "text/html":
            raise ValueError("The official Michigan response is not HTML.")
        chunks, size = [], 0
        for chunk in response.iter_content(16_384):
            size += len(chunk)
            if size > MAX_RESPONSE_BYTES or time.monotonic() - started > FETCH_TIMEOUT_SECONDS:
                raise ValueError("The official Michigan page exceeded its read limit.")
            chunks.append(chunk)
        content = b"".join(chunks)
        # Strict decoding preserves a reproducible byte identity; a replacement
        # character must not silently alter a printed amount or qualifier.
        text = content.decode("utf-8")
        return MichiganDocument(text, sha256(content).hexdigest(), datetime.now(timezone.utc),
                                response.headers.get("Last-Modified"), content, response.headers.get("Content-Type"))


def _compact(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def _plain(node: Tag) -> str:
    if any(not isinstance(child, NavigableString) or isinstance(child, Comment) for child in node.children):
        raise ValueError("A table cell or results heading contains unsupported markup.")
    return _compact(node.get_text())


def _visible(node: Tag) -> None:
    for parent in [node, *node.parents]:
        if not isinstance(parent, Tag):
            continue
        if (parent.name in {"del", "s", "strike"} or parent.has_attr("hidden") or parent.has_attr("inert") or parent.has_attr("style")
                or str(parent.get("aria-hidden", "")).lower() == "true"):
            raise ValueError("The selected results contain hidden or qualified markup.")


def _children(node: Tag, names: list[str]) -> list[Tag]:
    elements = []
    for child in node.children:
        if isinstance(child, Tag):
            elements.append(child)
        elif isinstance(child, Comment) or str(child).strip():
            raise ValueError("The results contain unexplained text or markup.")
    if [child.name for child in elements] != names:
        raise ValueError("The official results geometry has changed.")
    return elements


def _table(text: str) -> tuple[str, list[list[str]]]:
    soup = BeautifulSoup(text, "html.parser")
    if len(soup.find_all()) > 2000 or soup.find_all(["script", "style", "template", "iframe"]):
        raise ValueError("Unsupported active, hidden or oversized source markup.")
    if (len(soup.select("#content")) != 1 or len(soup.select("#home")) != 1
            or len(soup.find_all("h1")) != 1 or len(soup.find_all("table")) != 1
            or len(soup.select("table#front_table")) != 1):
        raise ValueError("One unambiguous current heading and front table are required.")
    body, content, home = soup.body, soup.select_one("#content"), soup.select_one("#home")
    if body is None or _children(body, ["header", "nav", "main", "footer"])[2] is not content:
        raise ValueError("The current results are not in the supported active page body.")
    if _children(content, ["div"])[0] is not home:
        raise ValueError("Additional source blocks may qualify the current results.")
    sections = _children(home, ["div"] * 9)
    expected_sections = [{"class": ["grid_10"]}, {"class": ["grid_6"]}, {"class": ["clear"]},
                         {"class": ["grid_16"]}, {"class": ["clear"]}, {"class": ["grid_16"]},
                         {"class": ["clear"]}, {"class": ["grid_10"], "id": "richnote"},
                         {"class": ["grid_6"], "id": "book"}]
    if [section.attrs for section in sections] != expected_sections:
        raise ValueError("The page contains an unknown results or qualification block.")
    table, heading = soup.select_one("table#front_table"), soup.find("h1")
    holder = table.parent
    if (not isinstance(holder, Tag) or holder.parent != soup.select_one("#home")
            or soup.select_one("#home").parent != soup.select_one("#content")
            or heading.parent.parent != holder):
        raise ValueError("The results heading and table do not share their expected owner.")
    if (holder.attrs != {"class": ["grid_10"]} or table.attrs != {"id": "front_table"}
            or heading.attrs or heading.parent.attrs):
        raise ValueError("The selected results contain unsupported presentation qualifiers.")
    wrapper, selected = _children(holder, ["div", "table"])
    if selected is not table or _children(wrapper, ["h1"])[0] is not heading:
        raise ValueError("The results heading is not bound to this table.")
    rows = _children(table, ["tr"] * 5)
    values = []
    for row in rows:
        cells = _children(row, ["td"] * 6)
        if row.attrs or any(cell.attrs not in ({"class": []}, {"class": ["em"]}, {}) for cell in cells):
            raise ValueError("The selected table has qualified or hidden row/cell attributes.")
        for node in [row, *cells]:
            _visible(node)
            if node.has_attr("rowspan") or node.has_attr("colspan"):
                raise ValueError("Spanning result cells do not establish unique period ownership.")
        values.append([_plain(cell) for cell in cells])
    _visible(heading)
    title = _plain(heading)
    # No second full series label or results heading may be hidden elsewhere
    # on this page and silently excluded from the selected front table.
    whole = _compact(soup.get_text(" "))
    for _identifier, label in SERIES:
        if len(re.findall(re.escape(label), whole, re.I)) != 1:
            raise ValueError("A series has duplicate or conflicting source claims.")
    if len(re.findall(r"\b(?:Final|Preliminary) Results for\b", whole, re.I)) != 1:
        raise ValueError("The source contains more than one results identity.")
    # The remaining official page includes links, a next-release notice and
    # director commentary. Preserve that commentary as context, but reject
    # corrections, altered population/basis or explicit alternate index levels.
    holder.decompose()
    outside = _compact(soup.get_text(" "))
    if re.search(r"\b(?:correct(?:ed|ion)?|revis(?:ed|ion)|supersed\w*|withdrawn|hypothetical|provisional|"
                 r"not seasonally adjusted|seasonally adjusted|rebased|reweighted)\b", outside, re.I):
        raise ValueError("The current table has an unsupported source qualification.")
    # Explicit references back to the headline results are qualifications of
    # the selected table, even when embedded in the normal director narrative.
    # General discussion of demographic changes or inflation readings remains
    # context; it does not normalize an unexplained replacement/population.
    months = "|".join(calendar.month_name[1:])
    reference = (r"\b(?:these|those)\s+(?:results|figures|values|readings|indices|indexes)\b|"
                 rf"\bthe\s+(?:(?:{months})\s+)?(?:headline\s+index\s+reading|"
                 r"(?:headline\s+)?(?:index\s+)?(?:results|figures|values|readings|indices|indexes|table))\b")
    if re.search(reference, outside, re.I):
        raise ValueError("A commentary qualification of the current headline table is unsupported.")
    if re.search(r"\b(?:figures?|values?|indices|indexes|table|results|readings?)\b[^.!?]{0,100}"
                 r"\b(?:instead|exclude[sd]?|include[sd]? only|thousands|millions|percent(?:age)? points)\b", outside, re.I):
        raise ValueError("A source qualifier changes the displayed index basis.")
    if re.search(r"\b(?:consumer sentiment|current (?:economic )?conditions|consumer expectations)\b"
                 r"[^.!?]{0,100}\b(?:index|at|to|is|was|instead)\s*[:=]?\s*\d+(?:\.\d+)?(?!\d|\s*%)", outside, re.I):
        raise ValueError("An alternative index-level claim needs independent reconciliation.")
    return title, values


def _number(value: str, *, percent: bool = False) -> Decimal:
    pattern = r"[+-]?\d{1,4}\.\d%" if percent else r"\d{1,4}\.\d"
    if not re.fullmatch(pattern, value):
        raise ValueError("The table's printed numeric precision or unit is unsupported.")
    return Decimal(value.rstrip("%"))


def _reconciles(current: Decimal, prior: Decimal, change: Decimal) -> bool:
    # Each table value is rounded to one decimal. Its possible underlying
    # interval, rather than invented extra precision, must overlap the printed
    # percentage change's one-decimal interval.
    half = Decimal("0.05")
    if prior <= half:
        return False
    low = (max(Decimal(0), current - half) / (prior + half) - 1) * 100
    high = ((current + half) / (prior - half) - 1) * 100
    return low < change + half and high > change - half


def parse_michigan_page(document: MichiganDocument, *, now: datetime | None = None) -> EconomicRelease:
    now = now or datetime.now(timezone.utc)
    raw = document.text.encode("utf-8")
    if (not raw or len(raw) > MAX_RESPONSE_BYTES or "\ufffd" in document.text
            or not re.fullmatch(r"[0-9a-f]{64}", document.sha256)
            or sha256(raw).hexdigest() != document.sha256
            or document.retrieved_at.utcoffset() is None or now.utcoffset() is None
            or document.retrieved_at > now):
        raise ValueError("The source snapshot's bytes and retrieval identity are not verified.")
    title, rows = _table(document.text)
    match = re.fullmatch(r"(Final|Preliminary) Results for ([A-Z][a-z]+) (20\d{2})", title)
    if match is None or match[2] not in list(calendar.month_name):
        raise ValueError("The page does not print one supported month/year/stage identity.")
    month, year = list(calendar.month_name).index(match[2]), int(match[3])
    local_day = document.retrieved_at.astimezone(ZoneInfo("America/New_York")).date()
    if (year, month) > (local_day.year, local_day.month):
        raise ValueError("A future results month cannot be treated as published observations.")
    prior_month, prior_year = (12, year - 1) if month == 1 else (month - 1, year)
    expected_headers = [["", calendar.month_abbr[month], calendar.month_abbr[prior_month], calendar.month_abbr[month], "M-M", "Y-Y"],
                        ["", str(year), str(prior_year), str(year - 1), "Change", "Change"]]
    if rows[:2] != expected_headers or [row[0] for row in rows[2:]] != [label for _, label in SERIES]:
        raise ValueError("Printed current, previous-month and year-ago column identities do not agree.")
    label, previous_label, year_label = f"{match[2]} {year}", f"{calendar.month_name[prior_month]} {prior_year}", f"{match[2]} {year - 1}"
    readings = []
    for (identifier, series_label), row in zip(SERIES, rows[2:]):
        current, previous, year_ago = [_number(value) for value in row[1:4]]
        monthly_change, yearly_change = [_number(value, percent=True) for value in row[4:]]
        if not _reconciles(current, previous, monthly_change) or not _reconciles(current, year_ago, yearly_change):
            raise ValueError("Printed level and percentage changes do not reconcile at their stated precision.")
        excerpt = "\n".join([title, " | ".join(rows[0]), " | ".join(rows[1]), " | ".join(row)])
        readings.append(EconomicReading(id=identifier, label=series_label, value=float(current),
            unit="index_points", change_basis="index_level", seasonal_adjustment="unspecified",
            prior_period=EconomicComparison(value=float(previous), period_label=previous_label,
                note="Previous-month index level printed in this same current page snapshot; it may include later revisions, and its estimate stage and separate publication time are not supplied."),
            prior_year=EconomicComparison(value=float(year_ago), period_label=year_label,
                note="Same-month prior-year index level printed in this same current page snapshot; it may include later revisions and is not a previous estimate of the current month."),
            percent_change_from_prior_period=float(monthly_change), percent_change_from_prior_year=float(yearly_change),
            source_excerpt=excerpt,
            reason="Index levels and percentage changes retain the table's one-decimal precision. Seasonal adjustment and the index's base period are not specified on this page."))
    return EconomicRelease(id=f"michigan-{year}-{month:02d}-{match[1].lower()}-{document.sha256[:16]}",
        family="michigan_sentiment", title=title, published_at=None, published_date=None,
        publication_precision="unknown", publication_basis="official_page_snapshot", source_sha256=document.sha256,
        reference_period_label=label, reference_period_basis="reference_month", estimate_stage=match[1].lower(),
        vintage="page_snapshot", vintage_note=SOURCE_NOTE, is_latest_release=True, readings=readings,
        source_url=MICHIGAN_URL, retrieved_at=document.retrieved_at, source_updated_at=document.source_updated_at,
        notes=["One current page only; preliminary-to-final revisions and historical release coverage are not supplied.",
               "M-M and Y-Y are printed percentage changes in the index, not index-point differences or separate inflation readings."])


@cached_calendar_read(lambda result: result.availability is Availability.HEALTHY, maxsize=1)
def michigan_releases() -> EconomicReleasesOut:
    from api.services.economic_source_retention import retain_original_sources
    try:
        document = read_michigan_page()
        verified_at = datetime.now(timezone.utc)
        parsed = parse_michigan_page(document, now=verified_at)
        release = EconomicRelease.model_validate(parsed.model_dump())
        if (release.family != "michigan_sentiment" or release.source_url != MICHIGAN_URL
                or release.publication_basis != "official_page_snapshot" or release.vintage != "page_snapshot"
                or release.publication_precision != "unknown" or release.published_at is not None or release.published_date is not None
                or release.source_sha256 != document.sha256 or release.retrieved_at != document.retrieved_at
                or release.source_updated_at != document.source_updated_at
                or release.retrieved_at.utcoffset() is None or not release.retrieved_at <= verified_at
                or release.reference_period_basis != "reference_month" or release.reference_period_start is not None or release.reference_period_end is not None
                or release.estimate_stage not in {"final", "preliminary"}
                or [(row.id, row.unit, row.change_basis) for row in release.readings] != [(key, "index_points", "index_level") for key, _ in SERIES]
                or any(row.value is None or row.prior_period is None or row.prior_year is None
                       or row.percent_change_from_prior_period is None or row.percent_change_from_prior_year is None
                       or row.prior_estimate is not None or row.prior_period_unrevised is not None
                       or row.change_from_prior_period is not None or row.seasonal_adjustment != "unspecified" for row in release.readings)):
            raise ValueError("The Michigan parser did not retain the complete page snapshot identity.")
        release = retain_original_sources(release, document, media_type="html", parser_id="economic-michigan-sentiment-html-v1")
        records, notes = [release], []
    except Exception:
        records, notes = [], ["The official Michigan page was unavailable or its table, periods, changes and qualifications could not be verified within the source limits. No alternate source was substituted."]
    return EconomicReleasesOut(family="michigan_sentiment", releases=records,
        source="University of Michigan · Surveys of Consumers", source_url=MICHIGAN_URL, is_synthetic=False,
        checked_at=datetime.now(timezone.utc), availability=Availability.HEALTHY if records else Availability.UNAVAILABLE,
        message="Official current-page index levels and printed monthly/yearly changes. Publication date and time are not established by this source; no consensus forecasts are supplied.",
        coverage_note=SOURCE_NOTE + " Only the three headline indices are covered; inflation expectations, historical releases and preliminary-to-final changes are separate data.",
        notes=notes)

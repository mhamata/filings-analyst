"""Bounded official release pages and CPI feed summaries, separate from schedules."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from api import runtime
from api.economic_release_schemas import EconomicReleasesOut
from api.services import economic_release_sources as sources
from api.services import economic_cpi as cpi
from api.services import economic_claims as claims
from api.services.calendar_cache import cached_calendar_read

MAX_RELEASES = 3


@cached_calendar_read(lambda result: result.availability is runtime.Availability.HEALTHY, maxsize=1)
def _claims_live() -> EconomicReleasesOut:
    try:
        release = claims.parse_claims(claims.read_claims_pdf(), now=datetime.now(timezone.utc))
        records, notes = [release], []
    except Exception:
        records, notes = [], ["The official weekly claims PDF was unavailable or its publication, dates, tables and revision arithmetic could not be verified within the source limits."]
    return EconomicReleasesOut(family="jobless_claims", releases=records, source="U.S. Department of Labor · weekly claims PDF",
        source_url=claims.CLAIMS_URL, is_synthetic=False, checked_at=datetime.now(timezone.utc),
        availability=runtime.Availability.HEALTHY if records else runtime.Availability.UNAVAILABLE,
        message="Readings come from the latest available official weekly PDF. Current advance values and the prior week's revised or unrevised values remain distinct. No consensus forecasts are supplied.",
        coverage_note="One latest PDF snapshot: seasonally adjusted initial claims and their four-week average only. The mutable source URL is not a historical release archive; publication time differs from the measured week-ending date.",
        notes=notes)


@cached_calendar_read(lambda result: result.availability is runtime.Availability.HEALTHY, maxsize=1)
def _cpi_live() -> EconomicReleasesOut:
    try:
        release = cpi.parse_cpi_feed(cpi.read_cpi_feed(), now=datetime.now(timezone.utc))
        records, notes = [release], []
    except Exception:
        records, notes = [], ["The official CPI feed was unavailable or its latest entry could not be verified within this view's source limits."]
    return EconomicReleasesOut(family="cpi", releases=records, source="U.S. Bureau of Labor Statistics · CPI feed summary",
        source_url=cpi.CPI_FEED_URL, is_synthetic=False, checked_at=datetime.now(timezone.utc),
        availability=runtime.Availability.HEALTHY if records and len(records[0].readings) == 4 else runtime.Availability.DEGRADED if records else runtime.Availability.UNAVAILABLE,
        message="Readings come from the latest available official CPI feed entry. Feed publication time is distinct from release time; a missing measured year remains unknown. No consensus forecasts or prior-vintage comparisons are supplied.",
        coverage_note="One latest feed summary, with at most four printed CPI-U headline/core monthly and yearly changes. The full dated release is linked but not fetched; this is not historical release coverage.",
        notes=notes)


@cached_calendar_read(lambda result: result[1] is None, maxsize=1)
def _current_index():
    try:
        document = sources.read_bea(sources.CURRENT_URL)
        return {family: sources.release_links(document.content, family) for family in ("gdp", "personal_income")}, None
    except Exception:
        return {}, "BEA's current-release index could not be reached; the latest release is not verified."


@cached_calendar_read(lambda result: result[1] is None, maxsize=2)
def _archive_index(family: str):
    params = {"field_related_product_target_id": "451" if family == "gdp" else "All", "created_1": "All",
              "title": "Personal Income and Outlays" if family == "personal_income" else ""}
    try:
        document = sources.read_bea(sources.ARCHIVE_URL, params=params)
        return sources.release_links(document.content, family), None
    except Exception:
        return [], "BEA's archive index could not be reached. Historical coverage is partial."


@cached_calendar_read(lambda result: result[1] is None, maxsize=32)
def _release(url: str, family: str, expected_title: str):
    try:
        document = sources.read_bea(url)
        release = sources.parse_release(document, url, family, latest=False, now=datetime.now(timezone.utc), expected_title=expected_title)
        return release, None
    except Exception:
        return None, "A selected release was unavailable, unpublished, or could not be parsed within the source limits."


@cached_calendar_read(lambda result: result.availability is runtime.Availability.HEALTHY, maxsize=2)
def _live(family: str) -> EconomicReleasesOut:
    with ThreadPoolExecutor(max_workers=2) as executor:
        current_future = executor.submit(_current_index)
        archive_future = executor.submit(_archive_index, family)
        current, current_error = current_future.result()
        archive, archive_error = archive_future.result()
    latest = current.get(family) or []
    notes = [error for error in (current_error, archive_error) if error]
    if not latest and not current_error:
        notes.append("This family's latest release was not identified in BEA's current index.")
    candidates, blocked = {}, set()
    for link in [*latest, *archive]:
        url = link["url"]
        try:
            identity = sources.release_identity(link.get("title", ""), family)
            if url in candidates and sources.release_identity(candidates[url]["title"], family) != identity:
                blocked.add(url)
                notes.append("Current and archive index identities disagree for a release; that source was withheld.")
            candidates.setdefault(url, link)
        except ValueError:
            blocked.add(url)
            notes.append("A source index did not identify an unambiguous release period and stage.")
    candidates = {url: link for url, link in candidates.items() if url not in blocked}
    selected = list(candidates)[:MAX_RELEASES]
    latest_urls = {link["url"] for link in latest}
    with ThreadPoolExecutor(max_workers=3) as executor:
        results = list(executor.map(lambda url: _release(url, family, candidates[url]["title"]), selected))
    releases = []
    for release, error in results:
        if error:
            notes.append(error)
        if release:
            releases.append(release.model_copy(update={"is_latest_release": release.source_url in latest_urls}))
            if any(reading.value is None or reading.reason for reading in release.readings):
                notes.append("Some readings within the selected releases are unavailable; the original release remains linked.")
    releases.sort(key=lambda release: release.published_at, reverse=True)
    usable = any(reading.value is not None for release in releases for reading in release.readings)
    if not releases and not notes:
        notes.append("No supported dated releases were identified in the selected source indexes.")
    return EconomicReleasesOut(family=family, releases=releases, source="U.S. Bureau of Economic Analysis · dated releases",
        source_url=sources.CURRENT_URL, is_synthetic=False, checked_at=datetime.now(timezone.utc),
        availability=runtime.Availability.HEALTHY if usable and not notes else runtime.Availability.DEGRADED if usable else runtime.Availability.UNAVAILABLE,
        message="Published readings are release snapshots. A scheduled future event has no actual reading until an identified release is published. No consensus forecasts are supplied.",
        coverage_note="Up to 3 release pages per family from BEA's current index and first archive page. GDP and Personal Income and Outlays only; this is not a complete economic history. Monthly publication dates differ from the months measured.",
        more_available=len(candidates) > MAX_RELEASES, notes=list(dict.fromkeys(notes)))


def economic_releases_view(family: str) -> EconomicReleasesOut:
    if runtime.runtime_status().effective_mode is runtime.AppMode.DEMO:
        return EconomicReleasesOut(family=family, releases=[], source="DEMO · SYNTHETIC", source_url=None,
            is_synthetic=True, availability=runtime.Availability.UNAVAILABLE, checked_at=datetime(2026, 9, 6, 12, tzinfo=timezone.utc),
            message="The saved demo has calendar examples but no dated published-release snapshots. Synthetic previous values are not recast as real agency releases.",
            coverage_note="Published agency readings are available in live mode when the official sources can be reached.")
    if family == "cpi":
        return _cpi_live()
    if family == "jobless_claims":
        return _claims_live()
    return _live(family)

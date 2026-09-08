"""Bounded official releases and BLS feed summaries, separate from schedules."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from api import runtime
from api.economic_release_schemas import EconomicReleasesOut
from api.services import economic_release_sources as sources
from api.services import economic_cpi as cpi
from api.services import economic_claims as claims
from api.services import economic_employment as employment
from api.services.calendar_cache import cached_calendar_read
from api.services.economic_source_retention import retain_original_sources

MAX_RELEASES = 3


def _employment_response(*, releases, source_url: str, from_feed: bool,
                         availability: runtime.Availability, notes: list[str]) -> EconomicReleasesOut:
    return EconomicReleasesOut(family="employment", releases=releases,
        source=("U.S. Bureau of Labor Statistics · Employment Situation feed summary" if from_feed
                else "U.S. Bureau of Labor Statistics · Employment Situation PDF"),
        source_url=source_url, is_synthetic=False, checked_at=datetime.now(timezone.utc),
        availability=availability,
        message=("The official PDF could not be retrieved. These narrower readings come from the latest official feed summary: monthly nonfarm payroll job change and unemployment rate level. The feed timestamp is not a verified release time; no revised prior readings are supplied." if from_feed
                 else "Readings come from the latest available official Employment Situation PDF. Monthly payroll job changes and unemployment rate levels retain the source's reference month, seasonal adjustment and supported prior readings. No consensus forecasts are supplied."),
        coverage_note=("Transport-outage fallback only: one latest feed snapshot, separate from the full release and revised time series. Missing measured years and seasonal-adjustment bases remain unstated; publication dates do not supply them." if from_feed
                       else "One latest PDF snapshot, limited to nonfarm payroll changes and the unemployment rate. The reference month does not establish a full-month survey measurement interval. The mutable current PDF is not a historical archive or the latest revised time series."),
        notes=notes)


def _employment_feed_fallback() -> EconomicReleasesOut:
    try:
        document = employment.read_employment_feed()
        release = employment.parse_employment_feed(document, now=datetime.now(timezone.utc))
        if (release.family != "employment" or release.publication_basis != "feed_entry"
                or release.vintage != "feed_snapshot" or release.source_url != employment.EMPLOYMENT_FEED_URL):
            raise ValueError("The feed parser did not preserve its source identity.")
        release = retain_original_sources(release, document, media_type="feed", parser_id="economic-employment-feed-v1")
    except Exception:
        return _employment_response(releases=[], source_url=employment.EMPLOYMENT_FEED_URL, from_feed=True,
            availability=runtime.Availability.UNAVAILABLE,
            notes=["The official PDF could not be retrieved, and the fallback feed's latest entry could not be verified. No employment readings are available."])
    return _employment_response(releases=[release], source_url=employment.EMPLOYMENT_FEED_URL, from_feed=True,
        availability=runtime.Availability.DEGRADED,
        notes=["The official PDF could not be retrieved. Feed coverage is narrower: its timestamp, measured-year precision, seasonal adjustment and missing prior revisions remain explicit."])


@cached_calendar_read(lambda result: result.availability is runtime.Availability.HEALTHY, maxsize=1)
def _employment_live() -> EconomicReleasesOut:
    from api.services import economic_employment_pdf as pdf
    from api.services import economic_employment_pdf_reader as reader

    # A source outage permits the narrower feed. A source that was retrieved
    # but conflicts or cannot be parsed must never be replaced by another version.
    try:
        document = reader.read_employment_pdf()
    except reader.EmploymentSourceUnavailable:
        return _employment_feed_fallback()
    except Exception:
        return _employment_response(releases=[], source_url=reader.EMPLOYMENT_PDF_URL, from_feed=False,
            availability=runtime.Availability.UNAVAILABLE,
            notes=["The official PDF could not be verified within its source limits. The feed was not substituted for an unverified PDF."])
    try:
        release = pdf.parse_employment_pdf(document, now=datetime.now(timezone.utc))
        if (release.family != "employment" or release.publication_basis != "official_release"
                or release.vintage != "release_snapshot" or release.source_url != reader.EMPLOYMENT_PDF_URL):
            raise ValueError("The PDF parser did not preserve its source identity.")
    except Exception:
        return _employment_response(releases=[], source_url=reader.EMPLOYMENT_PDF_URL, from_feed=False,
            availability=runtime.Availability.UNAVAILABLE,
            notes=["The retrieved official PDF's release identity, reference month or readings could not be verified. The feed was not substituted for a malformed or conflicting PDF."])
    release = retain_original_sources(release, document, media_type="pdf", parser_id="economic-employment-pdf-v1")
    return _employment_response(releases=[release], source_url=reader.EMPLOYMENT_PDF_URL, from_feed=False,
        availability=runtime.Availability.HEALTHY, notes=[])


@cached_calendar_read(lambda result: result.availability is runtime.Availability.HEALTHY, maxsize=1)
def _claims_live() -> EconomicReleasesOut:
    try:
        document = claims.read_claims_pdf()
        release = claims.parse_claims(document, now=datetime.now(timezone.utc))
        release = retain_original_sources(release, document, media_type="pdf", parser_id="economic-jobless-claims-pdf-v1")
        records, notes = [release], []
    except Exception:
        records, notes = [], ["The official weekly claims PDF was unavailable or its publication, dates, tables and revision arithmetic could not be verified within the source limits."]
    return EconomicReleasesOut(family="jobless_claims", releases=records, source="U.S. Department of Labor · weekly claims PDF",
        source_url=claims.CLAIMS_URL, is_synthetic=False, checked_at=datetime.now(timezone.utc),
        availability=runtime.Availability.HEALTHY if records else runtime.Availability.UNAVAILABLE,
        message="Readings come from the latest available official weekly PDF. Current advance values and the prior week's revised or unrevised values remain distinct. No consensus forecasts are supplied.",
        coverage_note="One latest PDF snapshot: seasonally adjusted initial claims and their four-week average only. The mutable source URL is not a historical release archive; publication time differs from the measured week-ending date.",
        notes=notes)


def _cpi_response(*, releases, source_url: str, from_feed: bool,
                  availability: runtime.Availability, notes: list[str]) -> EconomicReleasesOut:
    return EconomicReleasesOut(family="cpi", releases=releases,
        source=("U.S. Bureau of Labor Statistics · CPI feed summary" if from_feed
                else "U.S. Bureau of Labor Statistics · CPI PDF"),
        source_url=source_url, is_synthetic=False, checked_at=datetime.now(timezone.utc),
        availability=availability,
        message=("The official PDF could not be retrieved. These narrower readings come from the latest official CPI feed summary. Its timestamp is not a verified release time; a missing measured year remains unknown. No prior readings or consensus forecasts are supplied." if from_feed
                 else "Readings come from the latest available official CPI PDF. National CPI-U all-items and core monthly changes are seasonally adjusted; 12-month changes are unadjusted. Prior readings come from this same release. No consensus forecasts are supplied."),
        coverage_note=("Transport-outage fallback only: one latest feed snapshot, with at most four printed CPI-U headline/core changes. The dated release is linked separately; the feed is not a historical archive or revised time series." if from_feed
                       else "One latest PDF snapshot, limited to four national CPI-U changes. The reference month does not establish exact observation dates for every price. The mutable source URL is not a historical archive or the latest revised time series."),
        notes=notes)


def _cpi_feed_fallback() -> EconomicReleasesOut:
    try:
        document = cpi.read_cpi_feed()
        release = cpi.parse_cpi_feed(document, now=datetime.now(timezone.utc))
        if (release.family != "cpi" or release.publication_basis != "feed_entry"
                or release.vintage != "feed_snapshot" or release.source_url != cpi.CPI_FEED_URL):
            raise ValueError("The feed parser did not preserve its source identity.")
        release = retain_original_sources(release, document, media_type="feed", parser_id="economic-cpi-feed-v1")
    except Exception:
        return _cpi_response(releases=[], source_url=cpi.CPI_FEED_URL, from_feed=True,
            availability=runtime.Availability.UNAVAILABLE,
            notes=["The official PDF could not be retrieved, and the fallback feed's latest entry could not be verified. No CPI readings are available."])
    return _cpi_response(releases=[release], source_url=cpi.CPI_FEED_URL, from_feed=True,
        availability=runtime.Availability.DEGRADED,
        notes=["The official PDF could not be retrieved. Feed coverage is narrower: its timestamp, measured-year precision and missing prior readings remain explicit."])


@cached_calendar_read(lambda result: result.availability is runtime.Availability.HEALTHY, maxsize=1)
def _cpi_live() -> EconomicReleasesOut:
    from api.services import economic_cpi_pdf as pdf
    from api.services import economic_cpi_pdf_reader as reader

    # Replace the former feed-only route with a verified PDF snapshot. Only
    # transport unavailability permits the narrower feed, never invalid evidence.
    try:
        document = reader.read_cpi_pdf()
    except reader.CpiSourceUnavailable:
        return _cpi_feed_fallback()
    except Exception:
        return _cpi_response(releases=[], source_url=reader.CPI_PDF_URL, from_feed=False,
            availability=runtime.Availability.UNAVAILABLE,
            notes=["The official PDF could not be verified within its source limits. The feed was not substituted for an unverified PDF."])
    try:
        release = pdf.parse_cpi_pdf(document, now=datetime.now(timezone.utc))
        if (release.family != "cpi" or release.publication_basis != "official_release"
                or release.vintage != "release_snapshot" or release.source_url != reader.CPI_PDF_URL):
            raise ValueError("The PDF parser did not preserve its source identity.")
    except Exception:
        return _cpi_response(releases=[], source_url=reader.CPI_PDF_URL, from_feed=False,
            availability=runtime.Availability.UNAVAILABLE,
            notes=["The retrieved official PDF's release identity, reference month or readings could not be verified. The feed was not substituted for a malformed or conflicting PDF."])
    release = retain_original_sources(release, document, media_type="pdf", parser_id="economic-cpi-pdf-v1")
    return _cpi_response(releases=[release], source_url=reader.CPI_PDF_URL, from_feed=False,
        availability=runtime.Availability.HEALTHY, notes=[])


@cached_calendar_read(lambda result: result.availability is runtime.Availability.HEALTHY, maxsize=1)
def _retail_live() -> EconomicReleasesOut:
    from api.services import economic_retail_pdf as pdf
    from api.services import economic_retail_pdf_reader as reader

    # The public HTML does not establish the PDF's exact clock and table
    # precision. A missing or invalid PDF cannot be replaced by that summary.
    try:
        document = reader.read_retail_pdf()
        release = pdf.parse_retail_pdf(document, now=datetime.now(timezone.utc))
        if (release.family != "retail_sales" or release.publication_basis != "official_release"
                or release.vintage != "release_snapshot" or release.source_url != reader.RETAIL_PDF_URL
                or release.reference_period_basis != "reference_month" or release.estimate_stage != "advance"):
            raise ValueError("The Census parser did not preserve its source identity.")
        release = retain_original_sources(release, document, media_type="pdf", parser_id="economic-retail-sales-pdf-v1")
        records, notes = [release], []
    except Exception:
        records, notes = [], ["The official Census PDF was unavailable or its publication, adjusted tables, headline and revision qualifications could not be verified within the source limits. No other source was substituted."]
    return EconomicReleasesOut(family="retail_sales", releases=records,
        source="U.S. Census Bureau · Advance Monthly Retail Trade PDF", source_url=reader.RETAIL_PDF_URL,
        is_synthetic=False, checked_at=datetime.now(timezone.utc),
        availability=runtime.Availability.HEALTHY if records else runtime.Availability.UNAVAILABLE,
        message="Readings come from the latest available official Census PDF: nominal adjusted retail-and-food-services monthly sales, monthly change and change from the same month one year earlier. Printed uncertainty and prior revision status remain attached. No consensus forecasts are supplied.",
        coverage_note="One latest PDF snapshot of the combined retail-and-food-services total, not a complete historical archive or latest revised time series. Dollar totals are monthly, not annualized, and are adjusted for seasonal variation and holiday/trading-day differences but not price changes. The reference month does not supply exact survey observation dates.",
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
        release = retain_original_sources(release, document, media_type="html", parser_id=f"economic-{family.replace('_', '-')}-html-v1")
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
    if family == "ppi":
        from api.services.economic_ppi import ppi_releases
        return ppi_releases()
    if family == "jobless_claims":
        return _claims_live()
    if family == "employment":
        return _employment_live()
    if family == "retail_sales":
        return _retail_live()
    if family in ("housing_starts", "durable_goods"):
        from api.services.economic_census import census_releases
        return census_releases(family)
    if family == "fomc":
        from api.services.economic_fomc import fomc_releases
        return fomc_releases()
    if family == "michigan_sentiment":
        from api.services.economic_michigan import michigan_releases
        return michigan_releases()
    return _live(family)

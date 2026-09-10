"""Current Census release snapshots keep their separate series and units."""
from datetime import datetime, timezone

from api.economic_release_schemas import EconomicRelease, EconomicReleasesOut
from api.runtime import Availability
from api.services.calendar_cache import cached_calendar_read
from api.services.economic_source_retention import retain_original_sources


@cached_calendar_read(lambda result: result.availability is Availability.HEALTHY, maxsize=2)
def census_releases(family: str) -> EconomicReleasesOut:
    # Only these two fixed reader/parser pairs can enter this adapter. Their
    # independent cache keys and shared PDF admission preserve source bounds.
    if family == "housing_starts":
        from api.services import economic_housing_pdf as parser
        from api.services import economic_housing_pdf_reader as reader
        read, parse, source_url = reader.read_housing_pdf, parser.parse_housing_pdf, reader.HOUSING_PDF_URL
        expected = {"housing_starts_saar": ("housing_units", "annualized_monthly_level"),
                    "housing_starts_mom": ("percent", "mom"), "housing_starts_yoy": ("percent", "yoy")}
        stage = "monthly_release"
        source = "U.S. Census Bureau and HUD · New Residential Construction PDF"
        message = "Privately owned housing starts retain their printed annualized rate and monthly/yearly percentage changes. Sampling uncertainty and the source's revised prior rate stay attached. No consensus forecasts are supplied."
        coverage = "One latest official PDF snapshot of total housing starts. A seasonally adjusted annual rate describes an annual pace, not homes actually started in one month. Permits, completions, regional and building-size subsets are different series and are not included. The reference month does not supply exact survey observation dates."
    elif family == "durable_goods":
        from api.services import economic_durable_pdf as parser
        from api.services import economic_durable_pdf_reader as reader
        read, parse, source_url = reader.read_durable_pdf, parser.parse_durable_pdf, reader.DURABLE_PDF_URL
        expected = {"durable_new_orders_total": ("USD", "monthly_total"),
                    "durable_new_orders_mom": ("percent", "mom"),
                    "durable_ex_transport_new_orders_total": ("USD", "monthly_total"),
                    "durable_ex_transport_new_orders_mom": ("percent", "mom")}
        stage = "advance"
        source = "U.S. Census Bureau · Advance Durable Goods PDF"
        message = "Durable-goods new orders are shown both in total and excluding transportation, with nominal monthly dollar totals and printed monthly changes. Prior readings come from the same release. No consensus forecasts are supplied."
        coverage = "One latest advance PDF snapshot, not a complete archive or the latest revised time series. New orders are net of cancellations, seasonally adjusted but not adjusted for inflation, and exclude semiconductor manufacturing. Shipments, unfilled orders, inventories, core capital-goods subsets and unadjusted year-to-date growth are different series."
    else:
        raise ValueError("Unsupported Census release family.")
    try:
        document = read()
        verified_at = datetime.now(timezone.utc)
        parsed = parse(document, now=verified_at)
        # model_copy can bypass nested Pydantic validation. Revalidate the
        # complete primitive snapshot inside this error boundary so malformed
        # source output is unavailable, never healthy data or a response 500.
        release = EconomicRelease.model_validate(parsed.model_dump())
        actual = {reading.id: (reading.unit, reading.change_basis) for reading in release.readings}
        if (release.family != family or release.publication_basis != "official_release"
                or release.vintage != "release_snapshot" or release.source_url != source_url
                or release.reference_period_basis != "reference_month" or release.estimate_stage != stage
                or actual != expected or len(release.readings) != len(expected)
                or release.published_at.utcoffset() is None or release.retrieved_at.utcoffset() is None
                or not release.published_at <= release.retrieved_at <= verified_at
                or any(reading.value is None or reading.seasonal_adjustment != "seasonally_adjusted" for reading in release.readings)):
            raise ValueError("The Census parser did not preserve its release and series identities.")
        release = retain_original_sources(release, document, media_type="pdf", parser_id=f"economic-{family.replace('_', '-')}-pdf-v1")
        records, notes = [release], []
    except Exception:
        records, notes = [], ["The official Census PDF was unavailable or its publication, reference month, readings and source qualifications could not be verified within the source limits. No other source was substituted."]
    return EconomicReleasesOut(family=family, releases=records, source=source, source_url=source_url,
        is_synthetic=False, checked_at=datetime.now(timezone.utc),
        availability=Availability.HEALTHY if records else Availability.UNAVAILABLE,
        message=message, coverage_note=coverage, notes=notes)

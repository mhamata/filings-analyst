"""One current official PPI PDF snapshot; unavailable never becomes old data."""
from datetime import datetime, timezone

from api.economic_release_schemas import EconomicRelease, EconomicReleasesOut
from api.runtime import Availability
from api.services.calendar_cache import cached_calendar_read
from api.services.economic_ppi_pdf import EXCLUSION, parse_ppi_pdf
from api.services.economic_ppi_pdf_reader import PPI_PDF_URL, read_ppi_pdf
from api.services.economic_source_retention import retain_original_sources

EXPECTED = {
    "ppi_final_demand_mom": ("Final demand", "mom", "seasonally_adjusted"),
    "ppi_final_demand_yoy": ("Final demand", "yoy", "not_seasonally_adjusted"),
    "ppi_ex_food_energy_trade_mom": (EXCLUSION, "mom", "seasonally_adjusted"),
    "ppi_ex_food_energy_trade_yoy": (EXCLUSION, "yoy", "not_seasonally_adjusted"),
}


@cached_calendar_read(lambda result: result.availability is Availability.HEALTHY, maxsize=1)
def ppi_releases() -> EconomicReleasesOut:
    try:
        document = read_ppi_pdf()
        verified_at = datetime.now(timezone.utc)
        parsed = parse_ppi_pdf(document, now=verified_at)
        # Revalidate primitives, including nested model_copy changes. Neither a
        # transport failure nor invalid fetched evidence permits an old release
        # or another source to be relabeled as the current PPI snapshot.
        release = EconomicRelease.model_validate(parsed.model_dump())
        actual = {reading.id: (reading.label, reading.change_basis, reading.seasonal_adjustment) for reading in release.readings}
        if (release.family != "ppi" or release.source_url != PPI_PDF_URL or release.release_url is not None
                or release.source_sha256 != document.sha256 or release.retrieved_at != document.retrieved_at
                or release.source_updated_at != document.source_updated_at or not release.is_latest_release
                or release.publication_basis != "official_release" or release.publication_precision != "timestamp"
                or release.reference_period_basis != "reference_month" or release.estimate_stage != "monthly_release"
                or release.vintage != "release_snapshot" or actual != EXPECTED or len(release.readings) != len(EXPECTED)
                or not release.published_at <= release.retrieved_at <= verified_at
                or any(reading.value is None or reading.unit != "percent" or not reading.source_excerpt
                       or reading.change_basis == "mom" and reading.prior_period is None for reading in release.readings)):
            raise ValueError("The PPI parser did not preserve its exact series and source identity.")
        release = retain_original_sources(release, document, media_type="pdf", parser_id="economic-ppi-pdf-v1")
        records, notes = [release], []
    except Exception:
        records, notes = [], ["The official PPI PDF was unavailable or its publication, reference month, exact aggregates and source qualifications could not be verified. No older release or alternate source was substituted."]
    return EconomicReleasesOut(family="ppi", releases=records, source="U.S. Bureau of Labor Statistics · Producer Price Index PDF",
        source_url=PPI_PDF_URL, is_synthetic=False, checked_at=datetime.now(timezone.utc),
        availability=Availability.HEALTHY if records else Availability.UNAVAILABLE,
        message="Final-demand producer-price changes retain their exact basket and monthly or annual adjustment basis. Monthly priors are from the same release. No consensus forecasts are supplied.",
        coverage_note="One latest available official PDF snapshot of final demand and final demand less foods, energy, and trade services. Monthly changes are seasonally adjusted and annual changes are unadjusted. Preliminary readings and revisions remain explicit; this is not a complete historical or latest revised time series. Annual priors are unavailable in this bounded reading.",
        notes=notes)

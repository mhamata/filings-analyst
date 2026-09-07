"""Source-shaped BLS headings, summary rows and revision arithmetic."""
from dataclasses import replace
from datetime import datetime, timezone

import pytest

from api.economic_release_schemas import EconomicReading, EconomicRelease
from api.services.economic_employment_pdf import parse_employment_pdf
from api.services.economic_employment_pdf_reader import EmploymentDocument, EMPLOYMENT_PDF_URL

NOW = datetime(2026, 9, 7, 16, tzinfo=timezone.utc)
FIRST = """Transmission of material in this news release is embargoed until USDL-26-1435
8:30 a.m. (ET) Friday, September 4, 2026
Technical information: Household data: www.bls.gov/cps Establishment data: www.bls.gov/ces
THE EMPLOYMENT SITUATION — AUGUST 2026
Total nonfarm payroll employment increased by 162,000 in August, and the unemployment rate was
unchanged at 4.1 percent, the U.S. Bureau of Labor Statistics reported today.
Household Survey Data
The unemployment rate was unchanged at 4.1 percent in August, and the number of unemployed people changed little.
"""
SECOND = """Establishment Survey Data
Total nonfarm payroll employment rose by 162,000 in August, higher than the average monthly gain of 31,000.
"""
REVISIONS = """The change in total nonfarm payroll employment for June was revised up by 11,000, from +20,000 to
+31,000, and the change for July was revised up by 44,000, from -23,000 to +21,000. With these
revisions, employment in June and July combined is 55,000 higher than previously reported.
The Employment Situation for September 2026 is scheduled to be published on Friday, October 2, 2026, at 8:30 a.m. (ET).
"""
HOUSEHOLD = """HOUSEHOLD DATA
Summary table A. Household data, seasonally adjusted
[Numbers in thousands]
Category Aug.
2025
June
2026
July
2026
Aug.
2026
Change from:
July 2026-
Aug. 2026
Employment status
Unemployment rate. . . . . . 4.3 4.2 4.1 4.1 0.0
Not in labor force. . . . 103251 105808 106189 105638 -551
Unemployment rates
Total, 16 years and over. . . . . . 4.3 4.2 4.1 4.1 0.0
Adult men. . . . . . 4.1 3.9 3.9 4.0 0.1
"""
PAYROLL = """ESTABLISHMENT DATA
Summary table B. Establishment data, seasonally adjusted
Category Aug.
2025
June
2026
July
2026p
Aug.
2026p
EMPLOYMENT BY SELECTED INDUSTRY
(Over-the-month change, in thousands)
Total nonfarm. . . . . . -70 31 21 162
Total private. . . . . . -20 26 71 127
(3-month average change, in thousands)
Total nonfarm. . . . . . -9 81 38 71
p Preliminary
NOTE: Data have been revised to reflect updated seasonal adjustment factors.
"""


def document():
    return EmploymentDocument((FIRST, SECOND, REVISIONS, HOUSEHOLD, PAYROLL), "a" * 64, NOW,
                              "Fri, 04 Sep 2026 11:07:02 GMT")


def parse(source=None, now=NOW):
    return parse_employment_pdf(source or document(), now=now)


def changed(index, old, new):
    pages = list(document().pages)
    assert old in pages[index]
    pages[index] = pages[index].replace(old, new)
    return replace(document(), pages=tuple(pages))


def test_returns_monthly_jobs_and_percent_level_with_same_release_priors():
    result = parse()
    assert [(r.value, r.unit, r.change_basis, r.prior_period.value,
             r.prior_period_unrevised.value if r.prior_period_unrevised else None,
             r.prior_estimate, r.change_from_prior_period) for r in result.readings] == [
        (162000, "jobs", "mom", 21000, -23000, None, None),
        (4.1, "percent", "monthly_level", 4.1, None, None, None)]


def test_uses_the_actual_embargo_clock_and_reference_month_without_invented_boundaries():
    result = parse()
    assert (result.published_at.isoformat(), result.reference_period_label, result.reference_period_basis,
            result.reference_period_start, result.reference_period_end, result.readings[0].prior_period.period_label) == (
        "2026-09-04T12:30:00+00:00", "August 2026", "reference_month", None, None, "July 2026")


def test_preserves_seasonal_adjustment_preliminary_status_and_mutable_pdf_provenance():
    result = parse()
    assert (all(r.seasonal_adjustment == "seasonally_adjusted" for r in result.readings),
            result.readings[0].reason, result.readings[0].prior_period.note, result.source_url,
            result.publication_basis, result.vintage, result.release_url,
            document().sha256 in " ".join(result.notes), "not an immutable" in result.vintage_note) == (
        True, "Preliminary monthly change.", "Revised monthly payroll change printed in this release. Still preliminary.",
        EMPLOYMENT_PDF_URL, "official_release", "release_snapshot", None, True, True)


@pytest.mark.parametrize("index,old,new", [
    (0, "Friday", "Thursday"), (0, "USDL-26", "USDL-25"), (0, "8:30", "13:30"),
    (0, "8:30", "8:61"), (0, "(ET)", "(UTC)"), (0, "AUGUST 2026", "AUGUST"),
    (0, "AUGUST 2026", "AUGUST 2025"), (0, "AUGUST", "GARBAGE"),
    (0, "AUGUST 2026", "SEPTEMBER 2026"), (0, "162,000", "163,000"),
    (0, "in August,", "in July,"), (0, "4.1 percent,", "4.2 percent,"),
    (0, "unchanged at 4.1 percent in August", "rose to 4.1 percent in August"),
    (0, "4.1 percent in August", "4.2 percent in August"),
    (1, "162,000", "161,000"), (1, "in August", "in July"), (1, "rose by", "fell by"),
    (1, "Establishment Survey Data", "Private Survey Data"),
    (2, "up by 11,000", "down by 11,000"), (2, "up by 11,000", "up by 12,000"),
    (2, "-23,000", "+23,000"), (2, "+21,000", "+22,000"),
    (2, "for July", "for August"), (2, "for June", "for May"),
    (2, "55,000 higher", "54,000 higher"), (2, "55,000 higher", "55,000 lower"),
    (2, "June and July", "May and July"),
    (3, "seasonally adjusted", "not seasonally adjusted"),
    (3, "July\n2026", "July\n2025"), (3, "July 2026-", "June 2026-"),
    (3, "4.3 4.2 4.1 4.1 0.0", "4.3 4.2 4.0 4.1 0.0"),
    (3, "4.3 4.2 4.1 4.1 0.0", "4.3 4.2 4.1 104.1 100.0"),
    (3, "Total, 16 years and over", "Total, 25 years and over"),
    (4, "seasonally adjusted", "not seasonally adjusted"),
    (4, "Over-the-month change", "Over-the-year change"),
    (4, "(Over-the-month change, in thousands)", "(Over-the-month change, in millions)"),
    (4, "Aug.\n2026p", "July\n2026p"), (4, "Aug.\n2026p", "Aug.\n2025p"),
    (4, "p Preliminary", "p Projected"), (4, "-70 31 21 162", "-70 31 21 71"),
    (4, "-70 31 21 162", "-70 32 21 162"), (4, "-70 31 21 162", "-70 31 20 162"),
    (4, "-70 31 21 162", "-70 31 21 162.0001"),
    (4, "Total nonfarm. . . . . . -70 31 21 162", "Total private. . . . . . -70 31 21 162"),
    (4, "Total nonfarm. . . . . . -70 31 21 162", "Excluding government: Total nonfarm. . . . . . -70 31 21 162"),
    (3, "Unemployment rate.", "Men: Unemployment rate."),
    (4, "(Over-the-month change, in thousands)", "(Over-the-month change, in thousands)\nThe following payroll readings are not seasonally adjusted."),
    (4, "(Over-the-month change, in thousands)", "(Over-the-month change, in thousands)\nThe following payroll readings are not seasonally\nadjusted."),
])
def test_withholds_readings_when_source_identity_units_values_or_revisions_disagree(index, old, new):
    with pytest.raises(ValueError):
        parse(changed(index, old, new))


@pytest.mark.parametrize("page", [FIRST, SECOND, HOUSEHOLD, PAYROLL, "CORRECTED RELEASE", REVISIONS,
    "Total nonfarm payroll employment increased by 362,000 in August.",
    "TOTAL NONFARM PAYROLL EMPLOYMENT INCREASED BY 362,000 IN AUGUST.",
    "The unemployment rate was unchanged at 9.1 percent in August."])
def test_withholds_duplicate_or_corrected_source_material(page):
    with pytest.raises(ValueError):
        parse(replace(document(), pages=document().pages + (page,)))


@pytest.mark.parametrize("changes", [
    {"sha256": "missing"}, {"pages": ()}, {"pages": ("x" * 400001,)}, {"pages": ("",) * 46},
    {"retrieved_at": NOW.replace(tzinfo=None)}, {"retrieved_at": NOW.replace(day=8)},
    {"retrieved_at": NOW.replace(day=4, hour=12, minute=29)},
])
def test_rejects_unbounded_or_unidentified_snapshots(changes):
    with pytest.raises(ValueError):
        parse(replace(document(), **changes))


def test_rejects_future_embargo_even_if_the_fetch_clock_is_later():
    with pytest.raises(ValueError):
        parse(now=NOW.replace(day=4, hour=12, minute=29))


def test_reads_downward_revisions_from_the_signed_original_values():
    source = changed(2, "up by 11,000, from +20,000", "down by 11,000, from +42,000")
    pages = list(source.pages)
    pages[2] = pages[2].replace("up by 44,000, from -23,000", "down by 44,000, from +65,000").replace("55,000 higher", "55,000 lower")
    assert parse(replace(source, pages=tuple(pages))).readings[0].prior_period_unrevised.value == 65000


def test_preserves_negative_current_month_payroll_changes():
    source = document()
    pages = [page.replace("increased by 162,000", "decreased by 162,000").replace("rose by 162,000", "fell by 162,000")
             .replace("-70 31 21 162", "-70 31 21 -162") for page in source.pages]
    assert parse(replace(source, pages=tuple(pages))).readings[0].value == -162000


def test_uses_printed_table_years_across_january_rollover():
    pages = list(document().pages)
    pages[0] = pages[0].replace("USDL-26", "USDL-27").replace("September 4, 2026", "February 5, 2027").replace("AUGUST 2026", "JANUARY 2027").replace("August", "January")
    pages[1] = pages[1].replace("August", "January")
    pages[2] = pages[2].replace("June", "November").replace("July", "December")
    for index in (3, 4):
        pages[index] = pages[index].replace("Aug.\n2025", "Jan.\n2026").replace("June", "Nov.").replace("July", "Dec.").replace("Aug.\n2026", "Jan.\n2027").replace("Aug. 2026", "Jan. 2027")
    now = datetime(2027, 2, 6, tzinfo=timezone.utc)
    result = parse(replace(document(), pages=tuple(pages), retrieved_at=now), now=now)
    assert (result.reference_period_label, result.readings[0].prior_period.period_label) == ("January 2027", "December 2026")


@pytest.mark.parametrize("updates", [
    {"unit": "jobs", "change_basis": "monthly_level"}, {"unit": "jobs", "value": 1.5},
    {"unit": "jobs", "prior_period": {"value": 1.5, "period_label": "July", "note": "Printed"}},
    {"unit": "claims", "change_basis": "monthly_level"},
])
def test_schema_rejects_fractional_job_counts_and_mislabeled_monthly_levels(updates):
    with pytest.raises(ValueError):
        EconomicReading.model_validate({**parse().readings[0].model_dump(), **updates})


@pytest.mark.parametrize("updates", [
    {"reference_period_start": "2026-08-01", "reference_period_end": "2026-08-31"},
    {"family": "cpi"}, {"estimate_stage": "weekly_release"}, {"vintage": "feed_snapshot"},
])
def test_schema_rejects_an_invented_survey_interval_or_conflicting_monthly_provenance(updates):
    with pytest.raises(ValueError):
        EconomicRelease.model_validate({**parse().model_dump(), **updates})

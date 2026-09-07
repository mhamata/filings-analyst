"""Offline printed-source regressions for the total housing-starts series.

Fixtures preserve pages 1, 2 and 5 of official Census/HUD PDFs fetched 2026-09-07:
current newresconst.pdf (July2026), newresconst_202601.pdf, newresconst_202605.pdf and the exceptional
two-month newresconst_202512.pdf. Other series' tables are omitted; the selected
pages retain literal headings, columns, footnotes, explanatory text and values.
"""
from dataclasses import replace
from datetime import datetime, timezone
import json
from pathlib import Path

import pytest

from api.services.economic_housing_pdf import parse_housing_pdf
from api.services.economic_housing_pdf_reader import HousingDocument

NOW = datetime(2026, 9, 7, 23, tzinfo=timezone.utc)


def fixture(name="july2026"):
    return tuple(json.loads((Path(__file__).parents[1] / "fixtures" / f"housing_release_{name}.json").read_text()))


PAGES = fixture()


def document(pages=PAGES, **changes):
    return replace(HousingDocument(tuple(pages), "a" * 64, NOW), **changes)


def parsed(pages=PAGES):
    return parse_housing_pdf(document(pages), now=NOW)


def altered(old, new, *, page=None):
    values = list(PAGES)
    indexes = range(len(values)) if page is None else [page]
    assert any(old in values[index] for index in indexes), old
    for index in indexes:
        values[index] = values[index].replace(old, new)
    return values


def test_reads_total_starts_annualized_level_and_two_percentage_changes_without_mixing_other_series():
    assert [(r.id, r.value, r.unit, r.change_basis) for r in parsed().readings] == [
        ("housing_starts_saar", 1239000, "housing_units", "annualized_monthly_level"),
        ("housing_starts_mom", -12.4, "percent", "mom"),
        ("housing_starts_yoy", -13.5, "percent", "yoy")]


def test_keeps_printed_publication_clock_separate_from_reference_month_and_http_update():
    result = parse_housing_pdf(document(source_updated_at="Tue, 25 Aug 2026 11:51:40 GMT"), now=NOW)
    assert (result.published_at.isoformat(), result.reference_period_label, result.reference_period_basis,
            result.reference_period_start, result.reference_period_end, result.source_updated_at) == (
        "2026-08-18T12:30:00+00:00", "July 2026", "reference_month", None, None, "Tue, 25 Aug 2026 11:51:40 GMT")


def test_retains_only_the_same_release_revised_level_as_prior_with_no_invented_prior_changes():
    readings = parsed().readings
    prior = readings[0].prior_period
    assert (prior.value, prior.period_label, prior.estimate_stage,
            [r.prior_period for r in readings[1:]], [r.prior_period_unrevised for r in readings]) == (
        1415000, "June 2026", "revised", [None, None], [None, None, None])


def test_preserves_annualization_precision_and_sampling_uncertainty_without_false_monthly_counts():
    readings = parsed().readings
    assert ([r.seasonal_adjustment for r in readings], "thousand-unit precision" in readings[0].reason,
            "not an actual monthly unit count" in readings[0].reason, "±9.5" in readings[1].reason,
            "±11.0" in readings[2].reason, "1,432,000" in readings[2].reason) == (
        ["seasonally_adjusted"] * 3, True, True, True, True, True)


def test_january_source_binds_prior_december_year_and_keeps_insignificant_changes_visible():
    result = parsed(fixture("january2026"))
    assert (result.published_at.isoformat(), result.reference_period_label,
            [r.value for r in result.readings], result.readings[0].prior_period.period_label,
            result.readings[0].prior_period.value, ["includes zero" in r.reason for r in result.readings[1:]]) == (
        "2026-03-12T12:30:00+00:00", "January 2026", [1487000, 7.2, 9.5], "December 2025", 1387000, [True, True])


def test_mutable_source_and_scope_limits_remain_explicit():
    result = parsed()
    assert (result.source_url, "not proof of an immutable original vintage" in result.vintage_note,
            "PDF SHA-256: " + "a" * 64 in result.notes, "permits, completions" in result.notes[0]) == (
        "https://www.census.gov/construction/nrc/pdf/newresconst.pdf", True, True, True)


def test_official_may_snapshot_keeps_the_publishers_printed_may_dot_comparison_labels():
    result = parsed(fixture("may2026"))
    assert (result.published_at.isoformat(), result.reference_period_label, [r.value for r in result.readings],
            result.readings[0].prior_period.value, result.readings[0].prior_period.period_label) == (
        "2026-06-16T12:30:00+00:00", "May 2026", [1177000, -15.4, -8.7], 1392000, "April 2026")


@pytest.mark.parametrize("old,new", [
    ("TUESDAY, AUGUST 18, 2026", "MONDAY, AUGUST 18, 2026"),
    ("8:30 AM EDT", "8:30 AM EST"),
    ("8:30 AM EDT", "13:30 AM EDT"),
    ("TUESDAY, AUGUST 18, 2026", "TUESDAY, AUGUST 18, 2026\n(time remains subject to confirmation)"),
    ("JULY 2026", "AUGUST 2026"),
    ("Release Number: CB26-127", "Release Number: CB25-127"),
    ("statistics for July 2026:", "statistics for July 2025:"),
    ("(Thousands of Units.", "(Millions of Units."),
    ("Table 3a - Seasonally adjusted annual rate", "Table 3a - Seasonally adjusted monthly count"),
    ("Total 1 unit\n2 to 4", "1 unit Total\n2 to 4"),
    ("United States Northeast Midwest South", "Northeast United States Midwest South"),
    ("July (p)", "July (r)"),
    ("June (r)", "June (p)"),
    ("July . . . .", "June . . . ."),
    ("1,239     808", "1,240     808"),
    ("1,415      897", "1,450      897"),
    ("Jul. 2026 from Jun. 2026", "Jul. 2026 from Jun. 2025"),
    ("Jul. 2026 from Jul. 2025", "Jun. 2026 from Jun. 2025"),
    ("-12.4% -9.9%", "12.4% -9.9%"),
    ("± 9.5 ± 10.4", "± 9.6 ± 10.4"),
    ("90 percent confidence interval3", "95 percent confidence interval3"),
    ("housing starts in July were", "housing starts in June were"),
    ("1,239,000.  This is", "1,240,000.  This is"),
    ("below the revised June estimate", "above the revised June estimate"),
    ("the July 2025 \nrate", "the July 2024 \nrate"),
    ("(±9.5 percent)", "(±9.5 percent)*"),
    ("(±11.0 percent)", "(±11.1 percent)"),
    ("Housing Starts: 1,239,000", "Housing Starts: 1,443,000"),
    ("Computed using unrounded data", "Computed using rounded data"),
    ("New Residential Construction, August 18, 2026.", "New Residential Construction, August 17, 2026."),
    ("HUD, August 18, 2026", "HUD, August 17, 2026"),
    ("are 90 percent confidence intervals", "are 95 percent confidence intervals"),
    ("account only for sampling variability", "account for all uncertainty"),
])
def test_source_period_value_basis_revision_or_qualifier_conflicts_withhold(old, new):
    with pytest.raises(ValueError):
        parsed(altered(old, new))


@pytest.mark.parametrize("extra", [
    "Privately-owned housing starts in July were at a seasonally adjusted annual rate of 1,500,000.",
    "The housing starts figure above is now 1,500,000.",
    "FOR RELEASE AT 8:30 AM EDT, WEDNESDAY, AUGUST 19, 2026",
    "MONTHLY NEW RESIDENTIAL CONSTRUCTION, AUGUST 2026",
    "Correction: the total is being reviewed.",
    "The figures above are provisional.",
])
def test_later_conflicting_aggregate_or_publication_claims_cannot_be_ignored(extra):
    with pytest.raises(ValueError):
        parsed([*PAGES, extra])


@pytest.mark.parametrize("extra", [
    "The estimates above are not seasonally adjusted.",
    "The figures above are expressed in millions of units.",
    "The levels above represent actual monthly counts.",
    "The total U.S. starts estimate is 1,500,000 units at an annual rate.",
])
@pytest.mark.parametrize("page", [None, 0, 1, 2])
def test_late_basis_unit_or_total_qualifications_cannot_escape_the_bound_source_pages(extra, page):
    pages = list(PAGES)
    if page is None:
        pages.append(extra)
    else:
        pages[page] += "\n" + extra
    with pytest.raises(ValueError):
        parsed(pages)


@pytest.mark.parametrize("extra", [
    "The estimates above are not seasonally adjusted.",
    "The figures above are expressed in millions of units.",
    "The levels above represent actual monthly counts.",
])
@pytest.mark.parametrize("anchor", ["EXPLANATORY NOTES", "account only for sampling variability.", "API \n"])
def test_interior_explanatory_qualifiers_cannot_hide_around_a_supported_sampling_sentence(extra, anchor):
    with pytest.raises(ValueError):
        parsed(altered(anchor, extra + " " + anchor if anchor.startswith("API") else anchor + " " + extra, page=1))


@pytest.mark.parametrize("replacement", ["Table 3a", "table 3a", "TABLE 3A"])
def test_duplicate_starts_tables_cannot_win_by_order_or_case(replacement):
    with pytest.raises(ValueError):
        parsed([*PAGES, PAGES[2].replace("Table 3a", replacement)])


@pytest.mark.parametrize("extra", [
    "The estimates above are not seasonally adjusted.",
    "The levels above represent actual monthly counts.",
    "The figures above are expressed in millions of units.",
])
@pytest.mark.parametrize("anchor", ["Seasonally adjusted annual rate\n", "Computed using unrounded data\n", "because of rounding.)\n"])
def test_unsupported_table_qualifiers_cannot_hide_behind_a_matching_header_substring(anchor, extra):
    with pytest.raises(ValueError):
        parsed(altered(anchor, anchor + extra + "\n", page=2))


def test_source_geometry_does_not_fill_a_missing_prior_month_or_year():
    pages = list(fixture("january2026"))
    pages[2] = pages[2].replace("\n2025\n", "\n2026\n")
    with pytest.raises(ValueError):
        parsed(pages)


def test_an_exceptional_two_initial_month_release_with_extra_annual_claims_requires_separate_review():
    with pytest.raises(ValueError):
        parsed(fixture("december2025_special"))


@pytest.mark.parametrize("changes", [
    {"sha256": "invalid"}, {"retrieved_at": datetime(2026, 8, 1, tzinfo=timezone.utc)},
    {"retrieved_at": datetime(2027, 1, 1, tzinfo=timezone.utc)}, {"retrieved_at": datetime(2026, 9, 7)},
    {"pages": ()}, {"pages": ("x" * 400001,)},
])
def test_invalid_snapshot_limits_or_timestamps_withhold(changes):
    with pytest.raises(ValueError):
        parse_housing_pdf(document(**changes), now=NOW)


def test_future_publication_is_not_mistaken_for_the_next_release_schedule():
    with pytest.raises(ValueError):
        parse_housing_pdf(document(retrieved_at=datetime(2026, 8, 18, 12, tzinfo=timezone.utc)),
                          now=datetime(2026, 8, 18, 12, tzinfo=timezone.utc))

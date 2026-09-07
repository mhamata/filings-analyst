"""National CPI source rows keep monthly/annual adjustment and period identity."""
from dataclasses import replace
from datetime import datetime, timezone

import pytest

from api.economic_release_schemas import EconomicRelease
from api.services.economic_cpi_pdf_reader import CpiDocument, CPI_PDF_URL
from api.services.economic_cpi_pdf import parse_cpi_pdf

NOW = datetime(2026, 9, 7, 17, tzinfo=timezone.utc)
FIRST = """Transmission of material in this release is embargoed until USDL-26-1378
8:30 a.m. (ET) Wednesday, August 12, 2026
Technical information: www.bls.gov/cpi
CONSUMER PRICE INDEX – JULY 2026
The Consumer Price Index for All Urban Consumers (CPI-U) increased 0.1 percent on a seasonally
adjusted basis in July after falling 0.4 percent in June, the U.S. Bureau of Labor Statistics reported today.
Over the last 12 months, the all items index increased 3.4 percent before seasonal adjustment.
The index for all items less food and energy rose 0.2 percent after being unchanged in June.
The all items index rose 3.4 percent for the 12 months ending July after rising 3.5 percent for the 12 months ending June.
The all items less food and energy index rose 2.5 percent over the year, following a 2.6-percent increase over the 12 months ending June.
"""
REPEATED = """All items less food and energy
The index for all items less food and energy rose 0.2 percent in July after being unchanged in June.
T
he index for all items less food and energy rose 2.5 percent over the past 12 months.
Not seasonally adjusted CPI measures
T
he Consumer Price Index for All Urban Consumers (CPI-U) increased 3.4 percent over the last 12 months to an index level of 333.918 (1982-84=100).
For the month, the index was unchanged prior to seasonal adjustment.
The Consumer Price Index news release for August 2026 is scheduled to be published on Friday, September 11, 2026, at 8:30 a.m. (ET).
"""
TABLE = """Table 1. Consumer Price Index for All Urban Consumers (CPI-U): U.S. city average, by expenditure category,
July
2026
[1982-84=100, unless otherwise noted]
Expenditure category
Relative
impor-
tance
Jun.
2026
Unadjusted indexes Unadjusted percent
change
Seasonally adjusted percent
change
Jul.
2025
Jun.
2026
Jul.
2026
Jul.
2025-
Jul.
2026
Jun.
2026-
Jul.
2026
Apr.
2026-
May
2026
May
2026-
Jun.
2026
Jun.
2026-
Jul.
2026
All items. . . . . . . 100.000 323.048 333.952 333.918 3.4 0.0 0.5 -0.4 0.1
Food. . . . . . . 13.522 340.036 349.731 350.164 3.0 0.1 0.2 0.2 0.1
All items less food and energy. . . . . . . 79.047 328.980 336.882 337.133 2.5 0.1 0.2 0.0 0.2
1 Not seasonally adjusted.
"""
HISTORY = """Table 5. Chained Consumer Price Index for All Urban Consumers (C-CPI-U) and the Consumer Price Index for
All Urban Consumers (CPI-U): U.S. city average, all items index, July 2026
[Percent changes]
Month Year
Unadjusted 1-month percent change Unadjusted 12-month percent change
C-CPI-U1 CPI-U C-CPI-U1 CPI-U
May 2026. . . . . . . 0.6 0.6 4.1 4.2
June 2026. . . . . . . -0.3 -0.3 3.5 3.5
July 2026. . . . . . . 0.0 0.0 3.3 3.4
1 The C-CPI-U indexes are subject to revisions.
"""
EXAMPLE = """For example, if the Food index had an effect of
0.40, and the All items index rose 1.2 percent, then the increase in food prices contributed 0.40 / 1.2.
For example, if the effect of food was a negative 0.1, and the All items index rose 0.5 percent, the All items
index actually would have been 0.1 percent higher had food prices been unchanged.
"""


def document():
    return CpiDocument((FIRST, REPEATED, TABLE, HISTORY, EXAMPLE), "b" * 64, NOW, "Wed, 12 Aug 2026 11:07:01 GMT")


def parse(source=None, now=NOW):
    return parse_cpi_pdf(source or document(), now=now)


def changed(index, old, new):
    pages = list(document().pages)
    assert old in pages[index]
    pages[index] = pages[index].replace(old, new)
    return replace(document(), pages=tuple(pages))


def test_returns_four_printed_changes_and_same_release_prior_comparisons():
    assert [(r.id, r.value, r.change_basis, r.seasonal_adjustment, r.prior_period.value) for r in parse().readings] == [
        ("cpi_all_items_mom", 0.1, "mom", "seasonally_adjusted", -0.4),
        ("cpi_all_items_yoy", 3.4, "yoy", "not_seasonally_adjusted", 3.5),
        ("cpi_core_mom", 0.2, "mom", "seasonally_adjusted", 0.0),
        ("cpi_core_yoy", 2.5, "yoy", "not_seasonally_adjusted", 2.6)]


def test_uses_exact_embargo_and_printed_reference_month_with_no_invented_observation_bounds():
    result = parse()
    assert (result.published_at.isoformat(), result.reference_period_label, result.reference_period_basis,
            result.reference_period_start, result.reference_period_end) == ("2026-08-12T12:30:00+00:00", "July 2026", "reference_month", None, None)


def test_does_not_label_prior_month_comparisons_as_revision_amounts_or_prior_current_month_estimates():
    assert [(r.prior_estimate, r.prior_period_unrevised, r.change_from_prior_period, r.prior_period.estimate_stage,
             r.prior_period.period_label) for r in parse().readings] == [
        (None, None, None, None, "June 2026"), (None, None, None, None, "12 months ending June 2026"),
        (None, None, None, None, "June 2026"), (None, None, None, None, "12 months ending June 2026")]


def test_prior_core_annual_reading_cites_its_narrative_without_claiming_a_prior_table_value():
    result = parse().readings[3]
    assert ("2.6-percent increase" in result.source_excerpt, "not the current-period Table 1 column" in result.prior_period.note) == (True, True)


def test_keeps_mutable_source_fingerprint_and_real_release_clock_distinct_from_a_feed_vintage():
    result = parse()
    assert (result.source_url, result.release_url, result.publication_basis, result.vintage,
            document().sha256 in " ".join(result.notes), "not an immutable" in result.vintage_note) == (
        CPI_PDF_URL, None, "official_release", "release_snapshot", True, True)


@pytest.mark.parametrize("index,old,new", [
    (0, "Wednesday", "Thursday"), (0, "USDL-26", "USDL-25"), (0, "8:30", "13:30"), (0, "8:30", "8:61"),
    (0, "(ET)", "(UTC)"), (0, "JULY 2026", "JULY"), (0, "JULY 2026", "JULY 2025"), (0, "JULY", "GARBAGE"),
    (0, "JULY 2026", "AUGUST 2026"), (0, "increased 0.1", "increased 0.2"),
    (0, "in July after", "in June after"), (0, "after falling 0.4", "after rising 0.4"),
    (0, "in June,", "in May,"), (0, "before seasonal adjustment", "after seasonal adjustment"),
    (0, "increased 3.4", "increased 3.5"), (0, "rose 0.2", "fell 0.2"), (0, "being unchanged", "rising 0.1 percent"),
    (0, "rising 3.5", "rising 3.6"), (0, "rose 2.5", "rose 2.6"),
    (1, "rose 0.2", "rose 0.3"), (1, "rose 2.5", "rose 2.6"), (1, "333.918", "334.918"),
    (1, "index was unchanged prior", "index increased 9.0 percent prior"),
    (2, "July\n2026", "July\n2025"), (2, "U.S. city average", "Northeast region"),
    (2, "Jun.\n2026", "May\n2026"), (2, "Jul.\n2025", "Jul.\n2024"),
    (2, "Unadjusted indexes", "Seasonally adjusted indexes"), (2, "Seasonally adjusted percent", "Unadjusted percent"),
    (2, "All items. . .", "Men: All items. . ."),
    (2, "All items less food and energy. . .", "Selected cities: All items less food and energy. . ."),
    (2, "All items. . .", "All items 1. . ."),
    (2, "100.000 323.048", "99.000 323.048"), (2, "323.048", "322.048"),
    (2, "333.952", "334.952"), (2, "333.918", "334.918"), (2, "333.918", "333.91"),
    (2, "337.133", "339.133"), (2, "3.4 0.0 0.5 -0.4 0.1", "3.4 0.0 0.5 -0.3 0.1"),
    (2, "3.4 0.0 0.5 -0.4 0.1", "3.4 0.0 0.5 -0.4 0.2"),
    (2, "3.4 0.0 0.5 -0.4 0.1", "3.4 0.0 0.5 -0.40 0.1"),
    (2, "2.5 0.1 0.2 0.0 0.2", "2.5 0.0 0.2 0.0 0.2"),
    (2, "2.5 0.1 0.2 0.0 0.2", "2.5 0.1 0.2 0.1 0.2"),
    (3, "C-CPI-U1 CPI-U C-CPI-U1 CPI-U", "CPI-U C-CPI-U1 CPI-U C-CPI-U1"),
    (3, "June 2026", "June 2025"), (3, "July 2026", "July 2025"),
    (3, "-0.3 -0.3 3.5 3.5", "-0.3 -0.3 3.5 3.6"),
    (3, "0.0 0.0 3.3 3.4", "0.0 0.0 3.4 3.3"), (3, "0.0 0.0 3.3 3.4", "0.0 0.1 3.3 3.4"),
])
def test_withholds_source_identity_units_values_or_comparisons_that_do_not_reconcile(index, old, new):
    with pytest.raises(ValueError):
        parse(changed(index, old, new))


@pytest.mark.parametrize("index,text", [
    (0, "The monthly all items and all items less food and energy changes above are not seasonally adjusted."),
    (0, "The monthly changes above are not seasonally\nadjusted."),
    (2, "The above all-items readings are not seasonally adjusted."),
    (2, "The unadjusted columns are seasonally adjusted."),
    (3, "All CPI-U percent changes in this table are seasonally adjusted."),
    (3, "All CPI-U percent changes in this table are seasonally\nadjusted."),
])
def test_rejects_conflicting_source_adjustment_qualifications(index, text):
    pages = list(document().pages)
    pages[index] += "\n" + text
    with pytest.raises(ValueError):
        parse(replace(document(), pages=tuple(pages)))


@pytest.mark.parametrize("page", [FIRST, REPEATED, TABLE, HISTORY, "CORRECTED RELEASE", "Consumer Price Index – AUGUST 2026",
    "The index for all items rose 0.9 percent on a seasonally adjusted basis in July.",
    "Updated figures: The all items index rose 9.4 percent for the 12 months ending July.",
    "UPDATED FIGURES: THE ALL ITEMS INDEX ROSE 9.4 PERCENT FOR THE 12 MONTHS ENDING JULY."])
def test_withholds_duplicated_or_conflicting_material_anywhere_in_the_source(page):
    with pytest.raises(ValueError):
        parse(replace(document(), pages=document().pages + (page,)))


@pytest.mark.parametrize("updates", [{"sha256": "missing"}, {"pages": ()}, {"pages": ("x" * 400001,)}, {"pages": ("",) * 46},
    {"retrieved_at": NOW.replace(tzinfo=None)}, {"retrieved_at": NOW.replace(day=8)}])
def test_withholds_unbounded_or_unidentified_snapshots(updates):
    with pytest.raises(ValueError):
        parse(replace(document(), **updates))


def test_does_not_expose_an_embargoed_release_before_its_actual_clock():
    now = datetime(2026, 8, 12, 12, 29, tzinfo=timezone.utc)
    with pytest.raises(ValueError):
        parse(replace(document(), retrieved_at=now), now=now)


def test_negative_seasonally_adjusted_current_changes_remain_signed():
    pages = [page.replace("increased 0.1 percent on", "fell 0.1 percent on").replace("0.5 -0.4 0.1", "0.5 -0.4 -0.1")
             for page in document().pages]
    assert parse(replace(document(), pages=tuple(pages))).readings[0].value == -0.1


def test_index_rounding_tolerance_retains_the_official_printed_percentage():
    result = parse(changed(2, "333.952", "333.951"))
    assert result.readings[0].value == 0.1


def test_december_reference_keeps_its_printed_year_when_published_in_january():
    pages = [page.replace("July", "December").replace("JULY", "DECEMBER").replace("June", "November")
             .replace("Jul.", "Dec.").replace("Jun.", "Nov.").replace("Apr.", "Sep.").replace("May", "October")
             for page in document().pages]
    pages[0] = pages[0].replace("USDL-26", "USDL-27").replace("Wednesday, August 12, 2026", "Wednesday, January 13, 2027")
    now = datetime(2027, 1, 14, tzinfo=timezone.utc)
    result = parse(replace(document(), pages=tuple(pages), retrieved_at=now), now=now)
    assert (result.reference_period_label, result.readings[0].prior_period.period_label) == ("December 2026", "November 2026")


def test_non_cpi_u_columns_cannot_replace_headline_history_comparisons():
    result = parse(changed(3, "-0.3 -0.3 3.5 3.5", "9.0 -0.3 9.0 3.5"))
    assert result.readings[1].prior_period.value == 3.5


def test_preserves_same_release_prior_core_annual_value_without_inventing_a_corroborating_table():
    result = parse(changed(0, "2.6-percent", "2.7-percent"))
    assert result.readings[3].prior_period.value == 2.7


def test_schema_rejects_invented_exact_cpi_observation_boundaries():
    with pytest.raises(ValueError):
        EconomicRelease.model_validate({**parse().model_dump(), "reference_period_start": "2026-07-01", "reference_period_end": "2026-07-31"})

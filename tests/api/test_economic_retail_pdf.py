"""Source-shaped Census release tests; no network or corpus reads.

Fixtures retain aggregate extracts from the official current July 2026 PDF and
linked historical adv2601.pdf, adv2602.pdf and adv2512.pdf, downloaded 2026-09-07.
Archive base: https://www2.census.gov/retail/releases/historical/marts/
Their printed dates belong to those snapshots, not to the current source URL.
The runtime still fetches only the one current PDF; these fixtures verify layout
and month/year rollover without widening runtime historical coverage.
"""
from dataclasses import replace
from datetime import datetime, timezone
import pytest
import json
from pathlib import Path
from api.services.economic_retail_pdf import parse_retail_pdf
from api.services.economic_retail_pdf_reader import RetailDocument

NOW = datetime(2026, 9, 7, 18, tzinfo=timezone.utc)
# Extracts preserve the official aggregate headers, qualifiers and values while
# omitting unrelated industry rows, graphs and multi-month statistical medians.
def fixture(name):
    return tuple(json.loads((Path(__file__).parents[1] / "fixtures" / f"retail_release_{name}.json").read_text()))


PAGES = fixture("july2026")


def document(pages=PAGES, **changes):
    return replace(RetailDocument(tuple(pages), "a" * 64, NOW), **changes)


def parsed(pages=PAGES):
    return parse_retail_pdf(document(pages), now=NOW)


def altered(old, new, *, page=None):
    values = list(PAGES)
    indexes = range(len(values)) if page is None else [page]
    assert any(old in values[index] for index in indexes)
    for index in indexes:
        values[index] = values[index].replace(old, new)
    return values


def test_reads_the_exact_adjusted_monthly_total_and_published_changes_with_same_release_priors():
    result = parsed()
    assert [(r.value, r.unit, r.change_basis, r.prior_period.value) for r in result.readings] == [
        (763602000000, "USD", "monthly_total", 768072000000), (-0.6, "percent", "mom", 0.2), (5.0, "percent", "yoy", 6.8)]


def test_publication_clock_is_distinct_from_reference_month_and_mutable_source_update():
    result = parsed()
    assert (result.published_at.isoformat(), result.reference_period_label, result.reference_period_start,
            result.reference_period_end, result.reference_period_basis, result.estimate_stage) == (
        "2026-08-14T12:30:00+00:00", "July 2026", None, None, "reference_month", "advance")


def test_unrevised_prior_monthly_change_has_no_duplicate_before_revision_value():
    prior = parsed().readings[1]
    assert (prior.prior_period_unrevised, "unrevised" in prior.prior_period.note,
            "±0.3" in prior.prior_period.note, "includes zero" in prior.prior_period.note) == (None, True, True, True)


def test_prior_sales_level_retains_both_printed_preliminary_and_revised_qualifiers():
    prior = parsed().readings[0].prior_period
    assert (prior.estimate_stage, "labels the level revised" in prior.note) == ("preliminary", True)


def test_readings_keep_nominal_adjustment_precision_and_printed_sampling_uncertainty():
    values = parsed().readings
    assert ([r.seasonal_adjustment for r in values], "million-dollar precision" in values[0].reason,
            "±0.4" in values[1].reason, "±0.5" in values[2].reason,
            "not a cumulative annual sales total" in values[2].reason) == (["seasonally_adjusted"] * 3, True, True, True, True)


def test_release_retains_fixed_source_snapshot_hash_and_archive_limit():
    result = parsed()
    assert (result.source_url, result.vintage, "PDF SHA-256: " + "a" * 64 in result.notes,
            "not an immutable original vintage" in result.vintage_note) == (
        "https://www.census.gov/retail/marts/www/marts_current.pdf", "release_snapshot", True, True)


@pytest.mark.parametrize("old,new", [
    ("FRIDAY, AUGUST 14, 2026", "THURSDAY, AUGUST 14, 2026"),
    ("8:30 AM EDT", "8:30 AM EST"),
    ("8:30 AM EDT", "13:30 AM EDT"),
    ("AUGUST 14, 2026  ", "AUGUST 14, 2026 (time to be confirmed)  "),
    ("AUGUST 14, 2026  ", "AUGUST 14, 2026\n(publication pending)  "),
    ("JULY 2026", "AUGUST 2026"),
    ("Release Number: CB26", "Release Number: CB25"),
    ("sales for July 2026:", "sales for July 2025:"),
    ("for July 2026, adjusted", "for June 2026, adjusted"),
    ("but not for price changes", "including price changes"),
    ("$763.6 billion, down", "$763.7 billion, down"),
    ("down 0.6 percent", "up 0.6 percent"),
    ("from July 2025.", "from July 2024."),
    ("unrevised from up 0.2", "unrevised from up 0.3"),
    ("(±0.3 percent)*", "(±0.3 percent)"),
    ("(±0.4 percent)", "(±0.7 percent)"),
    ("$768.1 billion", "$768.2 billion"),
    ("0.2%*", "0.2%"),
    ("(revised) $768.1", "(final) $768.1"),
    ("which is a 90 percent", "which is a 95 percent"),
    ("shown in millions of dollars", "shown in billions of dollars"),
    ("code % Chg. Jul. 3 Jun.", "code % Chg. Jun. 3 Jul."),
    ("20252026 2026 2025", "20252026 2025 2026"),
    ("Adjusted2", "Not Adjusted2"),
    ("763,602 768,072", "784,610 777,641"),
    ("763,602 768,072", "763,602.5 768,072"),
    ("-0.6 5.0 0.2 6.8", "-0.6 5.0 0.2 6.7"),
    ("Jul. 2026 Advance Jun. 2026 Preliminary", "Jun. 2026 Advance Jul. 2026 Preliminary"),
    ("derived from adjusted estimates", "derived from unadjusted estimates"),
    ("Source:  U.S. Census Bureau, Advance Monthly Retail Trade Survey, August 14, 2026.", "Source:  U.S. Census Bureau, Advance Monthly Retail Trade Survey, July 14, 2026."),
])
def test_conflicting_periods_units_values_publication_or_qualifiers_withhold_the_release(old, new):
    with pytest.raises(ValueError):
        parsed(altered(old, new))


@pytest.mark.parametrize("extra", [
    "FOR RELEASE AT 8:30 AM EDT, MONDAY, AUGUST 17, 2026",
    "ADVANCE MONTHLY SALES FOR RETAIL AND FOOD SERVICES, JUNE 2026",
    "Advance estimates of U.S. retail and food services sales for July 2026 were $800 billion.",
    "Correction: current figures have changed.",
])
def test_extra_publication_aggregate_or_correction_roots_cannot_hide_on_later_pages(extra):
    with pytest.raises(ValueError):
        parsed([*PAGES, extra])


@pytest.mark.parametrize("page", [2, 3])
def test_duplicate_tables_cannot_win_by_source_order(page):
    with pytest.raises(ValueError):
        parsed([*PAGES, PAGES[page]])


def test_a_second_conflicting_total_row_cannot_replace_the_original():
    values = list(PAGES)
    values[2] += "\nRetail & food services,\n total … 5,205,724 5.2 784,610 777,641 796,140 745,651 716,698 800,000 768,072 766,192 727,176 719,484"
    with pytest.raises(ValueError):
        parsed(values)


def test_explicit_prior_monthly_revision_preserves_former_value_and_each_sampling_margin():
    values = altered("unrevised from up 0.2 percent (±0.3 percent)*", "revised from up 0.1 percent (±0.3 percent)* to up 0.2 percent (±0.3 percent)*")
    reading = parsed(values).readings[1]
    assert (reading.prior_period.value, reading.prior_period_unrevised.value,
            reading.prior_period_unrevised.period_label, "includes zero" in reading.prior_period_unrevised.note) == (0.2, 0.1, "June 2026", True)


@pytest.mark.parametrize("changes", [{"sha256": "invalid"}, {"retrieved_at": datetime(2026, 8, 1, tzinfo=timezone.utc)},
    {"retrieved_at": datetime(2027, 1, 1, tzinfo=timezone.utc)}, {"retrieved_at": datetime(2026, 9, 7)}])
def test_invalid_fingerprints_and_retrieval_clocks_withhold_readings(changes):
    with pytest.raises(ValueError):
        parse_retail_pdf(document(**changes), now=NOW)


@pytest.mark.parametrize("name,publication,current,prior", [
    ("january2026", "2026-03-06T13:30:00+00:00", [733537000000, -0.2, 3.2], [734685000000, 0.0, 2.4]),
    ("february2026", "2026-04-01T12:30:00+00:00", [738366000000, 0.6, 3.7], [733955000000, -0.1, 3.2]),
    ("december2025", "2026-02-10T13:30:00+00:00", [734967000000, 0.0, 2.4], [735085000000, 0.6, 3.3]),
])
def test_official_rollover_layouts_preserve_each_month_year_and_table_precision(name, publication, current, prior):
    result = parsed(fixture(name))
    assert (result.published_at.isoformat(), [r.value for r in result.readings], [r.prior_period.value for r in result.readings]) == (publication, current, prior)


def test_february_release_retains_explicit_january_revision_and_different_sampling_margins():
    prior = parsed(fixture("february2026")).readings[1]
    assert (prior.prior_period_unrevised.value, "±0.4" in prior.prior_period_unrevised.note,
            prior.prior_period.value, "±0.3" in prior.prior_period.note) == (-0.2, True, -0.1, True)


def test_january_zero_prior_is_printed_virtually_unchanged_not_missing_or_inferred():
    prior = parsed(fixture("january2026")).readings[1]
    assert (prior.prior_period.value, prior.prior_period.period_label, prior.prior_period_unrevised,
            "includes zero" in prior.prior_period.note) == (0, "December 2025", None, True)


@pytest.mark.parametrize("name,old,new,page", [
    ("january2026", "NAICS1 2026 2024 2026 2024", "NAICS1 2026 2025 2026 2025", 2),
    ("january2026", "Adjusted2\n2025 2025", "Adjusted2\n2026 2026", 2),
    ("january2026", "Dec. 2024 through", "Dec. 2025 through", 3),
    ("february2026", "Dec. 2025 Jan. 2025", "Dec. 2026 Jan. 2025", 3),
    ("december2025", "Source:  U.S. Census Bureau, Advance Monthly Retail Trade Survey, February 10, 2026", "Source:  U.S. Census Bureau, Advance Monthly Retail Trade Survey, April 1, 2026", 3),
])
def test_rollover_headers_and_same_release_source_dates_cannot_be_reassigned(name, old, new, page):
    values = list(fixture(name))
    assert old in values[page]
    values[page] = values[page].replace(old, new)
    with pytest.raises(ValueError):
        parsed(values)


def test_later_unprefixed_conflicting_aggregate_statement_withholds_existing_values():
    with pytest.raises(ValueError):
        parsed([*PAGES, "Retail and food services sales for July 2026 were $900.0 billion, up 5.0 percent from the previous month."])


def test_lowercase_duplicate_table_identity_cannot_hide_conflicting_values():
    with pytest.raises(ValueError):
        parsed([*PAGES, PAGES[2].replace("Table 1.", "table 1.").replace("763,602", "900,000")])


@pytest.mark.parametrize("qualification", [
    "Note: The adjusted figures above are annualized.",
    "Note: The adjusted figures above are not seasonally adjusted.",
    "Note: The total sales row above is expressed in thousands of dollars.",
])
def test_complete_adjustment_footnote_rejects_unrecognized_qualifying_insertions(qualification):
    with pytest.raises(ValueError):
        parsed(altered("but not for price changes.", "but not for price changes. " + qualification, page=2))


@pytest.mark.parametrize("qualification", [
    "Note: These changes are annualized.",
    "Note: The figures above are not seasonally adjusted.",
    "Note: These values are ratios rather than percents.",
])
def test_complete_percentage_footnote_rejects_unrecognized_basis_qualifications(qualification):
    with pytest.raises(ValueError):
        parsed(altered("in Table 1 of this report.", "in Table 1 of this report. " + qualification, page=3))


def test_an_unrelated_negative_year_to_date_change_does_not_remove_supported_monthly_readings():
    result = parsed(altered("5,205,724 5.2", "5,205,724 -5.2", page=2))
    assert [value.value for value in result.readings] == [763602000000, -0.6, 5.0]

"""PPI observations retain the exact official basket, columns and source vintage."""
import json
import re
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import pytest

from api.services.economic_ppi_pdf import parse_ppi_pdf
from api.services.economic_ppi_pdf_reader import PPI_PDF_URL, PpiDocument

NOW = datetime(2026, 9, 7, 23, tzinfo=timezone.utc)
RETRIEVED = datetime(2026, 9, 7, 22, 23, 18, tzinfo=timezone.utc)
FIXTURES = Path(__file__).parents[1] / "fixtures" / "economic_ppi"
CURRENT_HASH = "34041c776cd8d463f38e31a2a40640615069b4202833cb2f010f62e4a8c5a70e"
JANUARY_HASH = "6e3cad5ab151a3768af7f73d3a1b6eb93e5eb3bca62705556ad94fa8dbf0fb82"


def document(january=False):
    name = "january_2026_pages.json" if january else "july_2026_pages.json"
    return PpiDocument(tuple(json.loads((FIXTURES / name).read_text())), JANUARY_HASH if january else CURRENT_HASH,
                       RETRIEVED, "Thu, 13 Aug 2026 11:04:53 GMT" if not january else None)


def changed(page, old, new, source=None):
    source = source or document()
    pages = list(source.pages)
    assert old in pages[page], "The adversary must change actual source text."
    pages[page] = pages[page].replace(old, new, 1)
    return replace(source, pages=tuple(pages))


def parse(source=None):
    return parse_ppi_pdf(source or document(), now=NOW)


def test_current_release_returns_exact_four_changes_and_only_two_same_snapshot_monthly_priors():
    assert [(item.id, item.value, item.change_basis, item.seasonal_adjustment,
             item.prior_period.value if item.prior_period else None) for item in parse().readings] == [
        ("ppi_final_demand_mom", 0.0, "mom", "seasonally_adjusted", -0.1),
        ("ppi_final_demand_yoy", 4.7, "yoy", "not_seasonally_adjusted", None),
        ("ppi_ex_food_energy_trade_mom", 0.4, "mom", "seasonally_adjusted", 0.1),
        ("ppi_ex_food_energy_trade_yoy", 4.7, "yoy", "not_seasonally_adjusted", None)]


def test_publication_uses_the_explicit_eastern_embargo_not_http_update_or_next_release():
    value = parse()
    assert (value.published_at.isoformat(), value.source_updated_at, value.reference_period_label,
            value.reference_period_start, value.reference_period_end) == (
        "2026-08-13T12:30:00+00:00", "Thu, 13 Aug 2026 11:04:53 GMT", "July 2026", None, None)


def test_readings_keep_preliminary_revisions_exact_basket_and_mutable_snapshot_identity():
    value = parse()
    assert (value.source_url, value.source_sha256, value.publication_basis, value.vintage,
            value.reference_period_basis, value.estimate_stage, value.readings[2].label,
            "4 months" in value.readings[0].source_excerpt, "5 years" in " ".join(value.notes),
            "Versions and revision policy" in value.readings[0].reason) == (
        PPI_PDF_URL, CURRENT_HASH, "official_release", "release_snapshot", "reference_month", "monthly_release",
        "Final demand less foods, energy, and trade services", True, True, True)


def test_comparisons_never_invent_unrevised_values_current_month_estimates_or_revision_arithmetic():
    assert [(item.prior_estimate, item.prior_period_unrevised, item.change_from_prior_period,
             item.prior_year) for item in parse().readings] == [(None, None, None, None)] * 4


def test_current_and_prior_monthly_changes_retain_exact_source_table_and_level_evidence():
    item = parse().readings[2]
    assert (item.prior_period.period_label, "Table 1, page 14" in item.source_excerpt,
            "Table 3, page 30" in item.source_excerpt, "FD 49116" in item.source_excerpt,
            "08/13" in item.source_excerpt, "p Preliminary" in item.source_excerpt) == (
        "June 2026", True, True, True, True, True)


def test_observed_january_archive_preserves_reference_year_and_separate_reanalysis_vintage():
    value = parse(document(january=True))
    assert (value.published_at.isoformat(), value.reference_period_label,
            [item.value for item in value.readings],
            [(item.prior_period.period_label, item.prior_period.value) for item in value.readings if item.prior_period],
            "separate vintage" in " ".join(value.notes)) == (
        "2026-02-27T13:30:00+00:00", "January 2026", [0.5, 2.9, 0.3, 3.4],
        [("December 2025", 0.4), ("December 2025", 0.3)], True)


@pytest.mark.parametrize("ordinal", ["tenth", "12th"])
def test_another_printed_positive_consecutive_count_does_not_change_current_table_readings(ordinal):
    value = parse(changed(0, "ninth consecutive increase", ordinal + " consecutive increase", document(january=True)))
    assert value.readings[2].value == 0.3


def test_negative_consecutive_direction_cannot_qualify_a_positive_current_reading():
    with pytest.raises(ValueError):
        parse(changed(0, "ninth consecutive increase", "ninth consecutive decrease", document(january=True)))


def test_unchanged_current_month_cannot_be_called_a_consecutive_increase():
    source = changed(0, "moved up 0.3 percent in January", "was unchanged in January", document(january=True))
    source = changed(17, "69.877 3.4 0.2 0.6 0.3 0.3 0.3", "69.877 3.4 0.2 0.6 0.3 0.3 0.0", source)
    source = changed(33, "138.906 139.342", "138.906 138.906", source)
    with pytest.raises(ValueError, match="direction conflict"):
        parse(source)


def test_component_bridge_can_change_order_when_exact_component_rows_agree():
    old = "a 0.2-percent increase in the index for final demand services and a 2.2-percent advance in prices \nfor final demand construction"
    new = "a 2.2-percent advance in the index for final demand construction and a 0.2-percent increase in prices \nfor final demand services"
    assert parse(changed(0, old, new)).readings[0].value == 0.0


def test_small_rounded_level_changes_do_not_replace_the_printed_unchanged_rate():
    assert parse(changed(28, "156.607 156.563", "156.607 156.562")).readings[0].value == 0.0


@pytest.mark.parametrize("page,old,new", [
    (0, "Thursday", "Friday"), (0, "USDL 26", "USDL 25"), (0, "8:30", "13:30"),
    (0, "(ET)", "(UTC)"), (0, "August 13, 2026", "August 13, 2026 (time provisional)"),
    (0, "August 13, 2026", "August 13, 2026\nTime to be confirmed"),
    (0, "JULY 2026", "JULY 2025"), (0, "JULY 2026", "AUGUST 2026"),
    (0, "was unchanged in July", "increased 0.1 percent in July"),
    (0, "edged down 0.1", "edged up 0.1"), (0, "in June and", "in May and"),
    (0, "increased 4.7", "increased 4.8"), (0, "rose 0.4", "fell 0.4"),
    (0, "inching up \n0.1", "inching down \n0.1"),
    (0, "a 0.2-percent increase", "a 0.3-percent increase"),
    (0, "a 2.2-percent advance", "a 2.2-percent decrease"),
    (12, "[July 2026]", "[July 2025]"), (13, "[July 2026]", "[July 2025]"),
    (12, "Unadjusted\n12-month", "Adjusted\n12-month"),
    (12, "Seasonally adjusted 1-month", "Unadjusted 1-month"),
    (12, "June to\nJulyp", "July to\nJunep"),
    (12, "July 2025\nto\nJuly 2026", "July 2024\nto\nJuly 2026"),
    (12, "100.000 4.7 0.8 1.1 0.5 -0.1 0.0", "99.000 4.7 0.8 1.1 0.5 -0.1 0.0"),
    (12, "100.000 4.7 0.8 1.1 0.5 -0.1 0.0", "100.000 4.7 0.8 1.1 0.5 -0.2 0.0"),
    (12, "100.000 4.7", "100.000 4.70"),
    (13, "FD 49116", "FD 49104"), (13, "Final demand less foods, energy, and trade services 5", "Final demand less foods and energy 5"),
    (13, "69.732 4.7 0.2 0.5 0.8 0.1 0.4", "69.732 4.2 0.2 0.5 0.8 0.1 0.2"),
    (13, "69.732 4.7 0.2 0.5 0.8 0.1 0.4", "69.732 4.7 0.2 0.5 0.8 0.0 0.4"),
    (17, "revision for 4 months", "revision for 9 months"), (17, "p Preliminary", "p Final"),
    (18, "FD 4 4.7 0.8 1.1 0.5 -0.1 0.0", "FD 4 4.7 0.8 1.1 0.5 -0.1 0.1"),
    (28, "Index base Nov. 2009=100", "Index base Jan. 2010=100"),
    (28, "June\n2026p", "June\n2025p"), (28, "156.607 156.563", "157.607 156.563"),
    (29, "08/13 FD 49116", "04/10 FD 49116"),
    (29, "142.410 142.909", "142.410 143.909"),
    (29, "Seasonally adjusted index 1", "Unadjusted index 1"),
])
def test_conflicting_values_periods_bases_series_and_source_qualifiers_withhold(page, old, new):
    with pytest.raises(ValueError):
        parse(changed(page, old, new))


@pytest.mark.parametrize("text", [
    "All figures above exclude trade services.", "The July final-demand figures are unadjusted.",
    "The index for final demand should instead read 0.5 percent for July.",
    "The figures in this table exclude construction.",
    "The preceding Table 3 indexes are not seasonally adjusted.",
    "The figures above are annualized.", "The release time above is provisional.",
])
@pytest.mark.parametrize("location", ["new_page", "technical_note"])
def test_late_aggregate_population_basis_and_publication_qualifications_are_not_discarded(text, location):
    source = document()
    if location == "new_page":
        source = replace(source, pages=source.pages + (text,))
    else:
        source = changed(5, "Technical Note", "Technical Note\n" + text, source)
    with pytest.raises(ValueError):
        parse(source)


@pytest.mark.parametrize("page,text", [(12, "Excluding construction"), (12, "Note: This table excludes construction"),
    (12, "The figures in this table exclude construction."), (28, "Not seasonally adjusted"),
    (33, "The preceding Table 3 indexes are not seasonally adjusted.")])
def test_unbound_table_qualifiers_with_or_without_sentence_punctuation_withhold(page, text):
    old = "Final demand." if page != 33 else "34"
    with pytest.raises(ValueError):
        parse(changed(page, old, text + "\n" + old))


@pytest.mark.parametrize("code,page", [("4", 12), ("49116", 13)])
@pytest.mark.parametrize("lowercase", [False, True])
def test_conflicting_duplicate_row_is_rejected_even_with_an_unsupported_case_variant(code, page, lowercase):
    source = document()
    row = next(line for line in source.pages[page].splitlines() if re.search(r"\bFD " + code + r" ", line))
    extra = row.lower() if lowercase else row
    with pytest.raises(ValueError):
        parse(changed(page, row, row + "\n" + extra.rsplit(" ", 1)[0] + " 9.0"))


@pytest.mark.parametrize("page", [0, 12, 13, 18, 28, 29])
def test_duplicate_published_blocks_or_tables_cannot_be_silently_ignored(page):
    source = document()
    with pytest.raises(ValueError):
        parse(replace(source, pages=source.pages + (source.pages[page].lower(),)))


@pytest.mark.parametrize("changes", [{"pages": ()}, {"pages": ("",) * 46}, {"pages": ("x" * 400001,)},
    {"sha256": "invalid"}, {"retrieved_at": RETRIEVED.replace(tzinfo=None)},
    {"retrieved_at": NOW.replace(day=8)}])
def test_unbounded_or_unidentified_documents_cannot_be_parsed(changes):
    with pytest.raises(ValueError):
        parse(replace(document(), **changes))


def test_release_is_withheld_until_its_explicit_embargo_clock():
    before = datetime(2026, 8, 13, 12, 29, tzinfo=timezone.utc)
    with pytest.raises(ValueError):
        parse_ppi_pdf(replace(document(), retrieved_at=before), now=before)


@pytest.mark.parametrize("page,old,new", [(16, "Jan. 2025", "Jan. 2024"), (16, "Dec. to\nJan.p", "Jan. to\nDec.p"),
    (32, "Dec.\n2025p", "Dec.\n2026p"), (0, "December \n2025", "December \n2026"),
    (6, "This differs from values shown", "This is identical to values shown")])
def test_january_rollover_and_separate_reanalysis_vintages_remain_source_bound(page, old, new):
    with pytest.raises(ValueError):
        parse(changed(page, old, new, document(january=True)))

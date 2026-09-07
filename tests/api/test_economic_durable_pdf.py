"""Exact source-shaped Census Durable Goods checks, with no network or corpus.

Six-page fixtures are the fixed current PDF (July 2026), fetched 2026-09-07,
and its observed official January 2026 archive link:
https://www.census.gov/manufacturing/m3/adv/pdf/durgd.pdf
https://www.census.gov/manufacturing/m3/historical_data/pressreleases/adv/2026/jan26adv.pdf
The archive only verifies year-boundary layout; runtime still reads one current PDF.
"""
from dataclasses import replace
from datetime import datetime, timezone
import json
from pathlib import Path

import pytest

from api.services.economic_durable_pdf import parse_durable_pdf
from api.services.economic_durable_pdf_reader import DurableDocument

NOW = datetime(2026, 9, 7, 20, tzinfo=timezone.utc)


def fixture(name="july2026"):
    return tuple(json.loads((Path(__file__).parents[1] / "fixtures" / f"durable_release_{name}.json").read_text()))


PAGES = fixture()


def document(pages=PAGES, **changes):
    return replace(DurableDocument(tuple(pages), "a" * 64, NOW), **changes)


def parsed(pages=PAGES):
    return parse_durable_pdf(document(pages), now=NOW)


def altered(old, new, *, page=None):
    values = list(PAGES)
    indexes = range(len(values)) if page is None else [page]
    assert any(old in values[index] for index in indexes), old
    for index in indexes:
        values[index] = values[index].replace(old, new)
    return values


def test_returns_only_both_exact_new_order_levels_and_their_printed_monthly_changes():
    result = parsed()
    assert [(row.id, row.value, row.unit, row.change_basis, row.prior_period.value) for row in result.readings] == [
        ("durable_new_orders_total", 339250000000, "USD", "monthly_total", 335653000000),
        ("durable_new_orders_mom", 1.1, "percent", "mom", 0.5),
        ("durable_ex_transport_new_orders_total", 223066000000, "USD", "monthly_total", 222095000000),
        ("durable_ex_transport_new_orders_mom", 0.4, "percent", "mom", 1.1),
    ]


def test_publication_reference_month_and_retrieval_metadata_remain_distinct():
    result = parse_durable_pdf(document(source_updated_at="Wed, 26 Aug 2026 12:30:04 GMT"), now=NOW)
    assert (result.family, result.published_at.isoformat(), result.reference_period_label,
            result.reference_period_basis, result.reference_period_start, result.reference_period_end,
            result.estimate_stage, result.source_updated_at) == (
        "durable_goods", "2026-08-26T12:30:00+00:00", "July 2026", "reference_month", None, None,
        "advance", "Wed, 26 Aug 2026 12:30:04 GMT")


def test_all_manufacturing_revision_values_do_not_become_unrevised_durable_priors():
    result = parsed()
    assert [(row.prior_period.period_label, row.prior_period.estimate_stage,
             row.prior_estimate, row.prior_period_unrevised) for row in result.readings] == [("June 2026", "revised", None, None)] * 4


def test_readings_retain_nominal_adjustment_semiconductor_exclusion_and_unmeasurable_uncertainty():
    assert all(row.seasonal_adjustment == "seasonally_adjusted"
               and "not adjusted for price changes" in row.reason
               and "exclude semiconductor industry" in row.reason
               and "confidence intervals" in row.reason
               and "not annualized" in row.reason for row in parsed().readings)


def test_new_order_evidence_retains_the_exact_category_and_printed_million_dollar_precision():
    result = parsed()
    assert ("Total: New Orders4" in result.readings[0].source_excerpt,
            "339,250 335,653 333,842" in result.readings[0].source_excerpt,
            "Excluding transportation: New Orders4" in result.readings[2].source_excerpt,
            "223,066 222,095 219,729" in result.readings[2].source_excerpt) == (True, True, True, True)


def test_latest_advance_snapshot_does_not_claim_subsequent_full_report_or_archive_vintage():
    result = parsed()
    assert (result.source_url, result.vintage, "not the subsequent full" in result.vintage_note,
            "PDF SHA-256: " + "a" * 64 in result.notes) == (
        "https://www.census.gov/manufacturing/m3/adv/pdf/durgd.pdf", "release_snapshot", True, True)


def test_source_proven_january_columns_keep_december_year_and_delayed_publication():
    result = parsed(fixture("january2026"))
    assert (result.published_at.isoformat(), result.reference_period_label,
            [(row.value, row.prior_period.value, row.prior_period.period_label) for row in result.readings]) == (
        "2026-03-13T12:30:00+00:00", "January 2026", [
            (321193000000, 321327000000, "December 2025"), (0, -0.9, "December 2025"),
            (207896000000, 207012000000, "December 2025"), (0.4, 1.3, "December 2025")])


def test_virtually_unchanged_is_a_printed_rounded_zero_with_its_qualification():
    reading = parsed(fixture("january2026")).readings[1]
    assert (reading.value, "virtually unchanged" in reading.reason, "not exact equality" in reading.reason,
            reading.prior_period_unrevised) == (0, True, True, None)


@pytest.mark.parametrize("old,new", [
    ("WEDNESDAY, AUGUST 26, 2026", "THURSDAY, AUGUST 26, 2026"),
    ("8:30 AM EDT", "8:30 AM EST"),
    ("8:30 AM EDT", "13:30 AM EDT"),
    ("AUGUST 26, 2026 \nMONTHLY", "AUGUST 26, 2026 (time pending)\nMONTHLY"),
    ("AUGUST 26, 2026 \nMONTHLY", "AUGUST 26, 2026\nTime to be confirmed\nMONTHLY"),
    ("INVENTORIES AND ORDERS JULY 2026", "INVENTORIES AND ORDERS AUGUST 2026"),
    ("Release Number: CB 26", "Release Number: CB 25"),
    ("M3-1 (26)-07", "M3-1 (26)-06"),
    ("M3-1 (26)-07", "M3-1 (25)-07"),
    ("announced the July advance", "announced the June advance"),
    ("New orders for manufactured durable goods in July", "New orders for manufactured durable goods in June"),
    ("$339.3 billion", "$339.4 billion"),
    ("increased $3.6 billion", "decreased $3.6 billion"),
    ("or 1.1 percent to $339.3", "or 1.2 percent to $339.3"),
    ("This followed a 0.5 percent", "This followed a 0.4 percent"),
    ("June increase.  Excluding", "June decrease.  Excluding"),
    ("Excluding transportation, new orders increased 0.4", "Excluding transportation, new orders increased 0.5"),
    ("$116.2 billion", "$118.2 billion"),
    ("+0.5%°", "+0.6%°"),
    ("JUNE 2026 \n(revised)", "JUNE 2025 \n(revised)"),
    ("(revised) $335.7", "(final) $335.7"),
    ("millions of dollars", "billions of dollars"),
    ("Jul Jun May Jun - May - Apr - Jul Jun Jul Change", "Jun Jul May Jun - May - Apr - Jul Jun Jul Change"),
    ("2026 2 2026 r 2026 Jul 2 Jun r May", "2026 2 2025 r 2026 Jul 2 Jun r May"),
    ("Seasonally Adjusted Not Seasonally Adjusted", "Not Seasonally Adjusted Seasonally Adjusted"),
    ("339,250 335,653 333,842", "334,722 331,505 328,237"),
    ("339,250 335,653 333,842", "339,250.5 335,653 333,842"),
    ("223,066 222,095 219,729", "85,946 85,771 84,360"),
    ("223,066 222,095 219,729", "223,066 221,095 219,729"),
    ("1.1 0.5 -4.0", "1.1 0.8 -4.0"),
    ("0.4 1.1 1.8", "0.4 1.5 1.8"),
    ("Estimates are not adjusted for price changes.", "Estimates are adjusted for price changes."),
    ("not for inflation.", "including inflation."),
    ("less than 0.05 percent", "less than 0.5 percent"),
    ("sampling error cannot be calculated.", "sampling error can be calculated."),
    ("orders exclude semiconductor industry data.", "orders include semiconductor industry data."),
    ("July Advance Report, August 26, 2026", "July Advance Report, July 26, 2026"),
    ("Revised data due to late receipts and concurrent seasonal adjustment.", "Final data due to late receipts."),
])
def test_conflicting_identity_geometry_units_values_or_qualifiers_withhold_the_release(old, new):
    with pytest.raises(ValueError):
        parsed(altered(old, new))


@pytest.mark.parametrize("extra", [
    "FOR RELEASE AT 8:30 AM EDT, THURSDAY, AUGUST 27, 2026",
    "MONTHLY ADVANCE REPORT ON DURABLE GOODS MANUFACTURERS’ SHIPMENTS, INVENTORIES AND ORDERS JULY 2026",
    "New orders for manufactured durable goods in July increased to $350 billion.",
    "The July total durable orders estimate was revised to $350.0 billion.",
    "The July total durable goods orders estimate was updated to $350.0 billion.",
    "The new orders total for July should instead read $350.0 billion.",
    "Excluding transportation, new orders were updated to $250.0 billion.",
    "The July durable goods new orders figure excludes aircraft.",
    "Correction: all figures above require revision.",
    "Hypothetical results only.",
])
def test_late_conflicting_or_qualifying_claims_cannot_preserve_an_older_reading(extra):
    with pytest.raises(ValueError):
        parsed([*PAGES, extra])


@pytest.mark.parametrize("extra", [
    "All dollar values above are now in thousands, not millions.",
    "The preceding figures are not seasonally adjusted.",
    "The July totals exclude defense orders.",
])
@pytest.mark.parametrize("location", ["new_page", "method_page_end", "inside_method_page", "inside_shipments"])
def test_generic_late_units_basis_or_scope_qualifiers_withhold_without_needing_a_series_name(extra, location):
    values = list(PAGES)
    if location == "new_page":
        values.append(extra)
    elif location == "method_page_end":
        values[2] += "\n" + extra
    elif location == "inside_method_page":
        values[3] = values[3].replace("RESOURCES", extra + "\nRESOURCES")
    else:
        values[0] = values[0].replace("DURABLE GOODS – NEW ORDERS", extra + "\nDURABLE GOODS – NEW ORDERS")
    with pytest.raises(ValueError):
        parsed(values)


def test_an_unknown_extra_page_withholds_even_without_a_recognized_correction_keyword():
    with pytest.raises(ValueError):
        parsed([*PAGES, "New publisher qualification requires review."])


@pytest.mark.parametrize("replacement", [PAGES[4], PAGES[4].lower()])
def test_duplicate_case_variant_tables_cannot_win_by_order(replacement):
    with pytest.raises(ValueError):
        parsed([*PAGES, replacement])


def test_a_second_total_row_cannot_hide_before_the_next_category():
    values = altered("         Excluding transportation:\n", " New Orders4………………………… 339,250 335,653 333,842 1.1 0.5 -4.0 321,228 361,400 284,519 2,300,748 2,138,168 7.6\n         Excluding transportation:\n", page=4)
    with pytest.raises(ValueError):
        parsed(values)


@pytest.mark.parametrize("extra", [" Except July is unadjusted.", " Total new orders are only illustrative.", " The above dollar figures exclude aircraft."])
def test_complete_footnote_binding_preserves_unrecognized_qualifiers(extra):
    with pytest.raises(ValueError):
        parsed(altered("Estimates are not adjusted for price changes.", "Estimates are not adjusted for price changes." + extra, page=4))


@pytest.mark.parametrize("changes", [{"sha256": "invalid"}, {"retrieved_at": datetime(2026, 8, 1, tzinfo=timezone.utc)},
    {"retrieved_at": datetime(2027, 1, 1, tzinfo=timezone.utc)}, {"retrieved_at": datetime(2026, 9, 7)},
    {"pages": ()}, {"pages": ("x" * 400001,)}, {"pages": ("page",) * 46}])
def test_invalid_snapshot_clocks_fingerprints_or_bounds_withhold_readings(changes):
    with pytest.raises(ValueError):
        parse_durable_pdf(document(**changes), now=NOW)


def test_same_release_priors_do_not_change_when_unrelated_all_manufacturing_revision_values_change():
    result = parsed(altered("$657.7 billion", "$900.0 billion"))
    assert [row.prior_period.value for row in result.readings] == [335653000000, 0.5, 222095000000, 1.1]


def test_the_nsa_ytd_percentage_is_not_used_as_a_monthly_or_year_over_year_reading():
    result = parsed(altered("2,300,748 2,138,168 7.6", "2,300,748 2,138,168 8.0"))
    assert [(row.change_basis, row.value) for row in result.readings] == [
        ("monthly_total", 339250000000), ("mom", 1.1), ("monthly_total", 223066000000), ("mom", 0.4)]

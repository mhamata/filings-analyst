"""explain_identities names the rule that proves or withholds each fiscal name.

It is a diagnostic beside resolve_identities: same scan, same decision, and
it never changes which names are proven.
"""
import json

import pytest

from fa import fiscal_identity


def anchor(end="2026-08-02", *, year=2026, focus="Q2", form="10-Q",
           accession="0001397187-26-000127", cik=1397187, **changes):
    return {"cik": cik, "filing_cik": cik, "accession": accession,
            "filing_accession": accession, "end_date": end, "report_date": end,
            "form": form, "filing_form": form, "fy": year, "fp": focus, **changes}


def explained(rows):
    return fiscal_identity.explain_identities(rows)["ends"]


def test_a_proven_end_carries_exactly_the_identity_resolve_returns():
    rows = [anchor()]
    assert explained(rows)["2026-08-02"] == {
        "status": "proven", "identity": fiscal_identity.resolve_identities(rows)["2026-08-02"]}


@pytest.mark.parametrize("change,rule", [
    ({"form": "10-K"}, "fact_form_differs_from_filing_form"),
    ({"fy": None}, "fiscal_year_invalid"),
    ({"fy": 2300}, "fiscal_year_invalid"),
    ({"fy": "2026"}, "fiscal_year_invalid"),
    ({"fp": "Q4"}, "fiscal_period_invalid"),
    ({"fp": None}, "fiscal_period_invalid"),
    ({"fp": "FY"}, "fiscal_period_contradicts_form"),
])
def test_invalid_focus_metadata_is_withheld_with_the_failing_check(change, rule):
    entry = explained([{**anchor(), **change}])["2026-08-02"]
    assert (entry["status"], entry["rule"], [row["rule"] for row in entry["rows"]]) == (
        "withheld", "invalid", [rule])


def test_one_invalid_amendment_withholds_an_otherwise_valid_end_as_invalid():
    rows = [anchor(), anchor(accession="0001397187-26-000128", form="10-Q/A",
                             filing_form="10-Q/A", fy=None)]
    entry = explained(rows)["2026-08-02"]
    assert (entry["rule"], [row["accession"] for row in entry["rows"]], entry["accessions"]) == (
        "invalid", ["0001397187-26-000128"], ["0001397187-26-000127"])


def test_a_valid_amendment_naming_another_quarter_is_ambiguous_not_invalid():
    rows = [anchor(), anchor(accession="0001397187-26-000128", fp="Q1", form="10-Q/A",
                             filing_form="10-Q/A")]
    assert explained(rows)["2026-08-02"]["rule"] == "ambiguous"


def test_disagreeing_valid_names_at_one_end_are_ambiguous_and_list_each_candidate():
    rows = [anchor(), anchor(accession="0001397187-26-000128", year=2027)]
    entry = explained(rows)["2026-08-02"]
    assert (entry["rule"], [c["fiscal_year"] for c in entry["candidates"]], entry["accessions"]) == (
        "ambiguous", [2026, 2027], ["0001397187-26-000127", "0001397187-26-000128"])


def test_a_name_repeated_at_two_ends_withholds_both_and_names_the_other_end():
    rows = [anchor(), anchor("2026-07-31", accession="0001397187-26-000129")]
    ends = explained(rows)
    assert {end: (entry["rule"], entry["ends"]) for end, entry in ends.items()} == {
        "2026-07-31": ("repeated_name", ["2026-07-31", "2026-08-02"]),
        "2026-08-02": ("repeated_name", ["2026-07-31", "2026-08-02"])}


def test_a_comparative_fact_binds_no_end_and_is_counted_as_unbound():
    result = fiscal_identity.explain_identities([anchor(end_date="2025-08-03")])
    assert (result["ends"], result["unbound_rows"]) == ({}, 1)


def test_exceeding_the_row_cap_withholds_every_seen_end_as_row_cap(monkeypatch):
    monkeypatch.setattr(fiscal_identity, "MAX_IDENTITY_ROWS", 2)
    result = fiscal_identity.explain_identities([anchor(), anchor(), anchor(fy=2027)])
    assert (result["row_cap_exceeded"], result["ends"]["2026-08-02"]["rule"]) == (True, "row_cap")


ROW_SETS = [
    [anchor()],
    [anchor(), anchor(end_date="2025-08-03")],
    [anchor(), anchor(accession="0001397187-26-000128", fy=2027)],
    [anchor(), anchor("2026-07-31", accession="0001397187-26-000129")],
    [anchor("2025-09-30", year=2025, focus="FY", form="10-K"),
     anchor("2026-12-31", year=2026, focus="FY", form="10-K", accession="second")],
    [anchor(accession="0001397187-26-000128", form="10-Q/A"), anchor(), anchor()],
    [anchor(), anchor("2026-05-03", focus="Q1", accession="q1"),
     anchor("2026-02-01", year=2025, focus="FY", form="10-K", accession="k"),
     anchor("2026-05-03", focus="Q1", accession="q1a", fy=None)],
]


@pytest.mark.parametrize("rows", ROW_SETS)
def test_the_proven_ends_are_exactly_the_resolved_identities(rows):
    ends = explained(rows)
    proven = {end: entry["identity"] for end, entry in ends.items() if entry["status"] == "proven"}
    assert proven == fiscal_identity.resolve_identities(rows)


@pytest.mark.parametrize("rows", ROW_SETS)
def test_the_explanation_survives_json(rows):
    result = fiscal_identity.explain_identities(rows)
    assert json.loads(json.dumps(result)) == result

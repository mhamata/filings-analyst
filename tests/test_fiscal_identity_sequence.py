"""A proven fiscal name that contradicts the issuer's own naming sequence is withheld.

The ends and names below are the issuers' own (local corpus, read 2026-10-15),
so the fixtures pin real 52/53-week, 12/16-week and calendar-change shapes.
"""
import json

import pytest

from fa import fiscal_identity


def own(end, year, focus, *, cik=1137789, accession=None):
    """One own-period identity row: a 10-K for FY, a 10-Q otherwise."""
    form = "10-K" if focus == "FY" else "10-Q"
    accession = accession or f"{cik}-{end}"
    return {"cik": cik, "filing_cik": cik, "accession": accession, "filing_accession": accession,
            "end_date": end, "report_date": end, "form": form, "filing_form": form,
            "fy": year, "fp": focus}


def names(identities):
    return {end: (f"FY{i['fiscal_year']}" if i["period_kind"] == "annual"
                  else f"Q{i['fiscal_quarter']} {i['fiscal_year']}")
            for end, i in identities.items()}


# Seagate (STX): a 52/53-week year ending near June 30. Its 10-K for the year
# ended 2025-06-27 (0001137789-25-000157) carries fy=2027 on every fact.
STX = [own("2023-06-30", 2023, "FY"), own("2023-09-29", 2024, "Q1"), own("2023-12-29", 2024, "Q2"),
       own("2024-03-29", 2024, "Q3"), own("2024-06-28", 2024, "FY"), own("2024-09-27", 2025, "Q1"),
       own("2024-12-27", 2025, "Q2"), own("2025-03-28", 2025, "Q3"), own("2025-06-27", 2027, "FY"),
       own("2025-10-03", 2026, "Q1"), own("2026-01-02", 2026, "Q2"), own("2026-04-03", 2026, "Q3"),
       own("2026-07-03", 2026, "FY")]


def test_a_year_end_named_out_of_the_issuers_sequence_is_withheld():
    identities = fiscal_identity.resolve_identities(STX)
    assert "2025-06-27" not in identities
    assert fiscal_identity.label("annual", "2025-06-27", identities) == "Year ended 2025-06-27"


def test_withholding_one_name_leaves_every_consistent_neighbour_proven():
    assert names(fiscal_identity.resolve_identities(STX)) == {
        "2023-06-30": "FY2023", "2023-09-29": "Q1 2024", "2023-12-29": "Q2 2024", "2024-03-29": "Q3 2024",
        "2024-06-28": "FY2024", "2024-09-27": "Q1 2025", "2024-12-27": "Q2 2025", "2025-03-28": "Q3 2025",
        "2025-10-03": "Q1 2026", "2026-01-02": "Q2 2026", "2026-04-03": "Q3 2026", "2026-07-03": "FY2026"}


def test_the_explanation_names_the_rule_the_majority_and_the_sequence_it_implies():
    entry = fiscal_identity.explain_identities(STX)["ends"]["2025-06-27"]
    assert entry == {"status": "withheld", "rule": "out_of_sequence",
                     "name": {"fiscal_year": 2027, "fiscal_quarter": 4, "period_kind": "annual"},
                     "proven_ends": 13, "agreeing_ends": 12, "majority": True,
                     "sequence_name": {"fiscal_year": 2025, "fiscal_quarter": 4},
                     "accessions": ["1137789-2025-06-27"]}


@pytest.mark.parametrize("rows", [
    # Kroger: fiscal years named by the calendar year they start in, a
    # 16-week first quarter and 12-week others, a 53-week year (2024-02-03).
    [own("2023-01-28", 2022, "FY", cik=56873), own("2023-05-20", 2023, "Q1", cik=56873),
     own("2023-08-12", 2023, "Q2", cik=56873), own("2023-11-04", 2023, "Q3", cik=56873),
     own("2024-02-03", 2023, "FY", cik=56873), own("2024-05-25", 2024, "Q1", cik=56873),
     own("2024-08-17", 2024, "Q2", cik=56873), own("2024-11-09", 2024, "Q3", cik=56873)],
    # Domino's: 12-week quarters and a 16/17-week fourth quarter ending
    # around the turn of the year.
    [own("2022-09-11", 2022, "Q3", cik=1286681), own("2023-01-01", 2022, "FY", cik=1286681),
     own("2023-03-26", 2023, "Q1", cik=1286681), own("2023-06-18", 2023, "Q2", cik=1286681),
     own("2023-09-10", 2023, "Q3", cik=1286681), own("2023-12-31", 2023, "FY", cik=1286681),
     own("2024-03-24", 2024, "Q1", cik=1286681)],
    # NVIDIA: a late-January year named by the calendar year it ends in.
    [own("2025-01-26", 2025, "FY", cik=1045810), own("2025-04-27", 2026, "Q1", cik=1045810),
     own("2025-07-27", 2026, "Q2", cik=1045810), own("2025-10-26", 2026, "Q3", cik=1045810),
     own("2026-01-25", 2026, "FY", cik=1045810), own("2026-04-26", 2027, "Q1", cik=1045810)],
    # A calendar-year filer with a gap of three missing filings.
    [own("2023-03-31", 2023, "Q1", cik=7), own("2023-06-30", 2023, "Q2", cik=7),
     own("2024-03-31", 2024, "Q1", cik=7), own("2024-12-31", 2024, "FY", cik=7)],
    [own("2026-08-02", 2026, "Q2", cik=1397187)],
])
def test_a_consistent_sequence_keeps_every_name(rows):
    assert len(fiscal_identity.resolve_identities(rows)) == len(rows)


# Ferguson (FERG) moved from a July fiscal year to the calendar year. Its old
# Q1 2026 ended 2025-10-31; its new Q1 2026 ended 2026-03-31.
FERG = [own("2024-07-31", 2024, "FY", cik=2011641), own("2024-10-31", 2025, "Q1", cik=2011641),
        own("2025-01-31", 2025, "Q2", cik=2011641), own("2025-04-30", 2025, "Q3", cik=2011641),
        own("2025-07-31", 2025, "FY", cik=2011641), own("2025-10-31", 2026, "Q1", cik=2011641),
        own("2026-03-31", 2026, "Q1", cik=2011641), own("2026-06-30", 2026, "Q2", cik=2011641)]


def test_a_fiscal_calendar_change_never_leaves_a_wrong_name_proven():
    """The names alone cannot tell the change from an error: the repeated
    Q1 2026 stays withheld, the new calendar's Q2 2026 (a minority) is
    withheld rather than shown, and the old calendar keeps its names."""
    explained = fiscal_identity.explain_identities(FERG)["ends"]
    assert {end: entry.get("rule", entry["status"]) for end, entry in explained.items()} == {
        "2024-07-31": "proven", "2024-10-31": "proven", "2025-01-31": "proven", "2025-04-30": "proven",
        "2025-07-31": "proven", "2025-10-31": "repeated_name", "2026-03-31": "repeated_name",
        "2026-06-30": "out_of_sequence"}


def test_two_names_that_disagree_with_no_majority_are_both_withheld():
    rows = [own("2025-09-30", 2025, "FY", cik=9), own("2026-12-31", 2026, "FY", cik=9)]
    explained = fiscal_identity.explain_identities(rows)["ends"]
    assert fiscal_identity.resolve_identities(rows) == {}
    assert {(e["rule"], e["majority"], e["sequence_name"]) for e in explained.values()} == {
        ("out_of_sequence", False, None)}


def test_an_even_split_withholds_every_name_of_that_issuer():
    rows = [own("2024-03-31", 2024, "Q1", cik=9), own("2024-06-30", 2024, "Q2", cik=9),
            own("2024-09-30", 2023, "Q3", cik=9), own("2024-12-31", 2023, "FY", cik=9)]
    assert fiscal_identity.resolve_identities(rows) == {}


def test_a_run_of_wrong_names_at_the_start_of_the_history_is_withheld():
    # CrowdStrike's 10-Qs for July and October 2021 carry fy=2021; its fiscal
    # 2022 ended 2022-01-31.
    rows = [own("2021-07-31", 2021, "Q2", cik=1535527), own("2021-10-31", 2021, "Q3", cik=1535527),
            own("2022-01-31", 2022, "FY", cik=1535527), own("2022-04-30", 2023, "Q1", cik=1535527),
            own("2022-07-31", 2023, "Q2", cik=1535527), own("2022-10-31", 2023, "Q3", cik=1535527)]
    assert list(fiscal_identity.resolve_identities(rows)) == [
        "2022-01-31", "2022-04-30", "2022-07-31", "2022-10-31"]


def test_names_already_withheld_as_repeated_do_not_vote():
    # PPL's 10-Qs from 2023-03-31 to 2024-09-30 all say Q3 2022 and its 10-Ks
    # for 2022-2024 all say FY2021. Those repeats are withheld; they must not
    # outvote the consistent names that remain.
    repeats = [own(end, 2022, "Q3", cik=922224) for end in
               ("2022-09-30", "2023-03-31", "2023-06-30", "2023-09-30", "2024-03-31")]
    repeats += [own(end, 2021, "FY", cik=922224) for end in ("2021-12-31", "2022-12-31", "2023-12-31")]
    consistent = [own("2022-03-31", 2022, "Q1", cik=922224), own("2022-06-30", 2022, "Q2", cik=922224),
                  own("2025-03-31", 2025, "Q1", cik=922224), own("2025-06-30", 2025, "Q2", cik=922224),
                  own("2025-09-30", 2025, "Q3", cik=922224)]
    assert list(fiscal_identity.resolve_identities(repeats + consistent)) == [
        "2022-03-31", "2022-06-30", "2025-03-31", "2025-06-30", "2025-09-30"]


def test_each_issuer_is_judged_against_its_own_names_only():
    kroger = [own("2024-02-03", 2023, "FY", cik=56873), own("2024-05-25", 2024, "Q1", cik=56873)]
    nvidia = [own("2025-01-26", 2025, "FY", cik=1045810), own("2025-04-27", 2026, "Q1", cik=1045810)]
    assert len(fiscal_identity.resolve_identities(kroger + nvidia)) == 4


def test_the_withheld_explanation_survives_json():
    result = fiscal_identity.explain_identities(STX + FERG)
    assert json.loads(json.dumps(result)) == result

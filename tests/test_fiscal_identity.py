"""Fiscal names bind to the issuer's own filing end, never a comparative."""
from datetime import date
import json
from types import SimpleNamespace

import pytest

from fa import fiscal_identity


def anchor(end="2026-08-02", *, year=2026, focus="Q2", form="10-Q",
           accession="0001397187-26-000127", cik=1397187, **changes):
    return {"cik": cik, "filing_cik": cik, "accession": accession,
            "filing_accession": accession, "end_date": end, "report_date": end,
            "form": form, "filing_form": form, "fy": year, "fp": focus, **changes}


@pytest.mark.parametrize("row,kind,expected", [
    (anchor(), "quarter", "Q2 2026"),
    (anchor("2026-02-01", year=2025, focus="FY", form="10-K"), "annual", "FY2025"),
    (anchor("2026-01-25", year=2026, focus="FY", form="10-K", cik=1045810), "annual", "FY2026"),
    (anchor("2026-07-26", year=2027, cik=1045810), "quarter", "Q2 2027"),
    (anchor("2026-06-27", year=2026, focus="Q3", cik=320193), "quarter", "Q3 2026"),
    (anchor("2026-06-30", year=2026, focus="FY", form="10-K", cik=789019,
            accession="0001193125-26-323660"), "annual", "FY2026"),
])
def test_labels_follow_each_issuers_proven_focus_including_filing_agent_accessions(row, kind, expected):
    assert fiscal_identity.label(kind, row["end_date"], fiscal_identity.resolve_identities([row])) == expected


def test_later_filings_comparative_metadata_does_not_rename_the_prior_quarter():
    rows = [anchor(), anchor(end_date="2025-08-03"),
            anchor("2025-08-03", year=2025, accession="0001397187-25-000039")]
    assert fiscal_identity.label("quarter", "2025-08-03", fiscal_identity.resolve_identities(rows)) == "Q2 2025"


def test_a_comparative_without_its_own_filing_identity_has_only_an_exact_date_label():
    identities = fiscal_identity.resolve_identities([anchor(end_date="2025-08-03")])
    assert fiscal_identity.label("quarter", "2025-08-03", identities) == "Quarter ended 2025-08-03"


@pytest.mark.parametrize("changes", [
    {"cik": 320193}, {"filing_cik": 320193}, {"cik": True},
    {"filing_accession": "0001397187-25-000039"}, {"accession": None},
    {"report_date": None}, {"report_date": "2026-08-03"},
    {"end_date": "2026-8-2"}, {"end_date": "2026-02-30"},
    {"fy": None}, {"fy": True}, {"fy": "2026"}, {"fy": 2300},
    {"fp": None}, {"fp": "Q4"}, {"fp": "FY"},
    {"form": "10-K"}, {"form": "8-K"}, {"filing_form": "8-K"},
])
def test_unbound_or_incompatible_metadata_cannot_supply_a_fiscal_name(changes):
    assert fiscal_identity.resolve_identities([{**anchor(), **changes}]) == {}


@pytest.mark.parametrize("change", [
    {"fy": 2027}, {"fp": "Q1"}, {"fy": None}, {"form": "10-K"},
    {"form": "10-K/A", "filing_form": "10-K/A", "fp": "FY"},
])
@pytest.mark.parametrize("reverse", [False, True])
def test_conflicting_amendment_or_invalid_own_period_metadata_withholds_the_name(change, reverse):
    rows = [anchor(), anchor(accession="0001397187-26-000128", **change)]
    assert fiscal_identity.resolve_identities(list(reversed(rows)) if reverse else rows) == {}


def test_agreeing_amendments_retain_sorted_exact_source_accessions():
    rows = [anchor(accession="0001397187-26-000128", form="10-Q/A"), anchor(), anchor()]
    assert fiscal_identity.resolve_identities(rows)["2026-08-02"]["accessions"] == [
        "0001397187-26-000127", "0001397187-26-000128"]


def test_duplicate_fiscal_names_at_distinct_exact_ends_are_both_withheld():
    rows = [anchor(), anchor("2026-07-31", accession="0001397187-26-000129")]
    assert fiscal_identity.resolve_identities(rows) == {}


def test_a_fiscal_calendar_change_seen_only_through_two_names_withholds_both():
    # Until 2026-10-15 (S4.7) this test required both names to stay proven.
    # The sequence rule now withholds a name that contradicts the issuer's
    # other names: FY2025 -> FY2026 advances one year across five quarters, and
    # two names cannot show which one (or whether a calendar change) explains
    # it, so both show exact-date labels. A change with more history keeps the
    # majority calendar's names (tests/test_fiscal_identity_sequence.py).
    rows = [anchor("2025-09-30", year=2025, focus="FY", form="10-K"),
            anchor("2026-12-31", year=2026, focus="FY", form="10-K", accession="second")]
    assert fiscal_identity.resolve_identities(rows) == {}


def test_an_annual_anchor_can_name_a_separately_qualified_fourth_quarter():
    identities = fiscal_identity.resolve_identities([anchor("2026-02-01", year=2025, focus="FY", form="10-K")])
    assert fiscal_identity.label("quarter", "2026-02-01", identities) == "Q4 2025"


def test_a_quarter_anchor_does_not_assert_an_annual_period():
    assert fiscal_identity.label("annual", "2026-08-02", fiscal_identity.resolve_identities([anchor()])) == "Year ended 2026-08-02"


def test_resolved_identity_survives_json_without_date_or_set_objects():
    rows = [anchor(end_date=date(2026, 8, 2), report_date=date(2026, 8, 2))]
    identities = fiscal_identity.resolve_identities(rows)
    assert json.loads(json.dumps(identities)) == identities


def test_a_capped_read_does_not_hide_a_conflict_beyond_the_limit(monkeypatch):
    monkeypatch.setattr(fiscal_identity, "MAX_IDENTITY_ROWS", 2)
    assert fiscal_identity.resolve_identities([anchor(), anchor(), anchor(fy=2027)]) == {}


class Connection:
    def __init__(self, rows):
        self.rows = rows
        self.calls = []

    def cursor(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, sql, params):
        self.calls.append((sql, params))
        self.columns = list(anchor())
        self.description = [SimpleNamespace(name=key) for key in self.columns]

    def fetchall(self):
        return [tuple(row[key] for key in self.columns) for row in self.rows]


def test_loading_uses_the_same_pure_source_validation():
    conn = Connection([anchor(), anchor(end_date="2025-08-03")])
    assert fiscal_identity.load_identities(conn, 1397187) == fiscal_identity.resolve_identities([anchor()])


def test_loading_bounds_distinct_metadata_and_joins_both_source_identifiers():
    conn = Connection([])
    cutoff = date(2026, 8, 2)
    fiscal_identity.load_identities(conn, 1397187, end_before=cutoff)
    sql, params = conn.calls[0]
    assert ("select distinct" in sql and "fi.accession = f.accession and fi.cik = f.cik" in sql
            and "f.end_date = fi.report_date" in sql and "fi.report_date <= %s" in sql
            and "limit %s" in sql and "f.val" not in sql
            and params == [1397187, cutoff, fiscal_identity.MAX_IDENTITY_ROWS + 1])

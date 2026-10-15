"""Live statement labels use filing identity without changing selected facts."""
from datetime import date

import pytest

from fa import fiscal_identity, statements


def source_identity(end, year, quarter):
    form, focus = ("10-K", "FY") if quarter == 4 else ("10-Q", f"Q{quarter}")
    accession = f"source-{end}"
    return {"cik": 1397187, "filing_cik": 1397187, "accession": accession,
            "filing_accession": accession, "end_date": end, "report_date": end,
            "form": form, "filing_form": form, "fy": year, "fp": focus}


def row(end, value, *, start=None, concept="Revenues"):
    return {"concept": concept, "unit": "USD", "val": value,
            "start_date": date.fromisoformat(start) if start else None,
            "end_date": date.fromisoformat(end), "form": "10-Q", "frame": None,
            "filed": date(2026, 9, 3), "accession": "0001397187-26-000127"}


@pytest.mark.parametrize("statement,concept", [("income", "Revenues"),
    ("cash_flow", "NetCashProvidedByUsedInOperatingActivities"), ("balance", "Assets")])
def test_current_and_comparative_cells_keep_their_own_fiscal_names(statement, concept):
    instant = statement == "balance"
    rows = [row("2025-08-03", 2200000000, start=None if instant else "2025-05-05", concept=concept),
            row("2026-08-02", 2415631000, start=None if instant else "2026-05-04", concept=concept)]
    identities = fiscal_identity.resolve_identities([
        source_identity("2025-08-03", 2025, 2), source_identity("2026-08-02", 2026, 2)])
    table = statements.build_from_rows(rows, statement, year_end_month=1, fiscal_identities=identities)
    assert [(period["key"], period["label"], period["start"]) for period in table["periods"]] == [
        ("Q:2025-08-03", "Q2 2025", None if instant else "2025-05-05"),
        ("Q:2026-08-02", "Q2 2026", None if instant else "2026-05-04")]


def test_missing_live_identity_preserves_the_amount_and_exact_date_without_guessing_year():
    table = statements.build_from_rows([row("2026-08-02", 2415631000, start="2026-05-04")],
                                       "income", year_end_month=1, fiscal_identities={})
    period, revenue = table["periods"][0], table["lines"][0]
    assert (period["label"], revenue["cells"][period["key"]]["value"]) == (
        "Quarter ended 2026-08-02", 2415631000)


def test_omitted_identity_map_keeps_the_explicit_legacy_fixture_convention():
    table = statements.build_from_rows([row("2026-08-02", 1, start="2026-05-04")],
                                       "income", year_end_month=1)
    assert table["periods"][0]["label"] == "Q2 2027" and table["fiscal_identities"] is None


def test_source_identity_changes_only_labels_and_not_fourth_quarter_arithmetic():
    rows = [row("2025-05-04", 10, start="2025-02-03"),
            row("2025-08-03", 25, start="2025-05-05"),
            row("2025-11-02", 42, start="2025-08-04"),
            row("2026-02-01", 140, start="2025-02-03")]
    identities = fiscal_identity.resolve_identities([source_identity(end, 2025, quarter)
        for end, quarter in [("2025-05-04", 1), ("2025-08-03", 2), ("2025-11-02", 3), ("2026-02-01", 4)]])
    legacy = statements.build_from_rows(rows, "income", year_end_month=1)
    resolved = statements.build_from_rows(rows, "income", year_end_month=1, fiscal_identities=identities)
    assert (resolved["lines"] == legacy["lines"] and resolved["flags"] == legacy["flags"]
            and resolved["lines"][0]["cells"]["Q:2026-02-01"]["value"] == 63
            and [p["label"] for p in resolved["periods"]] == ["Q1 2025", "Q2 2025", "Q3 2025", "Q4 2025", "FY2025"])


def test_annual_identity_does_not_create_a_quarter_without_a_valid_duration_partition():
    identities = fiscal_identity.resolve_identities([source_identity("2026-02-01", 2025, 4)])
    table = statements.build_from_rows([row("2026-02-01", 140, start="2025-02-03")],
                                       "income", fiscal_identities=identities)
    assert [(p["kind"], p["label"]) for p in table["periods"]] == [("annual", "FY2025")]


def test_annual_balances_follow_verified_historical_ends_not_the_year_end_month():
    # The ends close December years although year_end_month says September:
    # only the proven annual identities promote an instant to the annual spine.
    ends = ["2025-12-31", "2026-12-31"]
    identities = fiscal_identity.resolve_identities([source_identity(ends[0], 2025, 4),
                                                    source_identity(ends[1], 2026, 4)])
    table = statements.build_from_rows([row(end, 100, concept="Assets") for end in ends],
                                       "balance", year_end_month=9, fiscal_identities=identities)
    assert [(p["end"], p["label"], p["start"]) for p in table["periods"] if p["kind"] == "annual"] == [
        ("2025-12-31", "FY2025", None), ("2026-12-31", "FY2026", None)]


def test_a_calendar_change_seen_only_through_two_names_promotes_no_annual_balance():
    # Until 2026-10-15 (S4.7) the pair below was the calendar-change case of the
    # test above and both ends became FY columns. FY2025 (2025-09-30) -> FY2026
    # (2026-12-31) advances one year over five quarters; two names cannot show
    # which one is wrong, so the sequence rule withholds both
    # (fiscal_identity._sequence_conflicts) and the balances keep exact dates.
    ends = ["2025-09-30", "2026-12-31"]
    identities = fiscal_identity.resolve_identities([source_identity(ends[0], 2025, 4),
                                                    source_identity(ends[1], 2026, 4)])
    table = statements.build_from_rows([row(end, 100, concept="Assets") for end in ends],
                                       "balance", year_end_month=9, fiscal_identities=identities)
    assert [(p["kind"], p["label"]) for p in table["periods"]] == [
        ("quarter", "Quarter ended 2025-09-30"), ("quarter", "Quarter ended 2026-12-31")]


def test_unverified_instants_are_not_promoted_to_an_annual_spine_by_month_geometry():
    table = statements.build_from_rows([row("2026-02-01", 100, concept="Assets")],
                                       "balance", year_end_month=1, fiscal_identities={})
    assert [(p["kind"], p["label"]) for p in table["periods"]] == [("quarter", "Quarter ended 2026-02-01")]


def test_distinct_ends_with_duplicate_fiscal_names_keep_distinct_date_keys_and_labels():
    identities = fiscal_identity.resolve_identities([source_identity("2026-08-02", 2026, 2),
                                                    source_identity("2026-07-31", 2026, 2)])
    table = statements.build_from_rows([row(end, 100, concept="Assets")
        for end in ["2026-07-31", "2026-08-02"]], "balance", fiscal_identities=identities)
    assert len({p["key"] for p in table["periods"]}) == len({p["label"] for p in table["periods"]}) == 2


def test_live_builder_loads_one_shared_identity_snapshot_even_when_it_is_empty(monkeypatch):
    calls = []
    cutoff = date(2026, 8, 2)
    monkeypatch.setattr(statements, "fetch_rows", lambda *args, **kwargs: [
        row("2026-08-02", 2415631000, start="2026-05-04")])
    def load(conn, cik, *, end_before):
        calls.append((conn, cik, end_before))
        return {}
    monkeypatch.setattr(fiscal_identity, "load_identities", load)
    tables = statements.build_statements("connection", 1397187, ["income", "balance", "cash_flow"],
                                         end_before=cutoff, year_end_month=1)
    assert (calls == [("connection", 1397187, cutoff)]
            and all(table["fiscal_identities"] == {} for table in tables.values())
            and tables["income"]["periods"][0]["label"] == "Quarter ended 2026-08-02")

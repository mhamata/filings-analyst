"""Issuer fiscal names are evidence, not an ending-calendar-year estimate."""
from datetime import date

import pytest

from fa import graph


def identity(year, quarter, kind="quarter"):
    return {"fiscal_year": year, "fiscal_quarter": quarter, "period_kind": kind,
            "accessions": ["source"], "basis": "sec_own_period_focus"}


LULU = {"2026-08-02": identity(2026, 2), "2026-02-01": identity(2025, 4, "annual"),
        "2025-08-03": identity(2025, 2)}
NVDA = {"2026-07-26": identity(2027, 2)}


def scope(year=2026, quarter=2, identities=LULU):
    return {"tickers": ["LULU"], "ciks": [1397187], "fiscal_year": year,
            "fiscal_year_is_fiscal": True, "fiscal_year_end_months": {"LULU": 1},
            "fiscal_identities": {"LULU": identities},
            "fiscal_quarter": {"year": year, "quarter": quarter, "fiscal_year_end_month": 1}}


def fact(end="2026-08-02", identities=LULU):
    return {"ticker": "LULU", "end": end, "start": "2026-05-04", "frame": "CY2026Q2",
            "fiscal_year_end_month": 1, "fiscal_identities": identities}


def test_lulu_quarter_query_selects_its_reported_fiscal_year():
    assert [result["end"] for result in graph._scope_fact_results(
        [fact(), fact("2025-08-03")], scope())] == ["2026-08-02"]


def test_an_ending_year_guess_cannot_select_lulus_quarter():
    assert graph._scope_fact_results([fact()], scope(year=2027)) == []


def test_absent_fiscal_metadata_does_not_fall_back_to_calendar_geometry():
    assert graph._scope_fact_results([fact(identities={})], scope(identities={})) == []


def test_an_exact_end_remains_available_without_fiscal_metadata():
    assert graph._fact_satisfies_question(fact(identities={}), {"period_end": "2026-08-02"})


def test_an_annual_fiscal_query_uses_the_filers_year():
    annual = {**fact("2026-02-01"), "start": "2025-02-03"}
    analysis = {**scope(year=2025), "fiscal_quarter": None}
    assert graph._scope_fact_results([annual], analysis)[0]["period_label"] == "FY2025"


@pytest.mark.parametrize("sentence", ["Revenue in Q2 2027", "Revenue in Q2 FY2027 ended 2026-08-02"])
def test_a_wrong_fiscal_label_does_not_pass_even_with_an_exact_date(sentence):
    assert not graph._period_mentioned(sentence, fact())


def test_the_reported_quarter_label_verifies_without_a_calendar_guess():
    assert graph._period_mentioned("Revenue in Q2 FY2026", fact())


def test_nvidia_keeps_its_different_january_year_naming():
    assert graph._date_quarters({"2026-07-26"}, 1, NVDA) == {(2027, 2)}


def test_narrative_date_evidence_rejects_lulus_wrong_year():
    block = {"period_end": "2026-08-02", "form": "10-Q", "fiscal_year_end_month": 1,
             "fiscal_identities": LULU}
    assert not graph._block_matches_named_period("Revenue in Q2 FY2027", "August 2, 2026", block)


def test_narrative_date_evidence_accepts_lulus_reported_year():
    block = {"period_end": "2026-08-02", "form": "10-Q", "fiscal_year_end_month": 1,
             "fiscal_identities": LULU}
    assert graph._block_matches_named_period("Revenue in Q2 FY2026", "August 2, 2026", block)


def test_table_columns_use_their_own_comparative_identity():
    block = {"period_end": "2026-08-02", "fiscal_year_end_month": 1, "fiscal_identities": LULU}
    assert graph._table_cell_period_ok("Revenue in Q2 FY2025", {"date": "2025-08-03"}, block)


def test_fiscal_filing_scope_uses_exact_period_ends():
    clause, params = graph._fiscal_year_filter(scope(), [1397187], 2026)
    assert ("f.report_date = any(%s)" in clause, params) == (True, [1397187, [date(2026, 8, 2)]])


def test_missing_fiscal_identity_yields_no_filing_scope():
    assert graph._fiscal_year_filter(scope(identities={}), [1397187], 2026) == ("false", [])


def test_reported_nvidia_quarter_is_not_refused_for_its_future_calendar_year():
    assert not graph._question_requests_future_period("NVDA Q2 FY2027", {"NVDA": 1}, {"NVDA": NVDA})


@pytest.mark.parametrize("months", [{}, {"LULU": 12}, {"LULU": 1}])
def test_issuer_quarter_routing_uses_source_metadata_independent_of_configured_month(monkeypatch, months):
    class Model:
        def with_structured_output(self, output):
            return self

        def invoke(self, messages):
            return graph.Analysis(tickers=["LULU"], route="numeric", metric="revenue", latest=False)

    monkeypatch.setattr(graph, "_ingested_companies", lambda: {"LULU": (1397187, "lululemon athletica inc.")})
    monkeypatch.setattr(graph, "_fiscal_year_end_months", lambda: months)
    monkeypatch.setattr(graph, "_company_fiscal_identities", lambda companies: {"LULU": LULU})
    monkeypatch.setattr(graph, "_model", lambda fast=False: Model())
    result = graph.analyze({"standalone_question": "What was LULU revenue in Q2 FY2026?"})["analysis"]
    assert (result["fiscal_quarter"]["year"], result["fiscal_quarter"]["quarter"], result["calendar_frame"]) == (2026, 2, None)


def test_explicit_calendar_quarters_remain_calendar_scoped():
    assert graph._period_mentioned("calendar Q2 2026 revenue", fact())


def test_a_wrong_fiscal_year_does_not_pass_the_analysis_date_alias():
    assert not graph._analysis_period_mentioned("Revenue in Q2 FY2027 ended 2026-08-02", {**fact(), "period_label": "Q2 2026"})


def test_a_wrong_annual_name_does_not_pass_an_analysis_date_alias():
    annual = {**fact("2026-02-01"), "period_label": "FY2025"}
    assert not graph._analysis_period_mentioned("Revenue in FY2026 ended 2026-02-01", annual)


@pytest.mark.parametrize("identities", [LULU, {}])
def test_a_narrative_date_does_not_excuse_a_wrong_fiscal_name(identities):
    block = {"period_end": "2026-08-02", "fiscal_identities": identities}
    assert not graph._block_matches_named_period(
        "Revenue in Q2 FY2027 ended August 2, 2026", "August 2, 2026", block)


def test_a_table_date_does_not_excuse_a_wrong_fiscal_name():
    assert not graph._table_cell_period_ok(
        "Revenue in Q2 FY2027 ended August 2, 2026", {"date": "2026-08-02"}, {"fiscal_identities": LULU})


def test_an_explicit_unavailable_fiscal_year_cannot_turn_into_latest_revenue(monkeypatch):
    class Model:
        def with_structured_output(self, output):
            return self

        def invoke(self, messages):
            return graph.Analysis(tickers=["LULU"], route="numeric", metric="revenue", latest=True)

    monkeypatch.setattr(graph, "_ingested_companies", lambda: {"LULU": (1397187, "lululemon athletica inc.")})
    monkeypatch.setattr(graph, "_fiscal_year_end_months", lambda: {"LULU": 1})
    monkeypatch.setattr(graph, "_company_fiscal_identities", lambda companies: {"LULU": LULU})
    monkeypatch.setattr(graph, "_model", lambda fast=False: Model())
    result = graph.analyze({"standalone_question": "What was LULU revenue in FY2031?"})["analysis"]
    assert (result["fiscal_year"], result["latest"], graph._scope_fact_results([fact()], result)) == (2031, False, [])


def test_a_historical_report_is_bounded_by_the_verified_fiscal_end():
    assert graph._analysis_fiscal_end({**scope(year=2025), "fiscal_quarter": None}, "LULU") == date(2026, 2, 1)


def test_multiple_named_fiscal_years_keep_their_full_scope():
    requested = {**scope(year=2026), "fiscal_years": [2025, 2026], "fiscal_quarter": None}
    assert [row["end"] for row in graph._scope_fact_results([fact(), fact("2025-08-03")], requested)] == ["2026-08-02", "2025-08-03"]


def test_relative_wording_does_not_excuse_a_wrong_fiscal_label_next_to_a_date():
    assert not graph._analysis_period_mentioned(
        "Revenue in Q2 FY2027 ended August 2, 2026 rose from a year earlier", {**fact(), "period_label": "Q2 2026"})


def test_a_stale_calendar_frame_does_not_override_explicit_fiscal_scope():
    assert not graph._fact_satisfies_question(fact(), {**scope(year=2027), "calendar_frame": "CY2026Q2"})


def test_missing_fiscal_evidence_is_not_described_as_the_latest_filing():
    answer = graph._evidence_unavailable_answer({"analysis": scope(year=2031), "selected_accessions": []})
    assert "LULU Q2 FY2031" in answer and "latest" not in answer


def test_historical_changes_do_not_substitute_the_latest_pair(monkeypatch):
    monkeypatch.setattr(graph, "_resolve_filing_accessions", lambda analysis: ["historical"])
    monkeypatch.setattr(graph.deltas, "detect", lambda *args: pytest.fail("Must not compare the latest pair"))
    monkeypatch.setattr(graph, "fetch_section_blocks", lambda *args, **kwargs: [type("Block", (), {
        "n": 1, "accession": "historical", "header": "Source", "text": "Risk passage", "chunk_ids": [1], "url": "source"})()])
    monkeypatch.setattr(graph, "_entity_guarantee", lambda *args, **kwargs: ([], [], []))
    monkeypatch.setattr(graph, "_enrich_narrative_blocks", lambda blocks: blocks)
    result = graph.retrieve({"standalone_question": "What changed in LULU FY2025?", "analysis": {
        **scope(year=2025), "compare_filings": {"form": "10-K"}, "enumerate": True, "target_sections": ["1A"]}})
    assert result["selected_accessions"] == ["historical"]


def test_historical_peer_reports_keep_the_requested_scope_for_retrieval():
    analysis = {**scope(year=2025), "tickers": ["LULU", "NVDA"], "route": "analysis"}
    result = graph._peer_analysis({}, analysis)
    assert result["analysis"]["route"] == "narrative" and result["analysis"]["fiscal_year"] == 2025


def printed_period_fact():
    return {"period_label": "Q2 2026", "period_basis": "printed_header", "extracted": True,
            "end": "", "fiscal_identities": {}}


@pytest.mark.parametrize("verify", [graph._period_mentioned, graph._analysis_period_mentioned])
def test_a_source_printed_quarter_verifies_without_inventing_an_exact_date(verify):
    assert verify("Revenue in Q2 FY2026", printed_period_fact())


@pytest.mark.parametrize("sentence", ["Revenue in Q2 FY2027", "Revenue in Q2 FY2026 ended June 30, 2026"])
@pytest.mark.parametrize("verify", [graph._period_mentioned, graph._analysis_period_mentioned])
def test_a_printed_quarter_does_not_prove_a_different_year_or_an_unprinted_date(sentence, verify):
    assert not verify(sentence, printed_period_fact())


def test_printed_cumulative_headers_do_not_turn_into_single_quarters():
    assert not graph._analysis_period_mentioned("Revenue in Q2 FY2026", {
        **printed_period_fact(), "period_label": "six months to Q2 2026"})


def test_multiple_named_quarters_do_not_admit_other_quarters_in_the_same_year():
    requested = {**scope(), "fiscal_quarters": [{"year": 2025, "quarter": 2}, {"year": 2026, "quarter": 2}]}
    scoped = graph._scope_fact_results([fact(), fact("2026-02-01"), fact("2025-08-03")], requested)
    assert [row["end"] for row in scoped] == ["2026-08-02", "2025-08-03"]


def test_multiple_quarter_verification_preserves_each_requested_quarter():
    requested = {**scope(), "fiscal_quarters": [{"year": 2025, "quarter": 2}, {"year": 2026, "quarter": 2}]}
    assert not graph._fact_satisfies_question(fact("2026-02-01"), requested)

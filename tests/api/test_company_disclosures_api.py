"""Disclosure comparisons preserve the original reporting version and gaps."""
from datetime import date

import pytest
from fastapi.testclient import TestClient

from api import runtime
from api.main import create_app
from api.routes.company_disclosures import router
from api.services import company_disclosures as disclosures, documents
from api.services.disclosure_demo import disclosure_text


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("APP_MODE", "demo")
    application = create_app()
    if "/api/companies/{ticker}/disclosures" not in application.openapi()["paths"]:
        application.router.routes[0:0] = router.routes
    with TestClient(application) as client:
        yield client


def _block(text: str, **changes):
    return {"id": 101, "candidate_id": 101, "candidate_ordinal": 1,
        "ordinal": 1, "document_id": 22, "text": text, "cik": 320193,
        "accession": "0000320193-26-000020", "form": "10-Q", "filing_date": date(2026, 7, 30),
        "report_date": date(2026, 6, 27), "filename": "report.htm", "doc_type": "primary",
        "url": "https://www.sec.gov/Archives/edgar/data/320193/000032019326000020/report.htm",
        "section_label": "PI-1", **changes}


def _tables(text: str):
    return disclosures._build_tables("AAPL", "Apple Inc.", [_block(text)], False)


def _segment_text():
    return """Net sales by segment
(USD in millions)
Metric | Three Months Ended June 27, 2026 | Three Months Ended June 28, 2025
Platform | 120 | 100
Services | 80 | 60
Total net sales | 200 | 160
"""


def test_demo_tables_are_explicitly_synthetic_and_reader_sources_match(client):
    result = client.get("/api/companies/AAPL/disclosures").json()
    table = result["tables"][0]
    source = client.get(f"/api/documents/AAPL/{table['filing']['accession']}", params={"item": "DISCLOSURES"}).json()
    assert result["is_synthetic"] and table["bundle"]["is_synthetic"] and any("Products |" in block["text"] for block in source["blocks"])


def test_an_unknown_demo_company_has_no_invented_history(client):
    result = client.get("/api/companies/ZZZZ/disclosures").json()
    assert (result["tables"], result["availability"], result["is_synthetic"]) == ([], "unavailable", True)


def test_invalid_company_symbols_are_rejected(client):
    assert client.get("/api/companies/AAPL%20MSFT/disclosures").status_code == 422


def test_live_unavailability_never_substitutes_synthetic_tables(client, monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", lambda: runtime.RuntimeStatus(runtime.AppMode.LIVE, runtime.AppMode.LIVE, runtime.Availability.UNAVAILABLE, "LIVE", "unavailable", False))
    monkeypatch.setattr(disclosures, "_demo_sources", lambda ticker: pytest.fail("No synthetic fallback in live mode"))
    assert client.get("/api/companies/AAPL/disclosures").status_code == 503


def test_cells_use_their_printed_comparative_dates_not_the_filing_report_date():
    table = _tables(_segment_text())[0]
    assert [period.end for period in table.periods] == ["2026-06-27", "2025-06-28"]


def test_live_disclosures_cannot_use_the_synthetic_fiscal_calendar(monkeypatch):
    def legacy_unavailable(*args):
        pytest.fail("Live source tables must use printed dates without the legacy calendar")

    monkeypatch.setattr(disclosures.tables, "_legacy_period_label_for", legacy_unavailable)
    table = _tables(_segment_text())[0]
    assert [period.end for period in table.periods] == ["2026-06-27", "2025-06-28"]


def test_an_explicit_revenue_total_produces_source_closed_shares_and_growth():
    table = _tables(_segment_text())[0]
    cell = table.rows[0].cells[0]
    sources = {str(citation.n): citation for citation in table.bundle.citations}
    assert (cell.share.value, cell.growth.value, all(identifier in sources for citation in sources.values() for identifier in citation.inputs or [])) == (60, pytest.approx(20), True)


def test_segment_row_sums_are_never_used_as_an_invented_total():
    table = _tables(_segment_text().replace("Total net sales | 200 | 160\n", ""))[0]
    assert all(cell.share.value is None for row in table.rows for cell in row.cells)


def test_eliminations_prevent_a_revenue_mix_calculation():
    table = _tables(_segment_text() + "Intersegment eliminations | (20) | (10)\n")[0]
    assert all(cell.share.value is None for row in table.rows for cell in row.cells)


def test_native_customer_units_and_percentages_do_not_inherit_a_dollar_scale():
    table = _tables("""Key performance metrics
(USD in millions)
Metric | As of June 30, 2026 | As of June 30, 2025
Funded customers (millions) | 2.4 | 2.0
Retention (percentage) | 98% | 95%
""")[0]
    assert [(row.cells[0].value, row.cells[0].unit) for row in table.rows] == [(2_400_000, "customers"), (98, "percent")]


def test_a_per_user_dollar_row_does_not_inherit_a_million_dollar_table_scale():
    assert disclosures._unit("ARPU (in dollars)", "151", "USD in millions") == ("reported dollars", 1)


def test_an_unlabelled_percentage_or_per_share_row_does_not_inherit_currency_units():
    assert [disclosures._unit(label, "25", "USD in millions") for label in ("Annualized growth rate", "Diluted EPS", "Operating margin")] == [(None, 1)] * 3


@pytest.mark.parametrize("label", ["Diluted earnings per share", "Average revenue per user", "Revenue per customer"])
def test_a_dollar_symbol_does_not_authorize_scaling_a_per_unit_rate(label):
    assert disclosures._unit(label, "$3.20", "USD in millions, except per-share amounts") == (None, 1)


def test_a_genuine_zero_is_preserved_and_a_dash_remains_unknown():
    table = next(table for table in _tables(disclosure_text("2026-Q2")) if table.category == "operating_metrics")
    assert [(row.label, row.cells[0].value) for row in table.rows][-2:] == [("Example subscribers (millions)", 0), ("Retention (percentage)", None)]


def test_bare_currency_free_millions_remain_unavailable_as_normalized_values():
    table = _tables(_segment_text().replace("USD in millions", "in millions"))[0]
    assert all(cell.value is None and "unit" in cell.reason for row in table.rows for cell in row.cells)


def test_bare_year_headers_do_not_assume_a_fiscal_end_date():
    text = _segment_text().replace("Three Months Ended June 27, 2026", "2026").replace("Three Months Ended June 28, 2025", "2025")
    assert [period.end for period in _tables(text)[0].periods] == [None, None]


def test_invalid_printed_dates_are_not_silently_clipped_to_month_end():
    table = _tables(_segment_text().replace("June 27, 2026", "June 31, 2026"))[0]
    assert table.rows[0].cells[0].value is None


def test_unequal_durations_cannot_be_compared_as_year_over_year():
    table = _tables(_segment_text().replace("Three Months Ended June 28, 2025", "Six Months Ended June 28, 2025"))[0]
    assert table.rows[0].cells[0].growth.value is None


def test_a_zero_prior_value_keeps_growth_unavailable():
    table = _tables(_segment_text().replace("Platform | 120 | 100", "Platform | 120 | 0"))[0]
    assert table.rows[0].cells[0].growth.value is None


def test_repeated_span_headers_collapse_only_when_every_group_is_identical():
    text = """Segment net sales
(USD in millions)
Three Months Ended | Three Months Ended | Three Months Ended | Three Months Ended | Nine Months Ended | Nine Months Ended | Nine Months Ended | Nine Months Ended
June 27, 2026 | June 27, 2026 | June 28, 2025 | June 28, 2025 | June 27, 2026 | June 27, 2026 | June 28, 2025 | June 28, 2025
Americas | 120 | 100 | 320 | 300
Europe | 80 | 60 | 200 | 160
"""
    table = _tables(text)[0]
    assert (table.layout_verified, [period.months for period in table.periods]) == (True, [3, 3, 9, 9])


def test_inconsistent_row_widths_show_raw_source_instead_of_misaligned_numbers():
    text = """Key performance metrics
2025 | 2025 | 2025 | 2026 | 2026 | 2026 | % Change
Funded customers (millions) | 26.5 | 28.4 | 7%
Annualized growth | 25% | 25% | 25% | 28% | 28% | 28% | NM
"""
    table = _tables(text)[0]
    assert not table.layout_verified and "26.5 | 28.4 | 7%" in table.raw_text and all(cell.value is None for row in table.rows for cell in row.cells)


def test_a_mixed_year_and_change_header_never_relabels_growth_as_a_dated_value():
    text = """Segment results
Three Months Ended March 31,
(USD in millions) | 2026 | 2025 | Percentage Change
Platform revenue | 120 | 100 | 20%
Services revenue | 80 | 60 | 33%
"""
    table = _tables(text)[0]
    assert not table.layout_verified and all(cell.value is None for row in table.rows for cell in row.cells)


def test_an_end_of_period_membership_row_keeps_its_point_in_time_basis():
    text = _segment_text().replace("Platform | 120 | 100", "Paid memberships at end of period (millions) | 120 | 100")
    table = _tables(text)[0]
    assert table.rows[0].cells[0].period_kind == "instant"


def test_a_new_headerless_table_does_not_inherit_the_previous_table_dates():
    text = _segment_text() + "\nA separate key performance table follows.\n\nFunded customers (millions) | 2 | 1\nExample subscribers (millions) | 1 | 0.5\n"
    table = next(table for table in _tables(text) if table.rows[0].label.startswith("Funded"))
    assert all(period.end is None for period in table.periods)


def test_a_missing_middle_chunk_prevents_header_carry_across_the_gap():
    blocks = [_block(_segment_text().split("Platform |")[0], ordinal=1, id=100, candidate_id=101),
              _block("Segment revenue\nPlatform | 120 | 100\nServices | 80 | 60", ordinal=3)]
    table = disclosures._build_tables("AAPL", "Apple Inc.", blocks, False)[0]
    assert not table.layout_verified and all(cell.value is None for row in table.rows for cell in row.cells)


def test_reporting_definition_changes_block_automatic_comparisons():
    text = disclosure_text("2026-Q2").replace("We define this synthetic metric", "Starting in June 2026, we changed the reporting scope. We define this synthetic metric")
    table = next(table for table in _tables(text) if table.category == "operating_metrics")
    assert table.rows[0].definition_evidence_id and table.rows[0].cells[0].growth.value is None


def test_sources_preserve_the_exact_filing_document_and_contributing_chunks():
    table = _tables(_segment_text())[0]
    assert all(citation.accession == "0000320193-26-000020" and citation.model_extra["document_id"] == 22 and citation.model_extra["chunk_ids"] == [101] for citation in table.bundle.citations if not citation.derived)


def test_unsafe_source_urls_are_never_renderable():
    table = disclosures._build_tables("AAPL", "Apple Inc.", [_block(_segment_text(), url="javascript:alert(1)")], False)[0]
    assert table.filing.source_url is None and all(citation.source_url is None for citation in table.bundle.citations)


def test_renamed_rows_remain_in_separate_reporting_versions():
    first = _block(_segment_text())
    second = _block(_segment_text().replace("Platform", "Renamed platform"), accession="0000320193-25-000079", candidate_id=102, id=102)
    output = disclosures._build_tables("AAPL", "Apple Inc.", [first, second], False)
    assert [(table.filing.accession, table.rows[0].label) for table in output] == [(first["accession"], "Platform"), (second["accession"], "Renamed platform")]


def test_a_missing_table_does_not_claim_disclosure_was_discontinued(client, monkeypatch):
    monkeypatch.setattr(disclosures, "_demo_sources", lambda ticker: ("Apple", [_block("")], []))
    result = client.get("/api/companies/AAPL/disclosures").json()
    assert "does not establish" in result["versions"][0]["message"]

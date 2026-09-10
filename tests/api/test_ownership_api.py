"""Ownership keeps SEC table geometry and dated qualifications with the figures."""
from contextlib import contextmanager
from datetime import date, datetime, timezone
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from api import runtime
from api.routes.ownership import router
from api.schemas import Citation
from api.services import ownership

NOW = datetime(2026, 9, 7, 12, tzinfo=timezone.utc)
ACCESSION = "0000320193-26-000020"
COMPANY = {"ticker": "AAPL", "company": "Apple Inc.", "cik": 320193}
SOURCE = {"kind": "ownership", "form": "DEF 14A", "filed": date(2026, 1, 8), "accession": ACCESSION,
          "url": f"https://www.sec.gov/Archives/edgar/data/320193/{ACCESSION.replace('-', '')}/proxy.htm"}


@pytest.fixture(autouse=True)
def fresh_ownership_cache():
    ownership._live.clear()
    yield
    ownership._live.clear()


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", lambda: SimpleNamespace(effective_mode=runtime.AppMode.DEMO))
    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as client:
        yield client


def fact(value, end, start=None, concept="CommonStockDividendsPerShareCashPaid", unit="USD/shares", **changes):
    return {"val": value, "end_date": date.fromisoformat(end), "start_date": date.fromisoformat(start) if start else None,
            "concept": concept, "unit": unit, "form": "10-K", "filed": date(2026, 8, 1), "accession": ACCESSION,
            "primary_doc": "filing.htm", "frame": None, **changes}


def quarters():
    return [fact(.25, "2025-09-30", "2025-07-01"), fact(.25, "2025-12-31", "2025-10-01"),
            fact(.25, "2026-03-31", "2026-01-01"), fact(.27, "2026-06-30", "2026-04-01")]


def ownership_html(percentage="*", footnote="* Represents less than 1%.", header="Percent of Common Stock Outstanding"):
    return f'''<html><body><p>The following table is as of January 2, 2026, except as indicated.</p>
      <table><tr><td>Name of Beneficial Owner</td><td>Shares</td><td></td><td>{header}</td></tr>
      <tr><td>Vanguard (1)</td><td>1,415,826,462</td><td></td><td>9.63%</td></tr>
      <tr><td>All directors and officers as a group</td><td>9,079,765</td><td></td><td>{percentage}</td></tr></table>
      <p>{footnote} (1) Vanguard shares as of June 30, 2025. Other holder shares may be as of December 31, 2023.</p></body></html>'''.encode()


def repurchase_html(units="(in millions, except shares in thousands and per-share amounts)", currency="USD"):
    return f'''<html><body><ix:header><xbrli:unit><xbrli:measure>iso4217:{currency}</xbrli:measure></xbrli:unit></ix:header>
      <p>Share repurchase activity during the three months ended June 27, 2026 was as follows {units}.</p>
      <table><tr><td></td><td></td></tr><tr><th colspan="3">Periods</th><th colspan="3">Shares purchased</th>
      <th colspan="3">Average price paid</th><th colspan="3">Approximate Dollar Value of Shares That May Yet Be Purchased</th></tr>
      <tr><td colspan="3">Total</td><td colspan="3">79,611</td><td colspan="3"></td><td>$</td><td>138,004</td><td></td></tr></table>
      <p>(1) The program does not obligate the company to acquire shares and may be suspended.</p></body></html>'''.encode()


def parse(content, kind="ownership"):
    return ownership.extract_disclosures(content, {**SOURCE, "kind": kind, "form": "10-Q" if kind == "authorization" else "DEF 14A"}, NOW, True)


def test_demo_uses_explicit_synthetic_examples_without_sec_or_reader_destinations(client):
    body = client.get("/api/companies/aapl/ownership").json()
    assert (body["ticker"], body["is_synthetic"], len(body["holders"]),
        [(source["source_url"], source["can_read"]) for source in body["disclosures"]]) == ("AAPL", True, 3, [(None, False), (None, False)])


def test_ticker_route_rejects_a_source_url_as_a_ticker(client):
    assert client.get("/api/companies/evil%3Furl/ownership").status_code == 422


def test_live_failure_has_no_synthetic_replacement(live, monkeypatch):
    monkeypatch.setattr(ownership, "_capital", lambda _: (_ for _ in ()).throw(RuntimeError("offline")))
    monkeypatch.setattr(ownership.activity, "_company", lambda _: None)
    result = ownership.ownership_view("AAPL")
    assert (result.is_synthetic, result.availability, result.citations, result.disclosures) == (False, runtime.Availability.UNAVAILABLE, [], [])


def test_auto_mode_obeys_effective_demo_instead_of_connecting_sources(monkeypatch):
    monkeypatch.setenv("APP_MODE", "auto")
    monkeypatch.setattr(runtime, "runtime_status", lambda: SimpleNamespace(effective_mode=runtime.AppMode.DEMO))
    monkeypatch.setattr(ownership, "_live", lambda _: pytest.fail("Demo must not query live ownership"))
    assert ownership.ownership_view("AAPL").is_synthetic is True


def test_four_direct_quarters_on_one_comparative_basis_sum_to_dps():
    metrics, citations = ownership.extra_capital_facts(quarters(), COMPANY, date(2026, 6, 30))
    assert (metrics[0].value, citations[-1]["inputs"]) == (1.02, ["OC1", "OC2", "OC3", "OC4"])


@pytest.mark.parametrize("change", ["gap", "overlap", "annual", "declared", "different_basis", "derived", "bool"])
def test_incompatible_dps_quarters_are_withheld(change):
    rows = quarters()
    if change == "gap": rows[1]["start_date"] = date(2025, 10, 5)
    if change == "overlap": rows[1]["start_date"] = rows[0]["end_date"]
    if change == "annual": rows[0]["start_date"] = date(2024, 10, 1)
    if change == "declared": rows[0]["concept"] = "CommonStockDividendsPerShareDeclared"
    if change == "different_basis": rows[0]["accession"] = "0000320193-25-000001"
    if change == "derived": rows[0]["derived"] = True
    if change == "bool": rows[0]["val"] = True
    assert ownership.extra_capital_facts(rows, COMPANY, date(2026, 6, 30)) == ([], [])


def test_share_change_uses_same_reported_balance_concept_and_dates():
    rows = [fact(90, "2026-06-27", concept="CommonStockSharesOutstanding", unit="shares"),
            fact(100, "2024-06-29", concept="CommonStockSharesOutstanding", unit="shares")]
    metrics, citations = ownership.extra_capital_facts(rows, COMPANY, None)
    assert (metrics[0].value == pytest.approx(-.1), metrics[0].period_label, citations[-1]["formula"]) == (True, "2024-06-29 to 2026-06-27", "OC1 / OC2 - 1")


@pytest.mark.parametrize("concept", ["WeightedAverageNumberOfDilutedSharesOutstanding", "EntityCommonStockSharesOutstanding"])
def test_share_change_does_not_mix_cover_page_or_eps_denominators(concept):
    rows = [fact(90, "2026-06-27", concept="CommonStockSharesOutstanding", unit="shares"), fact(100, "2024-06-29", concept=concept, unit="shares")]
    assert ownership.extra_capital_facts(rows, COMPANY, None) == ([], [])


def test_share_comparison_does_not_substitute_a_different_month():
    rows = [fact(90, "2026-06-27", concept="CommonStockSharesOutstanding", unit="shares"), fact(100, "2024-03-30", concept="CommonStockSharesOutstanding", unit="shares")]
    assert ownership.extra_capital_facts(rows, COMPANY, None) == ([], [])


def test_proxy_preserves_blank_columns_and_holder_specific_dates():
    table = parse(ownership_html())[0]
    assert (table.rows[1], table.as_of_text, "December 31, 2023" in table.footnotes) == (["Vanguard (1)", "1,415,826,462", "", "9.63%"], "as of January 2, 2026", True)


def test_management_asterisk_remains_a_qualified_percentage():
    metric = ownership.management_metric(parse(ownership_html()))
    assert (metric.value, metric.display_value, metric.period_label) == (None, "<1%", "as of January 2, 2026")


@pytest.mark.parametrize("changes", [{"footnote": "* See note 1."}, {"header": "Percent of voting power"}])
def test_management_percentage_is_withheld_without_an_unambiguous_definition(changes):
    assert ownership.management_metric(parse(ownership_html(**changes))) is None


def test_repurchase_table_keeps_the_remaining_amount_in_its_original_column():
    table = parse(repurchase_html(), "authorization")[0]
    assert (table.rows[-1], table.colspans[-1], table.header_cells[0]) == (["Total", "79,611", "", "$", "138,004", ""], [3, 3, 3, 1, 1, 1], [True] * 4)


def test_remaining_authorization_is_only_the_direct_printed_remaining_total():
    metric = ownership.remaining_authorization_metric(parse(repurchase_html(), "authorization"))
    assert (metric.value, metric.period_end, metric.label) == (138_004_000_000, date(2026, 6, 27), "Approximate repurchase authorization remaining")


@pytest.mark.parametrize("change", ["unknown_units", "unknown_currency", "authorized_total", "missing_total", "multiple_totals", "crossing_column"])
def test_ambiguous_remaining_authorization_is_withheld(change):
    content = repurchase_html()
    if change == "unknown_units": content = repurchase_html(units="")
    if change == "unknown_currency": content = repurchase_html(currency="CAD")
    if change == "authorized_total": content = content.replace(b"Shares That May Yet Be Purchased", b"Total Authorization")
    if change == "missing_total": content = content.replace(b">Total<", b">April<")
    if change == "multiple_totals": content = content.replace(b"</table>", b'<tr><td colspan="3">Total</td><td colspan="3"></td><td colspan="3"></td><td colspan="3">100</td></tr></table>')
    if change == "crossing_column": content = content.replace(b'<td colspan="3"></td><td>$</td>', b'<td colspan="4">100</td><td>$</td>')
    assert ownership.remaining_authorization_metric(parse(content, "authorization")) is None


def test_source_text_is_not_executed_or_given_script_contents():
    table = parse(ownership_html().replace(b"<body>", b'<body><script>danger()</script><p style="display:none">Hidden payload</p>'))[0]
    assert "danger" not in table.context and "Hidden payload" not in table.context


def test_candidate_selection_is_bounded_to_one_latest_proxy_and_periodic_filing():
    payload = {"cik": 320193, "filings": {"recent": {"form": ["10-Q", "DEF 14A", "DEF 14A"], "accessionNumber": [ACCESSION] * 3,
               "primaryDocument": ["filing.htm", "proxy.htm", "old.htm"], "filingDate": ["2026-07-31", "2026-01-08", "2025-01-08"]}}}
    assert [item["url"].rsplit("/", 1)[1] for item in ownership.disclosure_candidates(payload, 320193)] == ["filing.htm", "proxy.htm"]


def test_candidate_source_requires_matching_issuer_identity():
    with pytest.raises(ValueError, match="identity"):
        ownership.disclosure_candidates({"cik": 789019}, 320193)


def test_candidate_paths_cannot_escape_the_sec_filing_directory():
    payload = {"cik": 320193, "filings": {"recent": {"form": ["10-Q"], "accessionNumber": [ACCESSION], "primaryDocument": ["../proxy.htm"], "filingDate": ["2026-07-31"]}}}
    assert ownership.disclosure_candidates(payload, 320193) == []


def test_capital_calculation_retains_all_filed_inputs_and_drops_unrelated_evidence(monkeypatch):
    output = SimpleNamespace(company="Apple", cik=None, is_synthetic=False,
       statements=[SimpleNamespace(statement="cash_flow", periods=[SimpleNamespace(kind="quarter", end="2026-06-27")])],
       calculations=[SimpleNamespace(key="capital_returned_ttm", end="2026-06-27", value=100, unit="USD", period_label="Q3 2026", evidence_id="D1")],
       citations=[Citation(n="D1", inputs=["F1", "D2"]), Citation(n="D2", inputs=["F2"]), Citation(n="F1", value=10), Citation(n="F2", value=90), Citation(n="UNRELATED")])
    monkeypatch.setattr(ownership.financials, "financials_view", lambda _: output)
    assert {citation["n"] for citation in ownership._capital("AAPL")[2]} == {"D1", "D2", "F1", "F2"}


def test_live_capital_context_rejects_an_accidental_synthetic_statement_response(monkeypatch):
    output = SimpleNamespace(company="Apple", cik=None, is_synthetic=True, statements=[], calculations=[], citations=[])
    monkeypatch.setattr(ownership.financials, "financials_view", lambda _: output)
    with pytest.raises(ValueError, match="Synthetic"):
        ownership._capital("AAPL")


def test_partial_disclosure_failure_retains_filed_capital_returns(live, monkeypatch):
    metric = ownership.OwnershipMetric(id="share_repurchases_ttm", label="Repurchases", value=42, unit="USD", evidence_id="F1")
    monkeypatch.setattr(ownership, "_capital", lambda _: (COMPANY, [metric], [{"n": "F1", "value": 42}], []))
    monkeypatch.setattr(ownership, "_disclosures", lambda _: (_ for _ in ()).throw(RuntimeError("unavailable")))
    result = ownership.ownership_view("AAPL")
    assert (result.availability, result.metrics[0].value, result.is_synthetic) == (runtime.Availability.DEGRADED, 42, False)


def test_a_public_sec_table_remains_available_when_the_reader_index_is_offline(monkeypatch):
    @contextmanager
    def offline():
        raise RuntimeError("Database unavailable")
        yield
    monkeypatch.setattr(ownership.documents, "_connection", offline)
    monkeypatch.setattr(ownership.activity_sources, "sec_read", lambda *_, **__: (b"{}", NOW))
    monkeypatch.setattr(ownership, "disclosure_candidates", lambda *_: [SOURCE])
    monkeypatch.setattr(ownership, "_read_disclosure", lambda source, readable: [parse(ownership_html())[0].model_copy(update={"can_read": source["accession"] in readable})])
    tables, notes = ownership._disclosures(320193)
    assert (len(tables), tables[0].can_read, "Indexed-reader" in notes[0]) == (1, False, True)

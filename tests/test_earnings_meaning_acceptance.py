"""Independent earnings-scope regressions, using local source-shaped rows only.

Original values/accessions come from the frozen Ford/GOLD diagnostics; these
small fixtures do not perform a fresh database or publisher observation.
"""
from copy import deepcopy
from datetime import date
from decimal import Decimal
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from fa import pipeline, statements
from tests.test_pipeline_dashboard import _identities


def fact(concept, amount, start, end, accession, filed, filename):
    return {"concept": concept, "val": Decimal(str(amount)), "start_date": date.fromisoformat(start),
        "end_date": date.fromisoformat(end), "accession": accession, "form": "10-Q", "filed": date.fromisoformat(filed),
        "primary_doc": filename, "frame": None, "unit": "USD", "derived": False}


def ford_rows():
    current = ("2026-01-01", "2026-03-31", "0000037996-26-000086", "2026-04-30", "f-20260331.htm")
    comparative = ("2025-01-01", "2025-03-31", "0000037996-26-000086", "2026-04-30", "f-20260331.htm")
    parent = ("2025-01-01", "2025-03-31", "0000037996-25-000147", "2025-07-31", "f-20250630.htm")
    return [fact("ProfitLoss", 2551000000, *current), fact("ProfitLoss", 473000000, *comparative),
        fact("NetIncomeLoss", 471000000, *parent), fact("Revenues", 43253000000, *current), fact("Revenues", 40659000000, *comparative)]


@pytest.fixture
def headline(monkeypatch):
    queries = []
    class Connection:
        def execute(self, sql, params=None):
            assert sql.lstrip().lower().startswith("select"), "The read-only fixture rejects writes"
            queries.append((sql, params)); return SimpleNamespace(fetchall=lambda: [])
        def close(self): pass
    monkeypatch.setattr(pipeline.db, "connect", lambda: Connection())
    monkeypatch.setattr(pipeline.fiscal_identity, "load_identities", lambda *_: _identities([date(2025,3,31), date(2026,3,31)]))
    monkeypatch.setattr(pipeline, "_margin_series", lambda *_args, **_kwargs: [])
    def run(rows, ticker="F", cik=37996):
        monkeypatch.setattr(pipeline.fiscal_identity, "load_identities", lambda *_:
            _identities([date(2025,3,31),date(2026,3,31)],quarter_offset=6 if ticker=="GOLD" else 0))
        monkeypatch.setattr(pipeline.facts, "lookup_company", lambda *_: (cik, ticker + " retained-source fixture", ticker))
        # The real SELECT reader converts PostgreSQL Decimal values to floats
        # before source snapshots or HTTP output; mirror that boundary here.
        monkeypatch.setattr(statements, "fetch_rows", lambda _connection, owner, concepts:
            [{**deepcopy(row), "val": float(row["val"])} for row in rows if row["concept"] in concepts])
        before = deepcopy(rows)
        result = pipeline.overview(ticker)
        assert rows == before
        return result
    return run


def test_ford_headline_uses_the_available_prior_consolidated_root_without_changing_current_earnings(headline):
    result = headline(ford_rows())
    assert result["net_income_b"] == 2.551
    assert result["net_income_yoy"] == pytest.approx((2551-473)/473)
    roots = result["metric_provenance"]["net_income_yoy"]["sources"]
    assert [(row["concept"], row["value"], row["accession"]) for row in roots] == [
        ("us-gaap:ProfitLoss", 2551000000, "0000037996-26-000086"),
        ("us-gaap:ProfitLoss", 473000000, "0000037996-26-000086")]


def test_missing_comparable_prior_earnings_withholds_only_the_comparison(headline):
    rows = [row for row in ford_rows() if not(row["concept"] == "ProfitLoss" and row["end_date"].year == 2025)]
    result = headline(rows)
    assert result["net_income_b"] == 2.551
    assert result["net_income_yoy"] is None
    assert result["revenue_yoy"] == pytest.approx((43253-40659)/40659)


def test_gold_parent_earnings_do_not_silently_switch_to_consolidated_earnings(headline):
    rows = []
    for year, parent, consolidated, revenue in [(2026,59487000,64037000,10350729000), (2025,-8546000,-8708000,3009125000)]:
        identity = (f"{year}-01-01",f"{year}-03-31","0001193125-26-215252","2026-05-11","gold-20260331.htm")
        rows += [fact("NetIncomeLoss",parent,*identity),fact("ProfitLoss",consolidated,*identity),fact("Revenues",revenue,*identity)]
    result = headline(rows, "GOLD",1591588)
    assert result["net_income_b"] == pytest.approx(0.059487)
    roots = result["metric_provenance"]["net_income_yoy"]["sources"]
    assert [(row["concept"],row["value"]) for row in roots] == [("us-gaap:NetIncomeLoss",59487000),("us-gaap:NetIncomeLoss",-8546000)]


@pytest.mark.parametrize("current,prior,expected", [(153030000,152795000,235000),(85381000,-17458000,102839000)])
def test_quarter_cash_remains_exact_and_retains_both_original_cumulative_inputs(current, prior, expected):
    fiscal_start = "2025-07-01" if expected == 235000 else "2024-07-01"
    end = "2026-03-31" if expected == 235000 else "2025-03-31"
    six_end = "2025-12-31" if expected == 235000 else "2024-12-31"
    rows = [fact("NetCashProvidedByUsedInOperatingActivities",current,fiscal_start,end,"0001193125-26-215252","2026-05-11","gold-20260331.htm"),
            fact("NetCashProvidedByUsedInOperatingActivities",prior,fiscal_start,six_end,"0001193125-26-041321","2026-02-06","gold-20251231.htm")]
    result = statements.canonical_series(statements.line_item("operating_cash_flow"),rows)["quarter"]
    actual = next(row for row in result if row["end_date"] == date.fromisoformat(end))
    assert actual["val"] == expected
    assert [(row["value"],row["start"],row["end"],row["accession"]) for row in actual["derivation_sources"]] == [
        (Decimal(current),fiscal_start,end,"0001193125-26-215252"),(Decimal(prior),fiscal_start,six_end,"0001193125-26-041321")]


def test_a_mixed_parent_and_consolidated_ytd_difference_cannot_become_a_usable_quarter():
    rows = [fact("ProfitLoss",90,"2025-01-01","2025-09-30","0000037996-25-000180","2025-10-30","f-20250930.htm"),
        fact("NetIncomeLoss",60,"2025-01-01","2025-06-30","0000037996-25-000147","2025-07-31","f-20250630.htm")]
    result = statements.canonical_series(statements.line_item("net_income"),rows)
    assert not any(row["end_date"] == date(2025,9,30) for row in result["quarter"])


@pytest.mark.parametrize("mismatch", [False, True])
def test_annual_earnings_subtraction_requires_all_three_quarters_to_share_its_scope(mismatch):
    annual = fact("ProfitLoss",100,"2025-01-01","2025-12-31","0000037996-26-000015","2026-02-11","f-20251231.htm")
    annual["form"] = "10-K"
    rows = [annual]
    for start,end in [("2025-01-01","2025-03-31"),("2025-04-01","2025-06-30"),("2025-07-01","2025-09-30")]:
        rows.append(fact("NetIncomeLoss" if mismatch and end.endswith("06-30") else "ProfitLoss",20,start,end,"0000037996-25-000180","2025-10-30","f-20250930.htm"))
    quarters = statements.canonical_series(statements.line_item("net_income"),rows)["quarter"]
    q4 = [row for row in quarters if row["end_date"] == date(2025,12,31)]
    assert ([row["val"] for row in q4] == []) if mismatch else ([row["val"] for row in q4] == [40])


@pytest.mark.parametrize("concept,value,expected", [
    ("NetIncomeLoss",1114000000,"parent"), ("ProfitLoss",1128000000,"consolidated"),
    ("NetIncomeLossAvailableToCommonStockholdersBasic",1116000000,"common_stockholders"),
    ("NetIncomeLoss",6628000000,"parent"), ("NetIncomeLossAvailableToCommonStockholdersBasic",6399000000,"common_stockholders"),
    ("NetIncomeLoss",21155000000,"parent"), ("NetIncomeLossAvailableToCommonStockholdersBasic",20752000000,"common_stockholders"),
    ("NetIncomeLoss",1540000000,"parent"), ("NetIncomeLossAvailableToCommonStockholdersBasic",1511000000,"common_stockholders")])
def test_representative_parent_consolidated_and_common_earnings_follow_the_concept_not_amount_order(concept,value,expected):
    from fa.earnings import earnings_metadata
    row={"concept":"us-gaap:"+concept,"value":value,"derived":False}
    assert earnings_metadata(row)=={"earnings_scope":expected,"earnings_scope_basis":"us_gaap_concept"}


@pytest.mark.parametrize("shape,expected", [("forged leaf","unknown"),("mixed children","mixed"),("unknown child","unknown"),
    ("incomplete inputs","unknown"),("cyclic inputs","unknown"),("forged aggregate label","parent")])
def test_serialized_scope_annotations_do_not_override_original_concepts_and_complete_leaf_scope(shape,expected):
    from fa.earnings import source_earnings_scope
    parent={"concept":"NetIncomeLoss","value":10,"derived":False}
    row={"concept":"NetIncomeLoss","value":20,"derived":True,"derivation_sources":[deepcopy(parent),deepcopy(parent)],
         "earnings_scope":"consolidated","earnings_scope_basis":"us_gaap_concept"}
    if shape=="forged leaf": row={"concept":"custom:NetIncomeLoss","value":20,"earnings_scope":"parent"}
    elif shape=="mixed children": row["derivation_sources"][1]["concept"]="ProfitLoss"
    elif shape=="unknown child": row["derivation_sources"][1]["concept"]="custom:UnverifiedEarnings"
    elif shape=="incomplete inputs": row["derivation_sources"]=[]
    elif shape=="cyclic inputs": row["derivation_sources"][1]=row
    assert source_earnings_scope(row)==expected


def _analysis_tables(earnings_values,scopes=None):
    ranges=[("2024-07-01","2024-09-30"),("2024-10-01","2024-12-31"),("2025-01-01","2025-03-31"),("2025-04-01","2025-06-30"),
        ("2025-07-01","2025-09-30"),("2025-10-01","2025-12-31"),("2026-01-01","2026-03-31"),("2026-04-01","2026-06-30")]
    rows=[]
    for index,((start,end),amount) in enumerate(zip(ranges,earnings_values)):
        identity=(start,end,"0000037996-26-000156","2026-07-29","f-20260630.htm")
        rows += [fact("Revenues",100+index,*identity),fact((scopes or ["NetIncomeLoss"]*8)[index],amount,*identity),
            fact("NetCashProvidedByUsedInOperatingActivities",25,*identity)]
    tables={kind:statements.build_from_rows(rows,kind,statements.Horizon(8,3),cik=37996,year_end_month=12) for kind in statements.STATEMENTS}
    statements.number_cells(tables)
    return tables


@pytest.mark.parametrize("denominator", [0,-10])
def test_financials_does_not_emit_cash_conversion_from_a_zero_or_negative_earnings_base(denominator):
    from fa import analytics
    tables=_analysis_tables([20]*7+[denominator])
    before=deepcopy(tables)
    result=analytics.analyze(tables)
    assert not any(row["key"]=="cash_conversion" and row["period_label"]=="Q2 2026" for row in result.derived)
    assert tables==before


def test_analysis_never_reintroduces_mixed_earnings_in_downstream_ttm_growth_or_acceleration_graphs():
    from fa import analytics
    tables=_analysis_tables([20,21,22,23,24,25,26,27],["NetIncomeLoss"]*5+["ProfitLoss"]+["NetIncomeLoss"]*2)
    result=analytics.analyze(tables)
    cells={cell["evidence_id"]:cell for table in tables.values() for line in table["lines"] for cell in line["cells"].values() if cell}
    derived={row["evidence_id"]:row for row in result.derived}
    def earnings_leaves(identifier):
        if identifier in cells:
            concept=cells[identifier]["concept"]
            return {concept} if concept in {"NetIncomeLoss","ProfitLoss"} else set()
        return set().union(*(earnings_leaves(child) for child in derived[identifier]["inputs"]))
    contaminated=[(row["key"],row["period_label"],row["evidence_id"]) for row in result.derived if len(earnings_leaves(row["evidence_id"]))>1]
    assert contaminated==[]


@pytest.mark.parametrize("current,prior,kind",[(10,5,"increase"),(5,10,"decrease"),(10,-5,"loss_to_profit"),
    (-5,10,"profit_to_loss"),(-5,-10,"increase"),(-10,-5,"decrease"),(0,0,"zero_base"),(10,0,"zero_base"),(5,5,"unchanged")])
def test_headline_comparison_keeps_the_original_prior_base_and_explicit_movement_meaning(headline,current,prior,kind):
    rows=ford_rows()
    rows=[row for row in rows if row["concept"]=="Revenues"]
    for year,value in [(2026,current),(2025,prior)]:
        rows.append(fact("NetIncomeLoss",value,f"{year}-01-01",f"{year}-03-31","0000037996-26-000086","2026-04-30","f-20260331.htm"))
    result=headline(rows)
    comparison=result["metric_comparisons"]["net_income"]
    assert comparison["change_kind"]==kind
    assert [(comparison[key]["value"],comparison[key]["earnings_scope"],comparison[key]["source"]["value"]) for key in ["current","prior"]]==[(current,"parent",current),(prior,"parent",prior)]
    assert comparison["change_ratio"] is None if prior==0 else comparison["change_ratio"]==pytest.approx((current-prior)/abs(prior))


def _adapt_tables(monkeypatch,tables,ticker="F",cik=37996):
    from api import runtime
    from api.services import financials
    monkeypatch.setattr(runtime,"runtime_status",lambda:SimpleNamespace(effective_mode=runtime.AppMode.LIVE,live_ready=True))
    monkeypatch.setattr(financials,"_live_tables",lambda *_args,**_kwargs:({"ticker":ticker,"company":ticker+" retained-source fixture","cik":cik},deepcopy(tables),[]))
    monkeypatch.setattr(financials.db,"connect",lambda:pytest.fail("Pure acceptance attempted a real database connection"))
    return financials.statement_snapshot(ticker)


def test_actual_metrics_adapter_retains_gold_cash_inputs_and_qualifies_its_parent_denominator(monkeypatch):
    from api.services.financial_values import FinancialValueBuilder
    pack=json.loads((Path(__file__).parents[1]/"docs/research-benchmark/GOLD-SOURCE-PACK-2026-09-08.json").read_text())
    filenames={row["accession"]:row["primary_doc"] for row in pack["filing_sources"]}
    rows=[]
    for value in pack["core_fact_rows"]:
        row={**value,"val":Decimal(value["val"]),"primary_doc":filenames[value["accession"]]}
        for key in ["start_date","end_date","filed"]:row[key]=date.fromisoformat(row[key]) if row[key] else None
        rows.append(row)
    tables={kind:statements.build_from_rows(rows,kind,statements.Horizon(8,3),cik=1591588,year_end_month=6) for kind in statements.STATEMENTS}
    data=_adapt_tables(monkeypatch,tables,"GOLD",1591588)
    builder=FinancialValueBuilder(data)
    income=builder.point("net_income","Q3 2026","quarterly")
    cash=builder.point("ocf","Q3 2026","quarterly")
    ratio=builder.point("cash_conv","Q3 2026","quarterly")
    assert (income.value,income.earnings_scope,cash.value)==(59487000,"parent",235000)
    assert ratio.value==pytest.approx(235000/59487000)
    assert ratio.earnings_scope is None and ratio.earnings_context is not None
    assert (ratio.earnings_context.scope,ratio.earnings_context.role)==("parent","denominator")
    sources=builder.sources([ratio.evidence_id])
    assert sources is not None
    source_map={str(row.n):row for row in sources}
    leaves=[source_map[identifier] for identifier in source_map[cash.evidence_id].inputs]
    assert [(row.value,row.accession,row.evidence_span["start_date"],row.period_end) for row in leaves]==[
        (153030000,"0001193125-26-215252","2025-07-01","2026-03-31"),
        (152795000,"0001193125-26-041321","2025-07-01","2025-12-31")]
    assert source_map[ratio.evidence_id].evidence_span["earnings_context"]["scope"]=="parent"


def test_actual_metrics_builder_withholds_a_mixed_scope_ttm_without_discarding_direct_quarter_values(monkeypatch):
    from api.services.financial_values import FinancialValueBuilder
    data=_adapt_tables(monkeypatch,_analysis_tables([20,21,22,23,24,25,26,27],["NetIncomeLoss"]*5+["ProfitLoss"]+["NetIncomeLoss"]*2))
    builder=FinancialValueBuilder(data)
    assert builder.point("net_income","Q2 2026","quarterly").value==27
    assert builder.point("net_income","Q2 2026","ttm").value is None
    assert builder.point("cash_conv","Q2 2026","ttm").value is None
    assert builder.point("revenue","Q2 2026","ttm").value==sum([104,105,106,107])


def api_overview(headline):
    """Exercise the real output model after the real reader's float boundary."""
    from api.schemas import OverviewOut
    output={**headline(ford_rows()), "is_synthetic": True}
    OverviewOut.model_validate(output)
    return output


def test_the_api_json_transport_keeps_native_ford_values_numeric_and_source_owned(headline):
    from api.schemas import OverviewOut
    output=OverviewOut.model_validate(api_overview(headline)).model_dump(mode="json")
    comparison=output["metric_comparisons"]["net_income"]
    assert [(observation["value"],observation["source"]["sources"][0]["value"])
            for observation in (comparison["current"],comparison["prior"])] == [(2551000000.0,2551000000.0),(473000000.0,473000000.0)]
    assert all(isinstance(observation["source"]["sources"][0]["value"],float) for observation in (comparison["current"],comparison["prior"]))


@pytest.mark.parametrize("failure", ["scalar","ratio","kind","foreign document","foreign graph ID","duplicate node","extra node","missing root","scope override","changed current source","two years old","different quarter","different fiscal year","missing period"])
def test_the_api_refuses_comparisons_whose_complete_source_identity_or_meaning_changes(headline,failure):
    from api.schemas import OverviewOut
    from pydantic import ValidationError
    output=deepcopy(api_overview(headline))
    comparison=output["metric_comparisons"]["net_income"]
    current,prior=comparison["current"],comparison["prior"]
    source=prior["source"];leaf=source["sources"][0]
    if failure=="scalar": output["net_income_b"]=2.552
    if failure=="ratio": output["net_income_yoy"]=comparison["change_ratio"]=9
    if failure=="kind": comparison["change_kind"]="decrease"
    if failure=="foreign document": source["url"]=leaf["url"]=leaf["url"].replace('/37996/','/1591588/')
    if failure=="foreign graph ID":
        leaf["id"]=leaf["id"].replace('37996','1591588');source["root_inputs"]=[leaf["id"]]
    if failure=="duplicate node": source["sources"].append(deepcopy(leaf))
    if failure=="extra node": source["sources"].append({**deepcopy(leaf),"id":"SF-37996-ffffffffffffffffffffffff"})
    if failure=="missing root": source["root_inputs"]=["SF-37996-ffffffffffffffffffffffff"]
    if failure=="scope override":
        for observation in (current,prior):
            observation["earnings_scope"]=observation["source"]["earnings_scope"]="parent"
    if failure=="changed current source":
        # The public current provenance stays as originally supplied; only the
        # comparison attempts to substitute a coherently named alternate file.
        current["source"]=deepcopy(current["source"])
        node=current["source"]["sources"][0];node["primary_doc"]="replacement.htm"
        node["url"]=node["url"].replace("f-20260331.htm","replacement.htm")
        current["source"]["url"]=node["url"]
    if failure=="two years old":
        for node in (prior,source,leaf): node["period_start"]="2024-01-01";node["period_end"]="2024-03-31"
        source["period"]="Q1 2024"
    if failure=="different quarter": source["period"]="Q2 2025"
    if failure=="different fiscal year": source["period"]="Q1 2024"
    if failure=="missing period":
        for node in (prior,source,leaf): node["period_start"]=node["period_end"]=None
    with pytest.raises(ValidationError): OverviewOut.model_validate(output)

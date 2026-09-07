"""Narrative measures retain printed units, periods and exact indexed evidence."""
from contextlib import contextmanager
from copy import deepcopy
import json
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from api import runtime
from api.disclosures_schemas import DisclosureNarrativeMetric
from api.routes.company_disclosures import router
from api.services import company_disclosures, disclosure_meta as meta, documents

SOURCES = json.loads((Path(__file__).parents[1] / "fixtures/meta_narrative_sources.json").read_text())
VERSIONS = list({row["accession"]: {key: row[key] for key in ("accession", "form", "filing_date", "report_date")} for row in SOURCES}.values())
CURRENT = next(row for row in SOURCES if row["chunk_id"] == 98231)


def build(rows=None, versions=None):
    return meta.build_metrics("META", "Meta Platforms, Inc.", versions or VERSIONS, deepcopy(SOURCES if rows is None else rows))


def changed(old, new):
    row = deepcopy(CURRENT)
    assert old in row["content"]
    row["content"] = row["content"].replace(old, new)
    return row


def test_actual_four_versions_produce_twelve_distinct_native_period_observations():
    assert [(str(m.filing.report_date), m.metric_key, m.value, m.period_basis) for m in build()] == [
        ("2026-06-30", "meta_dap", 3_600_000_000, "monthly_average"),
        ("2026-06-30", "meta_ad_impressions_yoy", 14, "quarterly_yoy"),
        ("2026-06-30", "meta_average_price_per_ad_yoy", 12, "quarterly_yoy"),
        ("2026-03-31", "meta_dap", 3_560_000_000, "monthly_average"),
        ("2026-03-31", "meta_ad_impressions_yoy", 19, "quarterly_yoy"),
        ("2026-03-31", "meta_average_price_per_ad_yoy", 12, "quarterly_yoy"),
        ("2025-12-31", "meta_dap", 3_580_000_000, "monthly_average"),
        ("2025-12-31", "meta_ad_impressions_yoy", 12, "annual_yoy"),
        ("2025-12-31", "meta_average_price_per_ad_yoy", 9, "annual_yoy"),
        ("2025-09-30", "meta_dap", 3_540_000_000, "monthly_average"),
        ("2025-09-30", "meta_ad_impressions_yoy", 14, "quarterly_yoy"),
        ("2025-09-30", "meta_average_price_per_ad_yoy", 10, "quarterly_yoy"),
    ]


def test_dap_preserves_billion_precision_month_average_and_reported_growth_context():
    metric = build()[0]
    assert (metric.printed, metric.unit, metric.period_label, "3% year-over-year" in metric.source_quote,
            "period_end" in metric.model_dump()) == ("3.60 billion", "people", "June 2026", True, False)


def test_worldwide_dap_error_margin_is_not_the_reported_level_or_a_derived_growth_rate():
    row = next(row for row in SOURCES if row["chunk_id"] == 98242)
    result = build([row])[0]
    assert (result.value, result.printed, result.period_label) == (3_600_000_000, "3.60 billion", "June 2026")


def test_overlapping_chunks_and_agreeing_duplicates_count_once_per_metric_and_version():
    rows = [row for row in SOURCES if row["document_id"] == 15]
    assert len(build([*rows, *rows])) == 3


def test_literal_truncated_overlap_does_not_disqualify_its_adjacent_complete_source():
    rows=json.loads((Path(__file__).parents[1]/'fixtures/meta_narrative_overlap.json').read_text())
    versions=[{key:rows[0][key] for key in ('accession','form','filing_date','report_date')}]
    result=meta.build_metrics('META','Meta Platforms, Inc.',versions,rows)
    assert next(m.value for m in result if m.metric_key=='meta_average_price_per_ad_yoy') == 6


def test_changed_truncated_overlap_is_a_conflict_not_an_agreeing_source_duplicate():
    rows=json.loads((Path(__file__).parents[1]/'fixtures/meta_narrative_overlap.json').read_text())
    overlap=next(row for row in rows if row['chunk_id']==101587)
    assert 'increased 6%' in overlap['content']
    overlap['content']=overlap['content'].replace('increased 6%','increased 7%')
    versions=[{key:rows[0][key] for key in ('accession','form','filing_date','report_date')}]
    result=meta.build_metrics('META','Meta Platforms, Inc.',versions,rows)
    metric=next(m for m in result if m.metric_key=='meta_average_price_per_ad_yoy')
    assert metric.value is None and any('increased 7%' in citation.snippet for citation in metric.bundle.citations)


def test_every_citation_quote_and_offsets_slice_its_original_chunk_and_preserve_identity():
    originals = {row["chunk_id"]: row for row in SOURCES}
    for metric in build():
        roots = [citation for citation in metric.bundle.citations if citation.n == metric.evidence_id]
        assert len(roots) == 1
        for citation in metric.bundle.citations:
            row = originals[citation.chunk_ids[0]]
            span = citation.evidence_span
            assert row["content"][span["start"]:span["end"]] == citation.snippet == span["text"]
            assert (citation.ticker, citation.cik, citation.accession, citation.document_id, span["kind"], citation.derived) == (
                "META", meta.CIK, metric.filing.accession, metric.filing.document_id, "filing_text", False)


def test_whitespace_tolerant_matching_does_not_invent_source_offsets():
    row = changed("3.60 billion on average", "3.60\n  billion  on average")
    metric = next(m for m in build([row]) if m.metric_key == "meta_dap")
    span = metric.bundle.citations[0].evidence_span
    assert row["content"][span["start"]:span["end"]] == metric.source_quote


@pytest.mark.parametrize("old,new,metric", [
    ("3.60 billion", "4.20 billion", "meta_dap"),
    ("increased by 14%", "increased by 15%", "meta_ad_impressions_yoy"),
    ("increased by 12%", "increased by 13%", "meta_average_price_per_ad_yoy"),
])
def test_conflicting_current_values_withhold_only_the_affected_measure(old, new, metric):
    alternate = changed(old, new); alternate["chunk_id"] = 777777
    values = {m.metric_key: m for m in build([CURRENT, alternate])}
    assert (values[metric].value, values[metric].status, len([m for m in values.values() if m.status == "available"])) == (None, "unavailable", 2)


@pytest.mark.parametrize("old,new,metric", [
    ("DAP) was", "DAP) was not", "meta_dap"),
    ("DAP) was", "DAP) is expected to be", "meta_dap"),
    ("on average for June 2026", "at June 30, 2026", "meta_dap"),
    ("3.60 billion", "3.60 million accounts", "meta_dap"),
    ("increased by 14% year-over-year.", "increased by 14% year-over-year, excluding Europe.", "meta_ad_impressions_yoy"),
    ("increased by 14% year-over-year.", "increased by 14% quarter-over-quarter.", "meta_ad_impressions_yoy"),
    ("increased by 12% year-over-year.", "increased by 12% year-over-year, subject to correction.", "meta_average_price_per_ad_yoy"),
    ("our Family of Apps", "Example Company's Family of Apps", "meta_ad_impressions_yoy"),
    ("increased by 12%", "decreased by 120%", "meta_average_price_per_ad_yoy"),
])
def test_unsupported_or_qualified_observations_keep_source_text_without_normalization(old, new, metric):
    result = next(m for m in build([changed(old, new)]) if m.metric_key == metric)
    assert result.status == "unavailable" and result.value is None and result.reason


def test_supported_decrease_preserves_the_reported_negative_rate_without_rescaling():
    result = next(m for m in build([changed("increased by 12%", "decreased by 12%")]) if m.metric_key == "meta_average_price_per_ad_yoy")
    assert (result.value, result.printed) == (-12, "12%")


@pytest.mark.parametrize("extra,metric", [
    ('Revised Family daily active people (DAP) for June 2026: 3.61 billion.','meta_dap'),
    ('Correction: The average price per ad for the second quarter of 2026 is 13% year-over-year.','meta_average_price_per_ad_yoy'),
    ('The DAP figure above excludes WhatsApp.','meta_dap'),
    ('Compared with the second quarter of 2025, average price per ad in the second quarter of 2026 increased by 13% year-over-year.','meta_average_price_per_ad_yoy'),
])
def test_later_corrections_and_current_conflicts_cannot_hide_behind_a_matching_earlier_clause(extra,metric):
    row={**CURRENT,'content':CURRENT['content']+'\n\n'+extra}
    result=next(m for m in build([row]) if m.metric_key==metric)
    assert result.value is None and any(extra in c.snippet for c in result.bundle.citations)


def test_hypothetical_group_heading_withholds_all_affected_measures():
    row=changed('Family of Apps Metrics','The following figures are hypothetical examples, not reported results.\n\nFamily of Apps Metrics')
    assert all(metric.value is None and metric.status=='unavailable' for metric in build([row]))


def test_printed_comparative_period_cannot_be_relabelled_as_the_current_quarter():
    result = build([changed("second quarter of 2026", "second quarter of 2025")])
    assert [m.metric_key for m in result] == ["meta_dap"]


def test_annual_filing_does_not_borrow_fourth_quarter_values_from_earnings_exhibits():
    annual = [row for row in SOURCES if row["form"] == "10-K"]
    exhibit = {**CURRENT, "form": "8-K", "doc_type": "ex99", "content": "Ad impressions increased by 18% year-over-year for the fourth quarter of 2025."}
    assert [(m.metric_key, m.value, m.period_basis) for m in build([*annual, exhibit])] == [
        ("meta_dap", 3_580_000_000, "monthly_average"), ("meta_ad_impressions_yoy", 12, "annual_yoy"),
        ("meta_average_price_per_ad_yoy", 9, "annual_yoy")]


def test_paired_period_details_are_not_split_into_nearest_number_observations():
    row = next(row for row in SOURCES if row["chunk_id"] == 98253)
    assert build([row]) == []


@pytest.mark.parametrize("key,value", [
    ("cik", 1), ("ticker", "AAPL"), ("filing_cik", 1), ("filing_accession", "0001628280-25-999999"),
    ("document_accession", "0001628280-25-999999"), ("filing_form", "8-K"),
    ("filing_report_date", "2025-06-30"), ("source_filing_date", "2025-07-30"),
    ("doc_type", "ex99"), ("document_id", "15"), ("chunk_id", "98231"),
    ("url", "https://example.com/report.htm"), ("url", CURRENT["url"] + "?source=other"),
    ("section_label", "PII-1A"), ("report_date", "2025-06-30"),
])
def test_unbound_source_identity_never_produces_a_narrative_metric(key,value):
    assert build([{**CURRENT,key:value}]) == []


def test_conflicting_primary_document_identity_has_no_arbitrary_winner():
    assert build([CURRENT,{**CURRENT,"document_id":999}]) == []


def test_conflicting_versions_of_the_same_chunk_cannot_win_by_row_order():
    assert build([CURRENT,changed("3.60", "4.20")]) == []


@pytest.mark.parametrize("extra", [{"candidate_count":25},{"content_length":20001}])
def test_truncated_candidate_or_text_coverage_withholds_normalization(extra):
    assert all(m.value is None and m.status == "unavailable" for m in build([{**CURRENT,**extra}]))


@pytest.mark.parametrize("patch", [{"value":None}, {"unit":"USD"}, {"period_basis":"quarterly_yoy"},
                                   {"value":float("nan")}, {"status":"unavailable"}, {"value":1.5}])
def test_narrative_schema_prevents_mislabelled_or_inconsistent_normalized_dap(patch):
    data = build()[0].model_dump();data.update(patch)
    with pytest.raises(ValueError):DisclosureNarrativeMetric.model_validate(data)


@pytest.mark.parametrize("location,key,value", [
    ("root","ticker","AAPL"), ("root","cik",1), ("root","accession","0001628280-25-111111"),
    ("root","document_id",16), ("root","derived",True), ("root","snippet","An unrelated sentence"),
    ("root","value",1), ("root","unit","USD"), ("root","period_label","March 2026"),
    ("root","chunk_ids",[1]), ("root","source_url","https://example.com"),
    ("span","text","An unrelated sentence"), ("span","kind","derived_fact"),
    ("span","period_label","March 2026"), ("span","period_basis","quarterly_yoy"),
    ("span","chunk_ids",[1]), ("bundle","ticker","AAPL"),
])
def test_malformed_source_roots_cannot_serialize_as_available_observations(location,key,value):
    data=build()[0].model_dump()
    target=data['bundle'] if location=='bundle' else data['bundle']['citations'][0]
    if location=='span':target=target['evidence_span']
    target[key]=value
    with pytest.raises(ValueError):DisclosureNarrativeMetric.model_validate(data)


def test_duplicate_root_citation_cannot_win_by_order():
    data=build()[0].model_dump();data['bundle']['citations'].append(deepcopy(data['bundle']['citations'][0]))
    with pytest.raises(ValueError):DisclosureNarrativeMetric.model_validate(data)


def test_narrative_query_has_independent_literal_candidates_and_bound_source_joins(monkeypatch):
    @contextmanager
    def connection():yield object()
    calls=[]
    monkeypatch.setattr(documents,"_connection",connection)
    monkeypatch.setattr(documents,"_query",lambda _connection,sql,params:calls.append((sql,params)) or [])
    meta.read_sources("META",VERSIONS)
    sql,params=calls[0]
    assert "position('|" not in sql and "ch.accession=f.accession" in sql and "ch.cik=f.cik" in sql and "primary_count=1" in sql
    assert params[-2:] == (24,20000)


def test_other_issuers_do_not_trigger_meta_source_reads(monkeypatch):
    monkeypatch.setattr(documents,"_connection",lambda:pytest.fail("Other issuer reached narrative query"))
    assert meta.read_sources("AAPL",VERSIONS) == []


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(runtime,"runtime_status",lambda:runtime.RuntimeStatus(runtime.AppMode.LIVE,runtime.AppMode.LIVE,runtime.Availability.HEALTHY,"LIVE","ready",True))
    monkeypatch.setattr(company_disclosures,"_live_sources",lambda ticker:("Meta Platforms, Inc.",VERSIONS,[]))
    monkeypatch.setattr(meta,"read_sources",lambda ticker,versions:deepcopy(SOURCES))
    app=FastAPI();app.include_router(router)
    with TestClient(app) as client:yield client


def test_api_includes_narrative_only_versions_with_exact_counts_and_serialized_source_roots(client):
    result=client.get('/api/companies/META/disclosures').json()
    assert len(result['narrative_metrics']) == 12 and result['tables'] == []
    assert [(v['tables'],v['narrative_metrics']) for v in result['versions']] == [(0,3)]*4
    assert result['narrative_metrics'][0]['bundle']['citations'][0]['document_id'] == 15


def test_demo_narrative_is_empty_and_never_reads_actual_meta_sources(client,monkeypatch):
    monkeypatch.setattr(runtime,"runtime_status",lambda:runtime.RuntimeStatus(runtime.AppMode.DEMO,runtime.AppMode.DEMO,runtime.Availability.HEALTHY,"DEMO","demo",False))
    monkeypatch.setattr(meta,"read_sources",lambda *args:pytest.fail("Demo leaked to live narrative sources"))
    result=client.get('/api/companies/META/disclosures').json()
    assert result['narrative_metrics'] == [] and result['is_synthetic'] is True


def test_additional_narrative_failure_does_not_remove_existing_table_results(client,monkeypatch):
    block={**CURRENT,'id':CURRENT['chunk_id'],'candidate_id':CURRENT['chunk_id'],'candidate_ordinal':CURRENT['ordinal'],
        'text':'Revenue by segment\nUSD in millions\nMetric | Three Months Ended June 30, 2026 | Three Months Ended June 30, 2025\nFamily of Apps | 120 | 100\nReality Labs | 10 | 8\nTotal revenue | 130 | 108'}
    monkeypatch.setattr(company_disclosures,'_live_sources',lambda ticker:('Meta Platforms, Inc.',VERSIONS,[block]))
    monkeypatch.setattr(meta,"read_sources",lambda *args:(_ for _ in ()).throw(runtime.DataUnavailable("narrative","unavailable")))
    result=client.get('/api/companies/META/disclosures')
    assert result.status_code == 200 and len(result.json()['tables']) == 1 and result.json()['narrative_metrics'] == [] and any("could not be read" in note for note in result.json()['notes'])

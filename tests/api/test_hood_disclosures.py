"""Source-shaped tests use saved public filing excerpts, never provider reads."""
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
from unittest.mock import Mock

from bs4 import BeautifulSoup
import pytest

from api import runtime
from api.services import disclosure_hood as hood, company_disclosures as disclosures

FIXTURE = Path(__file__).parents[1] / 'fixtures/hood_key_metrics_20260630.json'


@pytest.fixture
def source(tmp_path, monkeypatch):
    fixture = json.loads(FIXTURE.read_text())
    source = {**fixture['document'], 'chunks': fixture['chunks']}
    monkeypatch.setattr(hood.documents, 'settings', replace(hood.documents.settings, cache_dir=str(tmp_path)))
    return source, fixture['html'], tmp_path


def build(source, html=None, mutate=None):
    data, original, cache = source
    data = deepcopy(data)
    html = html or original
    if mutate:
        dom = BeautifulSoup(html, 'lxml')
        mutate(dom)
        html = str(dom)
    data['content_sha256'] = sha256(html.encode()).hexdigest()
    (cache / sha256(data['url'].encode()).hexdigest()).write_text(html)
    return hood.build_tables('HOOD',data['company'],[data],[data])


def replace_heading(dom, value):
    cell = next(cell for cell in summary(dom).find_all('td') if 'Three Months Ended June 30,' == ' '.join(cell.get_text(' ',strip=True).split()))
    cell.clear()
    cell.append(value)


def summary(dom):
    return next(table for table in dom.find_all('table') if 'ARPU (in dollars)' in table.get_text() and 'Total Platform Assets' in table.get_text())


def test_source_fixture_retains_four_native_values_stock_flow_and_printed_changes(source):
    table=build(source)[0]
    assert [(row.cells[1].value,row.cells[1].unit,row.cells[1].period_kind,row.cells[1].growth.value) for row in table.rows]==[
        (28400000,'customers','instant',7),(368700000000,'reported dollars','instant',32),
        (21700000000,'reported dollars','duration',None),(4840000,'subscribers','instant',39)]


def test_the_two_actual_year_columns_do_not_adopt_the_change_column_or_quarter_labels(source):
    table=build(source)[0]
    assert [(p.header,p.end,p.months) for p in table.periods]==[('Three Months Ended June 30, 2025','2025-06-30',3),('Three Months Ended June 30, 2026','2026-06-30',3)]


def test_printed_changes_are_filed_text_and_nm_never_becomes_computed_growth(source):
    table=build(source)[0]; sources={str(c.n):c for c in table.bundle.citations}
    assert ([(sources[row.cells[1].growth.evidence_id].derived,sources[row.cells[1].growth.evidence_id].evidence_span['kind']) for row in table.rows if row.cells[1].growth.evidence_id],table.rows[2].cells[1].growth.reason)==(
        [(None,'filing_text')]*3,'Issuer printed NM; no calculated growth replaces this source statement.')


def test_prior_values_and_original_full_table_are_retained(source):
    table=build(source)[0]
    assert ([row.cells[0].value for row in table.rows],all(text in table.raw_text for text in ['ARPU (in dollars)','Annualized Growth Rate','NM']))==([26500000,278600000000,13800000000,3480000],True)


def test_exact_filing_chunk_definition_and_scope_qualifications_are_preserved(source):
    table=build(source)[0]; citations=table.bundle.citations
    assert (table.filing.accession,table.filing.document_id,table.bundle.is_synthetic,
        all(c.cik==1783879 and c.accession==table.filing.accession and c.document_id==656 for c in citations),
        {chunk for c in citations for chunk in c.chunk_ids},'Starting in March 2026' in table.rows[2].definition,
        'previously reported as Assets Under Custody' in table.rows[1].definition)==(
        '0001783879-26-000114',656,False,True,{112608,112609,112748,112749,113051},True,True)


@pytest.mark.parametrize('mutation',[
    lambda dom: summary(dom).find_all('tr')[3].find('td').__setitem__('colspan','4'),
    lambda dom: summary(dom).find_all('tr')[3].find('td').__setitem__('rowspan','2'),
    lambda dom: summary(dom).find_all('tr')[2].find(string='2026').replace_with('2027'),
    lambda dom: replace_heading(dom,'Six Months Ended June 30,'),
    lambda dom: replace_heading(dom,'Three Months Ended June 31,'),
    lambda dom: summary(dom).find(string='28.4').replace_with('28.5'),
    lambda dom: summary(dom).wrap(dom.new_tag('del')),
    lambda dom: summary(dom).wrap(dom.new_tag('div',style='display:none')),
    lambda dom: summary(dom).append(dom.new_tag('table')),
    lambda dom: dom.body.append(deepcopy(summary(dom))),
])
def test_changed_geometry_dates_values_or_withdrawn_source_never_reuse_an_old_reading(source,mutation):
    assert build(source,mutate=mutation)==[]


def test_removing_currency_symbols_keeps_printed_money_values_but_withholds_normalized_amounts(source):
    def mutation(dom):
        for text in summary(dom).find_all(string=lambda text:text and text.strip()=='$'): text.replace_with('')
    table=build(source,mutate=mutation)[0]
    assert [(row.cells[1].printed,row.cells[1].value,row.cells[1].unit) for row in table.rows[1:3]]==[('368.7',None,None),('21.7',None,None)]


def test_missing_customer_ending_proof_does_not_label_a_three_month_count_as_a_stock(source):
    source[0]['chunks']=[row for row in source[0]['chunks'] if row['id'] not in {112749,112750}]
    table=build(source)[0]
    assert table.rows[0].cells[1].value is None


def test_missing_exact_definition_withholds_its_value_while_other_rows_remain(source):
    source[0]['chunks']=[row for row in source[0]['chunks'] if row['id']!=112609]
    table=build(source)[0]
    assert [row.cells[1].value for row in table.rows]==[28400000,None,21700000000,None]


def test_missing_material_qualification_keeps_the_generic_table_fallback(source):
    source[0]['chunks']=[row for row in source[0]['chunks'] if row['id']!=113051]
    assert build(source)==[]


@pytest.mark.parametrize(('key','value'),[('cik',320193),('doc_type','ex99'),('form','10-K'),('document_id',-1),('url','https://example.test/report.htm'),('accession','wrong')])
def test_wrong_issuer_document_or_source_identity_is_rejected(source,key,value):
    source[0][key]=value
    assert build(source)==[]


def test_indexed_passages_cannot_belong_to_a_different_filing_or_document(source):
    for row in source[0]['chunks']: row['document_id']=22
    assert build(source)==[]


def test_a_truncated_indexed_passage_cannot_supply_source_proof(source):
    for row in source[0]['chunks']: row['content_length']=len(row['content'])+1
    assert build(source)==[]


def test_changed_cache_bytes_or_metadata_are_not_adopted(source):
    data,html,cache=source;build(source)
    data['content_sha256']=sha256(html.encode()).hexdigest()
    path=cache/sha256(data['url'].encode()).hexdigest()
    path.write_text(html+'changed')
    assert hood.build_tables('HOOD',data['company'],[data],[data])==[]


def test_cache_metadata_must_match_its_exact_url_status_and_digest(source):
    data,html,cache=source;build(source);data['content_sha256']=sha256(html.encode()).hexdigest()
    path=cache/sha256(data['url'].encode()).hexdigest()
    path.with_name(path.name+'.meta.json').write_text(json.dumps({'url':data['url'],'status':200,'sha256':'0'*64}))
    assert hood.build_tables('HOOD',data['company'],[data],[data])==[]


def test_missing_cache_never_triggers_a_provider_fallback(source):
    data,_,_=source
    assert hood.build_tables('HOOD',data['company'],[data],[data])==[]


def test_the_adapter_does_not_claim_other_issuers_or_merge_duplicate_sources(source):
    table=build(source)[0]; data,html,_=source;data['content_sha256']=sha256(html.encode()).hexdigest()
    assert (hood.build_tables('META',data['company'],[data],[data]),hood.build_tables('HOOD',data['company'],[data],[data,data]))==([],[])


def test_preferred_kpis_remain_inside_the_four_table_version_bound(source):
    table=build(source)[0]
    source_data=source[0]
    blocks=[{**source_data,'id':index+1,'ordinal':index*4,'candidate_id':index+1,'candidate_ordinal':index*4,
        'text':f'Key performance metrics sample {index}\nMetric | As of June 30, 2026 | As of June 30, 2025\nFunded customers (millions) | {index+10} | 9','section_label':'PII-2'} for index in range(4)]
    original=disclosures._build_tables('HOOD',table.filing.company,blocks,False)
    result=disclosures._build_tables('HOOD',table.filing.company,blocks,False,preferred_tables=[table])
    assert (len(original),len(result),result[0].id,sum(item.id in {old.id for old in original} for item in result))==(4,4,table.id,3)


def test_live_adapter_failures_preserve_existing_indexed_tables(monkeypatch,source):
    table=build(source)[0];data,_,_=source
    monkeypatch.setattr(runtime,'runtime_status',lambda:runtime.RuntimeStatus(runtime.AppMode.LIVE,runtime.AppMode.LIVE,runtime.Availability.HEALTHY,'LIVE','Test',False))
    monkeypatch.setattr(disclosures,'_live_sources',lambda ticker:(data['company'],[data],[]))
    monkeypatch.setattr(hood,'read_sources',Mock(side_effect=runtime.DataUnavailable('HOOD KPIs','Unavailable')))
    monkeypatch.setattr(disclosures,'_build_tables',lambda *args,**kwargs:[table])
    result=disclosures.disclosures_view('HOOD')
    assert result.tables==[table] and any('existing indexed tables remain available' in note for note in result.notes)


def test_demo_does_not_read_real_hood_sources(monkeypatch):
    monkeypatch.setattr(runtime,'runtime_status',lambda:runtime.RuntimeStatus(runtime.AppMode.DEMO,runtime.AppMode.DEMO,runtime.Availability.HEALTHY,'DEMO','Test',True))
    monkeypatch.setattr(hood,'read_sources',lambda *args:pytest.fail('Demo cannot read real sources'))
    assert disclosures.disclosures_view('HOOD').is_synthetic is True


@pytest.mark.parametrize(('printed','expected'),[('-7 %',-7),('(7) %',-7),('−7 %',-7),('+7 %',7),('0 %',0)])
def test_signed_issuer_changes_remain_printed_figures_without_recomputation(source,printed,expected):
    data,html,cache=source
    dom=BeautifulSoup(html,'lxml')
    row=summary(dom).find_all('tr')[8]
    number=next(node for node in row.find_all(string=True) if node.strip()=='39')
    number.replace_with(printed.removesuffix(' %'))
    for chunk in data['chunks']:
        chunk['content']=chunk['content'].replace('Robinhood Gold Subscribers (in millions) | 3.48 | 4.84 | 39%', 'Robinhood Gold Subscribers (in millions) | 3.48 | 4.84 | '+printed.replace(' %','%'))
    table=build(source,html=str(dom))[0]
    assert (table.rows[3].cells[1].growth.value,table.rows[3].cells[1].growth.reason)==(expected,'Issuer-reported % Change; not recomputed from rounded levels.')


def test_only_money_citations_claim_literal_currency_symbol_proof(source):
    citations=build(source)[0].bundle.citations
    assert all(('dollar-symbol' in citation.evidence_span.get('unit_basis',''))==(citation.unit=='reported dollars') for citation in citations)


def test_loader_bounds_only_exact_selected_quarterly_issuer_sources(monkeypatch,source):
    from contextlib import nullcontext
    data,_,_=source
    calls=[]
    def query(connection,sql,parameters):
        calls.append((sql,parameters))
        return [data] if len(calls)==1 else data['chunks']
    monkeypatch.setattr(hood.documents,'_connection',lambda:nullcontext(object()))
    monkeypatch.setattr(hood.documents,'_query',query)
    versions=[{**data,'accession':f'0001783879-26-{index:06d}'} for index in range(15)]
    loaded=hood.read_sources('HOOD',versions)
    assert (len(calls),len(calls[0][1][-1]),calls[0][1][:3],calls[1][1][-2:],len(loaded))==(2,12,(1783879,'HOOD','HOOD'),(20000,32),1)


def test_other_issuers_and_no_quarterly_versions_do_not_issue_queries(monkeypatch):
    monkeypatch.setattr(hood.documents,'_connection',lambda:pytest.fail('No source scope'))
    assert (hood.read_sources('META',[]),hood.read_sources('HOOD',[]))==([],[])


@pytest.mark.parametrize('alter', [
    lambda text: text.replace('including metrics such as Funded Customers', 'excluding metrics such as Funded Customers'),
    lambda text: text + ' The preceding metrics exclude WonderFi.',
    lambda text: text.replace('could increase our compliance costs', 'cannot increase our compliance costs'),
])
def test_an_indexed_qualification_cannot_claim_text_absent_from_the_cached_filing(source, alter):
    chunk=next(row for row in source[0]['chunks'] if row['id']==113051)
    chunk['content']=alter(chunk['content'])
    assert build(source)==[]


@pytest.mark.parametrize('wrapper', ['del', 'hidden'])
def test_a_withdrawn_or_hidden_qualification_cannot_revive_the_indexed_warning(source, wrapper):
    def mutation(dom):
        node=next(node for node in dom.find_all('div') if 'have not been validated by any independent third party' in node.get_text())
        if wrapper=='del': node.wrap(dom.new_tag('del'))
        else: node['hidden']=''
    assert build(source,mutate=mutation)==[]


@pytest.mark.parametrize('identifier', [112748,112609])
def test_matching_values_and_definitions_do_not_authenticate_uncached_surrounding_text(source,identifier):
    chunk=next(row for row in source[0]['chunks'] if row['id']==identifier)
    chunk['content']='The figures below exclude WonderFi and are not comparable with the reported totals.\n'+chunk['content']
    assert build(source)==[]


def test_a_new_gold_measure_keeps_its_definition_but_cannot_reuse_period_end_normalization(source):
    old='as of the end of the relevant period'
    new=old+', averaged across daily subscriber totals'
    data,html,cache=source
    for chunk in data['chunks']:
        chunk['content']=chunk['content'].replace(old,new)
    table=build((data,html.replace(old,new),cache))[0]
    gold=table.rows[3]
    assert ([row.cells[1].value for row in table.rows],gold.cells[1].period_kind,
        gold.cells[1].growth.value,new in gold.definition,'definition' in gold.cells[1].reason)==(
        [28400000,368700000000,21700000000,None],'unknown',None,True,True)


@pytest.mark.parametrize(('concept','value'),[
    ('dei:EntityCentralIndexKey','0000320193'),
    ('dei:DocumentType','10-K'),
    ('dei:DocumentPeriodEndDate','March 31, 2026'),
])
def test_cached_dei_identity_must_agree_with_the_selected_issuer_form_and_period(source,concept,value):
    def mutation(dom):
        tag=dom.find('ix:nonnumeric',attrs={'name':concept})
        tag.clear();tag.append(value)
    assert build(source,mutate=mutation)==[]


@pytest.mark.parametrize('mutation',[
    lambda dom: dom.find('ix:nonnumeric',attrs={'name':'dei:DocumentType'}).extract(),
    lambda dom: dom.body.append(deepcopy(dom.find('ix:nonnumeric',attrs={'name':'dei:DocumentType'}))),
    lambda dom: dom.find('xbrli:identifier').string.replace_with('0000320193'),
    lambda dom: dom.find('xbrli:enddate').string.replace_with('2026-03-31'),
    lambda dom: dom.find('ix:nonnumeric',attrs={'name':'dei:DocumentPeriodEndDate'}).__setitem__('contextref','another-period'),
    lambda dom: dom.find('ix:nonnumeric',attrs={'name':'dei:DocumentType'}).wrap(dom.new_tag('del')),
])
def test_missing_ambiguous_or_conflicting_cached_identity_keeps_the_raw_fallback(source,mutation):
    assert build(source,mutate=mutation)==[]


def test_each_value_and_printed_change_carries_its_definition_and_limitations_when_opened_or_saved(source):
    table=build(source)[0]
    citations={str(citation.n):citation for citation in table.bundle.citations}
    for row in table.rows:
        for cell in row.cells:
            for identifier in [cell.evidence_id,cell.growth.evidence_id]:
                if identifier is None:
                    continue
                citation=citations[identifier]
                assert row.definition in hood._plain(citation.snippet)
                assert 'have not been validated by any independent third party' in citation.snippet
                assert getattr(citation,'currency',None) is None
                assert citation.chunk_id == citation.evidence_span['chunk_id'] == 112748


def test_source_citations_describe_stock_dates_and_flow_duration_without_relabeling_the_printed_columns(source):
    table=build(source)[0]
    citations={str(citation.n):citation for citation in table.bundle.citations}
    assert [(citations[row.cells[1].evidence_id].period_label,citations[row.cells[1].evidence_id].column) for row in table.rows]==[
        ('As of June 30, 2026','Three Months Ended June 30, 2026'),
        ('As of June 30, 2026','Three Months Ended June 30, 2026'),
        ('Three Months Ended June 30, 2026','Three Months Ended June 30, 2026'),
        ('As of June 30, 2026','Three Months Ended June 30, 2026')]


def test_conflicting_ending_customer_reconciliation_withholds_the_count_without_hiding_other_metrics(source):
    def mutation(dom):
        table=next(table for table in dom.find_all('table') if 'Ending Funded Customers' in table.get_text())
        conflict=deepcopy(table)
        row=next(row for row in conflict.find_all('tr') if 'Ending Funded Customers' in row.get_text())
        row.find(string=lambda text: text and text.strip()=='28.4').replace_with('28.5')
        dom.body.append(conflict)
    table=build(source,mutate=mutation)[0]
    assert [row.cells[1].value for row in table.rows]==[None,368700000000,21700000000,4840000]


def test_an_unindexed_conflicting_definition_cannot_leave_the_old_normalization_available(source):
    def mutation(dom):
        table=next(table for table in dom.find_all('table') if 'We define a Robinhood Gold Subscriber' in table.get_text())
        conflict=deepcopy(table)
        text=next(text for text in conflict.find_all(string=True) if 'as of the end of the relevant period' in text)
        text.replace_with(text.replace('as of the end of the relevant period','averaged over the relevant period'))
        dom.body.append(conflict)
    table=build(source,mutate=mutation)[0]
    assert [row.cells[1].value for row in table.rows]==[28400000,368700000000,21700000000,None]


def test_canonical_hidden_dei_issuer_metadata_remains_usable(source):
    def mutation(dom):
        dom.find('ix:nonnumeric',attrs={'name':'dei:EntityCentralIndexKey'}).wrap(dom.new_tag('ix:hidden'))
    assert build(source,mutate=mutation)[0].rows[0].cells[1].value == 28400000

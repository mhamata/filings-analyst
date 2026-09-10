"""Local behavior regressions for attributed earnings and portable headline meaning."""
from copy import deepcopy
from datetime import date, timedelta
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from api.earnings_schemas import HeadlineComparison, HeadlineObservation, source_root, validate_headline_owner
from api.schemas import OverviewOut
from fa import earnings, pipeline, statements
from fa.present.report_text import format_multiple
from tests.api.test_company_metrics_api import filed_data


def observation(amount, year, *, concept='ProfitLoss'):
    row = {'concept': concept, 'val': amount, 'start_date': date(year, 1, 1), 'end_date': date(year, 3, 31),
           'form': '10-Q', 'filed': date(2026, 4, 30), 'accession': '0000037996-26-000086',
           'primary_doc': 'f-20260331.htm', 'derived': False, 'unit': 'USD'}
    source = pipeline._metric_provenance(37996, 'net_income', [row], fiscal_identities={
        str(row['end_date']): {'fiscal_year': year, 'fiscal_quarter': 1}})
    return {'value': amount, 'unit': 'USD', 'period_start': str(row['start_date']), 'period_end': str(row['end_date']),
            **earnings.earnings_metadata(row), 'source': source}


def comparison(current=2551000000, prior=473000000):
    return {'current': observation(current, 2026), 'prior': observation(prior, 2025),
            'change_kind': 'increase', 'change_ratio': (current - prior) / abs(prior), 'reason': None}


@pytest.mark.parametrize('change', ['ratio', 'kind', 'scope', 'input value', 'input period', 'fiscal year', 'fiscal quarter', 'old prior'])
def test_headline_comparisons_reject_changes_that_break_the_original_evidence(change):
    value = comparison()
    if change == 'ratio': value['change_ratio'] += .01
    elif change == 'kind': value['change_kind'] = 'decrease'
    elif change == 'scope': value['current']['earnings_scope'] = 'parent'
    elif change == 'input value': value['current']['source']['sources'][0]['value'] += 1
    elif change == 'input period': value['current']['source']['sources'][0]['period_start'] = '2025-01-01'
    elif change == 'fiscal year': value['prior']['source']['period'] = 'Q1 2024'
    elif change == 'fiscal quarter': value['prior']['source']['period'] = 'Q2 2025'
    else: value['prior'] = observation(473000000, 2024)
    with pytest.raises(ValidationError): HeadlineComparison.model_validate(value)


@pytest.mark.parametrize('current,prior,kind', [(-5,-10,'increase'),(-10,-5,'decrease'),(0,-10,'increase'),
    (10,-5,'loss_to_profit'),(-10,5,'profit_to_loss'),(5,5,'unchanged')])
def test_headline_change_classification_preserves_signed_native_observations(current, prior, kind):
    value = comparison(current, prior)
    value['change_kind'] = kind
    assert HeadlineComparison.model_validate(value).change_ratio == (current-prior)/abs(prior)


def test_unknown_fiscal_identity_preserves_observations_without_authorizing_growth():
    value = comparison()
    value['current']['source']['period'] = 'Ended 2026-03-31'
    value.update(change_kind='unavailable', change_ratio=None, reason='Fiscal quarter is unverified.')
    assert HeadlineComparison.model_validate(value).current.value == 2551000000


@pytest.mark.parametrize('days,allowed', [(79,False),(80,True),(100,True),(101,False)])
def test_year_ago_period_gate_counts_both_first_and_last_days(days, allowed):
    sources = [{'period':f'Q2 {year}','period_start':str(date(year,6,30)-timedelta(days=days-1)),
                'period_end':f'{year}-06-30'} for year in (2026,2025)]
    assert earnings.comparable_headline_periods(*sources) is allowed


def test_missing_source_cannot_invent_an_attribution_for_a_legacy_amount():
    value = observation(10,2026)
    value['source'] = None
    with pytest.raises(ValidationError): HeadlineObservation.model_validate(value)


@pytest.mark.parametrize('change', ['company', 'scalar', 'growth', 'current evidence', 'filing summary', 'source owner id'])
def test_overview_binds_comparisons_to_its_current_figures_and_company(change):
    value = comparison()
    overview = {'ticker':'F','cik':37996,'name':'Ford source-shaped fixture','source':'SEC XBRL','is_synthetic':False,
                'net_income_b':2.551,'net_income_yoy':value['change_ratio'], 'metric_comparisons':{'net_income':value},
                'metric_provenance':{'net_income':deepcopy(value['current']['source'])}}
    assert OverviewOut.model_validate(overview).net_income_b == 2.551
    if change == 'company': overview['cik'] = 320193
    elif change == 'scalar': overview['net_income_b'] = 2.552
    elif change == 'growth': overview['net_income_yoy'] = 4
    elif change == 'current evidence': overview['metric_provenance']['net_income']['period_end'] = '2026-06-30'
    elif change == 'filing summary': value['prior']['source']['accession'] = '0000037996-25-000147'
    else:
        source = value['prior']['source']
        source['sources'][0]['id'] = source['sources'][0]['id'].replace('SF-37996-', 'SF-1591588-')
        source['root_inputs'] = [source['sources'][0]['id']]
    with pytest.raises(ValidationError): OverviewOut.model_validate(overview)


def test_same_scope_annual_and_nine_month_sources_can_recover_q4_without_mixed_quarters():
    def row(concept, amount, end, form):
        return {'concept':concept,'val':amount,'start_date':date(2025,1,1),'end_date':date.fromisoformat(end),
                'filed':date(2026,2,11),'accession':'0000037996-26-000015','primary_doc':'f-20251231.htm',
                'form':form,'frame':None,'unit':'USD','derived':False}
    inputs = [row('NetIncomeLoss',100,'2025-12-31','10-K'),row('NetIncomeLoss',60,'2025-09-30','10-Q'),
              row('ProfitLoss',45,'2025-06-30','10-Q')]
    result = statements.canonical_series(statements.line_item('net_income'),inputs)
    quarter = next(item for item in result['quarter'] if item['end_date']==date(2025,12,31))
    assert (quarter['val'],earnings.source_earnings_scope(quarter)) == (40,'parent')


@pytest.mark.parametrize('number,expected', [(235000/59487000,'0.00395044x'),(-235000/59487000,'-0.00395044x'),
    (0,'0x'),(1e-20,'1e-20x'),(1.74,'1.74x')])
def test_multiple_text_preserves_small_nonzero_values(number, expected):
    from fa.findings import mult
    from fa.graph import _format_evidence_value
    assert (format_multiple(number),mult(number),_format_evidence_value(number,'ratio','multiple')) == (expected,expected,expected)


def test_answer_citations_and_report_sources_keep_taxonomy_basis_separate_from_the_issuer_label():
    from fa import graph
    row = {'metric':'net_income','concept':'NetIncomeLoss','val':1114000000,'unit':'USD','start_date':'2026-04-01',
           'end_date':'2026-06-30','filed':'2026-07-23','form':'10-Q','accession':'0001628280-26-000001',
           'primary_doc':'tsla-20260630.htm','derived':False,'cik':1318605}
    public = graph._public_fact(row,'TSLA','Tesla source-shaped fixture')
    public.update(evidence_id='F1',label='Net income attributable to common stockholders',period_label='Q2 2026')
    citation = graph.fact_citations({'company':public['company'],'ticker':'TSLA','cik':1318605},public)[0]
    exported = graph.report_sources({'F1'},{'F1':public})[0]
    assert (citation['earnings_scope'],citation['evidence_span']['earnings_scope'],exported['earnings_scope'],exported['label']) == (
        'parent','parent','parent','Net income attributable to common stockholders')


def test_cash_conversion_answer_evidence_preserves_the_multiple_and_qualified_denominator():
    from fa import graph
    context = earnings.ratio_context('parent','denominator',cash_conversion=True)
    fact = {'evidence_id':'D1','key':'cash_conversion','company':'GOLD source-shaped fixture','ticker':'GOLD','cik':1591588,
            'label':'cash conversion','period_label':'Q3 2026','start':'2026-01-01','end':'2026-03-31','value':235000/59487000,
            'unit':'ratio','display':'multiple','formula':'operating cash flow / net income attributable to parent',
            'inputs':['F1','F2'],'op':'ratio','earnings_context':context}
    citation = graph.derived_citation(fact,{'D1':fact,'F1':{'cik':1591588,'accession':'0001193125-26-215252'},'F2':{}})
    assert (citation['earnings_context'],citation['evidence_span']['earnings_context'],citation['evidence_span']['display'],
            '0.00395044x' in citation['snippet'],citation['evidence_span']['start_date']) == (context,context,'multiple',True,'2026-01-01')


def test_financials_ratio_citations_retain_the_recomputable_operation_and_complete_period():
    from api.services import financials
    from fa import analytics
    def row(concept, amount):
        return {'concept':concept,'val':amount,'start_date':date(2026,1,1),'end_date':date(2026,3,31),
                'filed':date(2026,5,11),'accession':'0001193125-26-215252','primary_doc':'gold-20260331.htm',
                'form':'10-Q','frame':None,'unit':'USD','derived':False}
    rows=[row('Revenues',10350729000),row('NetIncomeLoss',59487000),row('NetCashProvidedByUsedInOperatingActivities',235000)]
    tables={kind:statements.build_from_rows(rows,kind,financials.HORIZON,cik=1591588,year_end_month=6) for kind in statements.STATEMENTS}
    entries=statements.number_cells(tables)
    analysis=analytics.analyze(tables)
    calculation=next(item for item in analysis.derived if item['key']=='cash_conversion')
    citations=financials._evidence({'ticker':'GOLD','company':'GOLD source-shaped fixture','cik':1591588},tables,analysis,entries,False)
    citation=next(item for item in citations if item['n']==calculation['evidence_id'])
    span=citation['evidence_span']
    assert (span['op'],span['params'],span['display'],span['start_date'],span['period_end'],span['inputs'],span['earnings_context']) == (
        'ratio',{},'multiple','2026-01-01','2026-03-31',calculation['inputs'],calculation['earnings_context'])


def test_company_metrics_definitions_name_the_verified_latest_earnings_and_cash_basis(filed_data):
    from api.services import company_metrics
    data = company_metrics.metrics_view('AAPL', 'quarterly', [])
    rows = {row.key: row for row in data.rows}
    assert ('net income attributable to parent' in rows['net_income'].definition.lower(),
            'consolidated entity while the denominator is parent-attributable earnings' in rows['cash_conv'].definition,
            'net income attributable to parent' in rows['net_margin'].definition.lower()) == (True,True,True)


@pytest.mark.parametrize('scope', ['parent','consolidated','common_stockholders','unknown'])
def test_metric_definition_never_substitutes_parent_for_another_or_unknown_source_basis(scope):
    from api.metrics_schemas import MetricPoint
    from api.services.company_metrics import _scoped_definition
    point = MetricPoint(value=10,unit='USD',earnings_scope=scope,earnings_scope_basis='unknown' if scope=='unknown' else 'us_gaap_concept')
    text = _scoped_definition('net_income','The source amount.',point)
    assert ('unavailable or unassessed' in text) if scope=='unknown' else earnings.LABELS[scope] in text.lower()


def test_peer_graphs_keep_distinct_ids_and_company_owned_inputs_after_unsafe_calculations_are_withheld(monkeypatch):
    from types import SimpleNamespace
    from fa import graph
    ranges=[('2024-07-01','2024-09-30'),('2024-10-01','2024-12-31'),('2025-01-01','2025-03-31'),('2025-04-01','2025-06-30'),
            ('2025-07-01','2025-09-30'),('2025-10-01','2025-12-31'),('2026-01-01','2026-03-31'),('2026-04-01','2026-06-30')]
    def build(_connection,cik,kinds,horizon,**kwargs):
        rows=[]
        for index,(start,end) in enumerate(ranges):
            for concept,value in [('Revenues',100+index),('ProfitLoss' if cik==1 and index==5 else 'NetIncomeLoss',20+index),
                                  ('NetCashProvidedByUsedInOperatingActivities',25+index)]:
                rows.append({'concept':concept,'val':value,'unit':'USD','start_date':date.fromisoformat(start),'end_date':date.fromisoformat(end),
                    'filed':date(2026,7,30),'form':'10-Q','accession':f'{cik:010d}-26-000001','primary_doc':'fixture.htm','frame':None})
        return {kind:statements.build_from_rows(rows,kind,horizon,cik=cik,year_end_month=12) for kind in kinds}
    monkeypatch.setattr(graph.db,'connect',lambda:SimpleNamespace(close=lambda:None))
    monkeypatch.setattr(statements,'build_statements',build)
    output=graph._peer_analysis({}, {'tickers':['TESTA','TESTB'],'ciks':[1,2],'company_names':['First synthetic issuer','Second synthetic issuer'],
                                    'fiscal_year_end_months':{'TESTA':12,'TESTB':12}})['facts_payload']
    first=[fact for fact in output['derived'] if fact['ticker']=='TESTA']
    assert max(int(fact['evidence_id'][1:]) for fact in first)>len(first)
    all_facts=[fact for company in output['per_company'] for fact in company['results']]+output['derived']
    by_id={fact['evidence_id']:fact for fact in all_facts}
    assert len(by_id)==len(all_facts)
    assert all(by_id[child]['cik']==fact['cik'] for fact in output['derived'] for child in fact['inputs'])


@pytest.mark.parametrize('mutation', ['net_income_wrong_unit','revenue_from_earnings'])
def test_overview_rejects_coherent_graph_mutations_that_change_native_metric_meaning(mutation):
    value=comparison()
    key='net_income' if mutation=='net_income_wrong_unit' else 'revenue'
    for item in (value['current'],value['prior']):
        source=item['source']
        if key=='net_income':
            item['unit']=source['unit']='USD/shares'
            for node in source['sources']+source['derivations']:node['unit']='USD/shares'
        else:
            source['metric']='revenue'
    overview={'ticker':'F','cik':37996,'name':'Local source-shaped fixture','source':'SEC XBRL','is_synthetic':False,
              key+'_b':value['current']['value']/1e9,key+'_yoy':value['change_ratio'],
              'metric_comparisons':{key:value},'metric_provenance':{key:deepcopy(value['current']['source'])}}
    with pytest.raises(ValidationError):OverviewOut.model_validate(overview)


def test_unavailable_attribution_keeps_its_original_observation_without_inventing_comparability():
    value=comparison()
    for item in (value['current'],value['prior']):
        source=item['source']
        item.update(earnings_scope='unknown',earnings_scope_basis='unknown')
        source.update(earnings_scope='unknown',earnings_scope_basis='unknown',concept='custom:RetainedEarningsAmount')
        source['sources'][0].update(concept='custom:RetainedEarningsAmount')
        source['sources'][0].pop('earnings_scope');source['sources'][0].pop('earnings_scope_basis')
    value.update(change_kind='unavailable',change_ratio=None,reason='The original earnings attribution is unassessed.')
    overview={'ticker':'F','cik':37996,'name':'Local source-shaped fixture','source':'SEC XBRL','is_synthetic':False,
              'net_income_b':2.551,'net_income_yoy':None,'metric_comparisons':{'net_income':value},
              'metric_provenance':{'net_income':deepcopy(value['current']['source'])}}
    assert OverviewOut.model_validate(overview).metric_comparisons['net_income'].current.source==value['current']['source']


def headline_provenance(name):
    """Real overview source graphs captured from the hosted corpus on 2026-09-10."""
    fixtures = Path(__file__).parent / 'fixtures' / 'overview_headline_provenance_2026-09-10.json'
    return deepcopy(json.loads(fixtures.read_text())[name])


def test_a_fourth_quarter_derived_from_iso_dated_annual_and_quarterly_inputs_resolves_to_its_root():
    # Microsoft's June 2026 quarter is the full year minus Q1 to Q3. The period
    # cursor used to add a timedelta to the ISO string exact_date() returns.
    source = headline_provenance('msft_q4_2026_revenue')
    root = source_root(source)
    assert (root['value'], len(root['derivation_sources'])) == (source['value'], 4)


def test_a_derived_fourth_quarter_headline_observation_validates_with_its_owner():
    observation = HeadlineObservation(**headline_provenance('msft_q4_2026_revenue_observation'))
    validate_headline_owner(observation.source, 789019)
    assert observation.period_start == '2026-04-01'


def test_headline_sources_without_an_indexed_primary_document_cite_the_filing_index_page():
    source = headline_provenance('ibkr_q2_2026_revenue')
    assert source['sources'][0]['primary_doc'] is None
    validate_headline_owner(source, 1381197)
    assert HeadlineObservation(**headline_provenance('ibkr_q2_2026_revenue_observation')).value == 760000000.0


def test_an_index_page_citation_still_has_to_name_the_filing_owner_and_accession():
    for wrong_path in ('/data/789019/', '/000138119726000146/'):
        source = headline_provenance('ibkr_q2_2026_revenue')
        original = source['sources'][0]['url']
        source['sources'][0]['url'] = original.replace('/data/1381197/', wrong_path) if wrong_path.startswith('/data') else original.replace('/000138119726000147/', wrong_path)
        with pytest.raises(ValueError, match='exact filing owner and document'):
            validate_headline_owner(source, 1381197)


def test_an_empty_primary_document_name_is_still_rejected():
    source = headline_provenance('ibkr_q2_2026_revenue')
    source['sources'][0]['primary_doc'] = ''
    with pytest.raises(ValueError, match='exact filing owner and document'):
        validate_headline_owner(source, 1381197)

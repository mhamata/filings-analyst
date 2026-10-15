"""Independent peer-meaning gates; complete synthetic source graphs, no I/O.

Actual unchanged Ford/GOLD books are replayed separately in the dated audit.
These modest portable fixtures exercise adversarial admission without relying
on temporary local captures or an external database.
"""
from copy import deepcopy
from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest

from api.grid_schemas import GridEvidenceBundle
from api.metrics_schemas import MetricPoint,MetricPeerStatus
from api.schemas import Citation
from api.services import company_metrics as metrics
from fa import earnings,graph,peers

CLOCK=datetime(2026,9,8,9,41,tzinfo=timezone.utc)
CONCEPTS={'parent':'NetIncomeLoss','consolidated':'ProfitLoss','common_stockholders':'NetIncomeLossAvailableToCommonStockholdersBasic'}
EQUITY={'parent':'StockholdersEquity','consolidated':'StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest','common_stockholders':'CommonStockholdersEquity'}


def observation(key='net_margin',scope='parent',ticker='SEL',cik=900001,*,amount=100):
    """A source-shaped generated original and its complete ordered ratio."""
    start='2025-04-01' if key=='roe' else '2026-01-01';end='2026-03-31'
    accession=f'{cik:010d}-26-000001';url=f'https://www.sec.gov/Archives/edgar/data/{cik}/{accession.replace("-","")}/source.htm'
    role='denominator' if key=='cash_conv' else 'numerator'
    context=earnings.ratio_context(scope,role,cash_conversion=key=='cash_conv')
    def leaf(n,concept,value,begin=start,finish=end):
        return Citation(n=n,ticker=ticker,cik=cik,company='Generated source fixture',value=value,unit='USD',
            form='10-K' if key=='roe' else '10-Q',filed_date='2026-05-01',accession=accession,source_url=url,url=url,period_end=finish,
            evidence_span={'kind':'structured_fact','concept':concept,'value':value,'unit':'USD','start_date':begin,'period_end':finish})
    income=leaf('F1',CONCEPTS[scope],amount)
    income.earnings_scope=scope;income.earnings_scope_basis='us_gaap_concept'
    income.evidence_span.update(earnings_scope=scope,earnings_scope_basis='us_gaap_concept')
    if key=='net_margin':leaves=[income,leaf('F2','Revenues',1000)];value=amount/1000
    elif key=='cash_conv':leaves=[leaf('F2','NetCashProvidedByUsedInOperatingActivities',200),income];value=200/amount
    else:leaves=[income,leaf('F2',EQUITY[scope],500,'',end),leaf('F3',EQUITY[scope],400,'','2025-03-31')];value=amount/450
    identifiers=[str(row.n) for row in leaves];op='ratio_to_avg' if key=='roe' else 'ratio'
    root=Citation(n='D1',ticker=ticker,cik=cik,company='Generated source fixture',value=value,unit='ratio',derived=True,
        inputs=identifiers,formula='Generated ratio of exact original inputs',period_end=end,period_label='Q1 2026',
        evidence_span={'kind':'derived_fact','op':op,'value':value,'unit':'ratio','inputs':identifiers,'formula':'Generated ratio of exact original inputs',
            'start_date':start,'period_end':end,'earnings_context':context})
    point=MetricPoint(value=value,unit='ratio',period_start=start,period_end=end,period_label='Q1 2026',evidence_id='D1',kind='derived',earnings_context=context)
    bundle=GridEvidenceBundle(id=ticker+'-generated',ticker=ticker,title='Explicitly generated source-shaped acceptance fixture',is_synthetic=False,citations=[root,*leaves])
    return point,bundle


def assessment(key,point,bundle):
    from api.services.peer_earnings import assess_peer_earnings
    return assess_peer_earnings(key,point,bundle,ticker=bundle.ticker,cik=bundle.citations[0].cik,synthetic=False)


def median(selected,candidates,key='net_margin'):
    builders={};statuses=[]
    for point,bundle in candidates:
        symbol=bundle.ticker;cik=bundle.citations[0].cik
        builders[symbol]=SimpleNamespace(data=SimpleNamespace(ticker=symbol,cik=cik,is_synthetic=False),quarters=[SimpleNamespace(label=point.period_label)],
            point=lambda *_args,p=point:p.model_copy(deep=True),bundle=lambda *_args,b=bundle:b.model_copy(deep=True))
        statuses.append(MetricPeerStatus(ticker=symbol,cik=cik,status='available',snapshot_at=CLOCK))
    return metrics._peer_median(key,key,'quarterly','ratio',SimpleNamespace(end='2026-03-31'),builders,statuses,
        selected_point=selected[0],selected_bundle=selected[1],selected_cik=selected[1].citations[0].cik)


@pytest.mark.parametrize('key',['net_margin','cash_conv','roe'])
@pytest.mark.parametrize('scope',['parent','consolidated','common_stockholders'])
def test_matching_complete_original_scope_and_role_admits_a_peer(key,scope):
    selected=observation(key,scope);peer=observation(key,scope,'PEER',900002,amount=120)
    original=deepcopy(peer)
    result=median(selected,[peer],key)
    assert (result.count,result.value,result.earnings_context.scope,result.earnings_context.role)==(1,peer[0].value,scope,'denominator' if key=='cash_conv' else 'numerator')
    assert result.members[0].bundle==original[1] and result.members[0].snapshot_at==CLOCK
    assert peer==original


@pytest.mark.parametrize('key',['net_margin','cash_conv','roe'])
def test_an_incompatible_but_useful_observation_is_retained_outside_the_median(key):
    selected=observation(key,'consolidated');peer=observation(key,'parent','PEER',900002)
    result=median(selected,[peer],key)
    assert (result.value,result.count,result.members)==(None,0,[])
    assert result.excluded[0].reason
    retained=result.excluded[0].observation
    assert retained is not None and retained.value==peer[0].value and retained.bundle==peer[1]
    assert retained.earnings_context.scope=='parent' and retained.snapshot_at==CLOCK


def test_mixed_member_population_uses_only_matching_members_without_losing_exclusions():
    selected=observation();valid1=observation(ticker='P1',cik=900002,amount=40);invalid=observation(scope='consolidated',ticker='P2',cik=900003,amount=900);valid2=observation(ticker='P3',cik=900004,amount=80)
    result=median(selected,[valid1,invalid,valid2])
    assert (result.value,result.count,[m.ticker for m in result.members])==(0.06,2,['P1','P3'])
    assert [(m.ticker,m.observation.value) for m in result.excluded]==[('P2',0.9)]


@pytest.mark.parametrize('kind',['missing amount','missing context','unknown original'])
def test_selected_basis_cannot_be_inferred_from_a_valid_peer(kind):
    selected=observation();peer=observation(ticker='PEER',cik=900002)
    if kind=='missing amount':selected[0].value=None;selected[0].evidence_id=None;selected[0].kind='missing'
    if kind=='missing context':selected[0].earnings_context=None;selected[1].citations[0].evidence_span.pop('earnings_context')
    if kind=='unknown original':
        leaf=selected[1].citations[1];leaf.evidence_span['concept']='IssuerSpecificProfit';leaf.earnings_scope=leaf.earnings_scope_basis=None
        leaf.evidence_span.pop('earnings_scope');leaf.evidence_span.pop('earnings_scope_basis')
    result=median(selected,[peer])
    assert (result.value,result.count,result.members)==(None,0,[])
    assert result.reason and result.excluded[0].observation.bundle==peer[1]


@pytest.mark.parametrize('defect',['forged scope','reversed role','foreign leaf','foreign URL','missing input','duplicate ID','cycle','changed amount','wrong unit','different source period'])
def test_source_or_attribution_conflicts_cannot_enter_a_peer_median(defect):
    selected=observation();point,bundle=observation(ticker='PEER',cik=900002);root,leaf=bundle.citations[:2]
    if defect=='forged scope':point.earnings_context.scope='consolidated';root.evidence_span['earnings_context']['scope']='consolidated'
    if defect=='reversed role':point.earnings_context.role='denominator';root.evidence_span['earnings_context']['role']='denominator'
    if defect=='foreign leaf':leaf.cik=900003
    if defect=='foreign URL':leaf.url=leaf.source_url=leaf.source_url.replace('/900002/','/900003/')
    if defect=='missing input':bundle.citations.pop()
    if defect=='duplicate ID':bundle.citations.append(leaf.model_copy(deep=True))
    if defect=='cycle':root.inputs=['D1','F2'];root.evidence_span['inputs']=['D1','F2']
    if defect=='changed amount':point.value=0.8
    if defect=='wrong unit':point.unit='USD'
    if defect=='different source period':leaf.period_end='2025-12-31';leaf.evidence_span['period_end']='2025-12-31'
    before=(point.model_dump(),bundle.model_dump());result=median(selected,[(point,bundle)])
    assert result.count==0 and result.value is None and result.excluded[0].reason
    assert (point.model_dump(),bundle.model_dump())==before


def test_a_negative_earnings_margin_remains_a_valid_comparable_observation():
    selected=observation(amount=-100);peer=observation(ticker='PEER',cik=900002,amount=-200)
    result=median(selected,[peer]);assert (result.value,result.count)==(-0.2,1)


def test_parent_equity_cannot_supply_common_stockholder_roe():
    point,bundle=observation('roe','common_stockholders')
    for leaf in bundle.citations[2:]:leaf.evidence_span['concept']='StockholdersEquity'
    assert assessment('roe',point,bundle).context is None


@pytest.fixture
def numeric(monkeypatch):
    """The actual numeric route receives exact frame-shaped SELECT results."""
    owners=[('F',37996,'Ford retained-source fixture'),('GOLD',1591588,'Gold retained-source fixture')]
    class Connection:
        def execute(self,query,args):
            assert query.lstrip().lower().startswith('select')
            return owners
        def close(self):pass
    monkeypatch.setattr(graph.db,'connect',lambda:Connection())
    monkeypatch.setattr(graph.facts,'latest_common_frame',lambda *_args,**_kwargs:'CY2026Q1')
    def run(concepts=('ProfitLoss','NetIncomeLoss'),mutate=None):
        framed={}
        for (ticker,cik,_name),concept,value in zip(owners,concepts,[2551000000,59487000]):
            framed[cik]={'metric':'net_income','concept':concept,'val':value,'unit':'USD','start_date':date(2026,1,1),
                'end_date':date(2026,3,31),'filed':date(2026,5,11),'form':'10-Q','frame':'CY2026Q1','taxonomy':'us-gaap',
                'accession':'0000037996-26-000086' if ticker=='F' else '0001193125-26-215252',
                'primary_doc':'f-20260331.htm' if ticker=='F' else 'gold-20260331.htm','cik':cik,'derived':False}
        if mutate:mutate(framed)
        original=deepcopy(framed)
        monkeypatch.setattr(graph.facts,'get_metric_for_frame',lambda *_args,**_kwargs:deepcopy(framed))
        state={'question':'Compare net income for F and GOLD in calendar Q1 2026','standalone_question':'Compare net income for F and GOLD in calendar Q1 2026',
            'analysis':{'route':'comparison','metric':'net_income','period_type':'quarter','tickers':['F','GOLD'],'ciks':[37996,1591588],
                'company_names':[name for _,_,name in owners],'fiscal_year_end_months':{'F':12,'GOLD':6}}}
        result=graph.facts_node(state)['facts_payload']
        assert framed==original
        return result
    return run


def test_numeric_same_frame_and_units_do_not_make_parent_and_consolidated_earnings_comparable(numeric):
    result=numeric()
    assert result['comparison_status']=='not_comparable' and result['alignment_error'] and result['comparison_note']
    assert result['frame']=='CY2026Q1'
    assert [(c['ticker'],c['results'][0]['value'],c['results'][0]['concept'],c['results'][0]['source']['accession']) for c in result['per_company']]==[
        ('F',2551000000,'ProfitLoss','0000037996-26-000086'),('GOLD',59487000,'NetIncomeLoss','0001193125-26-215252')]


@pytest.mark.parametrize('concept',list(CONCEPTS.values()))
def test_numeric_original_same_scope_controls_still_compare(concept,numeric):
    result=numeric((concept,concept))
    assert result['comparison_status']=='comparable' and not result.get('alignment_error')
    assert len(result['per_company'])==2 and result['comparison_note']


@pytest.mark.parametrize('failure',['unknown concept','custom taxonomy','forged annotation','different units','missing source period','foreign source owner'])
def test_numeric_metadata_cannot_override_incompatible_or_unverified_originals(failure,numeric):
    def mutate(rows):
        first=rows[37996]
        if failure=='unknown concept':first['concept']='IssuerCustomEarnings'
        if failure=='custom taxonomy':first['taxonomy']='issuer-extension'
        if failure=='forged annotation':first['concept']='ProfitLoss';first['earnings_scope']='parent';first['earnings_scope_basis']='us_gaap_concept'
        if failure=='different units':first['unit']='EUR'
        if failure=='missing source period':first['start_date']=None
        if failure=='foreign source owner':first['cik']=1591588
    result=numeric(('NetIncomeLoss','NetIncomeLoss'),mutate)
    assert result['comparison_status']=='not_comparable' and result['comparison_note']
    assert len(result['per_company'])==2


def research_company(key,scope,ticker,cik,offset=0,amount=100):
    """Native analysis graph, rather than annotations copied without inputs."""
    point,bundle=observation(key,scope,ticker,cik,amount=amount)
    ids={str(c.n):str(c.n)[0]+str(int(str(c.n)[1:])+offset) for c in bundle.citations}
    records=[]
    for citation in bundle.citations:
        span=citation.evidence_span
        native={'evidence_id':ids[str(citation.n)],'ticker':ticker,'cik':cik,'company':ticker,'taxonomy':'us-gaap',
            'value':citation.value,'unit':citation.unit,'concept':span.get('concept'),'start':span.get('start_date'),
            'end':citation.period_end,'filed':citation.filed_date,'accession':citation.accession,'form':citation.form,
            'primary_doc':'source.htm','source':{'cik':cik,'taxonomy':'us-gaap','accession':citation.accession},
            'period_label':point.period_label if citation.period_end=='2026-03-31' else 'Q1 2025','derived':citation.derived is True,
            'inputs':[ids[x] for x in citation.inputs or []],'op':span.get('op'),'params':{},'formula':citation.formula,
            'earnings_scope':span.get('earnings_scope'),'earnings_scope_basis':span.get('earnings_scope_basis'),
            'earnings_context':span.get('earnings_context')}
        records.append(native)
    root=records[0];root.update(key='cash_conversion' if key=='cash_conv' else key,display='multiple' if key=='cash_conv' else 'percent')
    cells={(str(row['evidence_id']),row['period_label']):row for row in records[1:]}
    return peers.Company(ticker,ticker,ticker,point.period_label,[root],cells)


@pytest.mark.parametrize('key',['net_margin','cash_conv','roe'])
def test_research_peer_rows_retain_original_qualifications_without_a_mismatched_comparison(key):
    first=research_company(key,'consolidated','F',37996);second=research_company(key,'parent','GOLD',1591588,100)
    original=deepcopy([first,second]);findings,table,_=peers.peer_findings([first,second]);record=table[0]
    assert record['comparison_status']=='not_comparable' and record['comparison_note']
    assert [value['earnings_context']['scope'] for value in record['values']]==['consolidated','parent']
    assert [value['value'] for value in record['values']]==[first.derived[0]['value'],second.derived[0]['value']]
    assert 'while' not in findings[0].claim and 'parent' in findings[0].claim and 'consolidated' in findings[0].claim
    assert [first,second]==original


@pytest.mark.parametrize('scope',['parent','consolidated','common_stockholders'])
def test_research_positive_controls_have_a_complete_same_scope_graph(scope):
    first=research_company('net_margin',scope,'ONE',900001);second=research_company('net_margin',scope,'TWO',900002,100,200)
    _,table,_=peers.peer_findings([first,second]);record=table[0]
    assert record['comparison_status']=='comparable' and all(value['earnings_context']['scope']==scope for value in record['values'])


def test_incompatible_research_values_do_not_gain_spread_salience_from_their_magnitude():
    first=research_company('net_margin','consolidated','F',37996)
    small=research_company('net_margin','parent','GOLD',1591588,100,1)
    large=research_company('net_margin','parent','GOLD',1591588,100,100000000)
    small_findings,_,_=peers.peer_findings([first,small]);large_findings,_,_=peers.peer_findings([first,large])
    assert (small_findings[0].salience,small_findings[0].magnitude)==(large_findings[0].salience,large_findings[0].magnitude)


@pytest.mark.parametrize('failure',['missing graph','wrong role','foreign input'])
def test_research_annotation_without_valid_original_inputs_cannot_establish_comparability(failure):
    first=research_company('net_margin','parent','ONE',900001);second=research_company('net_margin','parent','TWO',900002,100)
    if failure=='missing graph':second.cells={}
    if failure=='wrong role':second.derived[0]['earnings_context']['role']='denominator'
    if failure=='foreign input':next(iter(second.cells.values()))['cik']=900001
    _,table,_=peers.peer_findings([first,second])
    assert table[0]['comparison_status']=='not_comparable'


@pytest.mark.parametrize('unverified',['unknown concept','record taxonomy','span taxonomy'])
def test_intact_amount_with_unverified_attribution_stays_inspectable_but_excluded(unverified):
    selected=observation();point,bundle=observation(ticker='PEER',cik=900002)
    leaf=bundle.citations[1]
    if unverified=='unknown concept':leaf.evidence_span['concept']='IssuerCustomEarnings'
    if unverified=='record taxonomy':leaf.taxonomy='issuer-extension'
    if unverified=='span taxonomy':leaf.evidence_span['taxonomy']='issuer-extension'
    original=bundle.model_copy(deep=True)
    result=median(selected,[(point,bundle)])
    retained=result.excluded[0].observation
    assert result.count==0 and result.value is None and retained is not None
    assert retained.value==0.1 and retained.earnings_context is None and retained.bundle==original


def test_unrelated_source_cannot_be_smuggled_into_an_otherwise_valid_peer_book():
    selected=observation();point,bundle=observation(ticker='PEER',cik=900002)
    unrelated=bundle.citations[1].model_copy(deep=True);unrelated.n='F99'
    bundle.citations.append(unrelated)
    result=median(selected,[(point,bundle)])
    assert result.count==0 and result.excluded[0].observation is None


def test_a_valid_distant_period_is_retained_with_its_own_date_outside_the_median():
    selected=observation();point,bundle=observation(ticker='PEER',cik=900002)
    point.period_start='2025-10-01';point.period_end='2025-12-31';point.period_label='Q4 2025'
    for source in bundle.citations:
        source.period_end='2025-12-31'
        source.evidence_span.update(start_date='2025-10-01',period_end='2025-12-31')
    bundle.citations[0].period_label=point.period_label
    result=median(selected,[(point,bundle)])
    retained=result.excluded[0].observation
    assert result.count==0 and '45 days' in result.excluded[0].reason
    assert retained is not None and retained.bundle==bundle and retained.period_end=='2025-12-31'
    assert retained.earnings_context.scope=='parent' and retained.snapshot_at==CLOCK


@pytest.mark.parametrize('amount,expected',[(-0.024506970614755045,'-2.4507%'),(-0.00028993126957531205,'-0.0289931%')])
def test_peer_prose_preserves_the_nonzero_retained_ford_and_gold_free_cash_flow_margins(amount,expected):
    # Exact dated adapter values, exercised through the public peer findings
    # path. Source/graph identity is checked separately in the offline replay.
    def company(ticker,identifier):
        value={'key':'fcf_margin','period_label':'Q1 2026','value':amount,'unit':'ratio','display':'percent','evidence_id':identifier}
        return peers.Company(ticker,ticker,ticker,'Q1 2026',[value],{})
    findings,table,_=peers.peer_findings([company('ONE','D1'),company('TWO','D2')])
    assert expected in findings[0].claim and all(v['value']==amount for v in table[0]['values'])


@pytest.mark.parametrize('override,expected',[
    ({},'parent'),({'unit':'USD'},'parent'),({'unit':'EUR'},'unknown'),
    ({'taxonomy':'issuer-extension'},'unknown'),({'cik':900099},'unknown'),
])
def test_legacy_embedded_earnings_inherit_only_missing_native_fields(override,expected):
    from fa.peer_earnings import comparison_scope
    company=research_company('net_margin','parent','ONE',900001)
    income=next(row for row in company.cells.values() if row['concept']=='NetIncomeLoss')
    # This is the retained cumulative-original shape: the parent holds native
    # units and issuer metadata, while its exact embedded amounts omit them.
    original={key:income[key] for key in ('concept','form','filed','accession','primary_doc')}
    income.update(derived=True,earnings_scope_basis='same_scope_inputs',derivation_sources=[
        {**original,'value':1000,'start':'2025-10-01','end':'2026-03-31',**override},
        {**original,'value':900,'start':'2025-10-01','end':'2025-12-31'},
    ])
    saved=deepcopy(company)
    evidence={row['evidence_id']:row for row in [*company.cells.values(),*company.derived]}
    assert comparison_scope('net_margin',company.derived[0],evidence)==expected
    assert company==saved


def revenue_concept(concept):
    """The generated net margin with its revenue denominator filed under another concept."""
    point,bundle=observation('net_margin','parent')
    next(row for row in bundle.citations if row.n=='F2').evidence_span['concept']=concept
    return point,bundle


def test_a_utility_net_margin_over_regulated_operating_revenue_keeps_its_earnings_context():
    # DTE and XEL revenue is read from this concept when they file no standard one (fa/statements.py).
    assert assessment('net_margin',*revenue_concept('RegulatedAndUnregulatedOperatingRevenue')).context is not None


def test_a_net_margin_over_lease_income_has_no_verified_earnings_context():
    assert assessment('net_margin',*revenue_concept('OperatingLeaseLeaseIncome')).context is None

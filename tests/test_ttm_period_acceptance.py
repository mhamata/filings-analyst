"""Independent period semantics over explicit normalized source quarters.

Generated dates and amounts are portable controls, not issuer observations.
The separate dated replay binds every retained Ford/GOLD source and derived ID.
"""
from copy import deepcopy
from datetime import date, timedelta

import pytest

from fa import analytics, graph


LABELS=['Q4 2025','Q1 2026','Q2 2026','Q3 2026']
CONCEPTS={'parent':'NetIncomeLoss','consolidated':'ProfitLoss','common_stockholders':'NetIncomeLossAvailableToCommonStockholdersBasic'}
EQUITY={'parent':'StockholdersEquity','consolidated':'StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest','common_stockholders':'CommonStockholdersEquity'}


def book(calendar='calendar',scope='parent'):
    first,days={
        'calendar':('2025-04-01',[91,92,92,90]),
        'noncalendar':('2025-05-01',[92,92,92,89]),
        '52 weeks':('2025-03-30',[91,91,91,91]),
        '53 weeks':('2025-03-23',[91,91,98,91]),
    }[calendar]
    start=date.fromisoformat(first);spans=[]
    for length in days:
        end=start+timedelta(days=length-1);spans.append((start.isoformat(),end.isoformat()));start=end+timedelta(days=1)
    previous=(date.fromisoformat(first)-timedelta(days=1)).isoformat()
    periods=[{'key':'Q:'+previous,'label':'Q3 2025','kind':'quarter','start':None,'end':previous}]
    periods += [{'key':'Q:'+end,'label':label,'kind':'quarter','start':start,'end':end} for label,(start,end) in zip(LABELS,spans)]
    counter=0
    def cell(concept,value,start,end):
        nonlocal counter
        counter+=1
        return {'evidence_id':f'F{counter}','concept':concept,'value':value,'unit':'USD','start':start,'end':end,
            'derived':False,'form':'10-Q','filed':'2026-06-01','accession':'0000900001-26-000001','primary_doc':'fixture.htm',
            'cik':900001,'ticker':'GENERATED','company':'Generated period fixture','taxonomy':'us-gaap'}
    def line(key,concept,values):
        return {'key':key,'label':key.replace('_',' '),'unit':'USD','kind':'duration','tagged':True,
            'cells':{'Q:'+end:cell(concept,value,start,end) for value,(start,end) in zip(values,spans)}}
    income=[line('net_income',CONCEPTS[scope],[10,-1,11,59]),line('revenue','Revenues',[1000]*4)]
    cash=[line('operating_cash_flow','NetCashProvidedByUsedInOperatingActivities',[5,15,25,35]),
        line('capex','PaymentsToAcquirePropertyPlantAndEquipment',[1,2,3,4]),
        line('share_repurchases','PaymentsForRepurchaseOfCommonStock',[2,3,4,5]),
        line('dividends_paid','PaymentsOfDividendsCommonStock',[1]*4)]
    equity={'key':'stockholders_equity','label':'Equity','unit':'USD','kind':'instant','tagged':True,
        'cells':{period['key']:cell(EQUITY[scope],value,None,period['end']) for period,value in zip(periods,[400,420,430,440,500])}}
    flags={'derived_quarters':[],'not_tagged':[],'missing_quarters':[],'restatements':[],'unit_changes':[]}
    tables={kind:{'statement':kind,'label':kind,'periods':deepcopy(periods),'lines':lines,'flags':deepcopy(flags)}
        for kind,lines in [('income',income),('cash_flow',cash),('balance',[equity])]}
    return tables,spans


def source_cells(tables,key):
    return next(line['cells'] for table in tables.values() for line in table['lines'] if line['key']==key)


def run(tables):
    original=deepcopy(tables);result=analytics.analyze(tables)
    assert tables==original
    return result


def find(result,key,label=LABELS[-1]):
    return next((row for row in result.derived if row['key']==key and row['period_label']==label),None)


@pytest.mark.parametrize('calendar',['calendar','noncalendar','52 weeks','53 weeks'])
def test_complete_trailing_year_uses_actual_quarters_and_chronological_source_inputs(calendar):
    tables,spans=book(calendar);result=run(tables);root=find(result,'net_income_ttm')
    cells=source_cells(tables,'net_income');expected=[cells['Q:'+end]['evidence_id'] for _,end in spans]
    assert (root['start'],root['end'],root['inputs'],root['value'])==(spans[0][0],spans[-1][1],expected,79)
    assert [root['formula'].index(label) for label in LABELS]==sorted(root['formula'].index(label) for label in LABELS)


@pytest.mark.parametrize('scope',list(CONCEPTS))
def test_known_earnings_scope_survives_the_complete_trailing_window(scope):
    tables,spans=book(scope=scope);root=find(run(tables),'net_income_ttm')
    assert (root['earnings_scope'],root['earnings_scope_basis'],root['start'])==(scope,'same_scope_inputs',spans[0][0])


def test_normalized_fourth_quarter_start_wins_over_its_cumulative_originals():
    tables,spans=book();first=source_cells(tables,'net_income')['Q:'+spans[0][1]]
    first.update(derived=True,derived_from='year_to_date',derivation_sources=[
        {**deepcopy(first),'value':40,'start':'2024-07-01'},
        {**deepcopy(first),'value':30,'start':'2024-07-01','end':'2025-03-31'},
    ])
    root=find(run(tables),'net_income_ttm')
    assert root['start']=='2025-04-01' and root['value']==79


@pytest.mark.parametrize('failure',['missing quarter','missing start','gap','overlap','too short','wrong units','mixed attribution','unknown attribution','wrong column end'])
def test_incomplete_or_conflicting_windows_withhold_dependent_returns_without_losing_originals(failure):
    tables,spans=book();cells=source_cells(tables,'net_income');first=cells['Q:'+spans[0][1]];second=cells['Q:'+spans[1][1]]
    if failure=='missing quarter':cells.pop('Q:'+spans[1][1])
    if failure=='missing start':first['start']=None
    if failure=='gap':second['start']='2025-07-02'
    if failure=='overlap':second['start']='2025-06-30'
    if failure=='too short':first['start']='2025-05-01'
    if failure=='wrong units':second['unit']='EUR'
    if failure=='mixed attribution':second['concept']='ProfitLoss'
    if failure=='unknown attribution':second['concept']='IssuerCustomEarnings'
    if failure=='wrong column end':
        for table in tables.values():table['periods'][-1]['end']='2026-04-01'
    result=run(tables)
    assert find(result,'net_income_ttm') is None and find(result,'roe') is None
    if failure!='wrong column end':assert find(result,'operating_cash_flow_ttm') is not None


@pytest.mark.parametrize('key,expected',[('free_cash_flow_ttm',70),('capital_returned_ttm',18)])
def test_combined_trailing_amounts_retain_the_shared_full_duration(key,expected):
    tables,spans=book();result=run(tables);root=find(result,key);evidence={row['evidence_id']:row for row in result.derived}
    assert (root['start'],root['end'],root['value'])==(spans[0][0],spans[-1][1],expected)
    assert all((evidence[identifier]['start'],evidence[identifier]['end'])==(root['start'],root['end']) for identifier in root['inputs'])


def test_two_individually_valid_but_different_cash_windows_cannot_be_combined():
    tables,_=book()
    for cell in source_cells(tables,'capex').values():
        cell['start']=(date.fromisoformat(cell['start'])+timedelta(days=1)).isoformat()
        cell['end']=(date.fromisoformat(cell['end'])+timedelta(days=1)).isoformat()
    result=run(tables)
    assert find(result,'free_cash_flow_ttm') is None and find(result,'operating_cash_flow_ttm') is not None


@pytest.mark.parametrize('calendar',['calendar','noncalendar','52 weeks','53 weeks'])
def test_quarterly_return_on_equity_brackets_the_complete_source_earnings_year(calendar):
    tables,spans=book(calendar);root=find(run(tables),'roe');equity=source_cells(tables,'stockholders_equity')
    first=(date.fromisoformat(spans[0][0])-timedelta(days=1)).isoformat()
    assert (root['start'],root['end'],root['value'])==(spans[0][0],spans[-1][1],79/450)
    assert root['inputs'][1:]==[equity['Q:'+spans[-1][1]]['evidence_id'],equity['Q:'+first]['evidence_id']]


@pytest.mark.parametrize('failure',['prior day earlier','prior day later','current day earlier','equity duration','foreign units','foreign attribution'])
def test_altered_equity_brackets_do_not_acquire_a_return_for_the_selected_year(failure):
    tables,spans=book();equity=source_cells(tables,'stockholders_equity');prior=next(iter(equity.values()));current=equity['Q:'+spans[-1][1]]
    if failure=='prior day earlier':prior['end']='2025-03-30'
    if failure=='prior day later':prior['end']='2025-04-01'
    if failure=='current day earlier':current['end']='2026-03-30'
    if failure=='equity duration':prior['start']='2025-01-01'
    if failure=='foreign units':prior['unit']='EUR'
    if failure=='foreign attribution':prior['concept']='StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest'
    result=run(tables)
    assert find(result,'roe') is None and find(result,'net_income_ttm') is not None


def test_zero_total_earnings_are_a_recorded_amount_not_a_missing_window():
    tables,spans=book()
    for cell,value in zip(source_cells(tables,'net_income').values(),[-5,0,1,4]):cell['value']=value
    root=find(run(tables),'net_income_ttm')
    assert root['value']==0 and root['start']==spans[0][0]


@pytest.mark.parametrize('key',['net_income_ttm','free_cash_flow_ttm','roe'])
def test_calculation_citations_retain_full_period_chronology_and_native_amount(key):
    tables,spans=book();result=run(tables);root=find(result,key)
    evidence={cell['evidence_id']:cell for table in tables.values() for line in table['lines'] for cell in line['cells'].values()}
    evidence.update({row['evidence_id']:row for row in result.derived})
    citation=graph.derived_citation(root,evidence)
    assert (citation['evidence_span']['start_date'],citation['period_end'],citation['inputs'],citation['value'])==(spans[0][0],spans[-1][1],root['inputs'],root['value'])
    assert citation['evidence_span']['inputs']==root['inputs'] and citation['formula']==root['formula']


def test_withheld_window_does_not_renumber_an_independent_existing_calculation():
    tables,_=book();before=run(tables)
    next(iter(source_cells(tables,'net_income').values()))['start']=None
    after=run(tables)
    assert find(after,'capital_returned_ttm')==find(before,'capital_returned_ttm')

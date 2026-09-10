"""Reviewed manual ingestion behavior with fake I/O; never spends or connects."""
from copy import deepcopy
from dataclasses import replace
from datetime import date
from types import SimpleNamespace

import pytest

from fa import ingest, pipeline, public_ingestion as policy
from fa.ingestion_budget import IngestionBudgetExceeded
from fa.ingestion_jobs import ProviderQuotaExhausted, try_claim_filing, mark_filing_failed, IngestionError
from tests.ingestion_helpers import budget_settings, fake_budget


@pytest.mark.parametrize('today,expected', [(date(2026,9,9),'2021-09-09'), (date(2024,2,29),'2019-02-28'), (date(2025,3,1),'2020-03-01')])
def test_five_year_cutoff_uses_calendar_dates(today, expected):
    assert policy.five_years_ago(today) == expected


@pytest.mark.parametrize('field,value', [('ingest_max_input_tokens',200000), ('ingest_max_usd',2), ('ingest_embedding_usd_per_million',2), ('public_ingest_filing_limit',3)])
def test_a_changed_allowance_requires_a_new_review(field, value):
    configuration = budget_settings()
    reviewed = policy.ingestion_policy(configuration)
    with pytest.raises(policy.IngestionPolicyChanged):
        policy.require_reviewed_policy(replace(configuration, **{field:value}), reviewed)


def test_the_click_boundary_survives_midnight_without_expanding_the_scope(monkeypatch):
    configuration = budget_settings()
    reviewed = policy.ingestion_policy(configuration, since_date='2021-09-08')
    monkeypatch.setattr(policy, 'five_years_ago', lambda: '2021-09-09')
    assert policy.require_reviewed_policy(configuration, reviewed)['since_date'] == '2021-09-08'


def test_policy_binds_forms_model_cost_and_no_generation():
    reviewed = policy.ingestion_policy(budget_settings())
    assert (reviewed['supported_forms'], reviewed['scope'], reviewed['sdk_retries'], reviewed['requires_user_key']) == (['10-K','10-K/A','10-Q','10-Q/A','8-K'], 'embedding_input_only', 0, True)


def test_public_pipeline_never_inherits_an_operator_key(monkeypatch):
    monkeypatch.setattr(pipeline, '_effective_key', lambda key: 'sk-operator')
    monkeypatch.setattr(ingest, 'ingest_ticker', lambda *a, **kw: pytest.fail('ingest called'))
    with pytest.raises(RuntimeError, match='own OpenAI key'):
        pipeline.ingest('ACME', policy=policy.ingestion_policy(budget_settings()))


class Result:
    def __init__(self, row=None, rows=None): self.row, self.rows = row, rows or []
    def fetchone(self): return self.row
    def fetchall(self): return self.rows


class Connection:
    def __init__(self):
        self.calls=[]; self.closed=False; self.commits=0; self.rollbacks=0
        self.lock_available=True; self.claimed=[]; self.failed=[]; self.finished=[]
    def execute(self, query, params=()):
        sql=' '.join(query.split()); self.calls.append((sql,params))
        if 'pg_try_advisory_lock' in sql: return Result((self.lock_available,))
        if 'pg_advisory_unlock' in sql: return Result((True,))
        if "update filings f set status = 'processing'" in sql:
            self.claimed.append(params[0]); return Result((params[0],))
        if "update filings set status = 'failed'" in sql:
            self.failed.append(params); return Result()
        if 'select accession from filings' in sql: return Result(rows=[('a',),('b',),('c',)])
        if 'from (select f.status' in sql: return Result((5,len(self.finished),1))
        raise AssertionError(sql)
    def commit(self): self.commits+=1
    def rollback(self): self.rollbacks+=1
    def close(self): self.closed=True


def test_transfer_lock_is_held_on_the_worker_connection():
    conn=Connection()
    policy.acquire_public_ingestion_lock(conn)
    conn.commit()
    assert conn.calls == [('select pg_try_advisory_lock_shared(%s)', (761934820159,))]


def test_an_active_transfer_stops_before_a_lock_or_external_read(monkeypatch):
    conn=Connection(); monkeypatch.setenv('CORPUS_TRANSFER_ACTIVE','1')
    with pytest.raises(policy.IngestionMaintenance): policy.acquire_public_ingestion_lock(conn)
    assert conn.calls == []


def test_an_exclusive_transfer_lock_refuses_a_manual_worker():
    conn=Connection(); conn.lock_available=False
    with pytest.raises(policy.IngestionMaintenance): policy.acquire_public_ingestion_lock(conn)
    assert not conn.commits


def test_manual_claim_is_scoped_and_preserves_existing_source_ids():
    conn=Connection()
    assert try_claim_filing(conn,'a', manual_scope=(42,'2021-09-08'),allow_automatic_retry=False)
    query,params=conn.calls[-1]
    assert params == ('a',42,'2021-09-08',900)
    assert all(guard in query for guard in ['retryable = false','attempt_count = attempt_count + 1',"status in ('pending','failed','skipped')",'filing_date >= %s','next_retry_at <= now()', 'not exists (select 1 from chunks', "form = '8-K' and items like", "status = 'processing'"])
    assert "status = 'ingested'" not in query and 'attempt_count = 0' not in query


def test_manual_failures_do_not_schedule_unattended_retries():
    conn=Connection()
    mark_filing_failed(conn,'a',IngestionError('Timeout','safe',True),allow_automatic_retry=False)
    assert conn.failed[0][2] is False and conn.failed[0][4] is False


@pytest.fixture
def worker(monkeypatch):
    conn=Connection(); calls=[]
    monkeypatch.setattr(ingest,'connect',lambda:conn)
    monkeypatch.setattr(ingest,'EdgarClient',lambda:SimpleNamespace(ticker_map=lambda:{'ACME':{'cik':42,'name':'Generated Co'}},submissions=lambda cik:{}))
    monkeypatch.setattr(ingest,'get_embeddings',lambda **kw: calls.append(('embedder',kw)))
    monkeypatch.setattr(ingest,'upsert_company',lambda *a,**kw:None)
    monkeypatch.setattr(ingest,'register_filings',lambda *a,**kw:3)
    monkeypatch.setattr(ingest.facts,'load_companyfacts',lambda *a:17)
    monkeypatch.setattr(ingest,'company_readiness',lambda *a:SimpleNamespace(as_dict=lambda:{'ready':True}))
    def run(error=None, limit=None, busy=None):
        progress=[]
        def filing(*args, **kwargs):
            accession=args[4]; calls.append((accession,kwargs))
            if accession=='b' and error: raise error
            conn.finished.append(accession); return 10
        monkeypatch.setattr(ingest,'ingest_filing',filing)
        if busy:
            original=ingest.try_claim_filing
            monkeypatch.setattr(ingest,'try_claim_filing',lambda c,a,**kw:False if a==busy else original(c,a,**kw))
        result=ingest.ingest_ticker('acme',since='2021-09-08',budget=fake_budget(),api_key='sk-test',public_run=True,limit=limit,progress=lambda *args:progress.append(args))
        return result,progress
    return conn,calls,run


@pytest.mark.parametrize('error,reason', [(IngestionBudgetExceeded('bounded'),'embedding_budget'),(ProviderQuotaExhausted(),'provider_quota')])
def test_a_cost_stop_preserves_completed_work_and_stops_before_the_next_filing(worker,error,reason):
    conn,calls,run=worker; result,progress=run(error)
    assert (result['filings_ingested'],result['failed'],result['chunks'],result['fact_rows'],result['remaining_filings'],result['stopped_reason']) == (1,1,10,17,1,reason)
    assert conn.claimed == ['a','b'] and conn.closed
    assert result['scope_gaps']==4 and result['protected_filings']==1
    assert result['embedding_budget']['max_usd']=='1'


def test_an_individual_failed_filing_does_not_hide_later_success(worker):
    conn,calls,run=worker; result,progress=run(ValueError('generated invalid HTML'))
    assert (result['filings_ingested'],result['failed'],result['stopped_reason']) == (2,1,None)
    assert conn.claimed==['a','b','c'] and conn.closed


def test_a_count_cap_reports_unprocessed_filings(worker):
    conn,calls,run=worker; result,progress=run(limit=1)
    assert (result['filings_ingested'],result['remaining_filings'],result['stopped_reason']) == (1,2,'filing_limit')


def test_a_busy_filing_remains_unprocessed_without_being_rewritten(worker):
    conn,calls,run=worker; result,progress=run(busy='b')
    assert (result['filings_ingested'],result['remaining_filings'],result['attempts'][1]['state']) == (2,1,'busy')


def test_progress_and_all_worker_selection_share_the_reviewed_date(worker):
    conn,calls,run=worker; result,progress=run()
    selection=[(q,p) for q,p in conn.calls if 'select accession from filings' in q]
    assert all('filing_date >= %s' in q and p[1]=='2021-09-08' for q,p in selection)
    assert progress[0][0]=='Discovering filings' and progress[-1][0]=='Indexing filing 3 of 3'
    assert all(kw['allow_automatic_retry'] is False for a,kw in calls if a!='embedder')


def test_refused_transfer_lock_closes_connection_before_source_or_company_work(worker):
    conn,calls,run=worker; conn.lock_available=False
    with pytest.raises(policy.IngestionMaintenance): run()
    assert conn.closed and not conn.claimed and len(conn.calls)==1


@pytest.mark.parametrize('error_type,status', [('AuthenticationError',401),('PermissionDeniedError',403)])
def test_a_provider_access_rejection_stops_after_the_first_rejected_filing(worker,error_type,status):
    import httpx
    import openai
    response=httpx.Response(status,request=httpx.Request('POST','https://api.openai.com/v1/embeddings'))
    error=getattr(openai,error_type)('generated key failure',response=response,body=None)
    conn,calls,run=worker; result,progress=run(error)
    assert (result['filings_ingested'],result['failed'],result['remaining_filings'],result['stopped_reason']) == (1,1,1,'provider_access')
    assert conn.claimed == ['a','b'] and conn.closed
    assert result['attempts'][1]['error']['error_type']=='ProviderAccessDenied'


def test_a_sec_forbidden_response_is_not_mislabelled_as_a_key_failure(worker):
    import requests
    response=requests.Response(); response.status_code=403; response.url='https://www.sec.gov/Archives/generated'
    error=requests.HTTPError('generated source denial',response=response)
    conn,calls,run=worker; result,progress=run(error)
    assert (result['filings_ingested'],result['failed'],result['stopped_reason']) == (2,1,None)


def test_new_manual_registrations_cannot_become_an_unattended_retry_queue():
    from tests.test_ingestion_integrity import _RegisterConnection
    connection=_RegisterConnection([1,0])
    filings=[{'accession':name,'form':'10-Q','filing_date':'2026-04-01','report_date':'2026-03-31','items':'','primary_doc':'generated.htm'} for name in ['new','existing']]
    client=SimpleNamespace(iter_filings=lambda *a,**kw:iter(filings))
    assert ingest.register_filings(connection,client,42,'2021-09-08',allow_automatic_retry=False)==1
    updates=[params for sql,params in connection.calls if 'set retryable = false' in sql]
    assert updates==[(['new'],)] and connection.commits==1

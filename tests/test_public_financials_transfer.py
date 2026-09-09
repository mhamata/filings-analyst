"""Offline phase boundaries; real PostgreSQL rehearsal is retained separately."""
from copy import deepcopy
import hashlib
from types import SimpleNamespace

import pytest
from psycopg.pq import TransactionStatus

from scripts import transfer_public_financials as phase
from scripts import transfer_public_corpus as full


@pytest.fixture(autouse=True)
def no_database(monkeypatch):
    monkeypatch.setattr(full.psycopg,'connect',lambda *a,**k:pytest.fail('Offline tests must not connect'))


class Result:
    def __init__(self,rows=()):self.rows=list(rows)
    def fetchone(self):return self.rows.pop(0)


class Connection:
    def __init__(self):
        self.info=SimpleNamespace(transaction_status=TransactionStatus.IDLE)
        self.commands=[];self.commits=0;self.rollbacks=0;self.saved=[];self.pending=[]
    def execute(self,query,params=()):
        text=query.as_string() if hasattr(query,'as_string') else query
        self.commands.append((text,params))
        if text.startswith('begin'):self.pending=deepcopy(self.saved)
        if 'ingestion_jobs' in text:return Result([(False,)])
        if text.startswith('insert into corpus_versions'):return Result([(91,)])
        return Result()
    def commit(self):self.saved=deepcopy(self.pending);self.commits+=1
    def rollback(self):self.pending=deepcopy(self.saved);self.rollbacks+=1


def prepared(monkeypatch,count=2):
    monkeypatch.setattr(phase,'_rows',lambda connection,table,*a,**k:
        [{'cik':i,'ticker':str(i)} for i in range(1,count+1)] if table=='companies' else [])
    monkeypatch.setattr(phase,'_query',lambda *a,**k:[])


@pytest.mark.parametrize('kwargs',[{'apply':True},{'ciks':[1,1]},{'ciks':[True]},
    {'transfer_id':'bad\n'},{'max_company_bytes':0}])
def test_invalid_phase_authority_or_scope_does_not_touch_connections(kwargs):
    source,target=Connection(),Connection()
    with pytest.raises(phase.TransferError):
        phase.transfer_public_financials(source,target,**{'transfer_id':'fixture',**kwargs})
    assert (source.commands,target.commands)==([],[])


def test_phase_reuses_the_rehearsed_company_and_fact_methods_without_calling_prose(monkeypatch):
    worker=phase.FinancialsTransfer(Connection(),Connection(),1,'fixture',False,lambda _:None,1000,'scope')
    called=[]
    monkeypatch.setattr(phase,'_query',lambda *a,**k:[])
    monkeypatch.setattr(worker,'companies',lambda *a:called.append('companies'))
    monkeypatch.setattr(worker,'facts',lambda:called.append('facts'))
    for name in ('filings','documents','provisional'):
        monkeypatch.setattr(worker,name,lambda *a:pytest.fail('Financials phase reached prose'))
    result=worker.run({},[])
    assert (called,result['phase'],phase.FinancialsTransfer.companies is full.CompanyTransfer.companies,
        phase.FinancialsTransfer.facts is full.CompanyTransfer.facts)==(['companies','facts'],'companies_aliases_facts_only',True,True)


def test_dry_run_has_no_live_commit_or_corpus_lock(monkeypatch):
    prepared(monkeypatch)
    monkeypatch.setattr(phase.FinancialsTransfer,'run',lambda w,*a:{'cik':w.cik,'source_sha256':str(w.cik),'counts':{'facts_new':2}})
    source,target=Connection(),Connection()
    result=phase.transfer_public_financials(source,target,transfer_id='fixture')
    assert (result['counts'],target.commits,target.rollbacks,
        any('lock table' in text for text,_ in target.commands))==({'facts_new':4},0,2,False)


def test_failed_second_company_preserves_only_the_first_atomic_commit(monkeypatch):
    prepared(monkeypatch)
    def run(worker,*args):
        worker.destination.pending.append(worker.cik)
        if worker.cik==2:raise phase.TransferError('Synthetic failure')
        return {'cik':worker.cik,'source_sha256':'one','counts':{}}
    monkeypatch.setattr(phase.FinancialsTransfer,'run',run)
    source,target=Connection(),Connection()
    with pytest.raises(phase.TransferError):
        phase.transfer_public_financials(source,target,transfer_id='fixture',apply=True,writers_stopped=True)
    assert (target.saved,target.commits,target.rollbacks)==([1],1,1)


def test_company_and_final_receipts_are_separate_from_the_full_transfer(monkeypatch):
    prepared(monkeypatch,1)
    monkeypatch.setattr(phase.FinancialsTransfer,'run',lambda w,*a:{'cik':1,'source_sha256':'one','counts':{}})
    source,target=Connection(),Connection()
    result=phase.transfer_public_financials(source,target,transfer_id='fixture',apply=True,writers_stopped=True)
    inserts=[params for text,params in target.commands if text.startswith('insert into corpus_versions')]
    locks=[text for text,_ in target.commands if text.startswith('lock table')]
    assert (phase.REASON!=full.REASON,inserts[0][0],locks,result['phase'])==(True,
        'public financials transfer completed',['lock table companies,company_tickers,facts,corpus_versions in share row exclusive mode'],
        'companies_aliases_facts_only')


def test_changed_scope_cannot_start_an_additional_company_batch(monkeypatch):
    prepared(monkeypatch)
    monkeypatch.setattr(phase,'_query',lambda *a,**k:[{'metadata':{'scope_sha256':'other-scope'}}])
    monkeypatch.setattr(phase.FinancialsTransfer,'run',lambda *a:pytest.fail('Changed scope reached company'))
    source,target=Connection(),Connection()
    with pytest.raises(phase.TransferError,match='different company selection'):
        phase.transfer_public_financials(source,target,transfer_id='fixture',apply=True,writers_stopped=True)
    assert target.commits==0


def test_matching_completed_company_receipt_is_not_replaced(monkeypatch):
    worker=phase.FinancialsTransfer(Connection(),Connection(),1,'fixture',True,lambda _:None,1000,'scope')
    monkeypatch.setattr(phase,'_query',lambda *a,**k:[{'id':77,'metadata':{'source_sha256':hashlib.sha256().hexdigest()}}])
    monkeypatch.setattr(worker,'companies',lambda *a:None)
    monkeypatch.setattr(worker,'facts',lambda:None)
    worker.run({},[])
    assert (worker.version,worker.destination.commands)==(77,[])


def test_changed_company_source_cannot_be_acknowledged_by_an_old_receipt(monkeypatch):
    worker=phase.FinancialsTransfer(Connection(),Connection(),1,'fixture',True,lambda _:None,1000,'scope')
    monkeypatch.setattr(phase,'_query',lambda *a,**k:[{'id':77,'metadata':{'source_sha256':'old-source'}}])
    monkeypatch.setattr(worker,'companies',lambda *a:None)
    monkeypatch.setattr(worker,'facts',lambda:worker.record({'fact':'changed'}))
    with pytest.raises(phase.TransferError,match='Source financials changed'):worker.run({},[])
    assert worker.destination.commands==[]

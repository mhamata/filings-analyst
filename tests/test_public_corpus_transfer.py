"""Offline transfer boundaries; actual PostgreSQL COPY/joins require a disposable trial.

No test connects to a database. Synthetic connection doubles exercise atomic
transaction/receipt behavior; the binary stream test preserves exact bytes.
"""
from copy import deepcopy
from datetime import date
from decimal import Decimal
import hashlib
from types import SimpleNamespace

import pytest
from psycopg.pq import TransactionStatus

from scripts import transfer_public_corpus as transfer


@pytest.fixture(autouse=True)
def no_database_connections(monkeypatch):
    monkeypatch.setattr(transfer.psycopg, 'connect', lambda *args, **kwargs: pytest.fail('Tests must not connect to a database'))


def filing(status='failed'):
    row = dict.fromkeys(transfer.FILING)
    row.update(accession='0000000001-26-000001', cik=1, form='10-Q', filing_date=date(2026,8,1),
        report_date=date(2026,6,30), status=status, attempt_count=3, max_attempts=3, retryable=True,
        next_retry_at='2026-08-02', error_code='ProviderQuotaExhausted', corpus_version_id=99)
    return row


@pytest.mark.parametrize('status', ['processing','pending','invented'])
def test_unfinished_registrations_cannot_create_new_live_work(status):
    assert transfer.safe_filing(filing(status), 100) is None


@pytest.mark.parametrize('status', ['failed','skipped','ingested'])
def test_imported_filing_retains_its_history_but_cannot_be_retried_implicitly(status):
    original=filing(status)
    result=transfer.safe_filing(original, 100)
    assert (result['status'],result['attempt_count'],result['filing_date'],result['retryable'],result['next_retry_at'],result['corpus_version_id'],original['retryable']) == (
        status,3,date(2026,8,1),False,None,100,True)


def test_private_error_details_and_unknown_provenance_are_not_transfer_columns():
    assert all(name not in fields for fields in transfer.TABLES.values() for name in ('error_detail','metadata','question','session_id','answer'))


def test_an_error_message_cannot_masquerade_as_a_portable_error_class():
    row=filing();row['error_code']='ProviderError: key=secret'
    assert transfer.safe_filing(row,100)['error_code'] is None


def test_equal_source_hash_does_not_erase_a_different_document_length():
    source={'content_sha256':'a'*64,'char_len':120}; hosted={**source,'char_len':121}
    assert transfer.differing_fields(source,hosted,('content_sha256','char_len')) == ['char_len']


def test_decimal_precision_and_unknown_dates_survive_public_receipt_encoding():
    value={'val':Decimal('12345678901234567890.123456789'),'start_date':None,'end_date':date(2026,6,30)}
    assert transfer.canonical(value) == b'{"end_date":"2026-06-30","start_date":null,"val":"12345678901234567890.123456789"}'


def test_fact_key_keeps_nullable_source_identity_and_indexable_required_fields():
    rendered=transfer._key_equal('s','d',transfer.FACT_KEY).as_string()
    assert ('"s"."start_date" is not distinct from "d"."start_date"' in rendered,
            '"s"."accession" is not distinct from "d"."accession"' in rendered,
            '"s"."cik" = "d"."cik"' in rendered) == (True,True,True)


class Result:
    def __init__(self, rows=(), names=()):
        self.rows=list(rows);self.description=[SimpleNamespace(name=name) for name in names]
    def fetchone(self): return self.rows.pop(0) if self.rows else None
    def fetchall(self): values=self.rows;self.rows=[];return values


class Connection:
    def __init__(self):
        self.info=SimpleNamespace(transaction_status=TransactionStatus.IDLE)
        self.commands=[];self.commits=0;self.rollbacks=0
        self.persisted={'public':[], 'private':{'query':{'id':7,'answer':'do not transfer or replace'}}}
        self.pending=deepcopy(self.persisted)
        self.version=200
    def execute(self,query,params=()):
        text=query.as_string() if hasattr(query,'as_string') else query
        self.commands.append((text,params))
        if text.startswith('begin'):self.pending=deepcopy(self.persisted)
        if "ingestion_jobs where status='running'" in text:return Result([(False,)])
        if text.startswith('insert into corpus_versions'):
            self.version+=1;return Result([(self.version,)])
        return Result()
    def commit(self):self.commits+=1;self.persisted=deepcopy(self.pending)
    def rollback(self):self.rollbacks+=1;self.pending=deepcopy(self.persisted)


def company_rows(monkeypatch, count=2):
    monkeypatch.setattr(transfer,'_rows',lambda conn,table,fields,*args,**kwargs:
        [{'cik':index,'ticker':f'ISSUER{index}'} for index in range(1,count+1)] if table=='companies' else [])
    monkeypatch.setattr(transfer,'_query',lambda *args,**kwargs: [])


@pytest.mark.parametrize('options', [{'apply':True},{'apply':True,'writers_stopped':1},{'transfer_id':'bad\n'},
    {'ciks':[1,1]},{'ciks':[True]},{'ciks':[]},{'max_company_bytes':0}])
def test_invalid_scope_or_apply_authority_is_rejected_before_any_connection_work(options):
    source,destination=Connection(),Connection()
    settings={'transfer_id':'fixture',**options}
    with pytest.raises(transfer.TransferError): transfer.transfer_public_corpus(source,destination,**settings)
    assert (source.commands,destination.commands) == ([],[])


def test_one_connection_cannot_be_both_source_and_destination():
    connection=Connection()
    with pytest.raises(transfer.TransferError):transfer.transfer_public_corpus(connection,connection,transfer_id='fixture')
    assert connection.commands == []


def test_dry_run_rolls_back_each_company_without_live_locks_or_versions(monkeypatch):
    company_rows(monkeypatch)
    def run(worker,*args):
        assert worker.apply is False
        return {'cik':worker.cik,'source_sha256':str(worker.cik),'counts':{'facts_new':2}}
    monkeypatch.setattr(transfer.CompanyTransfer,'run',run)
    source,destination=Connection(),Connection()
    before=deepcopy(destination.persisted)
    result=transfer.transfer_public_corpus(source,destination,transfer_id='fixture')
    assert (result['applied'],result['counts'],destination.commits,destination.rollbacks,destination.persisted,
        any('lock table' in text or 'insert into corpus_versions' in text for text,_ in destination.commands)) == (
        False,{'facts_new':4},0,2,before,False)


def test_failed_second_company_preserves_the_first_commit_and_every_private_row(monkeypatch):
    company_rows(monkeypatch)
    def run(worker,*args):
        worker.destination.pending['public'].append(worker.cik)
        if worker.cik==2:raise transfer.TransferError('Synthetic second-company failure')
        return {'cik':worker.cik,'source_sha256':'first','counts':{'facts_new':2}}
    monkeypatch.setattr(transfer.CompanyTransfer,'run',run)
    source,destination=Connection(),Connection(); private=deepcopy(destination.persisted['private'])
    with pytest.raises(transfer.TransferError):
        transfer.transfer_public_corpus(source,destination,transfer_id='fixture',apply=True,writers_stopped=True)
    assert (destination.persisted,destination.commits,destination.rollbacks,source.rollbacks) == (
        {'public':[1],'private':private},1,1,1)


def test_success_appends_one_final_version_after_all_atomic_company_commits(monkeypatch):
    company_rows(monkeypatch)
    monkeypatch.setattr(transfer.CompanyTransfer,'run',lambda worker,*args:{'cik':worker.cik,'source_sha256':str(worker.cik),'counts':{'documents_conflicts':1}})
    source,destination=Connection(),Connection()
    result=transfer.transfer_public_corpus(source,destination,transfer_id='fixture',apply=True,writers_stopped=True)
    inserts=[params for text,params in destination.commands if text.startswith('insert into corpus_versions')]
    assert (result['outcome'],result['counts'],destination.commits,len(inserts),inserts[0][0]) == (
        'completed_with_conflicts',{'documents_conflicts':2},3,1,transfer.FINAL_REASON)


def test_lost_progress_acknowledgement_does_not_undo_a_committed_batch(monkeypatch):
    company_rows(monkeypatch,1)
    def run(worker,*args):
        worker.destination.pending['public'].append(worker.cik)
        return {'event':'company_complete','cik':worker.cik,'source_sha256':'first','counts':{}}
    monkeypatch.setattr(transfer.CompanyTransfer,'run',run)
    source,destination=Connection(),Connection()
    def progress(value):raise OSError('Synthetic log write failure after commit')
    with pytest.raises(OSError):transfer.transfer_public_corpus(source,destination,transfer_id='fixture',apply=True,writers_stopped=True,progress=progress)
    assert (destination.persisted['public'],destination.commits,source.rollbacks) == ([1],1,1)


class Stream:
    def __init__(self,frames=()):self.frames=frames;self.written=[]
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def __iter__(self):return iter(self.frames)
    def write(self,value):self.written.append(bytes(value))


class CopyCursor:
    def __init__(self,stream):self.stream=stream;self.queries=[]
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def copy(self,query):self.queries.append(query.as_string());return self.stream


def copy_worker(frames,max_bytes):
    source,destination=Connection(),Connection()
    reader,writer=CopyCursor(Stream(frames)),CopyCursor(Stream())
    source.cursor=lambda:reader;destination.cursor=lambda:writer
    worker=transfer.CompanyTransfer(source,destination,1,'fixture',False,lambda _:None,max_bytes)
    return worker,reader,writer


def test_binary_copy_transports_exact_bytes_without_vector_or_decimal_reencoding():
    body=b'PGCOPY\n\xff\r\n\x00\x80\x00\x00\x00'+bytes(range(256))
    worker,reader,writer=copy_worker([memoryview(body[:31]),memoryview(body[31:])],1000)
    worker.copy_stage('chunks',transfer.CHUNK,transfer.sql.SQL('document_id=1'),transfer.sql.Identifier('ordinal'))
    assert (b''.join(writer.stream.written),worker.copied_bytes,'tsv' in writer.queries[0],reader.queries[0].endswith('to stdout (format binary)')) == (body,len(body),False,True)


def test_a_copy_frame_over_the_byte_bound_is_not_written():
    worker,reader,writer=copy_worker([b'ab',b'cdef'],4)
    with pytest.raises(transfer.TransferError):worker.copy_stage('facts',transfer.FACT,transfer.sql.SQL('cik=1'),transfer.sql.Identifier('id'))
    assert writer.stream.written == [b'ab']


def batch_worker(monkeypatch,receipt=None,value='unchanged'):
    source,destination=Connection(),Connection()
    worker=transfer.CompanyTransfer(source,destination,1,'fixture',True,lambda _:None,1000)
    monkeypatch.setattr(transfer,'_query',lambda *args,**kwargs: [receipt] if receipt else [])
    monkeypatch.setattr(worker,'companies',lambda *args:worker.record({'public':value}))
    monkeypatch.setattr(worker,'filings',lambda: {})
    monkeypatch.setattr(worker,'documents',lambda *args:None)
    monkeypatch.setattr(worker,'facts',lambda:None)
    monkeypatch.setattr(worker,'provisional',lambda:None)
    return worker,destination


def test_a_verified_batch_retry_reuses_its_version_and_cannot_duplicate_it(monkeypatch):
    original,destination=batch_worker(monkeypatch)
    first=original.run({},[])
    retry,target=batch_worker(monkeypatch,{'id':321,'metadata':{'source_sha256':first['source_sha256']}})
    second=retry.run({},[])
    assert (first['source_sha256']==second['source_sha256'],retry.version,
        any(text.startswith('insert into corpus_versions') or text.startswith('update corpus_versions') for text,_ in target.commands)) == (True,321,False)


def test_changed_source_content_cannot_reuse_a_completed_batch_identity(monkeypatch):
    worker,destination=batch_worker(monkeypatch,{'id':321,'metadata':{'source_sha256':'0'*64}},'changed')
    with pytest.raises(transfer.TransferError,match='Source company changed'):worker.run({},[])
    assert not any(text.startswith('update corpus_versions') for text,_ in destination.commands)


def test_cli_never_echoes_a_driver_exception_or_secret(monkeypatch,capsys):
    monkeypatch.setenv('CORPUS_SOURCE_DSN','source-secret');monkeypatch.setenv('CORPUS_DESTINATION_DSN','target-secret')
    def failed(*args,**kwargs):raise RuntimeError('source-secret target-secret private copied payload')
    monkeypatch.setattr(transfer.psycopg,'connect',failed)
    with pytest.raises(SystemExit):transfer.main(['--transfer-id','fixture'])
    assert capsys.readouterr().out == '{"event":"transfer_failed","error_code":"RuntimeError"}\n'


def test_scalar_queries_accept_a_callers_dictionary_row_factory():
    assert transfer._scalar(Result([{'count': 17}], ['count'])) == 17


def test_resuming_a_different_company_selection_refuses_before_live_company_work(monkeypatch):
    company_rows(monkeypatch, 2)
    original_scope=hashlib.sha256(transfer.canonical({'format':1,'ciks':[1]})).hexdigest()
    monkeypatch.setattr(transfer,'_query',lambda *args,**kwargs:[{'metadata':{'scope_sha256':original_scope}}])
    monkeypatch.setattr(transfer.CompanyTransfer,'run',lambda *args:pytest.fail('A changed selection must not write a company'))
    source,destination=Connection(),Connection(); events=[]
    with pytest.raises(transfer.TransferError,match='different company selection'):
        transfer.transfer_public_corpus(source,destination,transfer_id='fixture',apply=True,writers_stopped=True,progress=events.append)
    assert (destination.commits,events[0]['event'],events[0]['phase']) == (0,'company_failed','preflight')


def test_retry_of_the_same_scope_retains_the_completed_final_receipt(monkeypatch):
    company_rows(monkeypatch, 1)
    scope=hashlib.sha256(transfer.canonical({'format':1,'ciks':[1]})).hexdigest()
    digest=hashlib.sha256(transfer.canonical([(1,'same-source')])).hexdigest()
    def query(connection,statement,params=()):
        metadata={'scope_sha256':scope,'source_sha256':digest}
        return [{'id':219,'metadata':metadata}]
    monkeypatch.setattr(transfer,'_query',query)
    monkeypatch.setattr(transfer.CompanyTransfer,'run',lambda worker,*args:{'cik':1,'source_sha256':'same-source','counts':{}})
    source,destination=Connection(),Connection()
    result=transfer.transfer_public_corpus(source,destination,transfer_id='fixture',apply=True,writers_stopped=True)
    assert (result['corpus_version_id'],destination.commits,
        any(text.startswith('insert into corpus_versions') for text,_ in destination.commands)) == (219,2,False)


def test_failed_company_reports_safe_phase_and_sqlstate_without_driver_payload(monkeypatch):
    company_rows(monkeypatch,1)
    def failed(worker,*args):
        worker.phase='facts'
        error=RuntimeError('password and secret copied values')
        error.sqlstate='23505'
        raise error
    monkeypatch.setattr(transfer.CompanyTransfer,'run',failed)
    source,destination=Connection(),Connection();events=[]
    with pytest.raises(RuntimeError):
        transfer.transfer_public_corpus(source,destination,transfer_id='fixture',apply=True,writers_stopped=True,progress=events.append)
    assert events == [{'event':'company_failed','cik':1,'phase':'facts','error_code':'RuntimeError','sqlstate':'23505'}]


def document_worker(monkeypatch, source_differences, vector_differences):
    source,destination=Connection(),Connection();events=[]
    document={key:None for key in transfer.DOCUMENT}
    document.update(id=99,accession='0000000001-26-000001',filename='fixture.htm',
        url='https://www.sec.gov/Archives/edgar/data/1/000000000126000001/fixture.htm',
        doc_type='primary',char_len=123,content_sha256='a'*64)
    hosted={**document,'id':7}
    monkeypatch.setattr(transfer,'_rows',lambda conn,*args,**kwargs:[document if conn is source else hosted])
    def query(conn,statement,params=()):
        text=statement.as_string() if hasattr(statement,'as_string') else statement
        if 'source_differences' in text:
            return [{'source_differences':source_differences,'vector_differences':vector_differences}]
        return []
    monkeypatch.setattr(transfer,'_query',query)
    original=destination.execute
    def execute(statement,params=()):
        text=statement.as_string() if hasattr(statement,'as_string') else statement
        if 'select count(*) from pt_chunks' == text:
            return Result([(2,)])
        if text.startswith('select exists(select 1 from pt_chunks'):
            return Result([(False,)])
        if text.startswith('select count(*) from chunks where'):
            return Result([(3,)])
        return original(statement,params)
    destination.execute=execute
    worker=transfer.CompanyTransfer(source,destination,1,'fixture',True,events.append,10000)
    monkeypatch.setattr(worker,'copy_stage',lambda *args:None)
    monkeypatch.setattr(transfer,'_insert',lambda *args:pytest.fail('An overlapping document cannot be replaced'))
    worker.documents({document['accession']:filing('ingested')})
    return worker,destination,events


def test_vector_only_drift_preserves_hosted_bytes_but_maps_identical_source_for_tier_two(monkeypatch):
    worker,destination,events=document_worker(monkeypatch,0,2)
    mapping=[text for text,_ in destination.commands if text.startswith('insert into pt_chunk_map')]
    assert (worker.counts['documents_reused'],worker.counts['documents_vectors_preserved'],
        worker.counts['documents_conflicts'],mapping,events[0]['tier2_mapping_eligible']) == (
        1,1,0,['insert into pt_chunk_map select s.id,d.id,true from pt_chunks s join chunks d on d.document_id=%s and d.ordinal=s.ordinal'],True)


def test_any_ordered_source_difference_holds_the_complete_hosted_document_and_tier_two_map(monkeypatch):
    worker,destination,events=document_worker(monkeypatch,1,2)
    mapping=[text for text,_ in destination.commands if text.startswith('insert into pt_chunk_map')]
    assert (worker.counts['documents_retained_hosted'],worker.counts['chunks_retained_hosted'],
        worker.counts['documents_reused'],mapping,events[0]['fields']) == (
        1,3,0,['insert into pt_chunk_map select id,null,false from pt_chunks'],['ordered_source_or_layout'])


@pytest.mark.parametrize('apply', [False, True])
def test_every_fact_destination_lookup_has_an_explicit_company_bound(monkeypatch, apply):
    source,destination=Connection(),Connection();lookups=[]
    worker=transfer.CompanyTransfer(source,destination,37996,'fixture',apply,lambda _:None,10000)
    monkeypatch.setattr(worker,'copy_stage',lambda *args:None)
    monkeypatch.setattr(worker,'stage_conflicts',lambda table,query,reason:lookups.append(query.as_string()))
    original=destination.execute
    def execute(statement,params=()):
        text=statement.as_string() if hasattr(statement,'as_string') else statement
        if 'facts d' in text:lookups.append(text)
        if text == 'select count(*) from pt_facts':return Result([(3,)])
        if text.startswith('select count(*) from pt_facts s join facts d'):return Result([(2,)])
        return original(statement,params)
    destination.execute=execute
    worker.facts()
    assert (len(lookups),all('d.cik=37996 and (' in query for query in lookups),
        all('"s"."start_date" is not distinct from "d"."start_date"' in query for query in lookups),
        worker.counts['facts_new'],worker.counts['facts_reused']) == (4 if apply else 3,True,True,1,2)

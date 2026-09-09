"""Selective public-corpus transfer; dry-run by default, no source/provider calls.

Only explicit public columns cross the connection boundary. Binary COPY keeps
numeric and float32 vector values intact without a Python-sized corpus. Each
company is one atomic destination transaction; retries recheck its complete
source digest and reuse hosted natural keys, never local database IDs.
"""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
import hashlib
import json
import os
import re
from typing import Callable

import psycopg
from psycopg import sql
from psycopg.pq import TransactionStatus
from psycopg.rows import tuple_row
from psycopg.types.json import Jsonb

COMPANY = ('cik', 'ticker', 'name', 'fiscal_year_end', 'website_domain', 'added_at')
ALIAS = ('ticker', 'cik', 'is_primary', 'added_at')
FILING_IDENTITY = ('accession', 'cik', 'form', 'filing_date', 'report_date', 'items', 'primary_doc', 'acceptance_datetime')
FILING = (*FILING_IDENTITY, 'status', 'ingested_at', 'attempt_count', 'last_attempt_at', 'next_retry_at',
          'error_code', 'content_sha256', 'retryable', 'max_attempts', 'corpus_version_id')
DOCUMENT = ('id', 'accession', 'filename', 'doc_type', 'url', 'char_len', 'content_sha256', 'corpus_version_id')
CHUNK = ('id', 'document_id', 'accession', 'cik', 'form', 'report_date', 'filing_date', 'section_label',
         'section_title', 'ordinal', 'parent_start', 'parent_end', 'header', 'content', 'token_count', 'embedding', 'corpus_version_id')
FACT = ('id', 'cik', 'taxonomy', 'concept', 'unit', 'val', 'start_date', 'end_date', 'fy', 'fp', 'frame', 'form', 'filed', 'accession')
FACT_KEY = ('cik', 'taxonomy', 'concept', 'unit', 'start_date', 'end_date', 'accession')
PR = ('id', 'cik', 'accession', 'metric', 'period_label', 'end_date', 'val', 'unit', 'confidence',
      'source_chunk_id', 'extracted_at', 'source_start', 'source_end', 'source_text_hash', 'extraction_version',
      'model', 'prompt_hash', 'reconciliation_status', 'reconciled_fact_id', 'difference_ratio', 'reconciled_at', 'corpus_version_id')
PR_KEY = ('cik', 'accession', 'metric', 'period_label', 'unit', 'source_chunk_id', 'source_start')
TABLES = {'companies': COMPANY, 'company_tickers': ALIAS, 'filings': FILING,
          'documents': DOCUMENT, 'chunks': CHUNK, 'facts': FACT, 'pr_facts': PR}
LOCK_ID = 761_934_820_159
REASON = 'public corpus transfer company'
FINAL_REASON = 'public corpus transfer completed'


class TransferError(RuntimeError):
    """A reviewed public transfer invariant failed; no provider fallback exists."""


def _json(value):
    if isinstance(value, (date, datetime, Decimal)):
        return str(value)
    raise TypeError('Unsupported public transfer scalar')


def canonical(value) -> bytes:
    return json.dumps(value, default=_json, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()


def differing_fields(left: dict, right: dict, fields) -> list[str]:
    return [key for key in fields if left.get(key) != right.get(key)]


def safe_filing(row: dict, version: int | None) -> dict | None:
    """Keep historical failure state but never import runnable claims/errors."""
    if row['status'] not in {'ingested', 'skipped', 'failed'}:
        return None
    result = {key: row[key] for key in FILING if key != 'corpus_version_id'}
    result.update(corpus_version_id=version, retryable=False, next_retry_at=None)
    # Error details are intentionally not an exported column. Class-only codes
    # retain useful failure provenance without transporting arbitrary messages.
    code = result.get('error_code')
    if code is not None and not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_.]{0,159}', code):
        result['error_code'] = None
    return result


def _columns(names, prefix=None):
    return sql.SQL(', ').join(sql.Identifier(prefix, key) if prefix else sql.Identifier(key) for key in names)


def _query(connection, query, params=()):
    cursor = connection.execute(query, params)
    names = [column.name for column in cursor.description] if cursor.description else []
    return [dict(row) if isinstance(row, dict) else dict(zip(names, row)) for row in cursor.fetchall()]


def _scalar(cursor):
    row = cursor.fetchone()
    return next(iter(row.values())) if isinstance(row, dict) else row[0]


def _rows(connection, table, fields, where=sql.SQL('true'), order=sql.SQL('1')):
    return _query(connection, sql.SQL('select {} from public.{} where {} order by {}').format(
        _columns(fields), sql.Identifier(table), where, order))


def _insert(connection, table, row):
    keys = tuple(row)
    return connection.execute(sql.SQL('insert into public.{} ({}) values ({}) returning *').format(
        sql.Identifier(table), _columns(keys), sql.SQL(',').join(sql.Placeholder() for _ in keys)),
        tuple(row[key] for key in keys))


def _equal(left: str, right: str, names):
    return sql.SQL(' and ').join(sql.SQL('{}.{} is not distinct from {}.{}').format(
        sql.Identifier(left), sql.Identifier(name), sql.Identifier(right), sql.Identifier(name)) for name in names)


def _key_equal(left, right, names):
    # Equality on required columns remains hash/index joinable at corpus scale.
    # Nullable natural-key fields retain the database's NULLS NOT DISTINCT rule.
    nullable = {'start_date', 'accession', 'source_chunk_id', 'source_start'}
    return sql.SQL(' and ').join(sql.SQL('{}.{} {} {}.{}').format(
        sql.Identifier(left), sql.Identifier(name),
        sql.SQL('is not distinct from' if name in nullable else '='),
        sql.Identifier(right), sql.Identifier(name)) for name in names)


def _different(left, right, names):
    return sql.SQL('not ({})').format(_equal(left, right, names))


@dataclass
class CompanyTransfer:
    source: object
    destination: object
    cik: int
    transfer_id: str
    apply: bool
    emit: Callable[[dict], None]
    max_bytes: int
    scope_sha256: str = ''
    phase: str = 'company'
    digest: object = field(default_factory=hashlib.sha256)
    counts: Counter = field(default_factory=Counter)
    versions: set[int] = field(default_factory=set)
    copied_bytes: int = 0
    version: int | None = None

    def record(self, value):
        raw = canonical(value)
        self.digest.update(len(raw).to_bytes(8, 'big')); self.digest.update(raw)

    def conflict(self, table, source_id, reason, **detail):
        self.counts[f'{table}_conflicts'] += 1
        self.emit(dict(event='conflict', cik=self.cik, table=table, source_id=source_id, reason=reason, **detail))

    def remember_version(self, row):
        if row.get('corpus_version_id') is not None:
            self.versions.add(row['corpus_version_id'])

    def copy_stage(self, table, fields, where, order):
        """COPY binary frames directly; tsv is generated only by destination."""
        stage = 'pt_' + table
        self.destination.execute(sql.SQL('create temporary table {} on commit drop as select {} from public.{} with no data').format(
            sql.Identifier(stage), _columns(fields), sql.Identifier(table)))
        query = sql.SQL('copy (select {} from public.{} where {} order by {}) to stdout (format binary)').format(
            _columns(fields), sql.Identifier(table), where, order)
        target = sql.SQL('copy {} ({}) from stdin (format binary)').format(sql.Identifier(stage), _columns(fields))
        self.record({'table': table, 'cik': self.cik, 'order': str(order)})
        with self.source.cursor() as reader, self.destination.cursor() as writer:
            with reader.copy(query) as incoming, writer.copy(target) as outgoing:
                for frame in incoming:
                    self.copied_bytes += len(frame)
                    if self.copied_bytes > self.max_bytes:
                        raise TransferError('Company COPY payload exceeds its explicit byte bound')
                    self.digest.update(frame)
                    outgoing.write(frame)
        self.digest.update(b'\0COPY-END\0')
        self.destination.execute(sql.SQL('analyze {}').format(sql.Identifier(stage)))
        return stage

    def stage_conflicts(self, table, query, reason):
        # Server cursor bounds conflict-report memory; only public scalar IDs
        # and field names are emitted, never arbitrary metadata/error strings.
        with self.destination.cursor(name='pt_conflicts', row_factory=tuple_row) as cursor:
            cursor.execute(query)
            while rows := cursor.fetchmany(250):
                for row in rows:
                    self.conflict(table, row[0], reason, hosted_id=row[1])

    def companies(self, company, aliases):
        self.record({'company': company, 'aliases': aliases})
        hosted = _rows(self.destination, 'companies', COMPANY, sql.SQL('cik={}').format(sql.Literal(self.cik)))
        by_ticker = _rows(self.destination, 'company_tickers', ALIAS,
            sql.SQL('ticker = any({})').format(sql.Literal([company['ticker'], *(row['ticker'] for row in aliases)])))
        fallback = _rows(self.destination, 'companies', COMPANY,
            sql.SQL('ticker = any({})').format(sql.Literal([company['ticker'], *(row['ticker'] for row in aliases)])))
        if any(row['cik'] != self.cik for row in [*by_ticker, *fallback]):
            raise TransferError('Ticker ownership conflict prevents the company transfer')
        if hosted:
            differences = differing_fields(company, hosted[0], ('ticker', 'name', 'fiscal_year_end', 'website_domain'))
            if differences: self.conflict('companies', self.cik, 'hosted_metadata_preserved', fields=differences)
            self.counts['companies_reused'] += 1
        else:
            self.counts['companies_new'] += 1
            if self.apply: _insert(self.destination, 'companies', company)
        primary = _query(self.destination, 'select ticker from company_tickers where cik=%s and is_primary', (self.cik,))
        owned = {row['ticker'] for row in by_ticker}
        chosen = primary[0]['ticker'] if primary else (hosted[0]['ticker'] if hosted else company['ticker'])
        for row in aliases:
            if row['ticker'] in owned:
                self.counts['aliases_reused'] += 1; continue
            value = {**row, 'is_primary': row['ticker'] == chosen}
            self.counts['aliases_new'] += 1
            if self.apply: _insert(self.destination, 'company_tickers', value)

    def filings(self):
        rows = _rows(self.source, 'filings', FILING, sql.SQL('cik={}').format(sql.Literal(self.cik)), sql.Identifier('accession'))
        self.record({'filings': rows})
        hosted = {row['accession']: row for row in _rows(self.destination, 'filings', FILING,
            sql.SQL('cik={}').format(sql.Literal(self.cik)), sql.Identifier('accession'))}
        admitted = {}
        for row in rows:
            self.remember_version(row)
            accession = row['accession']; value = safe_filing(row, self.version)
            if value is None:
                self.conflict('filings', accession, 'runnable_or_unfinished_registration_omitted'); continue
            existing = hosted.get(accession)
            if not existing:
                # Accession is global; the company-scoped lookup alone cannot
                # establish that another issuer has not already claimed it.
                other = _rows(self.destination, 'filings', FILING, sql.SQL('accession={}').format(sql.Literal(accession)))
                existing = other[0] if other else None
            if existing:
                differences = differing_fields(row, existing, FILING_IDENTITY)
                if differences:
                    self.conflict('filings', accession, 'source_identity_differs', fields=differences); continue
                self.counts['filings_reused'] += 1
                if row['status'] == existing['status'] == 'ingested': admitted[accession] = row
            else:
                if self.apply: _insert(self.destination, 'filings', value)
                self.counts['filings_new'] += 1
                if row['status'] == 'ingested': admitted[accession] = row
        return admitted

    def documents(self, admitted):
        self.destination.execute('create temporary table pt_chunk_map (source_id bigint primary key, target_id bigint, eligible boolean not null) on commit drop')
        rows = _rows(self.source, 'documents', DOCUMENT,
            sql.SQL('accession in (select accession from filings where cik={})').format(sql.Literal(self.cik)), sql.Identifier('id'))
        self.record({'documents': rows})
        for row in rows:
            self.remember_version(row)
            if row['accession'] not in admitted:
                self.conflict('documents', row['id'], 'filing_not_admitted'); continue
            filing = admitted[row['accession']]
            self.copy_stage('chunks', CHUNK, sql.SQL('document_id={}').format(sql.Literal(row['id'])), sql.Identifier('ordinal'))
            self.destination.execute('create unique index pt_chunks_ordinals on pt_chunks(ordinal)')
            count = _scalar(self.destination.execute('select count(*) from pt_chunks'))
            invalid = _scalar(self.destination.execute('''select exists(select 1 from pt_chunks ch
                where ch.accession is distinct from %s or ch.cik is distinct from %s or ch.form is distinct from %s
                or ch.filing_date is distinct from %s or ch.report_date is distinct from %s or ch.document_id<>%s
                or ch.ordinal<0 or ch.parent_start<0 or ch.parent_start>ch.ordinal or ch.parent_end<ch.ordinal
                or ch.token_count<0 or vector_dims(ch.embedding)<>1536
                or (select count(*) from pt_chunks p where p.ordinal between ch.parent_start and ch.parent_end)
                   <>ch.parent_end-ch.parent_start+1)''',
                (row['accession'], self.cik, filing['form'], filing['filing_date'], filing['report_date'], row['id'])))
            if not count or invalid:
                raise TransferError('An indexed source document has an empty or inconsistent chunk closure')
            self.versions.update(row['corpus_version_id'] for row in _query(self.destination, 'select distinct corpus_version_id from pt_chunks where corpus_version_id is not null'))
            existing = _rows(self.destination, 'documents', DOCUMENT,
                sql.SQL('accession={} and filename={}').format(sql.Literal(row['accession']), sql.Literal(row['filename'])))
            target_id = existing[0]['id'] if existing else None
            differences = differing_fields(row, existing[0], ('url', 'doc_type', 'char_len', 'content_sha256')) if existing else []
            # A vector-only difference never authorizes replacing hosted bytes.
            # Exact ordered source/layout equality can still establish a safe
            # Tier 2 reference mapping; a parser/text difference cannot.
            vector_differences = 0
            if existing:
                fields = tuple(key for key in CHUNK if key not in {'id', 'document_id', 'corpus_version_id', 'embedding'})
                overlap = _query(self.destination, sql.SQL("""select
                    count(*) filter(where s.id is null or d.id is null or {}) source_differences,
                    count(*) filter(where vector_send(s.embedding) is distinct from vector_send(d.embedding)) vector_differences
                    from pt_chunks s full join (select * from chunks where document_id=%s) d using(ordinal)""").format(
                        _different('s', 'd', fields)), (target_id,))[0]
                if overlap['source_differences']: differences.append('ordered_source_or_layout')
                vector_differences = overlap['vector_differences']
            if differences:
                self.conflict('documents', row['id'], 'whole_document_preserved', hosted_id=target_id, fields=differences)
                self.counts['documents_retained_hosted'] += 1
                self.counts['chunks_retained_hosted'] += _scalar(self.destination.execute('select count(*) from chunks where document_id=%s', (target_id,)))
                self.destination.execute('insert into pt_chunk_map select id,null,false from pt_chunks')
            else:
                if vector_differences:
                    self.counts['documents_vectors_preserved'] += 1
                    self.counts['chunks_vector_differences'] += vector_differences
                    self.emit(dict(event='hosted_vectors_preserved', cik=self.cik, source_id=row['id'],
                        hosted_id=target_id, differing_vectors=vector_differences, tier2_mapping_eligible=True))
                if not existing and self.apply:
                    inserted = _insert(self.destination, 'documents', {key: self.version if key == 'corpus_version_id' else row[key] for key in DOCUMENT if key != 'id'})
                    names = [col.name for col in inserted.description]; inserted_row = inserted.fetchone()
                    target_id = (inserted_row if isinstance(inserted_row, dict) else dict(zip(names, inserted_row)))['id']
                    fields = tuple(key for key in CHUNK if key not in {'id', 'document_id', 'corpus_version_id'})
                    self.destination.execute(sql.SQL('insert into chunks ({},document_id,corpus_version_id) select {},%s,%s from pt_chunks order by ordinal').format(
                        _columns(fields), _columns(fields)), (target_id, self.version))
                self.counts['documents_reused' if existing else 'documents_new'] += 1
                self.counts['chunks_reused' if existing else 'chunks_new'] += count
                if target_id is not None:
                    self.destination.execute('insert into pt_chunk_map select s.id,d.id,true from pt_chunks s join chunks d on d.document_id=%s and d.ordinal=s.ordinal', (target_id,))
                else: self.destination.execute('insert into pt_chunk_map select id,null,true from pt_chunks')
            self.destination.execute('drop table pt_chunks')
            self.emit(dict(event='document_checked', cik=self.cik, source_id=row['id'], chunks=count, conflict=bool(differences)))

    def facts(self):
        self.copy_stage('facts', FACT, sql.SQL('cik={}').format(sql.Literal(self.cik)), sql.Identifier('id'))
        key = _key_equal('s', 'd', FACT_KEY)
        # The stage contains one issuer. Bind the destination to that constant
        # too, rather than relying on planner inference through nullable keys.
        # Keep this in the join so missing rows survive the mapping LEFT JOIN.
        key = sql.SQL('d.cik={} and ({})').format(sql.Literal(self.cik), key)
        payload = tuple(name for name in FACT if name not in {'id', *FACT_KEY})
        conflict = _different('s', 'd', payload)
        self.stage_conflicts('facts', sql.SQL('select s.id,d.id from pt_facts s join facts d on {} where {}').format(key, conflict), 'same_source_key_different_payload')
        total = _scalar(self.destination.execute('select count(*) from pt_facts'))
        existing = _scalar(self.destination.execute(sql.SQL('select count(*) from pt_facts s join facts d on {}').format(key)))
        if self.apply:
            fields = FACT[1:]
            self.destination.execute(sql.SQL('insert into facts ({}) select {} from pt_facts s where not exists (select 1 from facts d where {}) on conflict ({}) do nothing').format(
                _columns(fields), _columns(fields, 's'), key, _columns(FACT_KEY)))
        self.counts['facts_new'] += total-existing
        self.counts['facts_reused'] += existing-self.counts['facts_conflicts']
        self.destination.execute(sql.SQL('''create temporary table pt_fact_map on commit drop as
            select s.id source_id,d.id target_id,(d.id is null or not ({})) eligible from pt_facts s left join facts d on {}''').format(conflict, key))
        self.destination.execute('create unique index on pt_fact_map(source_id)')

    def provisional(self):
        self.copy_stage('pr_facts', PR, sql.SQL('cik={}').format(sql.Literal(self.cik)), sql.Identifier('id'))
        count = _scalar(self.destination.execute('select count(*) from pt_pr_facts'))
        if count > 10000: raise TransferError('Provisional rows exceed the company review bound')
        # Source text is fetched only for the bounded provisional subset. It
        # never requires retaining the full company's vectors/chunks in Python.
        sources = _query(self.source, '''select distinct p.source_chunk_id,c.cik,c.accession,c.content,d.url
            from pr_facts p join chunks c on c.id=p.source_chunk_id join documents d on d.id=c.document_id
            where p.cik=%s order by p.source_chunk_id''', (self.cik,))
        self.record({'provisional_sources': sources})
        book = {row['source_chunk_id']: row for row in sources}
        rows = _query(self.destination, 'select * from pt_pr_facts order by id')
        maps = {row['source_id']: row for row in _query(self.destination, 'select * from pt_chunk_map where source_id in (select source_chunk_id from pt_pr_facts)')}
        fact_maps = {row['source_id']: row for row in _query(self.destination, 'select * from pt_fact_map where source_id in (select reconciled_fact_id from pt_pr_facts)')}
        for row in rows:
            self.remember_version(row)
            source = book.get(row['source_chunk_id']); mapping = maps.get(row['source_chunk_id'])
            start, end = row['source_start'], row['source_end']
            valid = (source and mapping and mapping['eligible'] and source['cik'] == self.cik
                and source['accession'] == row['accession'] and isinstance(start, int) and isinstance(end, int)
                and 0 <= start < end <= len(source['content'])
                and hashlib.sha256(source['content'][start:end].encode()).hexdigest() == row['source_text_hash'])
            reconciled = fact_maps.get(row['reconciled_fact_id'])
            if not valid or row['reconciled_fact_id'] is not None and (not reconciled or not reconciled['eligible']):
                self.conflict('pr_facts', row['id'], 'unmapped_or_unverified_source_or_reconciliation'); continue
            value = {key: row[key] for key in PR if key != 'id'}
            value.update(source_chunk_id=mapping['target_id'], reconciled_fact_id=reconciled['target_id'] if reconciled else None,
                corpus_version_id=self.version)
            matches = []
            if mapping['target_id'] is not None:
                where = sql.SQL(' and ').join(sql.SQL('{} is not distinct from {}').format(sql.Identifier(key), sql.Literal(value[key])) for key in PR_KEY)
                matches = _rows(self.destination, 'pr_facts', PR, where)
            if len(matches) > 1:
                self.conflict('pr_facts', row['id'], 'ambiguous_hosted_evidence_identity'); continue
            differences = differing_fields(value, matches[0], tuple(key for key in PR if key not in {'id', 'corpus_version_id'})) if matches else []
            if differences:
                self.conflict('pr_facts', row['id'], 'hosted_extraction_preserved', hosted_id=matches[0]['id'], fields=differences); continue
            self.counts['pr_facts_reused' if matches else 'pr_facts_new'] += 1
            if self.apply and not matches:
                value['metadata'] = Jsonb({'source_url': source['url']})
                _insert(self.destination, 'pr_facts', value)

    def run(self, company, aliases):
        receipts = _query(self.destination, 'select id,metadata from corpus_versions where reason=%s and metadata->>\'transfer_id\'=%s and metadata->>\'cik\'=%s',
                          (REASON, self.transfer_id, str(self.cik)))
        if len(receipts) > 1: raise TransferError('Ambiguous company transfer receipt')
        if receipts: self.version = receipts[0]['id']
        elif self.apply:
            self.version = _scalar(self.destination.execute('insert into corpus_versions(reason,metadata) values(%s,%s) returning id',
                (REASON, Jsonb({'transfer_id': self.transfer_id, 'cik': self.cik, 'status': 'staging', 'scope_sha256': self.scope_sha256}))))
        self.phase = 'company'; self.companies(company, aliases)
        self.phase = 'filings'; admitted = self.filings()
        self.phase = 'documents'; self.documents(admitted)
        self.phase = 'facts'; self.facts()
        self.phase = 'provisional'; self.provisional()
        digest = self.digest.hexdigest()
        if receipts and receipts[0]['metadata'].get('source_sha256') != digest:
            raise TransferError('Source company changed since the completed transfer batch; use a newly reviewed transfer identity')
        result = dict(event='company_complete', cik=self.cik, source_sha256=digest,
            copied_bytes=self.copied_bytes, counts=dict(self.counts), applied=self.apply)
        if self.apply and not receipts:
            self.destination.execute('update corpus_versions set metadata=%s where id=%s',
                (Jsonb({'transfer_id': self.transfer_id, 'cik': self.cik, 'source_sha256': digest,
                    'source_version_ids': sorted(self.versions), 'scope_sha256': self.scope_sha256,
                    'counts': dict(self.counts), 'status': 'complete'}), self.version))
        return result


def transfer_public_corpus(source, destination, *, apply: bool = False, ciks: list[int] | None = None,
                           transfer_id: str, writers_stopped: bool = False,
                           progress: Callable[[dict], None] | None = None,
                           max_company_bytes: int = 1_500_000_000) -> dict:
    """Use fresh passed connections; caller retains ownership of both handles.

    Dry runs create/roll back destination temporary staging only. No live row,
    sequence, version or private table is mutated. Apply requires the operator's
    stopped-writers assertion; locks also serialize corpus rows during batches.
    """
    if type(apply) is not bool or type(writers_stopped) is not bool or apply and not writers_stopped:
        raise TransferError('Apply requires an explicit stopped-corpus-writers assertion')
    if not isinstance(transfer_id, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}', transfer_id):
        raise TransferError('A bounded explicit transfer identity is required')
    if type(max_company_bytes) is not int or not 1 <= max_company_bytes <= 8_000_000_000:
        raise TransferError('Invalid company COPY byte bound')
    if ciks is not None and (not isinstance(ciks, list) or not ciks or len(ciks) > 10000
            or any(type(cik) is not int or not 0 < cik < 10_000_000_000 for cik in ciks) or len(set(ciks)) != len(ciks)):
        raise TransferError('Select distinct positive company CIKs')
    if source is destination or any(conn.info.transaction_status != TransactionStatus.IDLE for conn in (source, destination)):
        raise TransferError('Source and destination must be distinct fresh idle connections')
    emit = progress or (lambda _: None)
    results = []
    source.execute('begin isolation level repeatable read read only')
    try:
        where = sql.SQL('true') if ciks is None else sql.SQL('cik=any({})').format(sql.Literal(ciks))
        companies = _rows(source, 'companies', COMPANY, where, sql.Identifier('cik'))
        if len(companies) > 10000 or ciks is not None and len(companies) != len(ciks):
            raise TransferError('Selected source company inventory does not match the request')
        scope_sha256 = hashlib.sha256(canonical({'format': 1, 'ciks': [row['cik'] for row in companies]})).hexdigest()
        for company in companies:
            cik = company['cik']
            if type(cik) is not int or not 0 < cik < 10_000_000_000:
                raise TransferError('Source company has an invalid owner identity')
            aliases = _rows(source, 'company_tickers', ALIAS, sql.SQL('cik={}').format(sql.Literal(cik)), sql.Identifier('ticker'))
            destination.execute('begin' if apply else 'begin isolation level repeatable read')
            worker = None
            try:
                if apply:
                    destination.execute('select pg_advisory_xact_lock(%s)', (LOCK_ID,))
                    destination.execute('lock table companies,company_tickers,filings,documents,chunks,facts,pr_facts,corpus_versions in share row exclusive mode')
                    if _scalar(destination.execute("select exists(select 1 from ingestion_jobs where status='running')")):
                        raise TransferError('A corpus worker still owns a running job')
                # Bind every batch to the complete selection before any live
                # insert. A restarted transfer cannot add companies by reusing
                # an earlier identity, even if the final receipt is absent.
                receipts = _query(destination, "select metadata from corpus_versions where reason in (%s,%s) and metadata->>'transfer_id'=%s", (REASON, FINAL_REASON, transfer_id))
                if any(row['metadata'].get('scope_sha256') != scope_sha256 for row in receipts):
                    raise TransferError('Transfer identity belongs to a different company selection')
                worker = CompanyTransfer(source, destination, cik, transfer_id, apply, emit, max_company_bytes, scope_sha256)
                result = worker.run(company, aliases)
                destination.commit() if apply else destination.rollback()
            except BaseException as error:
                destination.rollback()
                state = getattr(error, 'sqlstate', None)
                emit({'event': 'company_failed', 'cik': cik, 'phase': worker.phase if worker else 'preflight',
                    'error_code': type(error).__name__, 'sqlstate': state if isinstance(state, str) and re.fullmatch(r'[0-9A-Z]{5}', state) else None})
                raise
            results.append(result); emit(result)
        digest = hashlib.sha256(canonical([(row['cik'], row['source_sha256']) for row in results])).hexdigest()
        totals = Counter()
        for row in results: totals.update(row['counts'])
        summary = dict(event='transfer_complete', transfer_id=transfer_id, source_sha256=digest,
            applied=apply, companies=len(results), scope_sha256=scope_sha256, counts=dict(totals),
            outcome='completed_with_conflicts' if any(value for key,value in totals.items() if key.endswith('_conflicts')) else 'completed')
        if apply:
            destination.execute('begin')
            try:
                destination.execute('select pg_advisory_xact_lock(%s)', (LOCK_ID,))
                existing = _query(destination, "select id,metadata from corpus_versions where reason=%s and metadata->>'transfer_id'=%s", (FINAL_REASON, transfer_id))
                if len(existing)>1 or existing and existing[0]['metadata'].get('source_sha256') != digest:
                    raise TransferError('Final transfer identity conflicts with an earlier source snapshot')
                if not existing:
                    version = _scalar(destination.execute('insert into corpus_versions(reason,metadata) values(%s,%s) returning id',
                        (FINAL_REASON, Jsonb({key:value for key,value in summary.items() if key!='event'}))))
                else: version = existing[0]['id']
                destination.commit(); summary['corpus_version_id'] = version
            except BaseException:
                destination.rollback(); raise
        emit(summary)
        return summary
    finally:
        source.rollback()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-dsn-env', default='CORPUS_SOURCE_DSN')
    parser.add_argument('--destination-dsn-env', default='CORPUS_DESTINATION_DSN')
    parser.add_argument('--transfer-id', required=True)
    parser.add_argument('--ciks', help='Comma-separated explicit issuer CIKs; otherwise all source issuers')
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--writers-stopped', action='store_true')
    parser.add_argument('--max-company-bytes', type=int, default=1_500_000_000)
    args = parser.parse_args(argv)
    def emit(value): print(json.dumps(value, default=_json, separators=(',', ':')), flush=True)
    try:
        if any(not re.fullmatch(r'[A-Z][A-Z0-9_]{0,99}', name) for name in (args.source_dsn_env,args.destination_dsn_env)):
            raise TransferError('Invalid DSN environment variable name')
        source_dsn, target_dsn = os.environ.get(args.source_dsn_env), os.environ.get(args.destination_dsn_env)
        if not source_dsn or not target_dsn or source_dsn == target_dsn:
            raise TransferError('Distinct source and destination DSN environment variables are required')
        with psycopg.connect(source_dsn) as source, psycopg.connect(target_dsn) as destination:
            transfer_public_corpus(source, destination, apply=args.apply,
                ciks=[int(value) for value in args.ciks.split(',')] if args.ciks else None,
                transfer_id=args.transfer_id, writers_stopped=args.writers_stopped,
                progress=emit, max_company_bytes=args.max_company_bytes)
    except Exception as error:
        # Driver errors can contain credential-bearing DSNs or copied values.
        # Emit only the class; full source/target diagnostics belong to a secure
        # operator session, never the portable public progress receipt.
        emit({'event':'transfer_failed','error_code':type(error).__name__})
        raise SystemExit(1) from None


if __name__ == '__main__':
    main()

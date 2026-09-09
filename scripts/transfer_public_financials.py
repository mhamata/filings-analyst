"""Selective companies/aliases/facts transfer, without filing or passage writes.

The separate orchestration intentionally keeps the rehearsed full-corpus utility
frozen. It shares its exact company and fact merge methods, but uses distinct
phase receipts so a later full transfer can reuse the original facts unchanged.
"""
from __future__ import annotations

import hashlib
import re
from collections import Counter
from typing import Callable

from psycopg import sql
from psycopg.pq import TransactionStatus
from psycopg.types.json import Jsonb

from scripts.transfer_public_corpus import (
    ALIAS, COMPANY, LOCK_ID, CompanyTransfer, TransferError,
    _query, _rows, _scalar, canonical,
)

REASON = 'public financials transfer company'
FINAL_REASON = 'public financials transfer completed'


class FinancialsTransfer(CompanyTransfer):
    def run(self, company, aliases):
        receipts = _query(self.destination,
            "select id,metadata from corpus_versions where reason=%s and metadata->>'transfer_id'=%s and metadata->>'cik'=%s",
            (REASON, self.transfer_id, str(self.cik)))
        if len(receipts) > 1:
            raise TransferError('Ambiguous financials company receipt')
        if receipts:
            self.version = receipts[0]['id']
        elif self.apply:
            self.version = _scalar(self.destination.execute(
                'insert into corpus_versions(reason,metadata) values(%s,%s) returning id',
                (REASON, Jsonb({'transfer_id': self.transfer_id, 'cik': self.cik,
                    'scope_sha256': self.scope_sha256, 'status': 'staging'}))))
        self.phase = 'company'
        self.companies(company, aliases)
        self.phase = 'facts'
        self.facts()
        digest = self.digest.hexdigest()
        if receipts and receipts[0]['metadata'].get('source_sha256') != digest:
            raise TransferError('Source financials changed since the completed company receipt')
        if self.apply and not receipts:
            self.destination.execute('update corpus_versions set metadata=%s where id=%s',
                (Jsonb({'transfer_id': self.transfer_id, 'cik': self.cik, 'scope_sha256': self.scope_sha256,
                    'source_sha256': digest, 'counts': dict(self.counts), 'status': 'complete',
                    'phase': 'companies_aliases_facts_only'}), self.version))
        return dict(event='company_complete', cik=self.cik, source_sha256=digest,
            copied_bytes=self.copied_bytes, counts=dict(self.counts), applied=self.apply,
            phase='companies_aliases_facts_only')


def transfer_public_financials(source, destination, *, apply: bool = False,
        ciks: list[int] | None = None, transfer_id: str, writers_stopped: bool = False,
        progress: Callable[[dict], None] | None = None,
        max_company_bytes: int = 1_500_000_000) -> dict:
    """Use fresh caller-owned connections; dry runs roll back temporary stages."""
    if type(apply) is not bool or type(writers_stopped) is not bool or apply and not writers_stopped:
        raise TransferError('Apply requires an explicit stopped-corpus-writers assertion')
    if not isinstance(transfer_id, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}', transfer_id):
        raise TransferError('A bounded explicit transfer identity is required')
    if type(max_company_bytes) is not int or not 1 <= max_company_bytes <= 8_000_000_000:
        raise TransferError('Invalid company COPY byte bound')
    if ciks is not None and (not isinstance(ciks, list) or not ciks or len(ciks) > 10000
            or any(type(cik) is not int or not 0 < cik < 10_000_000_000 for cik in ciks)
            or len(set(ciks)) != len(ciks)):
        raise TransferError('Select distinct positive company CIKs')
    if source is destination or any(conn.info.transaction_status != TransactionStatus.IDLE for conn in (source, destination)):
        raise TransferError('Source and destination must be distinct fresh idle connections')
    emit = progress or (lambda _: None)
    results = []
    source.execute('begin isolation level repeatable read read only')
    try:
        where = sql.SQL('true') if ciks is None else sql.SQL('cik=any({})').format(sql.Literal(ciks))
        companies = _rows(source, 'companies', COMPANY, where, sql.Identifier('cik'))
        if not companies or len(companies) > 10000 or ciks is not None and len(companies) != len(ciks):
            raise TransferError('Selected source company inventory does not match the request')
        scope = hashlib.sha256(canonical({'format': 1, 'phase': 'financials_only',
            'ciks': [row['cik'] for row in companies]})).hexdigest()
        for company in companies:
            cik = company['cik']
            if type(cik) is not int or not 0 < cik < 10_000_000_000:
                raise TransferError('Source company has an invalid owner identity')
            aliases = _rows(source, 'company_tickers', ALIAS,
                sql.SQL('cik={}').format(sql.Literal(cik)), sql.Identifier('ticker'))
            destination.execute('begin' if apply else 'begin isolation level repeatable read')
            worker = None
            try:
                if apply:
                    destination.execute('select pg_advisory_xact_lock(%s)', (LOCK_ID,))
                    destination.execute('lock table companies,company_tickers,facts,corpus_versions in share row exclusive mode')
                    if _scalar(destination.execute("select exists(select 1 from ingestion_jobs where status='running')")):
                        raise TransferError('A corpus worker still owns a running job')
                receipts = _query(destination,
                    "select metadata from corpus_versions where reason in (%s,%s) and metadata->>'transfer_id'=%s",
                    (REASON, FINAL_REASON, transfer_id))
                if any(row['metadata'].get('scope_sha256') != scope for row in receipts):
                    raise TransferError('Financials identity belongs to a different company selection')
                worker = FinancialsTransfer(source, destination, cik, transfer_id, apply, emit, max_company_bytes, scope)
                result = worker.run(company, aliases)
                destination.commit() if apply else destination.rollback()
            except BaseException as error:
                destination.rollback()
                state = getattr(error, 'sqlstate', None)
                emit({'event': 'company_failed', 'cik': cik, 'phase': worker.phase if worker else 'preflight',
                    'error_code': type(error).__name__,
                    'sqlstate': state if isinstance(state, str) and re.fullmatch(r'[0-9A-Z]{5}', state) else None})
                raise
            results.append(result)
            emit(result)
        digest = hashlib.sha256(canonical([(row['cik'], row['source_sha256']) for row in results])).hexdigest()
        totals = Counter()
        for row in results:
            totals.update(row['counts'])
        summary = dict(event='transfer_complete', transfer_id=transfer_id, source_sha256=digest,
            applied=apply, companies=len(results), scope_sha256=scope, counts=dict(totals),
            phase='companies_aliases_facts_only',
            outcome='completed_with_conflicts' if any(value for key, value in totals.items() if key.endswith('_conflicts')) else 'completed')
        if apply:
            destination.execute('begin')
            try:
                destination.execute('select pg_advisory_xact_lock(%s)', (LOCK_ID,))
                existing = _query(destination,
                    "select id,metadata from corpus_versions where reason=%s and metadata->>'transfer_id'=%s",
                    (FINAL_REASON, transfer_id))
                if len(existing) > 1 or existing and existing[0]['metadata'].get('source_sha256') != digest:
                    raise TransferError('Final financials identity conflicts with an earlier source snapshot')
                if existing:
                    version = existing[0]['id']
                else:
                    version = _scalar(destination.execute('insert into corpus_versions(reason,metadata) values(%s,%s) returning id',
                        (FINAL_REASON, Jsonb({key: value for key, value in summary.items() if key != 'event'}))))
                destination.commit()
                summary['corpus_version_id'] = version
            except BaseException:
                destination.rollback()
                raise
        emit(summary)
        return summary
    finally:
        source.rollback()

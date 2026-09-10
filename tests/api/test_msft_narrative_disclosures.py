"""Microsoft operating metrics retain original indexed and raw-source ownership."""
from contextlib import contextmanager
from copy import deepcopy
from decimal import Decimal
from dataclasses import replace
import gzip
from hashlib import sha256
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from api.disclosures_schemas import DisclosureNarrativeMetric
from api.services import disclosure_msft as msft, disclosure_msft_source as source

FIXTURES = Path(__file__).parents[1] / 'fixtures'
CAPTURE = json.loads((FIXTURES / 'msft_narrative_sources.json').read_text())
ROWS = CAPTURE['rows']
VERSIONS = [{key: row[key] for key in ('accession', 'form', 'filing_date', 'report_date')} for row in CAPTURE['documents']]
RAW = {9: gzip.decompress((FIXTURES / 'msft_narrative_annual.html.gz').read_bytes()).decode(),
    10: gzip.decompress((FIXTURES / 'msft_narrative_exhibit.html.gz').read_bytes()).decode()}


@pytest.fixture(autouse=True)
def cached_sources(monkeypatch):
    monkeypatch.setattr(msft, '_cached_html', lambda row: RAW[row['document_id']])


def build(rows=None):
    return msft.build_metrics('MSFT', 'MICROSOFT CORP', VERSIONS, deepcopy(ROWS if rows is None else rows))


def one(metrics, key='msft_cloud_revenue', basis='quarterly_revenue'):
    return next(metric for metric in metrics if metric.metric_key == key and metric.period_basis == basis)


def changed_row(chunk, old, new):
    rows = deepcopy(ROWS)
    row = next(row for row in rows if row['chunk_id'] == chunk)
    row['content'] = row['content'].replace(old, new)
    row['content_length'] = len(row['content'])
    return rows


def test_five_reviewed_observations_have_distinct_native_measurement_bases():
    assert sorted((m.metric_key, m.period_basis, m.value) for m in build() if m.status == 'available') == sorted([
        ('msft_cloud_revenue', 'quarterly_revenue', 59_300_000_000), ('msft_cloud_revenue', 'annual_revenue', 214_400_000_000),
        ('msft_azure_revenue_yoy', 'quarterly_yoy', 43), ('msft_azure_revenue_yoy', 'annual_yoy', 41),
        ('msft_commercial_rpo', 'instant', 678_000_000_000)])


def test_undated_exhibit_backlog_keeps_its_printed_source_without_borrowing_an_instant():
    metric = one(build(), 'msft_commercial_rpo', 'unknown')
    assert (metric.printed, metric.value, metric.period_end, metric.status) == ('$678 billion', None, None, 'unavailable')


def test_exact_root_offsets_slice_unmodified_original_chunks_and_value_tokens():
    rows = {row['chunk_id']: row for row in ROWS}
    for metric in build():
        citation = metric.bundle.citations[0]
        span = citation.evidence_span
        assert (rows[citation.chunk_ids[0]]['content'][span['start']:span['end']], rows[citation.chunk_ids[0]]['content'][span['value_start']:span['value_end']]) == (metric.source_quote, metric.printed)


def test_annual_money_carries_raw_unit_inline_fact_and_period_context_in_the_source_graph():
    metric = one(build(), basis='annual_revenue')
    raw = [citation for citation in metric.bundle.citations if citation.evidence_span['kind'] == 'raw_filing_source']
    assert len(raw) == 3
    for citation in raw:
        span = citation.evidence_span
        assert RAW[9][span['start']:span['end']] == span['text']


def test_quarterly_definitions_keep_their_distinct_annual_owner():
    metric = one(build())
    citations = {str(item.n): item for item in metric.bundle.citations}
    assert {citations[ref.evidence_id].document_id for ref in metric.supporting_evidence if ref.role == 'definition'} == {9}


def test_both_filing_versions_with_the_same_period_end_remain_separate():
    cloud = [m for m in build() if m.metric_key == 'msft_cloud_revenue']
    assert [(m.period_end, m.period_basis, m.filing.document_id) for m in cloud] == [('2026-06-30', 'annual_revenue', 9), ('2026-06-30', 'quarterly_revenue', 10)]


@pytest.mark.parametrize('field,value', [('cik', 320193), ('ticker', 'AAPL'), ('chunk_cik', 320193), ('chunk_accession', '0001193125-26-323660'), ('document_accession', '0001193125-26-323660'), ('url', 'https://example.com/source'), ('form', '10-Q'), ('doc_type', 'primary')])
def test_changed_source_identity_does_not_acquire_microsoft_normalization(field, value):
    rows = deepcopy(ROWS)
    for row in rows:
        if row['document_id'] == 10:
            row[field] = value
    assert not [m for m in build(rows) if m.filing.document_id == 10]


@pytest.mark.parametrize('chunk', [102576, 102578, 102580])
def test_missing_quarter_scope_or_an_intervening_chunk_withholds_quarter_values(chunk):
    metrics = build([row for row in ROWS if row['chunk_id'] != chunk])
    assert not [m for m in metrics if m.filing.document_id == 10 and m.status == 'available']
    assert len([m for m in metrics if m.filing.document_id == 9 and m.status == 'available']) == 3


def test_missing_currency_withholds_quarter_cloud_but_preserves_azure_reported_percent():
    metrics = build([row for row in ROWS if row['chunk_id'] != 102585])
    assert (one(metrics).value, one(metrics, 'msft_azure_revenue_yoy', 'quarterly_yoy').value) == (None, 43)


def test_changed_definition_withholds_only_its_supported_metric():
    rows = changed_row(102390, 'and Dynamics 365', 'and a different business')
    metrics = build(rows)
    assert [(m.period_basis, m.value) for m in metrics if m.metric_key == 'msft_cloud_revenue'] == [('annual_revenue', None), ('quarterly_revenue', None)]
    assert one(metrics, 'msft_azure_revenue_yoy', 'quarterly_yoy').value == 43


def test_changed_indexed_value_is_not_supported_by_the_unchanged_raw_source():
    assert one(build(changed_row(102579, '$59.3 billion', '$60.3 billion'))).value is None


@pytest.mark.parametrize('prefix', ['Not ', 'Provisional ', 'Hypothetical ', 'Corrected ', 'Adjusted ', 'Non-GAAP ', 'The following figures are hypothetical.\n\n'])
def test_qualified_or_negated_source_cannot_normalize_a_nested_familiar_clause(prefix, monkeypatch):
    rows = changed_row(102579, 'Microsoft Cloud revenue was', prefix + 'Microsoft Cloud revenue was')
    modified = RAW[10].replace('Microsoft Cloud revenue was', prefix + 'Microsoft Cloud revenue was')
    monkeypatch.setattr(msft, '_cached_html', lambda row: modified if row['document_id'] == 10 else RAW[9])
    assert one(build(rows)).value is None


def test_candidate_exhaustion_preserves_source_text_and_withholds_normalization():
    rows = deepcopy(ROWS)
    for row in rows:
        if row['document_id'] == 10:
            row['candidate_count'] = source.MAX_CANDIDATES + 1
    assert one(build(rows)).value is None


def test_truncated_indexed_context_cannot_claim_complete_normalization():
    rows = deepcopy(ROWS)
    rows[-1]['content_length'] = len(rows[-1]['content']) + 1
    assert one(build(rows)).value is None


def test_agreeing_duplicate_original_rows_do_not_create_new_observations():
    assert len(build(ROWS + ROWS)) == 6


def test_conflicting_duplicate_chunk_identity_has_no_arbitrary_winner():
    duplicate = deepcopy(next(row for row in ROWS if row['chunk_id'] == 102579))
    duplicate['content'] = duplicate['content'].replace('$59.3 billion', '$60.3 billion')
    assert not [m for m in build([*ROWS, duplicate]) if m.filing.document_id == 10]


@pytest.mark.parametrize('mutation', ['value', 'precision', 'period_end', 'role', 'support_missing', 'raw_as_chunk', 'raw_hash', 'root_offset', 'token_offset', 'unit', 'issuer', 'basis'])
def test_mutated_metric_payload_fails_closed_at_the_typed_source_contract(mutation):
    metric = one(build(), basis='annual_revenue').model_dump(mode='json')
    root = metric['bundle']['citations'][0]
    if mutation == 'value':
        metric['value'] = root['value'] = 123
    elif mutation == 'precision':
        metric['printed_precision'] = root['evidence_span']['printed_precision'] = 1
    elif mutation == 'period_end':
        metric['period_end'] = root['period_end'] = root['evidence_span']['period_end'] = '2025-06-30'
    elif mutation == 'role':
        metric['supporting_evidence'][0]['role'] = 'definition'
    elif mutation == 'support_missing':
        metric['bundle']['citations'].pop()
    elif mutation == 'raw_as_chunk':
        metric['bundle']['citations'][-1]['chunk_ids'] = [102384]
    elif mutation == 'raw_hash':
        metric['bundle']['citations'][-1]['evidence_span']['source_sha256'] = '0' * 64
    elif mutation == 'root_offset':
        root['evidence_span']['start'] += 1
    elif mutation == 'token_offset':
        root['evidence_span']['value_start'] += 1
    elif mutation == 'unit':
        metric['unit'] = root['unit'] = 'CAD'
    elif mutation == 'issuer':
        metric['filing']['cik'] = 320193
    else:
        metric['period_basis'] = root['evidence_span']['period_basis'] = 'quarterly_revenue'
    with pytest.raises(ValidationError):
        DisclosureNarrativeMetric.model_validate(metric)


def test_raw_duplicate_unit_ids_do_not_choose_the_last_matching_currency():
    raw = RAW[9].replace('<xbrli:unit id="U_USD">', '<xbrli:unit id="U_USD"><xbrli:measure>iso4217:CAD</xbrli:measure></xbrli:unit><xbrli:unit id="U_USD">', 1)
    assert source.money_anchors(raw, 'msft_cloud_revenue', Decimal('214.4'), '2026-06-30') == []


def test_missing_raw_cache_withholds_money_and_retains_the_literal_source(monkeypatch):
    monkeypatch.setattr(msft, '_cached_html', lambda row: None)
    assert all(m.value is None and m.source_quote for m in build())


def test_cache_reader_verifies_original_bytes_url_status_and_digest(tmp_path, monkeypatch):
    row = deepcopy(ROWS[0]);raw = RAW[9].encode();path = tmp_path / sha256(row['url'].encode()).hexdigest()
    path.write_bytes(raw);metadata = path.with_name(path.name + '.meta.json')
    metadata.write_text(json.dumps({'url': row['url'], 'status': 200, 'sha256': sha256(raw).hexdigest()}))
    monkeypatch.setattr(source.documents, 'settings', replace(source.documents.settings, cache_dir=str(tmp_path)))
    assert source.cached_html(row) == RAW[9]
    metadata.write_text(json.dumps({'url': row['url'], 'status': 404, 'sha256': sha256(raw).hexdigest()}))
    assert source.cached_html(row) is None


def test_selector_is_bounded_and_binds_each_original_chunk_to_its_document_and_filing(monkeypatch):
    calls = []
    @contextmanager
    def connection():
        yield object()
    def query(connection, sql, params):
        calls.append((sql, params));return []
    monkeypatch.setattr(source.documents, '_connection', connection)
    monkeypatch.setattr(source.documents, '_query', query)
    assert source.read_sources('MSFT', VERSIONS) == []
    sql, params = calls[0]
    assert ('candidate_rank<=%s' in sql and 'ch.document_id=candidates.document_id' in sql and 'ch.accession=f.accession' in sql and 'owner_count=1' in sql and params[-2:] == (source.MAX_CANDIDATES, source.MAX_CHARS))


def test_conflicting_repeated_quarter_amount_cannot_hide_behind_one_supported_headline(monkeypatch):
    rows = changed_row(102579, '$59.3 billion', '$60.3 billion')
    modified = RAW[10] + '<div>' + next(row['content'] for row in rows if row['chunk_id'] == 102579) + '</div>'
    monkeypatch.setattr(msft, '_cached_html', lambda row: modified if row['document_id'] == 10 else RAW[9])
    metric = one(build(rows))
    assert metric.value is None and any(c.chunk_ids == [102577] for c in metric.bundle.citations)


def test_following_named_metric_exclusion_withholds_its_normalized_value(monkeypatch):
    rows = changed_row(102579, '\n\nRevenue', '\n\nThe Microsoft Cloud revenue figure above excludes Europe.\n\nRevenue')
    modified = RAW[10] + '<div>' + next(row['content'] for row in rows if row['chunk_id'] == 102579) + '</div>'
    monkeypatch.setattr(msft, '_cached_html', lambda row: modified if row['document_id'] == 10 else RAW[9])
    assert one(build(rows)).value is None

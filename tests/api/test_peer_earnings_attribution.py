"""Peer medians retain original observations without pooling different earnings.

The small books below are explicitly synthetic source-graph controls. IO is
replaced only at the builder facade; typed points, citations, and admission run.
"""
from copy import deepcopy
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from api.earnings_schemas import EarningsContext
from api.grid_schemas import GridEvidenceBundle
from api.metrics_schemas import MetricMedian, MetricPeerStatus, MetricPoint
from api.schemas import Citation
from api.services import company_metrics as metrics
from api.services.peer_earnings import assess_peer_earnings
from fa import earnings

CLOCK = datetime(2026, 9, 8, tzinfo=timezone.utc)
CONCEPTS = {scope: concept for concept, scope in earnings.SCOPES.items()}
EQUITY = {'parent': 'StockholdersEquity', 'consolidated': 'StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest', 'common_stockholders': 'CommonStockholdersEquity'}


def book(key='net_margin', scope='parent', *, ticker='PEER', cik=2, income=10):
    start = '2025-04-01' if key == 'roe' else '2026-01-01'
    end = '2026-03-31'
    citations = []
    def source(identifier, value, concept, *, start=start, end=end):
        span = dict(kind='structured_fact', value=value, unit='USD', concept=concept, start_date=start, period_end=end)
        if concept in earnings.SCOPES:
            span.update(earnings_scope=earnings.SCOPES[concept], earnings_scope_basis='us_gaap_concept')
        citations.append(Citation(n=identifier, ticker=ticker, cik=cik, value=value, unit='USD', period_end=end,
            period_label='Q1 2026', snippet='Synthetic original source control.', evidence_span=span))
        return identifier
    earnings_id = source('F-income', income, CONCEPTS[scope])
    if key == 'roe':
        inputs = [earnings_id, source('F-current-equity', 100, EQUITY[scope], start=None),
                  source('F-prior-equity', 80, EQUITY[scope], start=None, end='2025-03-31')]
        value = income / 90
    elif key == 'cash_conv':
        inputs = [source('F-cfo', 20, 'NetCashProvidedByUsedInOperatingActivities'), earnings_id]
        value = 20 / income
    else:
        inputs = [earnings_id, source('F-revenue', 200, 'RevenueFromContractWithCustomerExcludingAssessedTax')]
        value = income / 200
    context = earnings.ratio_context(scope, 'denominator' if key == 'cash_conv' else 'numerator', cash_conversion=key == 'cash_conv')
    span = dict(kind='derived_fact', op='ratio_to_avg' if key == 'roe' else 'ratio', inputs=inputs,
        value=value, unit='ratio', start_date=start, period_end=end, earnings_context=context)
    citations.append(Citation(n='D-result', ticker=ticker, cik=cik, value=value, unit='ratio', period_label='Q1 2026',
        period_end=end, inputs=inputs, derived=True, evidence_span=span, earnings_context=context))
    point = MetricPoint(value=value, unit='ratio', period_label='Q1 2026', period_start=start, period_end=end,
        evidence_id='D-result', kind='derived', earnings_context=context)
    bundle = GridEvidenceBundle(id='synthetic-' + ticker, title='Synthetic source control', ticker=ticker, is_synthetic=True, citations=citations)
    return SimpleNamespace(data=SimpleNamespace(ticker=ticker, cik=cik, is_synthetic=True),
        quarters=[SimpleNamespace(label='Q1 2026', end=end)], point=lambda *args: point, bundle=lambda *args: bundle,
        original_point=point, original_bundle=bundle)


def pooled(selected, peers, key='net_margin', **overrides):
    options = dict(selected_point=selected.original_point, selected_bundle=selected.original_bundle, selected_cik=selected.data.cik)
    options.update(overrides)
    statuses = [MetricPeerStatus(ticker=peer.data.ticker, cik=peer.data.cik, status='available', snapshot_at=CLOCK) for peer in peers]
    return metrics._peer_median(key, key, 'quarterly', 'ratio', selected.quarters[-1],
        {peer.data.ticker: peer for peer in peers}, statuses, **options)


@pytest.mark.parametrize('key', ['net_margin', 'cash_conv', 'roe'])
@pytest.mark.parametrize('scope', ['parent', 'consolidated', 'common_stockholders'])
def test_same_verified_source_basis_and_role_participate_in_the_exact_median(key, scope):
    selected = book(key, scope, ticker='SELECTED', cik=1)
    peer = book(key, scope)
    result = pooled(selected, [peer], key)
    assert (result.value, result.count, result.earnings_context.scope) == (peer.original_point.value, 1, scope)


@pytest.mark.parametrize('key', ['net_margin', 'cash_conv', 'roe'])
def test_different_earnings_are_excluded_with_the_exact_original_observation(key):
    selected, peer = book(key, 'consolidated', ticker='SELECTED', cik=1), book(key, 'parent')
    before = peer.original_bundle.model_dump(mode='json')
    result = pooled(selected, [peer], key)
    excluded = result.excluded[0]
    assert (result.value, result.count, excluded.observation.value, excluded.observation.bundle.model_dump(mode='json'),
        excluded.observation.earnings_context.scope, 'Different earnings basis' in excluded.reason) == (None, 0, peer.original_point.value, before, 'parent', True)


@pytest.mark.parametrize('missing', ['selected_point', 'selected_bundle', 'selected_cik'])
def test_missing_selected_basis_keeps_peers_inspectable_without_inventing_a_median(missing):
    selected, peer = book(ticker='SELECTED', cik=1), book()
    result = pooled(selected, [peer], **{missing: None})
    assert (result.count, result.value, result.earnings_context, result.reason, result.excluded[0].observation.value) == (0, None, None, metrics.SELECTED_EARNINGS_UNVERIFIED, 0.05)


def test_unknown_peer_attribution_retains_a_recomputable_source_observation():
    selected, peer = book(ticker='SELECTED', cik=1), book()
    peer.original_bundle.citations[0].evidence_span['concept'] = 'IssuerUnclassifiedEarnings'
    result = pooled(selected, [peer])
    assert (result.count, result.excluded[0].observation.value, result.excluded[0].observation.earnings_context) == (0, 0.05, None)


@pytest.mark.parametrize('change', ['missing_leaf', 'wrong_amount', 'wrong_company', 'duplicate_id', 'cycle'])
def test_corrupt_original_graphs_do_not_become_inspectable_verified_observations(change):
    selected, peer = book(ticker='SELECTED', cik=1), book()
    records = peer.original_bundle.citations
    if change == 'missing_leaf':
        records.pop(0)
    elif change == 'wrong_amount':
        records[0].value = records[0].evidence_span['value'] = 100
    elif change == 'wrong_company':
        records[0].cik = 99
    elif change == 'duplicate_id':
        records.append(records[0].model_copy(deep=True))
    else:
        records[-1].inputs[0] = 'D-result'
    result = pooled(selected, [peer])
    assert (result.count, result.excluded[0].observation) == (0, None)


@pytest.mark.parametrize('change', ['wrong_equity_basis', 'wrong_prior_date', 'annual_flow_gap'])
def test_roe_requires_two_same_basis_equity_instants_for_the_exact_earnings_window(change):
    selected, peer = book('roe', ticker='SELECTED', cik=1), book('roe')
    records = peer.original_bundle.citations
    if change == 'wrong_equity_basis':
        records[1].evidence_span['concept'] = EQUITY['consolidated']
    elif change == 'wrong_prior_date':
        records[2].period_end = records[2].evidence_span['period_end'] = '2025-03-30'
    else:
        records[0].evidence_span['start_date'] = '2025-05-01'
    result = pooled(selected, [peer], 'roe')
    assert (result.count, result.excluded[0].observation.value, result.excluded[0].observation.earnings_context) == (0, 10 / 90, None)


def test_later_peer_periods_remain_inspectable_outside_the_existing_45_day_window():
    selected, peer = book(ticker='SELECTED', cik=1), book()
    selected.quarters[-1].end = '2025-12-31'
    result = pooled(selected, [peer])
    assert (result.count, result.excluded[0].observation.period_end, '45 days' in result.excluded[0].reason) == (0, '2026-03-31', True)


def test_comparison_does_not_mutate_original_source_books():
    selected, peer = book(ticker='SELECTED', cik=1), book(scope='consolidated')
    before = deepcopy((selected.original_point.model_dump(), selected.original_bundle.model_dump(), peer.original_bundle.model_dump()))
    pooled(selected, [peer])
    assert (selected.original_point.model_dump(), selected.original_bundle.model_dump(), peer.original_bundle.model_dump()) == before


def test_legacy_median_shapes_remain_readable_without_invented_earnings_metadata():
    result = MetricMedian.model_validate(dict(count=0, convention='Legacy comparison', members=[]))
    assert (result.earnings_context, result.reason, result.excluded) == (None, None, [])


@pytest.mark.parametrize('key', ['net_margin', 'cash_conv', 'roe'])
@pytest.mark.parametrize('location', ['record', 'span'])
def test_issuer_taxonomy_cannot_borrow_the_attribution_of_a_us_gaap_concept(key, location):
    selected, peer = book(key, ticker='SELECTED', cik=1), book(key)
    leaf = peer.original_bundle.citations[0]
    if location == 'span':
        leaf.evidence_span['taxonomy'] = 'issuer-extension'
    else:
        leaf.taxonomy = 'issuer-extension'
    result = pooled(selected, [peer], key)
    assert (result.count, result.excluded[0].observation.value, result.excluded[0].observation.earnings_context) == (0, peer.original_point.value, None)


@pytest.mark.parametrize('foreign', [False, True])
def test_extra_originals_do_not_escape_the_exact_source_graph_boundary(foreign):
    selected, peer = book(ticker='SELECTED', cik=1), book()
    extra = peer.original_bundle.citations[0].model_copy(deep=True, update={'n': 'F-unrelated', 'cik': 99 if foreign else 2})
    peer.original_bundle.citations.append(extra)
    result = pooled(selected, [peer])
    assert (result.count, result.excluded[0].observation) == (0, None)


@pytest.mark.parametrize('key', ['net_margin', 'roe'])
@pytest.mark.parametrize('income', [0, -10])
def test_zero_or_negative_numerator_remains_a_valid_same_basis_margin_or_return(key, income):
    selected, peer = book(key, ticker='SELECTED', cik=1), book(key, income=income)
    result = pooled(selected, [peer], key)
    assert (result.count, result.value) == (1, peer.original_point.value)


def test_cash_conversion_keeps_a_negative_denominator_out_of_comparisons():
    selected, peer = book('cash_conv', ticker='SELECTED', cik=1), book('cash_conv', income=-10)
    result = pooled(selected, [peer], 'cash_conv')
    assert (result.count, result.excluded[0].observation.value, result.excluded[0].observation.earnings_context) == (0, -2, None)


def test_coherent_sources_for_a_different_selected_owner_cannot_choose_the_basis():
    selected, peer = book(ticker='SELECTED', cik=1), book()
    result = pooled(selected, [peer], selected_cik=99)
    assert (result.value, result.reason, result.excluded[0].observation.earnings_context.scope) == (None, metrics.SELECTED_EARNINGS_UNVERIFIED, 'parent')


@pytest.mark.parametrize('source_url', [None, 'https://www.sec.gov/Archives/edgar/data/2/000000000226000001/source.htm'])
def test_original_live_identity_is_preserved_even_when_its_source_link_is_unavailable(source_url):
    peer = book()
    peer.original_bundle.is_synthetic = False
    for citation in peer.original_bundle.citations[:-1]:
        citation.form = '10-Q'
        citation.accession = '0000000002-26-000001'
        citation.filed_date = '2026-04-30'
        citation.source_url = source_url
    assessment = assess_peer_earnings('net_margin', peer.original_point, peer.original_bundle, ticker='PEER', cik=2, synthetic=False)
    assert assessment.context.scope == 'parent'

"""Source-card copy retains exact durations without turning fiscal labels into dates."""
from copy import deepcopy

import pytest

from fa.present import citations
from fa.present.answer_notes import source_meta


def derived():
    return dict(n='D883', ticker='GOLD', company='Gold.com, Inc.', form='derived', period_label='Q3 2026',
        period_end='2026-03-31', accession='0001193125-26-215252',
        evidence_span=dict(kind='derived_fact', start_date='2025-04-01', period_end='2026-03-31'))


def test_full_source_card_shows_the_actual_trailing_year_and_original_fiscal_label():
    card, = citations.presented_citations([derived()])
    assert card['meta'] == 'derived · 2025-04-01 to 2026-03-31 · Fiscal label Q3 2026'


def test_a_repeated_filing_still_shows_each_calculations_own_duration():
    quarter = derived()
    quarter['n'] = 'D1'
    quarter['evidence_span']['start_date'] = '2026-01-01'
    first, second = citations.presented_citations([quarter, derived()])
    assert (first['period'], second['same_as'], second['meta']) == ('2026-01-01 to 2026-03-31', 'D1', '2025-04-01 to 2026-03-31 · Fiscal label Q3 2026')


@pytest.mark.parametrize('location', ['root', 'span', 'both'])
def test_exact_dates_can_be_recorded_on_the_citation_or_its_source_span(location):
    source = derived()
    if location in ('root', 'both'):
        source['start_date'] = '2025-04-01'
    if location == 'root':
        source.pop('evidence_span')
    identity = citations.citation_identity(source)
    assert source_meta(identity) == 'derived · 2025-04-01 to 2026-03-31 · Fiscal label Q3 2026'


@pytest.mark.parametrize('change', ['different_start', 'different_end', 'invalid_date', 'compact_date', 'reverse', 'invalid_type'])
def test_conflicting_or_invalid_source_dates_are_explicitly_unverified(change):
    source = derived()
    if change == 'different_start':
        source['start_date'] = '2026-01-01'
    elif change == 'different_end':
        source['evidence_span']['period_end'] = '2026-06-30'
    elif change == 'invalid_date':
        source['evidence_span']['start_date'] = '2025-02-30'
    elif change == 'compact_date':
        source['evidence_span']['start_date'] = '20250401'
    elif change == 'invalid_type':
        source['evidence_span']['start_date'] = ['2025-04-01']
    else:
        source['evidence_span']['start_date'] = '2026-04-01'
    card, = citations.presented_citations([source])
    assert (card['period'], 'Reporting dates unverified' in card['meta'], 'Fiscal label Q3 2026' in card['meta']) == ('Unverified', True, True)


def test_a_fiscal_label_without_dates_is_not_presented_as_a_period_end():
    source = dict(n='D1', form='derived', period_label='Q3 2026')
    card, = citations.presented_citations([source])
    assert card['meta'] == 'derived · Fiscal label Q3 2026; exact reporting dates unavailable'


def test_end_only_sources_do_not_invent_a_duration_start():
    card, = citations.presented_citations([dict(n='F1', form='10-Q', period_end='2026-03-31')])
    assert card['meta'] == '10-Q · period ended 2026-03-31'


def test_an_explicit_instant_is_an_as_of_date_without_a_fabricated_duration():
    card, = citations.presented_citations([dict(n='F1', form='10-Q', period_kind='instant', period_end='2026-03-31')])
    assert card['meta'] == '10-Q · as of 2026-03-31'


def test_a_duration_cannot_be_relabelled_as_an_instant():
    source = derived()
    source['period_kind'] = 'instant'
    card, = citations.presented_citations([source])
    assert 'Reporting dates unverified' in card['meta']


def test_a_known_start_without_an_end_stays_a_partial_period():
    card, = citations.presented_citations([dict(n='F1', form='10-Q', start_date='2025-04-01')])
    assert card['meta'] == '10-Q · period starts 2025-04-01; end date unavailable'


def test_displaying_dates_does_not_rewrite_the_original_source_record():
    source = derived()
    before = deepcopy(source)
    citations.presented_citations([source])
    assert source == before


@pytest.mark.parametrize('kind', ['filing_text', 'raw_filing_source'])
def test_passage_character_offsets_do_not_become_reporting_dates(kind):
    source = dict(n=1, form='10-Q', period_end='2026-03-31',
        evidence_span=dict(kind=kind, start=200, end=475, text='Original excerpt'))
    card, = citations.presented_citations([source])
    assert card['meta'] == '10-Q · period ended 2026-03-31'


def test_passage_offsets_do_not_hide_a_real_canonical_reporting_date_conflict():
    source = dict(n=1, form='10-Q', period_end='2026-03-31',
        evidence_span=dict(kind='filing_text', start=200, end=475, period_end='2026-06-30'))
    card, = citations.presented_citations([source])
    assert 'Reporting dates unverified' in card['meta']


def test_financial_start_and_end_aliases_retain_their_duration_semantics():
    source = dict(n='D1', form='derived', derived=True, start='2025-04-01', end='2026-03-31')
    card, = citations.presented_citations([source])
    assert card['meta'] == 'derived · 2025-04-01 to 2026-03-31'

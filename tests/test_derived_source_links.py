"""Generated values/accessions test link stability when TTM inputs become chronological.

Company identity is Gold.com, Inc.; these are behavioral fixtures, not filed facts.
"""
from copy import deepcopy

import pytest

from fa import graph


def evidence_book():
    ranges = [('2025-04-01', '2025-06-30'), ('2025-07-01', '2025-09-30'),
              ('2025-10-01', '2025-12-31'), ('2026-01-01', '2026-03-31')]
    book = {}
    for index, (start, end) in enumerate(ranges, 1):
        identifier = f'F{index}'
        book[identifier] = dict(evidence_id=identifier, cik=1591588, ticker='GOLD', company='Gold.com, Inc.',
            metric='net_income', concept='NetIncomeLoss', unit='USD', value=index * 100,
            start=start, end=end, accession=f'0001193125-26-00000{index}',
            primary_doc=f'gold-{end.replace("-", "")}.htm', filed='2026-05-11', form='10-Q', derived=False)
    book['D1'] = dict(evidence_id='D1', cik=1591588, ticker='GOLD', company='Gold.com, Inc.',
        key='net_income_ttm', label='net income, trailing four quarters', unit='USD', value=1000,
        start=ranges[0][0], end=ranges[-1][1], period_label='Q3 2026', op='sum',
        inputs=['F1', 'F2', 'F3', 'F4'], formula='Q4 2025 + Q1 2026 + Q2 2026 + Q3 2026')
    return book


def link_fields(citation):
    return {key: citation[key] for key in ('accession', 'url', 'source_url', 'filed_date')}


def expected_link(row):
    url = f'https://www.sec.gov/Archives/edgar/data/{row["cik"]}/{row["accession"].replace("-", "")}/{row["primary_doc"]}'
    return dict(accession=row['accession'], url=url, source_url=url, filed_date=row['filed'])


@pytest.mark.parametrize('order', [['F1', 'F2', 'F3', 'F4'], ['F4', 'F3', 'F2', 'F1'], ['F2', 'F4', 'F1', 'F3']])
def test_ttm_links_to_the_latest_normalized_quarter_independent_of_display_order(order):
    book = evidence_book()
    book['D1']['inputs'] = order
    assert link_fields(graph.derived_citation(book['D1'], book)) == expected_link(book['F4'])


def test_roe_inherits_the_latest_quarter_link_from_its_first_ttm_input():
    book = evidence_book()
    book['D2'] = {**book['D1'], 'evidence_id': 'D2', 'key': 'roe', 'op': 'ratio_to_avg',
                  'inputs': ['D1', 'F5', 'F6'], 'value': .1, 'unit': 'ratio'}
    book.update(F5={'cik': 1591588, 'end': '2026-03-31'}, F6={'cik': 1591588, 'end': '2025-03-31'})
    assert link_fields(graph.derived_citation(book['D2'], book)) == expected_link(book['F4'])


def test_combined_ttm_follows_its_logical_first_ttm_operand():
    book = evidence_book()
    book['D2'] = {**book['D1'], 'evidence_id': 'D2', 'key': 'capital_returned_ttm', 'inputs': ['D1', 'D3']}
    book['D3'] = {**book['D1'], 'evidence_id': 'D3', 'key': 'dividends_paid_ttm'}
    assert link_fields(graph.derived_citation(book['D2'], book)) == expected_link(book['F4'])


def test_normalized_q4_keeps_its_annual_filing_instead_of_picking_a_cumulative_leaf():
    book = evidence_book()
    # A normalized quarter owns its annual filing even when the first embedded
    # cumulative source was subsequently reported with a later filing date.
    book['F4'].update(derived=True, form='10-K', derivation_sources=[
        {**book['F4'], 'start': '2025-04-01', 'filed': '2026-09-01', 'accession': '0001193125-26-999999'},
        {**book['F3'], 'start': '2025-04-01'}])
    assert link_fields(graph.derived_citation(book['D1'], book)) == expected_link(book['F4'])


@pytest.mark.parametrize('operation', ['ratio', 'sum', 'subtract'])
def test_unrelated_formulas_keep_their_logical_first_source(operation):
    book = evidence_book()
    book['D1'].update(key='net_margin', op=operation)
    assert link_fields(graph.derived_citation(book['D1'], book)) == expected_link(book['F1'])


def test_the_source_link_choice_does_not_reorder_or_mutate_complete_evidence():
    book = evidence_book()
    original = deepcopy(book)
    sources = graph.report_sources({'D1'}, book)
    citation = graph.derived_citation(book['D1'], book)
    assert (book, citation['inputs'], graph._resolve_fact_inputs('D1', book, set()), graph.report_sources({'D1'}, book)) == (
        original, ['F1', 'F2', 'F3', 'F4'], ['F1', 'F2', 'F3', 'F4'], sources)


@pytest.mark.parametrize('mutation', ['missing', 'missing_date', 'compact_date', 'wrong_end', 'gap',
    'foreign_quarter', 'foreign_embedded_source', 'foreign_ticker', 'unknown_owner', 'cycle', 'duplicate'])
def test_unverified_ttm_sources_preserve_the_calculation_without_inventing_a_filing_link(mutation):
    book = evidence_book()
    if mutation == 'missing': del book['F4']
    elif mutation == 'missing_date': book['F2'].pop('end')
    elif mutation == 'compact_date': book['F2']['end'] = '20250930'
    elif mutation == 'wrong_end': book['D1']['end'] = '2026-06-30'
    elif mutation == 'gap': book['F2']['start'] = '2025-07-02'
    elif mutation == 'foreign_quarter': book['F2']['cik'] = 37996
    elif mutation == 'foreign_embedded_source': book['F2']['derivation_sources'] = [{'cik': 37996}]
    elif mutation == 'foreign_ticker': book['F2']['ticker'] = 'F'
    elif mutation == 'unknown_owner': book['D1'].pop('cik')
    elif mutation == 'cycle': book['D1']['inputs'][0] = 'D1'
    else: book['D1']['inputs'][0] = 'F2'
    citation = graph.derived_citation(book['D1'], book)
    assert (link_fields(citation), citation['value'], citation['inputs']) == (
        dict.fromkeys(('accession', 'url', 'source_url', 'filed_date')), 1000, book['D1']['inputs'])


def test_a_missing_selected_source_does_not_borrow_a_later_formula_operand():
    book = evidence_book()
    book['D1'].update(key='net_margin', op='ratio', inputs=['F99', 'F4'])
    assert link_fields(graph.derived_citation(book['D1'], book)) == dict.fromkeys(('accession', 'url', 'source_url', 'filed_date'))

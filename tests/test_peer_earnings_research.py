"""Peer answers retain useful observations and their earnings definition."""
from copy import deepcopy
from datetime import date
from types import SimpleNamespace

import pytest

from fa import earnings, graph, peer_earnings, peers


def original(ticker, identifier, concept='NetIncomeLoss', value=100):
    return {'ticker': ticker, 'company': ticker, 'cik': 100 if ticker == 'FIRST' else 200,
            'evidence_id': identifier, 'metric': 'net_income', 'concept': concept,
            'value': value, 'unit': 'USD', 'start': '2026-01-01', 'end': '2026-03-31',
            'form': '10-Q', 'accession': '0000000100-26-000001', 'derived': False}


def margin_company(ticker, scope, prefix):
    concept = next(name for name, basis in earnings.SCOPES.items() if basis == scope)
    income = original(ticker, f'F{prefix}', concept)
    revenue = {**original(ticker, f'F{prefix + 1}', 'Revenues', 1000), 'metric': 'revenue'}
    margin = {'ticker': ticker, 'company': ticker, 'cik': income['cik'], 'evidence_id': f'D{prefix}',
              'key': 'net_margin', 'value': .1, 'unit': 'ratio', 'derived': True,
              'op': 'ratio', 'inputs': [income['evidence_id'], revenue['evidence_id']],
              'period_label': 'Q1 2026', 'start': '2026-01-01', 'end': '2026-03-31',
              'earnings_context': earnings.ratio_context(scope, 'numerator')}
    return peers.Company(ticker, ticker, ticker, 'Q1 2026', [margin],
                         {('net_income', 'Q1 2026'): income, ('revenue', 'Q1 2026'): revenue})


@pytest.mark.parametrize('scope', sorted(earnings.KNOWN))
def test_compatible_source_graphs_keep_a_comparable_peer_row(scope):
    _, rows, _ = peers.peer_findings([margin_company('FIRST', scope, 1), margin_company('SECOND', scope, 3)])
    assert rows[0]['comparison_status'] == 'comparable'


def test_different_bases_keep_each_value_and_explain_the_missing_comparison():
    companies = [margin_company('FIRST', 'parent', 1), margin_company('SECOND', 'consolidated', 3)]
    findings, rows, _ = peers.peer_findings(companies)
    assert [(item['value'], item['earnings_context']['scope']) for item in rows[0]['values']] == [(.1, 'parent'), (.1, 'consolidated')]
    assert rows[0]['comparison_status'] == 'not_comparable'
    assert 'while' not in findings[0].claim


def test_a_missing_peer_does_not_hide_the_other_original_observation():
    second = margin_company('SECOND', 'consolidated', 3)
    second.derived = []
    _, rows, _ = peers.peer_findings([margin_company('FIRST', 'parent', 1), second])
    assert (len(rows[0]['values']), rows[0]['comparison_status']) == (1, 'not_comparable')


@pytest.mark.parametrize('defect', ['context', 'input', 'owner', 'unit', 'value'])
def test_comparability_cannot_be_established_by_forged_or_incomplete_metadata(defect):
    company = margin_company('FIRST', 'parent', 1)
    if defect == 'context': company.derived[0]['earnings_context'] = earnings.ratio_context('consolidated', 'numerator')
    if defect == 'input': company.derived[0]['inputs'][0] = 'MISSING'
    if defect == 'owner': company.cells[('net_income', 'Q1 2026')]['cik'] = 999
    if defect == 'unit': company.cells[('net_income', 'Q1 2026')]['unit'] = 'USD/shares'
    if defect == 'value': company.derived[0]['value'] = 10
    assert company.earnings_scope('net_margin', company.derived[0]) == 'unknown'


def test_cross_company_value_queries_keep_the_source_rows_and_produce_a_verified_useful_answer(monkeypatch):
    originals = {100: original('FIRST', 'unused', 'NetIncomeLoss', 100), 200: original('SECOND', 'unused', 'ProfitLoss', 200)}
    source_rows = {cik: {**row, 'val': row['value'], 'start_date': date(2026, 1, 1), 'end_date': date(2026, 3, 31)} for cik, row in originals.items()}
    monkeypatch.setattr(graph.db, 'connect', lambda: SimpleNamespace(close=lambda: None,
        execute=lambda *args: [('FIRST', 100, 'FIRST'), ('SECOND', 200, 'SECOND')]))
    monkeypatch.setattr(graph.facts, 'latest_common_frame', lambda *args, **kwargs: 'CY2026Q1')
    monkeypatch.setattr(graph.facts, 'get_metric_for_frame', lambda *args: deepcopy(source_rows))
    state = {'analysis': {'route': 'comparison', 'metric': 'net_income', 'period_type': 'quarter', 'tickers': ['FIRST', 'SECOND'], 'ciks': [100, 200]},
             'standalone_question': 'Compare FIRST and SECOND net income', 'question': 'Compare net income', 'blocks': []}
    state.update(graph.facts_node(state))
    assert state['facts_payload']['comparison_status'] == 'not_comparable'
    assert [row['value'] for company in state['facts_payload']['per_company'] for row in company['results']] == [100, 200]
    # No model client is constructed for this bounded source-only answer.
    monkeypatch.setattr(graph, 'ChatOpenAI', lambda *args, **kwargs: pytest.fail('Unexpected model call'))
    state.update(graph.generate(state))
    answer = graph.verify(state)
    assert answer.get('verification_failed') is False, answer
    assert 'parent' in answer['answer'] and 'consolidated' in answer['answer'] and '[F1]' in answer['answer'] and '[F2]' in answer['answer']


def test_unqualified_or_ranked_mixed_earnings_claims_fail_the_narrow_meaning_check():
    records = [original('FIRST', 'F1'), original('SECOND', 'F2', 'ProfitLoss')]
    evidence = {row['evidence_id']: row for row in records}
    assert peer_earnings.sentence_problems('FIRST net income was $100 [F1], while SECOND net income was $100 [F2].', evidence)
    assert peer_earnings.sentence_problems('FIRST parent net income was higher than SECOND consolidated net income [F1] [F2].', evidence)


def test_separate_qualified_mixed_earnings_observations_remain_useful():
    records = [original('FIRST', 'F1'), original('SECOND', 'F2', 'ProfitLoss')]
    evidence = {row['evidence_id']: row for row in records}
    assert peer_earnings.sentence_problems('FIRST net income attributable to parent was $100 for the period ended 2026-03-31 [F1].', evidence) == []


def test_the_answer_verifier_preserves_each_sentence_of_a_recorded_comparison_limitation():
    note = 'Earnings attribution differs between these observations. A pooled comparison is not supported.'
    fact = {**original('FIRST', 'F1'), 'period_label': 'Q1 2026', 'label': 'Net income'}
    payload = {'per_company': [{'ticker': 'FIRST', 'cik': 100, 'company': 'FIRST', 'results': [fact]}],
               'derived': [], 'notes': [note], 'latest_label': 'Q1 2026'}
    state = {'analysis': {'route': 'analysis'}, 'facts_payload': payload, 'blocks': [], 'retries': 1,
             'draft': note + '\n\nFIRST reported net income of $100 for the quarter ended 2026-03-31 [F1].'}
    result = graph.verify(state)
    assert note in result['answer'] and not result.get('omitted_sentences'), result

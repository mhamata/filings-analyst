"""Trailing durations describe actual normalized quarters, not their last column."""
from copy import deepcopy
from datetime import date, timedelta
import json
from pathlib import Path

import pytest

from fa import analytics, statements


def quarters(lengths=(91, 91, 91, 91), start='2025-04-01'):
    cursor = date.fromisoformat(start)
    cells = []
    for index, length in enumerate(lengths):
        end = cursor + timedelta(days=length - 1)
        cells.append(dict(start=cursor.isoformat(), end=end.isoformat(), value=index + 1,
            unit='USD', concept='NetIncomeLoss', evidence_id=f'F{index + 1}'))
        cursor = end + timedelta(days=1)
    return cells


@pytest.mark.parametrize('lengths', [(91, 91, 91, 91), (98, 91, 91, 91), (91, 92, 92, 90)])
def test_actual_noncalendar_52_and_53_week_dates_determine_the_trailing_window(lengths):
    cells = quarters(lengths)
    assert analytics.trailing_window(cells) == (cells[0]['start'], cells[-1]['end'])


@pytest.mark.parametrize('change', ['missing_start', 'gap', 'overlap', 'reverse', 'missing_quarter', 'mixed_unit', 'unknown_unit', 'unknown_scope', 'mixed_scope', 'boolean', 'infinite', 'compact_date'])
def test_unverified_quarter_windows_cannot_become_trailing_years(change):
    cells = quarters()
    if change == 'missing_start':
        cells[0]['start'] = None
    elif change in ('gap', 'overlap'):
        cells[1]['start'] = (date.fromisoformat(cells[1]['start']) + timedelta(days=1 if change == 'gap' else -1)).isoformat()
    elif change == 'reverse':
        cells.reverse()
    elif change == 'missing_quarter':
        cells.pop()
    elif change in ('mixed_unit', 'unknown_unit'):
        cells[0]['unit'] = 'EUR' if change == 'mixed_unit' else None
    elif change == 'unknown_scope':
        cells[0].update(concept='IssuerUnknownEarnings', earnings_scope='unknown')
    elif change == 'mixed_scope':
        cells[0]['concept'] = 'ProfitLoss'
    elif change in ('boolean', 'infinite'):
        cells[0]['value'] = True if change == 'boolean' else float('inf')
    else:
        cells[0]['start'] = cells[0]['start'].replace('-', '')
    assert analytics.trailing_window(cells) is None


@pytest.fixture(scope='module')
def apple_tables():
    rows = json.loads((Path(__file__).parent / 'fixtures/apple_facts.json').read_text())
    for row in rows:
        for key in ('start_date', 'end_date', 'filed'):
            row[key] = date.fromisoformat(row[key]) if row[key] else None
    tables = {kind: statements.build_from_rows(rows, kind, statements.Horizon(8, 5)) for kind in statements.STATEMENTS}
    statements.number_cells(tables)
    return tables


def find(result, key, label='Q3 2026'):
    return next((fact for fact in result.derived if fact['key'] == key and fact['period_label'] == label), None)


def source_map(tables):
    return {cell['evidence_id']: cell for table in tables.values() for line in table['lines']
            for cell in line['cells'].values() if cell is not None}


def test_ttm_input_order_formula_and_duration_agree_with_original_quarter_cells(apple_tables):
    result = analytics.analyze(apple_tables)
    fact = find(result, 'net_income_ttm')
    sources = source_map(apple_tables)
    cells = [sources[identifier] for identifier in fact['inputs']]
    assert (fact['start'], fact['end'], [cell['start'] for cell in cells]) == (cells[0]['start'], cells[-1]['end'], sorted(cell['start'] for cell in cells))


def test_combined_ttm_amounts_keep_the_same_full_window_as_both_operands(apple_tables):
    result = analytics.analyze(apple_tables)
    rows = {row['evidence_id']: row for row in result.derived}
    combined = [find(result, key) for key in ('free_cash_flow_ttm', 'capital_returned_ttm')]
    assert all((fact['start'], fact['end']) == (rows[identifier]['start'], rows[identifier]['end']) for fact in combined for identifier in fact['inputs'])


def test_quarterly_roe_uses_full_earnings_duration_and_two_original_equity_instants(apple_tables):
    result = analytics.analyze(apple_tables)
    roe, income = find(result, 'roe'), find(result, 'net_income_ttm')
    sources = source_map(apple_tables)
    assert (roe['start'], sources[roe['inputs'][1]]['end'], sources[roe['inputs'][2]]['end']) == (income['start'], roe['end'], (date.fromisoformat(income['start']) - timedelta(days=1)).isoformat())


def test_annual_roe_keeps_the_original_fiscal_year_duration(apple_tables):
    result = analytics.analyze(apple_tables)
    roe = find(result, 'roe', 'FY2025')
    source = source_map(apple_tables)[roe['inputs'][0]]
    assert (roe['start'], roe['end']) == (source['start'], source['end'])


def test_a_bad_cash_flow_window_withholds_its_dependents_without_renumbering_other_results(apple_tables):
    tables = deepcopy(apple_tables)
    before = analytics.analyze(tables)
    line = next(line for line in tables['cash_flow']['lines'] if line['key'] == 'operating_cash_flow')
    line['cells']['Q:2026-06-27']['start'] = None
    retained_inputs = deepcopy(tables)
    after = analytics.analyze(tables)
    expected = {(f['key'], f['period_label']): f['evidence_id'] for f in before.derived}
    assert (find(after, 'operating_cash_flow_ttm'), find(after, 'free_cash_flow_ttm'), tables == retained_inputs,
        all(f['evidence_id'] == expected[f['key'], f['period_label']] for f in after.derived), any('trailing' in note for note in after.notes)) == (None, None, True, True, True)


@pytest.mark.parametrize('change', ['prior_end', 'current_end', 'instant_start', 'equity_unit', 'boolean_equity', 'infinite_equity', 'compact_prior_date'])
def test_roe_is_unavailable_when_equity_does_not_bracket_the_earnings_window(apple_tables, change):
    tables = deepcopy(apple_tables)
    equity = next(line for line in tables['balance']['lines'] if line['key'] == 'stockholders_equity')
    current, prior = equity['cells']['Q:2026-06-27'], equity['cells']['Q:2025-06-28']
    if change == 'prior_end':
        prior['end'] = '2025-06-27'
    elif change == 'current_end':
        current['end'] = '2026-06-26'
    elif change == 'instant_start':
        current['start'] = '2026-03-29'
    elif change == 'equity_unit':
        prior['unit'] = 'EUR'
    elif change in ('boolean_equity', 'infinite_equity'):
        prior['value'] = True if change == 'boolean_equity' else float('inf')
    else:
        prior['end'] = prior['end'].replace('-', '')
    assert find(analytics.analyze(tables), 'roe') is None


def test_a_normalized_q4_uses_its_residual_period_not_its_annual_original_start():
    cells = quarters()
    cells[0]['derived'] = True
    cells[0]['derivation_sources'] = [dict(concept='NetIncomeLoss', value=12, start='2024-07-01', end=cells[0]['end']),
                                    dict(concept='NetIncomeLoss', value=11, start='2024-07-01', end='2025-03-31')]
    assert analytics.trailing_window(cells)[0] == '2025-04-01'

import { describe, expect, it } from 'vitest';
import { earningsCitationResolver, earningsMeaning } from '../src/features/financials/earningsMeaning';

type RecordValue = Record<string, unknown>;

// Generated source-shaped observations: period expectations come from these
// four actual selected intervals, independently of the ratio's stored dates.
function graph() {
  const source = (n: string, concept: string, value: number, start: string | null, end: string) => ({
    n, ticker: 'GENERATED', cik: 900001, concept, value, unit: 'USD', start_date: start, period_end: end,
  });
  const quarters = [
    source('F1', 'NetIncomeLoss', 1, '2025-04-01', '2025-06-30'),
    source('F2', 'NetIncomeLoss', 2, '2025-07-01', '2025-09-30'),
    source('F3', 'NetIncomeLoss', 3, '2025-10-01', '2025-12-31'),
    source('F4', 'NetIncomeLoss', 4, '2026-01-01', '2026-03-31'),
  ];
  const numerator = { ...source('D1', 'NetIncomeLoss', 10, '2025-04-01', '2026-03-31'),
    derived: true, op: 'sum', inputs: quarters.map((entry) => entry.n),
    earnings_scope: 'parent', earnings_scope_basis: 'same_scope_inputs' };
  const equity = [source('F5', 'StockholdersEquity', 100, null, '2026-03-31'), source('F6', 'StockholdersEquity', 100, null, '2025-03-31')];
  const ratio = { ...source('D2', '', 0.1, '2025-04-01', '2026-03-31'),
    unit: 'ratio', derived: true, op: 'ratio_to_avg', inputs: ['D1', 'F5', 'F6'],
    earnings_context: { scope: 'parent', role: 'numerator', label: 'net income attributable to parent',
      note: 'Trailing parent earnings divided by average parent equity.' } };
  const all: RecordValue[] = [ratio, numerator, ...quarters, ...equity];
  return { ratio, numerator, quarters, equity, all };
}

function explain(value: ReturnType<typeof graph>) {
  return earningsMeaning(value.ratio, earningsCitationResolver(value.all));
}

describe('independent retained trailing-period admission', () => {
  it('qualifies a complete source-defined trailing window without modifying its graph', () => {
    const value = graph(), before = structuredClone(value);
    expect(explain(value).contextNote).toContain('Trailing parent earnings');
    expect(value).toEqual(before);
  });

  it.each([
    ['non-calendar', '2025-05-01', [92, 92, 92, 89]],
    ['52-week', '2025-03-30', [91, 91, 91, 91]],
    ['53-week', '2025-03-23', [91, 91, 98, 91]],
  ] as const)('retains qualification for complete %s source intervals', (_label, start, lengths) => {
    const value = graph();
    let next = Date.parse(`${start}T00:00:00Z`);
    const date = (time: number) => new Date(time).toISOString().slice(0, 10);
    for (const [index, length] of lengths.entries()) {
      value.quarters[index]!.start_date = date(next);
      value.quarters[index]!.period_end = date(next + (length - 1) * 86_400_000);
      next += length * 86_400_000;
    }
    value.ratio.start_date = value.numerator.start_date = start;
    value.ratio.period_end = value.numerator.period_end = date(next - 86_400_000);
    value.equity[0]!.period_end = value.ratio.period_end;
    value.equity[1]!.period_end = date(Date.parse(`${start}T00:00:00Z`) - 86_400_000);
    expect(explain(value).contextNote).not.toBeNull();
  });

  it('retains an original annual earnings numerator with the same exact equity brackets', () => {
    const value = graph();
    const annual: RecordValue = { ...value.numerator, derived: false, earnings_scope_basis: 'us_gaap_concept' };
    delete annual.op;
    delete annual.inputs;
    value.all[1] = annual;
    expect(explain(value).contextNote).not.toBeNull();
  });

  it('does not qualify coherently shortened ratio and numerator dates over four unchanged quarters', () => {
    const value = graph();
    value.ratio.start_date = value.numerator.start_date = '2026-01-01';
    value.equity[1]!.period_end = '2025-12-31';
    expect(explain(value).contextNote).toBeNull();
  });

  it.each(['gap', 'overlap', 'missing start'] as const)('does not qualify a trailing sum with a source quarter %s', (change) => {
    const value = graph();
    value.quarters[1]!.start_date = change === 'gap' ? '2025-07-02' : change === 'overlap' ? '2025-06-30' : null;
    expect(explain(value).contextNote).toBeNull();
  });

  it('does not qualify a duration equity observation as an instant bracket', () => {
    const value = graph();
    value.equity[0]!.start_date = '2026-01-01';
    expect(explain(value).contextNote).toBeNull();
  });

  it('does not qualify source quarters supplied in reversed chronological order', () => {
    const value = graph();
    value.numerator.inputs.reverse();
    expect(explain(value).contextNote).toBeNull();
  });
});

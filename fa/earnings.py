"""Attribution comes from the source concept and every original input.

Parent, consolidated and common-stockholder earnings are separate measures.
No ordering or arithmetic bridge between them is inferred from their amounts.
"""
SCOPES = {'NetIncomeLoss': 'parent', 'ProfitLoss': 'consolidated',
          'NetIncomeLossAvailableToCommonStockholdersBasic': 'common_stockholders'}
LABELS = {'parent': 'net income attributable to parent', 'consolidated': 'consolidated net income including noncontrolling interests',
          'common_stockholders': 'net income available to common stockholders',
          'unknown': 'earnings with unknown attribution', 'mixed': 'earnings with mixed attribution'}
KNOWN = frozenset(SCOPES.values())


def concept(row):
    value = row.get('concept') if isinstance(row, dict) else None
    return value.removeprefix('us-gaap:') if isinstance(value, str) else None


def is_earnings(row):
    return isinstance(row, dict) and (concept(row) in SCOPES or row.get('metric') == 'net_income'
        or row.get('earnings_scope') is not None)


def source_earnings_scope(row, *, _seen=None, _depth=0, _budget=None):
    budget = [1024] if _budget is None else _budget
    budget[0] -= 1
    if not isinstance(row, dict) or _depth > 16 or budget[0] < 0:
        return 'unknown'
    seen = set() if _seen is None else _seen
    if id(row) in seen:
        return 'unknown'
    own = SCOPES.get(concept(row), 'unknown')
    if not row.get('derived'):
        return own
    children = row.get('derivation_sources')
    if not isinstance(children, list) or not 2 <= len(children) <= 256:
        return 'unknown'
    scopes = {source_earnings_scope(child, _seen=seen | {id(row)}, _depth=_depth + 1, _budget=budget) for child in children}
    if own in KNOWN:
        scopes.add(own)
    if 'mixed' in scopes or len(scopes & KNOWN) > 1:
        return 'mixed'
    return next(iter(scopes)) if len(scopes) == 1 else 'unknown'


def compatible_earnings(rows):
    scopes = {source_earnings_scope(row) for row in rows}
    return len(scopes) == 1 and next(iter(scopes)) in KNOWN


def earnings_metadata(row):
    if not is_earnings(row):
        return {}
    scope = source_earnings_scope(row)
    basis = ('mixed_inputs' if scope == 'mixed' else 'unknown' if scope == 'unknown'
             else 'same_scope_inputs' if row.get('derived') else 'us_gaap_concept')
    return {'earnings_scope': scope, 'earnings_scope_basis': basis}


def ratio_context(scope, role, *, cash_conversion=False):
    note = ('The earnings attribution is unverified; this ratio is unavailable.' if scope not in KNOWN else
            f'The earnings {role} follows the US GAAP concept for {LABELS[scope]}; this is an attribution basis, not a quotation of the issuer’s printed row label.')
    if cash_conversion and scope in KNOWN:
        note += (' Operating cash flow covers the consolidated entity while the denominator is parent-attributable earnings; no noncontrolling-interest adjustment is inferred.' if scope == 'parent' else
                 ' Operating cash flow covers the consolidated entity while the denominator is common-stockholder earnings; no common-earnings bridge is inferred.' if scope == 'common_stockholders' else
                 ' Both inputs use consolidated attribution; common-stockholder earnings are not inferred.')
    return {'scope': scope, 'role': role, 'label': LABELS.get(scope, LABELS['unknown']),
        'note': note}


def equity_scope(row):
    return {'StockholdersEquity': 'parent',
            'StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest': 'consolidated',
            'CommonStockholdersEquity': 'common_stockholders'}.get(concept(row), 'unknown')


def comparable_headline_periods(current, prior):
    """Source-owned fiscal labels and durations must establish a year-ago quarter."""
    import re
    from datetime import date
    try:
        labels = [re.fullmatch(r'Q([1-4]) ([0-9]{4})', item['period']) for item in (current, prior)]
        if not all(labels) or labels[0][1] != labels[1][1] or int(labels[0][2]) != int(labels[1][2]) + 1:
            return False
        starts = [date.fromisoformat(item['period_start']) for item in (current, prior)]
        ends = [date.fromisoformat(item['period_end']) for item in (current, prior)]
        return all(80 <= (end - start).days + 1 <= 100 for start, end in zip(starts, ends)) and 350 <= (ends[0] - ends[1]).days <= 380
    except (KeyError, TypeError, ValueError):
        return False

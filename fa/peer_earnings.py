"""Keep peer earnings observations useful without inventing comparability.

The source graph establishes attribution. Presentation annotations alone cannot
turn parent earnings into consolidated or common-stockholder earnings.
"""
from __future__ import annotations

import math
import re
from datetime import date

from fa import analytics, earnings

SENSITIVE_METRICS = frozenset({'net_income', 'net_income_yoy', 'net_margin', 'cash_conversion', 'roe'})
ROLES = {'net_margin': 'numerator', 'cash_conversion': 'denominator', 'roe': 'numerator'}


def _value(row: dict) -> float | None:
    value = row.get('value', row.get('val'))
    if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value):
        return None
    return float(value)


def comparison_scope(metric: str, fact: dict, evidence: dict[str, dict]) -> str:
    """Inspect complete original earnings inputs and the recorded formula role."""
    if metric not in SENSITIVE_METRICS:
        return 'unknown'
    seen = 0
    owner = {key: fact.get(key) for key in ('ticker', 'cik') if fact.get(key) is not None}

    def inspect(row, ancestors):
        nonlocal seen
        seen += 1
        if not isinstance(row, dict) or id(row) in ancestors or len(ancestors) > 24 or seen > 1024:
            return None
        if any(row.get(key) is not None and row[key] != value for key, value in owner.items()):
            return None
        native = _value(row)
        if native is None:
            return None
        inputs = row.get('inputs')
        children = row.get('derivation_sources')
        if inputs:
            if not isinstance(inputs, list) or not all(isinstance(key, str) and key in evidence for key in inputs):
                return None
            parts = [inspect(evidence[key], ancestors | {id(row)}) for key in inputs]
            if any(part is None for part in parts):
                return None
            computed = analytics.recompute(row, {key: _value(evidence[key]) for key in inputs})
            if computed is None or not math.isfinite(computed) or not math.isclose(native, computed, rel_tol=1e-9, abs_tol=1e-9):
                return None
            return [leaf for part in parts for leaf in part]
        if row.get('derived'):
            # Statement normalization retains cumulative originals directly;
            # analytics instead uses the identifier graph above.
            if not isinstance(children, list) or len(children) < 2:
                return None
            # The legacy embedded statement shape inherits native units and
            # owner from its parent; explicit child fields still take priority.
            parts = [inspect({**{key: row[key] for key in ('unit', 'taxonomy', 'ticker', 'cik') if key in row}, **child},
                             ancestors | {id(row)}) if isinstance(child, dict) else None for child in children]
            if any(part is None for part in parts) or any(_value(child) is None for child in children):
                return None
            computed = _value(children[0]) - sum(_value(child) for child in children[1:])
            if not math.isclose(native, computed, rel_tol=1e-9, abs_tol=1e-9):
                return None
            return [leaf for part in parts for leaf in part]
        return [row]

    leaves = inspect(fact, set())
    if not leaves:
        return 'unknown'
    original_earnings = [row for row in leaves if earnings.is_earnings(row)]
    if not original_earnings or any(row.get('unit') != 'USD' or row.get('taxonomy', 'us-gaap') != 'us-gaap' for row in original_earnings):
        return 'unknown'
    for row in original_earnings:
        try:
            start = date.fromisoformat(str(row.get('start') or row.get('start_date') or ''))
            end = date.fromisoformat(str(row.get('end') or row.get('end_date') or ''))
            if start > end:
                return 'unknown'
        except ValueError:
            return 'unknown'
    scopes = {earnings.source_earnings_scope(row) for row in original_earnings}
    if 'unknown' in scopes or 'mixed' in scopes:
        return 'unknown'
    if len(scopes) > 1:
        return 'mixed'
    scope = next(iter(scopes))
    if any(row.get('earnings_scope') not in (None, scope) for row in original_earnings):
        return 'unknown'
    if fact.get('earnings_scope') not in (None, scope):
        return 'unknown'
    if metric in ROLES:
        role = ROLES[metric]
        context = fact.get('earnings_context') or {}
        if not isinstance(context, dict) or context.get('scope') != scope or context.get('role') != role or context.get('label') != earnings.LABELS[scope]:
            return 'unknown'
        inputs = fact.get('inputs') or []
        required = 3 if metric == 'roe' else 2
        if len(inputs) != required or fact.get('op') != ('ratio_to_avg' if metric == 'roe' else 'ratio') or fact.get('unit') != 'ratio':
            return 'unknown'
        target = inspect(evidence.get(inputs[1 if role == 'denominator' else 0]), set())
        if not target or any(not earnings.is_earnings(row) or earnings.source_earnings_scope(row) != scope for row in target):
            return 'unknown'
        if metric == 'cash_conversion':
            other = inspect(evidence.get(inputs[0]), set())
            if not other or any(earnings.concept(row) != 'NetCashProvidedByUsedInOperatingActivities' for row in other) or _value(evidence[inputs[1]]) <= 0:
                return 'unknown'
        if metric == 'roe':
            equity = [row for key in inputs[1:] for row in inspect(evidence[key], set()) or []]
            if len(equity) < 2 or any(earnings.equity_scope(row) != scope for row in equity):
                return 'unknown'
    return scope


def comparison_note(scopes: list[tuple[str, str]]) -> tuple[str, str]:
    distinct = {scope for _, scope in scopes}
    if len(distinct) == 1 and distinct <= earnings.KNOWN:
        scope = next(iter(distinct))
        return 'comparable', f'Earnings attribution matches: {earnings.LABELS[scope]}. Each company retains its own fiscal period and accounting presentation; this does not establish economic equivalence.'
    details = '; '.join(f'{ticker}: {earnings.LABELS.get(scope, earnings.LABELS["unknown"])}' for ticker, scope in scopes)
    return 'not_comparable', f'Earnings attribution differs or is unverified ({details}). Original observations remain available separately; a direct ranking or pooled comparison is not supported.'


def sentence_problems(sentence: str, evidence: dict[str, dict]) -> list[str]:
    """Check the narrow cross-issuer earnings assertion, beside value checks."""
    referenced = [evidence[key] for key in re.findall(r'\[([FD][0-9]+)\]', sentence) if key in evidence]
    problems = []
    for fact in referenced:
        metric = fact.get('key') or fact.get('metric')
        if metric not in SENSITIVE_METRICS:
            continue
        peers = [row for row in evidence.values() if (row.get('key') or row.get('metric')) == metric
                 and row.get('ticker') != fact.get('ticker')]
        if not peers:
            continue
        scope = comparison_scope(metric, fact, evidence)
        # Restrict this check to the periods actually cited or the latest
        # selected comparison, not every historical observation in a report.
        same_period_peers = [row for row in peers if row in referenced or row.get('end') == fact.get('end')]
        if not same_period_peers:
            continue
        incompatible = scope not in earnings.KNOWN or any(comparison_scope(metric, row, evidence) != scope for row in same_period_peers)
        if not incompatible:
            continue
        basis_words = {'parent': r'\bparent\b', 'consolidated': r'\bconsolidated\b',
                       'common_stockholders': r'\bcommon[ -](?:stockholders?|shareholders?|earnings)\b'}
        pattern = basis_words.get(scope, r'\b(?:unknown|unverified|mixed)\b')
        if not re.search(pattern, sentence, re.I):
            problems.append(f'[{fact.get("evidence_id")}] must name its {earnings.LABELS.get(scope, "unverified earnings attribution")} basis because peer attribution differs or is unverified')
        if re.search(r'\b(?:higher|lower|better|worse|stronger|weaker|outperform\w*|rank\w*|median|average|exceed\w*|greater|less than|more than)\b', sentence, re.I):
            problems.append('A ranking or pooled earnings comparison is not supported across differing or unverified attribution; retain separately qualified original observations')
    return list(dict.fromkeys(problems))

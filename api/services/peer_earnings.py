"""Pure admission of earnings-sensitive peer ratios from their exact source book.

An intact numeric observation can remain useful when its attribution is not
verified. That distinction lets the interface retain evidence without pooling
incompatible ratios or treating a caller's annotation as source proof.
"""
from dataclasses import dataclass
from datetime import date, timedelta
import math
from urllib.parse import urlsplit

from api.earnings_schemas import EarningsContext
from api.grid_schemas import GridEvidenceBundle
from api.metrics_schemas import MetricPoint
from fa import earnings, statements
from fa.statement_coverage import exact_date

EARNINGS_PEER_KEYS = frozenset(('net_margin', 'cash_conv', 'roe'))


@dataclass(frozen=True)
class PeerEarningsAssessment:
    observation_verified: bool
    context: EarningsContext | None
    reason: str | None


@dataclass
class _Node:
    record: dict
    value: float
    unit: str
    start: str | None
    end: str
    concept: str | None
    op: str | None
    children: list


def _field(record, key):
    span = record.get('evidence_span') or {}
    values = [value for value in (record.get(key), span.get(key)) if value is not None]
    if len(values) == 2 and values[0] != values[1]:
        raise ValueError('The citation and its source span disagree.')
    if key == 'value' and any(isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value) for value in values):
        raise ValueError('An original source amount is not finite numeric data.')
    return values[0] if values else None


def _period(record, keys):
    span = record.get('evidence_span') or {}
    values = [value for source in (record, span) for key in keys if (value := source.get(key)) not in (None, '')]
    if any(not isinstance(value, str) or exact_date(value) is None or value != values[0] for value in values):
        raise ValueError('The original source periods are invalid or disagree.')
    return values[0] if values else None


def _source_book(point, bundle, ticker, cik, synthetic):
    if bundle.ticker != ticker or bundle.is_synthetic != synthetic or not 1 <= len(bundle.citations) <= 1500:
        raise ValueError('The source book does not identify the same company and mode.')
    records = {}
    for citation in bundle.citations:
        key = str(citation.n)
        if not key or key in records:
            raise ValueError('The source book contains ambiguous source identifiers.')
        records[key] = citation.model_dump(mode='json')
    resolved, visiting = {}, set()
    def visit(identifier):
        if identifier in visiting or len(visiting) > 24 or identifier not in records:
            raise ValueError('The complete original source graph is unavailable.')
        if identifier in resolved:
            return resolved[identifier]
        record = records[identifier]
        if _field(record, 'ticker') != ticker or _field(record, 'cik') != cik:
            raise ValueError('An original input belongs to another company.')
        value, unit = _field(record, 'value'), _field(record, 'unit')
        if value is None or not isinstance(unit, str):
            raise ValueError('An original input lacks its native amount or unit.')
        start, end = _period(record, ('start_date', 'period_start', 'start')), _period(record, ('period_end', 'end'))
        if end is None or start and start > end:
            raise ValueError('An original input lacks a valid reporting period.')
        inputs = _field(record, 'inputs') or []
        if not isinstance(inputs, list) or any(not isinstance(child, str) or not child for child in inputs):
            raise ValueError('The source input identifiers are malformed.')
        visiting.add(identifier)
        children = [visit(child) for child in inputs]
        visiting.remove(identifier)
        span = record.get('evidence_span') or {}
        derived = record.get('derived') is True or span.get('kind') == 'derived_fact'
        op = _field(record, 'op')
        if derived != bool(children):
            raise ValueError('A source calculation is missing its original inputs.')
        if children:
            values = [child.value for child in children]
            if op == 'sum' and 2 <= len(values) <= 4:
                expected = sum(values)
            elif op in ('subtract', 'diff') and 2 <= len(values) <= 4:
                expected = values[0] - sum(values[1:])
            elif op == 'ratio' and len(values) == 2 and values[1] != 0:
                expected = values[0] / values[1]
            elif op == 'ratio_to_avg' and len(values) == 3 and values[1] + values[2] != 0:
                expected = values[0] / ((values[1] + values[2]) / 2)
            else:
                raise ValueError('The source operation cannot be recomputed.')
            if not math.isclose(expected, value, rel_tol=1e-10, abs_tol=1e-8):
                raise ValueError('The source calculation does not reproduce the original amount.')
        elif not synthetic:
            accession, filed = record.get('accession'), exact_date(record.get('filed_date'))
            if not accession or record.get('form') not in ('10-K', '10-Q', '10-K/A', '10-Q/A') or filed is None or filed < exact_date(end):
                raise ValueError('The original filing identity or date is unavailable.')
            for address in (record.get('source_url'), record.get('url')):
                if address:
                    url = urlsplit(address)
                    prefix = f'/Archives/edgar/data/{cik}/{accession.replace("-", "")}/'
                    if url.scheme != 'https' or url.netloc != 'www.sec.gov' or not url.path.startswith(prefix) or not url.path[len(prefix):] or '/' in url.path[len(prefix):] or url.query or url.fragment:
                        raise ValueError('An original source URL conflicts with its filing owner.')
        node = _Node(record, value, unit, start, end, earnings.concept({'concept': _field(record, 'concept')}), op, children)
        resolved[identifier] = node
        return node
    if not point.evidence_id:
        raise ValueError('The selected original observation is unavailable.')
    root = visit(point.evidence_id)
    if len(resolved) != len(records):
        raise ValueError('The source book includes unrelated or unowned observations.')
    if (root.value, root.unit, root.start, root.end) != (point.value, point.unit, point.period_start, point.period_end):
        raise ValueError('The displayed observation does not match its original source root.')
    if root.record.get('period_label') != point.period_label:
        raise ValueError('The observation and its original fiscal label disagree.')
    return root


def _gaap(node):
    # Older structured citations omit taxonomy; an explicit issuer taxonomy
    # must never borrow the meaning of a same-named US GAAP concept.
    return _field(node.record, 'taxonomy') in (None, 'us-gaap')


def _flow(node, allowed):
    if not _gaap(node) or node.unit != 'USD' or node.start is None or node.concept and node.concept not in allowed:
        return False
    if not node.children:
        return node.concept in allowed
    if not all(_flow(child, allowed) for child in node.children):
        return False
    if node.op == 'sum':
        intervals = node.children
        cursor = node.start
        for child in intervals:
            if child.start != cursor:
                return False
            cursor = (date.fromisoformat(child.end) + timedelta(days=1)).isoformat()
        return node.children[-1].end == node.end
    if node.op in ('subtract', 'diff'):
        first, *removed = node.children
        cursor = first.start
        for child in removed:
            if child.start != cursor:
                return False
            cursor = (date.fromisoformat(child.end) + timedelta(days=1)).isoformat()
        return cursor == node.start and first.end == node.end
    return False


def _earnings_scope(node):
    if not _flow(node, set(earnings.SCOPES)):
        return None
    def scopes(item):
        if item.children:
            values = {scope for child in item.children for scope in scopes(child)}
            if item.concept:
                values.add(earnings.SCOPES.get(item.concept))
        else:
            values = {earnings.SCOPES.get(item.concept)}
        if len(values) != 1 or not values <= earnings.KNOWN:
            return {None}
        scope = next(iter(values))
        for key, expected in [('earnings_scope', scope), ('earnings_scope_basis', 'same_scope_inputs' if item.children else 'us_gaap_concept')]:
            declared = _field(item.record, key)
            if declared is not None and declared != expected:
                return {None}
        return values
    result = scopes(node)
    return next(iter(result)) if len(result) == 1 else None


def _context(key, point, root, mode):
    role = 'denominator' if key == 'cash_conv' else 'numerator'
    if root.unit != 'ratio' or root.op != ('ratio_to_avg' if key == 'roe' else 'ratio') or len(root.children) != (3 if key == 'roe' else 2):
        return None
    target = root.children[1 if key == 'cash_conv' else 0]
    scope = _earnings_scope(target)
    if scope not in earnings.KNOWN or (target.start, target.end) != (root.start, root.end):
        return None
    days = (date.fromisoformat(target.end) - date.fromisoformat(target.start)).days + 1
    if not ((350 <= days <= 380) if key == 'roe' or mode == 'ttm' else (80 <= days <= 100)):
        return None
    if key == 'roe':
        current, prior = root.children[1:]
        if any(not _gaap(item) or item.children or item.unit != 'USD' or item.start is not None or earnings.equity_scope({'concept': item.concept}) != scope for item in (current, prior)):
            return None
        if current.end != root.end or date.fromisoformat(prior.end) + timedelta(days=1) != date.fromisoformat(root.start) or current.value + prior.value <= 0:
            return None
    else:
        other = root.children[0 if key == 'cash_conv' else 1]
        allowed = {'NetCashProvidedByUsedInOperatingActivities'} if key == 'cash_conv' else set(statements.line_concepts(statements.line_item('revenue')))
        if not _flow(other, allowed) or (other.start, other.end) != (root.start, root.end) or root.children[1].value <= 0:
            return None
    expected = earnings.ratio_context(scope, role, cash_conversion=key == 'cash_conv')
    if point.earnings_context is None or point.earnings_context.model_dump() != expected or _field(root.record, 'earnings_context') != expected:
        return None
    return EarningsContext.model_validate(expected)


def assess_peer_earnings(key: str, point: MetricPoint, bundle: GridEvidenceBundle, *, ticker: str,
                         cik: int, synthetic: bool, mode: str = 'quarterly') -> PeerEarningsAssessment:
    try:
        root = _source_book(point, bundle, ticker, cik, synthetic)
    except (TypeError, ValueError, KeyError, ZeroDivisionError, OverflowError):
        return PeerEarningsAssessment(False, None, 'The original observation could not be verified against its complete source graph and company identity.')
    try:
        context = _context(key, point, root, mode) if key in EARNINGS_PEER_KEYS else None
    except (TypeError, ValueError, KeyError, ZeroDivisionError, OverflowError):
        context = None
    return PeerEarningsAssessment(True, context, None if context else 'The peer’s earnings attribution, ratio role, or compatible source periods could not be verified.')

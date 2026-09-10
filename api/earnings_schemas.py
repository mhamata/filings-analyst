"""Source attribution is distinct from a financial number or a ratio's role."""
from typing import Any, Literal
from math import isclose, isfinite
from urllib.parse import urlsplit
from datetime import date, timedelta
import re
from pydantic import BaseModel, ConfigDict, FiniteFloat, model_validator
from fa.statement_coverage import exact_date
from fa import earnings

EarningsScope = Literal['parent', 'consolidated', 'common_stockholders', 'unknown', 'mixed']
EarningsScopeBasis = Literal['us_gaap_concept', 'same_scope_inputs', 'unknown', 'mixed_inputs']


def source_root(source: dict) -> dict:
    """Resolve a bounded, complete subtraction graph back to the displayed amount."""
    leaves, derived, roots = source.get('sources'), source.get('derivations'), source.get('root_inputs')
    if not isinstance(leaves, list) or not isinstance(derived, list) or not 1 <= len(leaves) + len(derived) <= 256 or not isinstance(roots, list) or len(roots) != 1:
        raise ValueError('A headline observation requires one complete source root.')
    nodes = {}
    for node in leaves + derived:
        if not isinstance(node, dict) or not isinstance(node.get('id'), str) or node['id'] in nodes:
            raise ValueError('Headline source identities must be distinct.')
        nodes[node['id']] = node
    visited, budget = set(), [1024]
    def visit(identifier, path=()):
        budget[0] -= 1
        if budget[0] < 0 or not isinstance(identifier, str) or identifier not in nodes or identifier in path or len(path) > 16:
            raise ValueError('Headline source inputs must be complete and acyclic.')
        node = nodes[identifier]
        number = node.get('value')
        if isinstance(number, bool) or not isinstance(number, (int, float)) or not isfinite(number) or node.get('unit') != source.get('unit'):
            raise ValueError('Headline inputs must retain finite native amounts and units.')
        visited.add(identifier)
        result = {**node, 'start': node.get('period_start'), 'end': node.get('period_end')}
        if node in derived:
            inputs = node.get('inputs')
            if node.get('derived') is not True or node.get('op') != 'subtract' or not isinstance(inputs, list) or not 2 <= len(inputs) <= 4:
                raise ValueError('A derived headline requires its exact subtraction inputs.')
            children = [visit(child, (*path, identifier)) for child in inputs]
            if not isclose(number, children[0]['value'] - sum(child['value'] for child in children[1:]), rel_tol=1e-12, abs_tol=1e-8):
                raise ValueError('Headline subtraction must reproduce the source amount.')
            first_start, first_end = exact_date(children[0].get('period_start')), exact_date(children[0].get('period_end'))
            cursor = first_start
            for child in children[1:]:
                child_end = exact_date(child.get('period_end'))
                if cursor is None or child_end is None or exact_date(child.get('period_start')) != cursor or child_end < cursor:
                    raise ValueError('Headline subtraction inputs must cover consecutive periods.')
                # exact_date() yields ISO strings; step the cursor as a date so the
                # next input must begin the day after this one ends.
                cursor = (date.fromisoformat(child_end) + timedelta(days=1)).isoformat()
            if first_end is None or cursor is None or cursor > first_end or exact_date(node.get('period_start')) != cursor or exact_date(node.get('period_end')) != first_end:
                raise ValueError('The derived headline period must be the exact residual source period.')
            result['derivation_sources'] = children
        elif node.get('derived') is not False or node.get('inputs'):
            raise ValueError('A filed headline input cannot hide a derivation.')
        meaning = earnings.earnings_metadata(result)
        if any(node.get(key) != value for key, value in meaning.items()):
            raise ValueError('Headline attribution must follow every original concept.')
        return result
    root = visit(roots[0])
    if visited != set(nodes) or any(root.get(key) != source.get(key) for key in ('value', 'unit', 'period_start', 'period_end')):
        raise ValueError('The complete source graph must own the displayed headline.')
    return root


def validate_headline_owner(source: dict, cik: int | None):
    if cik is None or isinstance(cik, bool) or cik <= 0:
        raise ValueError('Headline evidence requires a known company owner.')
    for key, prefix in (('sources', 'SF'), ('derivations', 'SD')):
        if any(re.fullmatch(rf'{prefix}-{cik}-[0-9a-f]{{24}}', str(row.get('id') or '')) is None for row in source.get(key, [])):
            raise ValueError('Headline source IDs must retain their original company and source kind.')
    for row in source.get('sources', []):
        accession, filename = row.get('accession'), row.get('primary_doc')
        url = urlsplit(str(row.get('url') or ''))
        # A filing whose primary document is not indexed yet cites its SEC
        # filing index page, which still names the exact owner and accession.
        document = filename if filename is not None else f'{accession}-index.htm'
        expected = f'/Archives/edgar/data/{cik}/{str(accession).replace("-", "")}/{document}'
        if not isinstance(accession, str) or re.fullmatch(r'[0-9]{10}-[0-9]{2}-[0-9]{6}', accession) is None or not isinstance(document, str) or not document or url.scheme != 'https' or url.netloc != 'www.sec.gov' or url.path != expected or url.query or url.fragment:
            raise ValueError('Headline sources must preserve the exact filing owner and document.')
        filed, end = exact_date(row.get('filed_date')), exact_date(row.get('period_end'))
        if row.get('form') not in ('10-K', '10-Q', '10-K/A', '10-Q/A') or filed is None or end is None or filed < end:
            raise ValueError('Headline evidence must retain a valid original filing and reporting date.')
    if source.get('url') not in {row.get('url') for row in source.get('sources', [])}:
        raise ValueError('The headline inspection URL must belong to an original input.')
    rows = source.get('sources', [])
    accessions = list(dict.fromkeys(row['accession'] for row in rows))
    forms = list(dict.fromkeys(row['form'] for row in rows))
    if source.get('accessions') != accessions or source.get('accession') != (accessions[0] if len(accessions) == 1 else None) or source.get('form') != ', '.join(forms) or source.get('filed_date') != max(row['filed_date'] for row in rows):
        raise ValueError('Headline filing summaries must agree with every original owner.')


class EarningsContext(BaseModel):
    model_config = ConfigDict(extra='forbid')
    scope: EarningsScope
    role: Literal['numerator', 'denominator']
    label: str
    note: str


class HeadlineObservation(BaseModel):
    model_config = ConfigDict(extra='forbid')
    value: FiniteFloat
    unit: str
    period_start: str | None
    period_end: str | None
    earnings_scope: EarningsScope | None = None
    earnings_scope_basis: EarningsScopeBasis | None = None
    source: dict[str, Any] | None

    @model_validator(mode='after')
    def source_owns_value_and_period(self):
        if any(value is not None and exact_date(value) is None for value in (self.period_start, self.period_end)):
            raise ValueError('Headline periods must retain exact source dates or null.')
        if self.source is not None and any(self.source.get(key) != value for key, value in
            [('value', self.value), ('unit', self.unit), ('period_start', self.period_start), ('period_end', self.period_end)]):
            raise ValueError('The source must own the displayed headline amount and period.')
        if self.source is not None:
            root = source_root(self.source)
            meaning = earnings.earnings_metadata(root)
            if self.source.get('metric') == 'net_income' and not meaning:
                meaning = {'earnings_scope': 'unknown', 'earnings_scope_basis': 'unknown'}
            if any(getattr(self, key) != meaning.get(key) or self.source.get(key) != meaning.get(key)
                   for key in ('earnings_scope', 'earnings_scope_basis')):
                raise ValueError('Headline attribution cannot override source attribution.')
        elif self.earnings_scope not in (None, 'unknown') or self.earnings_scope_basis not in (None, 'unknown'):
            raise ValueError('Missing source evidence cannot establish an earnings attribution.')
        return self


class HeadlineComparison(BaseModel):
    model_config = ConfigDict(extra='forbid')
    current: HeadlineObservation | None
    prior: HeadlineObservation | None
    change_kind: Literal['increase', 'decrease', 'loss_to_profit', 'profit_to_loss', 'unchanged', 'zero_base', 'unavailable']
    change_ratio: FiniteFloat | None
    reason: str | None

    @model_validator(mode='after')
    def comparison_is_source_owned(self):
        if self.change_kind == 'unavailable':
            if self.change_ratio is not None or not self.reason:
                raise ValueError('An unavailable comparison must preserve its limitation without a ratio.')
            return self
        current, prior = self.current, self.prior
        if current is None or prior is None or current.source is None or prior.source is None:
            raise ValueError('Both exact original observations are required for a comparison.')
        if current.unit != prior.unit or current.source.get('metric') != prior.source.get('metric') or not earnings.comparable_headline_periods(current.source, prior.source):
            raise ValueError('A year-ago comparison requires matching source-owned fiscal quarters and units.')
        if current.earnings_scope is not None or prior.earnings_scope is not None:
            if current.earnings_scope not in earnings.KNOWN or current.earnings_scope != prior.earnings_scope:
                raise ValueError('A comparison requires the same known earnings attribution.')
        if current.source.get('metric') == 'eps_diluted' and any(
            earnings.concept(source_root(observation.source)) != 'EarningsPerShareDiluted' or observation.source.get('derived')
            for observation in (current, prior)):
            raise ValueError('Diluted EPS comparisons require the same directly filed per-share measure.')
        expected = ('zero_base' if prior.value == 0 else 'loss_to_profit' if prior.value < 0 < current.value
                    else 'profit_to_loss' if current.value < 0 < prior.value else 'increase' if current.value > prior.value
                    else 'decrease' if current.value < prior.value else 'unchanged')
        ratio = None if prior.value == 0 else (current.value - prior.value) / abs(prior.value)
        if self.change_kind != expected or (self.change_ratio is None) != (ratio is None) or (ratio is not None and not isclose(self.change_ratio, ratio, rel_tol=1e-12, abs_tol=1e-12)):
            raise ValueError('The comparison kind and ratio must reproduce the exact native observations.')
        if expected == 'zero_base' and not self.reason:
            raise ValueError('A zero base requires its percentage-change limitation.')
        return self

"""Microsoft's reviewed Cloud, Azure growth and commercial backlog source shapes.

Values come from printed clauses, with independent period, unit and definition
owners. Quarter and annual observations remain separate, and the undated exhibit
backlog headline stays readable without borrowing the annual filing's date.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, date
from decimal import Decimal
from hashlib import sha256
import re

from api.disclosures_schemas import DisclosureNarrativeMetric, NarrativeSupportingEvidence
from api.grid_schemas import GridEvidenceBundle
from api.schemas import Citation
from api.services import documents
from api.services import disclosure_msft_source as source

read_sources = source.read_sources
_cached_html = source.cached_html
CIK = source.CIK
MAX_CANDIDATES = source.MAX_CANDIDATES
MAX_CHARS = source.MAX_CHARS
LABELS = {'msft_cloud_revenue': 'Microsoft Cloud revenue',
    'msft_azure_revenue_yoy': 'Azure and other cloud services revenue · reported year-over-year change',
    'msft_commercial_rpo': 'Commercial remaining performance obligation'}
DEFINITIONS = {
    'msft_cloud_revenue': 'Microsoft Cloud revenue and revenue growth | Revenue from Microsoft 365 Commercial cloud, Azure and other cloud services, the commercial portion of LinkedIn, and Dynamics 365',
    'msft_azure_revenue_yoy': 'Azure and other cloud services revenue growth | Revenue from Azure and other cloud services, including cloud and AI consumption-based services, GitHub cloud services, Health and Life Sciences cloud services (formerly Nuance Healthcare cloud services), virtual desktop offerings, and other cloud services',
    'msft_commercial_rpo': 'Commercial remaining performance obligation | Commercial portion of revenue allocated to remaining performance obligations, which includes unearned revenue and amounts that will be invoiced and recognized as revenue in future periods',
}
NUMBER = r'\d{1,12}(?:\.\d{1,9})?'
DATE = r'(?:January|February|March|April|May|June|July|August|September|October|November|December) \d{1,2}, 20\d{2}'
QUARTER = rf'Microsoft Corp\. today announced the following results for the (?P<period>quarter ended (?P<end>{DATE})), as compared to the corresponding period of last fiscal year:'
BOUNDARY = rf'Microsoft Corp\. today announced the following results for the fiscal year ended {DATE}, as compared to the corresponding period of last fiscal year:'
ANNUAL = r'Highlights from (?P<period>fiscal year (?P<year>20\d{2})) compared with fiscal year (?P<prior>20\d{2}) included:'
MDA = rf'This section generally discusses the results of our operations for the (?P<period>year ended (?P<end>{DATE})) compared to the year ended (?P<prior>{DATE})\.'
CURRENCY = 'To present this information, current and comparative prior period results for entities reporting in currencies other than United States dollars are converted into United States dollars using the average exchange rates from the comparative period rather than the actual exchange rates in effect during the respective periods.'
QUALIFIER = re.compile(r'\b(?:not|never|provisional|preliminary|hypothetical|illustrative|adjusted|non[ -]GAAP|constant[ -]currency|revised|corrected|withdrawn|superseded|unverified)\b', re.I)
ROOT_PATTERNS = {
    'msft_cloud_revenue': rf'Microsoft Cloud revenue (?:was |increased {NUMBER}% to )(?P<token>\$(?P<number>{NUMBER}) billion)(?: and increased {NUMBER}%, and commercial remaining performance obligation increased {NUMBER}% to \${NUMBER} billion)?\.',
    'msft_azure_revenue_yoy': rf'Azure and other cloud services revenue increased (?P<token>(?P<number>{NUMBER})%)(?:\.|(?=\n\n|$))',
    'msft_commercial_rpo': rf'Revenue allocated to remaining performance obligations related to the commercial portion of revenue was (?P<token>\$(?P<number>{NUMBER}) billion) (?P<period>as of (?P<end>{DATE})), with a weighted average duration of approximately {NUMBER} years\.',
}


@dataclass(frozen=True)
class Anchor:
    row: dict
    start: int
    end: int
    text: str
    role: str
    raw: bool = False
    element_id: str | None = None


def anchor(row: dict, match, role: str, group=0) -> Anchor:
    return Anchor(row, match.start(group), match.end(group), match[group], role)


def find(rows: list[dict], pattern: str, role: str) -> list[tuple[Anchor, re.Match]]:
    return [(anchor(row, match, role), match) for row in rows for match in re.finditer(pattern, row['content'])]


def parsed_date(text: str) -> str | None:
    try:
        return datetime.strptime(text, '%B %d, %Y').date().isoformat()
    except ValueError:
        return None


def _period(metric: str, root: Anchor, match, rows: list[dict]) -> tuple[str, str, str | None, list[Anchor], str | None]:
    if metric == 'msft_commercial_rpo':
        end = parsed_date(match['end'])
        good = end == str(root.row['report_date'])
        return match['period'], 'instant' if good else 'unknown', end if good else None, [Anchor(root.row, root.start, root.end, root.text, 'period')], None if good else 'The commercial balance date does not match this annual source.'
    if root.row['form'] == '8-K':
        quarters, boundaries = find(rows, QUARTER, 'period'), find(rows, BOUNDARY, 'period')
        if len(quarters) != 1 or len(boundaries) != 1:
            return 'Period not established', 'unknown', None, [], 'The complete quarter opening and later annual boundary are not uniquely available.'
        opening, period = quarters[0]; boundary = boundaries[0][0]
        start, finish = opening.row['ordinal'], boundary.row['ordinal']
        ordinals = {row['ordinal'] for row in rows}
        contiguous = set(range(start, finish + 1)) <= ordinals
        end = parsed_date(period['end'])
        good = contiguous and start <= root.row['ordinal'] < finish and end and date.fromisoformat(end) <= date.fromisoformat(str(root.row['filing_date']))
        return period['period'], ('quarterly_revenue' if metric == 'msft_cloud_revenue' else 'quarterly_yoy') if good else 'unknown', end if good else None, [opening, boundary], None if good else 'The quarter-to-annual source boundary is incomplete or does not own this clause.'
    highlights = find([root.row], ANNUAL, 'period')
    scopes = find([row for row in rows if row['section_label'] == '7' and row['ordinal'] == root.row['ordinal'] - 1], MDA, 'period')
    if len(highlights) != 1 or len(scopes) != 1:
        return 'Period not established', 'unknown', None, [entry[0] for entry in highlights + scopes], 'The annual highlights and exact annual endpoint are not uniquely available.'
    heading, period = highlights[0]; scope, interval = scopes[0]
    end, prior = parsed_date(interval['end']), parsed_date(interval['prior'])
    good = end == str(root.row['report_date']) and end == f"{period['year']}-06-30" and prior == f"{period['prior']}-06-30" and int(period['year']) == int(period['prior']) + 1 and heading.end < root.start
    return period['period'], ('annual_revenue' if metric == 'msft_cloud_revenue' else 'annual_yoy') if good else 'unknown', end if good else None, [heading, scope], None if good else 'The annual fiscal-year and endpoint owners disagree.'


def _definition(metric: str, root: Anchor, documents_by_id: dict, period_end: str | None) -> list[Anchor]:
    candidates = []
    for document in documents_by_id.values():
        first = document['rows'][0]
        if first['form'] != '10-K' or not document['raw'] or not document['bounded']:
            continue
        # Context comes from the contemporaneous selected annual source only;
        # the exhibit's July report_date never supplies a June instant date.
        if str(first['filing_date']) != str(root.row['filing_date']) or (period_end and str(first['report_date']) != period_end):
            continue
        found = find([row for row in document['rows'] if row['section_label'] == '7'], re.escape(DEFINITIONS[metric]), 'definition')
        for item, _ in found:
            if item.start and item.row['content'][item.start - 1] != '\n':
                continue
            if all(source.plain(part) in document['plain'] for part in item.text.split(' | ')):
                candidates.append(item)
    return candidates if len({entry.row['document_id'] for entry in candidates}) == 1 else []


def _citation(item: Anchor, marker: str, metric: str, company: str) -> Citation:
    row = item.row
    if item.raw:
        span = {'kind': 'raw_filing_source', 'offset_basis': 'cached_document', 'source_sha256': row['content_sha256'], 'element_id': item.element_id}
        extra = {}
    else:
        span = {'kind': 'filing_text', 'offset_basis': 'indexed_chunk', 'chunk_ids': [row['chunk_id']],
            'chunk_content': row['content'], 'chunk_content_sha256': sha256(row['content'].encode()).hexdigest(), 'document_content_sha256': row['content_sha256'], 'ordinal': row['ordinal']}
        extra = {'chunk_ids': [row['chunk_id']]}
    span.update(text=item.text, start=item.start, end=item.end, evidence_role=item.role, metric_key=metric)
    return Citation(n=marker, ticker='MSFT', company=company, cik=CIK, accession=row['accession'], form=row['form'],
        filed_date=str(row['filing_date']), report_date=str(row['report_date']), document_id=row['document_id'], doc_type=row['doc_type'], filename=row['filename'], section=row['section_label'],
        source_url=row['url'], url=row['url'], header=f"{company} | {row['form']} | {LABELS[metric]} · {item.role}",
        metric=LABELS[metric], snippet=item.text, derived=False, evidence_span=span, **extra)


def _build_one(metric: str, root: Anchor, match, document: dict, documents_by_id: dict, company: str, *, undated=False) -> DisclosureNarrativeMetric:
    if undated:
        period, basis, end, supporting, reason = 'Observation date not established', 'unknown', None, [], 'The exhibit commercial backlog headline has no metric-specific as-of date; the annual filing date is not borrowed.'
    else:
        period, basis, end, supporting, reason = _period(metric, root, match, document['rows'])
    printed, number = match['token'], Decimal(match['number'])
    monetary = metric != 'msft_azure_revenue_yoy'
    scale, precision = (1e9, float(Decimal(10) ** (9 + number.as_tuple().exponent))) if monetary else (1, float(Decimal(10) ** number.as_tuple().exponent))
    currency = 'USD' if monetary else None
    raw = document['raw']
    paragraph_start = root.row['content'].rfind('\n\n', 0, root.start)
    paragraph_start = paragraph_start + 2 if paragraph_start >= 0 else 0
    paragraph_end = root.row['content'].find('\n\n', root.end)
    paragraph = root.row['content'][max(0, paragraph_start):paragraph_end if paragraph_end >= 0 else len(root.row['content'])]
    scoped_qualification = any(re.search(r'(?:following|these|above|reported) (?:figures|metrics|results|observations)[^.\n]{0,120}(?:hypothetical|provisional|preliminary|revised|withdrawn)', row['content'], re.I) or re.search(r'(?:hypothetical|provisional|preliminary|revised|withdrawn)[^.\n]{0,120}(?:following|these|above|reported) (?:figures|metrics|results|observations)', row['content'], re.I) for row in document['rows'])
    metric_qualification = any(re.search(re.escape(LABELS[metric].split(' · ')[0]) + r'[^.\n]{0,120}(?:exclud\w*|provisional|preliminary|revised|withdrawn|superseded|not reported)', row['content'], re.I) for row in document['rows'])
    if QUALIFIER.search(paragraph) or scoped_qualification or metric_qualification or (metric == 'msft_azure_revenue_yoy' and re.search(r'constant[ -]currency', paragraph, re.I)):
        reason = reason or 'The source qualifies or negates this reported clause; normalization is withheld.'
    if not raw or source.plain(root.text) not in document['plain']:
        reason = reason or 'The immutable cached source or its literal root clause could not be verified.'
    if not document['bounded']:
        reason = 'The indexed candidate or text bound was reached; normalization is withheld.'
    definitions = _definition(metric, root, documents_by_id, end)
    supporting.extend(definitions)
    if not definitions:
        reason = reason or 'The complete reviewed metric definition is unavailable in its contemporaneous annual source.'
    # Repeated prose is not an independent confirmation, but a conflicting
    # repeated value must not disappear because only one clause is normalized.
    repeats = []
    if metric == 'msft_cloud_revenue' and root.row['form'] == '8-K':
        repeats = find([row for row in document['rows'] if row['ordinal'] <= root.row['ordinal']],
            rf'[^\n]*Microsoft Cloud revenue of \$(?P<number>{NUMBER}) billion[^\n]*', 'unit')
    elif metric == 'msft_cloud_revenue' and root.row['form'] == '10-K':
        repeats = find(document['rows'], rf'Our Microsoft Cloud revenue, which includes [^\n]+?, was \$(?P<number>{NUMBER}) billion[^\n]*', 'unit')
    elif metric == 'msft_azure_revenue_yoy' and root.row['form'] == '10-K':
        repeats = find([row for row in document['rows'] if row['section_label'] == '7'],
            rf'Azure and other cloud services revenue grew (?P<number>{NUMBER})%[^\n]*', 'unit')
    supporting.extend(item for item, _ in repeats)
    if any(Decimal(repeated['number']) != number for _, repeated in repeats):
        reason = reason or 'A repeated clause in this document conflicts with the printed observation.'
    supporting.append(anchor(root.row, match, 'unit', 'token'))
    if monetary and root.row['form'] == '8-K':
        currencies = find(document['rows'], re.escape(CURRENCY), 'unit')
        supporting.extend(item for item, _ in currencies)
        if len(currencies) != 1:
            reason = reason or 'The exhibit reporting-currency owner is missing or ambiguous.'
    if monetary and root.row['form'] == '10-K':
        anchors = source.money_anchors(raw, metric, number, end) if raw and end else []
        supporting.extend(Anchor(root.row, item.start(), item.end(), item[0], role, True, element) for role, item, element in anchors)
        if not anchors:
            reason = reason or 'The original USD unit, scaled inline value and exact dimensional period context could not be verified.'
    for item in supporting:
        if item.raw:
            continue
        owner = documents_by_id[item.row['document_id']]
        if item.role != 'definition' and source.plain(item.text) not in owner['plain']:
            reason = reason or 'An indexed period or unit owner does not match its immutable source.'
    # Unverified context remains useful as a separately attributed passage.
    supporting = list({(item.row['document_id'], item.row['chunk_id'] if not item.raw else None, item.start, item.end, item.role, item.raw): item for item in supporting}.values())
    key = sha256(f"MSFT|{root.row['accession']}|{root.row['document_id']}|{metric}|{basis}|{period}".encode()).hexdigest()[:16]
    marker = 'N' + key
    citations = [_citation(root, marker, metric, company)]
    refs = []
    for index, item in enumerate(supporting):
        identity = f'{marker}-{index + 1}'
        refs.append({'role': item.role, 'evidence_id': identity})
        citations.append(_citation(item, identity, metric, company))
    value = float(number * Decimal(str(scale))) if not reason else None
    root_citation = citations[0]
    root_citation.value, root_citation.unit, root_citation.period_label, root_citation.period_end = value, 'USD' if monetary else 'percent', period, end
    root_citation.inputs = [item['evidence_id'] for item in refs]
    root_citation.evidence_span.update(printed=printed, period_label=period, period_basis=basis, period_end=end,
        currency=currency, scale=scale, printed_precision=precision, value_start=match.start('token'), value_end=match.end('token'),
        supporting_evidence=refs, inputs=root_citation.inputs)
    filing = documents._identity({'ticker': 'MSFT', 'company': company, **{key: root.row[key] for key in ('cik', 'accession', 'form', 'filing_date', 'report_date')}},
        {'id': root.row['document_id'], 'filename': root.row['filename'], 'doc_type': root.row['doc_type'], 'url': root.row['url']}, synthetic=False)
    notes = ['As printed in this exact source document. Quarter revenue, annual revenue, reported YoY changes and dated backlog balances remain separate; repeated clauses are not independent confirmations.',
        'Definitions retain their annual filing attribution. This reviewed source shape does not establish complete Microsoft history or unchanged historical definitions.']
    if root.row['form'] == '8-K':
        notes.append('The 8-K report date is the release date; the observation period comes from the exhibit opening. Annual definitions are separately attributed context.')
    if metric == 'msft_cloud_revenue':
        notes.append('Microsoft Cloud includes multiple services and is neither Azure alone nor the Intelligent Cloud segment. No revenue share or growth is calculated.')
    elif metric == 'msft_azure_revenue_yoy':
        notes.append('This is the reported change in Azure and other cloud services revenue, not an Azure revenue amount or constant-currency substitution. No growth-of-growth is calculated.')
    else:
        notes.append('Commercial remaining performance obligation is a future-revenue backlog balance. Total-company remaining performance obligations, recognition percentages and weighted duration are distinct measures.')
    return DisclosureNarrativeMetric(id=key, metric_key=metric, label=LABELS[metric], filing=filing, printed=printed, value=value,
        unit=root_citation.unit, period_label=period, period_basis=basis, period_end=end, currency=currency, scale=scale,
        printed_precision=precision, supporting_evidence=refs, status='available' if value is not None else 'unavailable', reason=reason,
        source_quote=root.text, evidence_id=marker, bundle=GridEvidenceBundle(id='narrative-' + key, title='MSFT · ' + LABELS[metric], ticker='MSFT', is_synthetic=False, citations=citations), notes=notes)


def build_metrics(ticker: str, company: str, versions: list[dict], rows: list[dict]) -> list[DisclosureNarrativeMetric]:
    if ticker != 'MSFT':
        return []
    selected = {row['accession']: row for row in versions[:source.MAX_VERSIONS] if row['form'] in {'10-K', '8-K'}}
    grouped = defaultdict(list)
    for row in rows:
        if source.valid_source(row, selected):
            grouped[row['document_id']].append(row)
    # Ambiguous selected owners do not acquire an arbitrary winning document.
    counts = defaultdict(set)
    for document_id, entries in grouped.items():
        counts[entries[0]['accession']].add(document_id)
    available = {}
    for document_id, entries in grouped.items():
        if len(counts[entries[0]['accession']]) != 1:
            continue
        unique = {row['chunk_id']: row for row in entries}
        if any(row != unique[row['chunk_id']] for row in entries) or len({row['ordinal'] for row in unique.values()}) != len(unique):
            continue
        ordered = sorted(unique.values(), key=lambda row: row['ordinal'])
        bounded = len(ordered) <= MAX_CANDIDATES * 3 and all(isinstance(row.get('content'), str) and 0 < len(row['content']) <= MAX_CHARS
            and row.get('content_length', len(row['content'])) == len(row['content']) and row.get('candidate_count', 0) <= MAX_CANDIDATES for row in ordered)
        ordered = [row for row in ordered[:MAX_CANDIDATES * 3] if isinstance(row.get('content'), str) and 0 < len(row['content']) <= MAX_CHARS]
        if not ordered:
            continue
        raw = _cached_html(ordered[0])
        if raw and not source.raw_identity(raw, ordered[0]):
            raw = None
        available[document_id] = {'rows': ordered, 'raw': raw, 'plain': source.plain(raw) if raw else '', 'bounded': bounded}
    observations = []
    for document in available.values():
        for metric, pattern in ROOT_PATTERNS.items():
            for root, match in find(document['rows'], pattern, 'value'):
                if root.row['section_label'] not in ({'8'} if metric == 'msft_commercial_rpo' else {'7', 'PR-2'}):
                    continue
                observations.append(_build_one(metric, root, match, document, available, company))
                if metric == 'msft_cloud_revenue' and root.row['form'] == '8-K':
                    rpo = re.search(rf'commercial remaining performance obligation increased {NUMBER}% to (?P<token>\$(?P<number>{NUMBER}) billion)', root.row['content'][root.start:root.end])
                    if rpo:
                        # Match over the unmodified chunk so token offsets retain
                        # the same coordinate system as the full root sentence.
                        full = re.compile(rf'commercial remaining performance obligation increased {NUMBER}% to (?P<token>\$(?P<number>{NUMBER}) billion)').search(root.row['content'], root.start, root.end)
                        observations.append(_build_one('msft_commercial_rpo', root, full, document, available, company, undated=True))
    grouped_metrics = defaultdict(list)
    for metric in observations:
        grouped_metrics[(metric.filing.accession, metric.filing.document_id, metric.metric_key, metric.period_basis, metric.period_label)].append(metric)
    output = []
    for found in grouped_metrics.values():
        primary = found[0]
        if len({(item.value, item.printed, item.status) for item in found}) > 1:
            reason = 'Conflicting or unverified repeated clauses prevent a normalized observation in this exact document and period.'
            primary = primary.model_copy(deep=True)
            primary.value, primary.status, primary.reason = None, 'unavailable', reason
            primary.bundle.citations[0].value = None
            for conflict in found[1:]:
                citation = conflict.bundle.citations[0].model_copy(deep=True)
                citation.n = primary.evidence_id + '-conflict-' + str(len(primary.supporting_evidence))
                citation.inputs = None
                citation.value = None
                citation.evidence_span['evidence_role'] = 'unit'
                citation.evidence_span.pop('inputs', None)
                citation.evidence_span.pop('supporting_evidence', None)
                primary.bundle.citations.append(citation)
                primary.supporting_evidence.append(NarrativeSupportingEvidence(role='unit', evidence_id=citation.n))
            root = primary.bundle.citations[0]
            root.inputs = [entry.evidence_id for entry in primary.supporting_evidence]
            root.evidence_span['inputs'] = root.inputs
            root.evidence_span['supporting_evidence'] = [entry.model_dump() for entry in primary.supporting_evidence]
            primary.notes.append('Conflicting printed quantities retain their original source passages in the evidence bundle; they are not corroboration.')
            primary = DisclosureNarrativeMetric.model_validate(primary.model_dump())
        output.append(primary)
    return sorted(output, key=lambda item: (str(item.filing.filing_date), item.filing.accession, item.metric_key, item.period_basis), reverse=True)

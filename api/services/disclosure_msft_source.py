"""Read-only Microsoft source ownership and immutable raw XML anchors.

Raw context/unit offsets belong to the cached document, never to an indexed
chunk. This helper deliberately has no fetch, ingestion or database write lane.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import html
import json
from pathlib import Path
import re

from api.services import documents

CIK = 789019
MAX_VERSIONS = 18
MAX_CANDIDATES = 32
MAX_CHARS = 20_000
MAX_SOURCE_BYTES = 12_000_000
PATTERN = r"Microsoft Cloud revenue|Azure and other cloud services revenue|commercial remaining performance obligation|commercial portion of revenue was|quarter ended|fiscal year ended|Highlights from fiscal year|Financial metrics are calculated|Microsoft presents constant currency information"


def read_sources(ticker: str, versions: list[dict]) -> list[dict]:
    if ticker != "MSFT":
        return []
    accessions = [row['accession'] for row in versions if row['form'] in {'10-K', '8-K'}][:MAX_VERSIONS]
    if not accessions:
        return []
    with documents._connection() as connection:
        return documents._query(connection, f"""
            with selected as (
                select f.* from filings f where f.cik=%s and f.cik={documents._COMPANY_CIK}
                    and f.accession=any(%s) and f.status='ingested' and f.form in ('10-K','8-K')
            ), owned as (
                select d.*,count(*) over(partition by d.accession) as owner_count
                from documents d join selected f on f.accession=d.accession
                where (f.form='10-K' and d.doc_type='primary') or (f.form='8-K' and d.doc_type='ex99')
            ), ranked as (
                select ch.document_id,ch.ordinal,count(*) over(partition by ch.document_id) as candidate_count,
                    row_number() over(partition by ch.document_id order by ch.ordinal,ch.id) as candidate_rank
                from chunks ch join owned d on d.id=ch.document_id and d.owner_count=1
                    join selected f on f.accession=d.accession
                where ch.cik=f.cik and ch.accession=f.accession and ch.form=f.form
                    and ch.filing_date=f.filing_date and ch.report_date=f.report_date and ch.content ~* %s
            ), candidates as (select * from ranked where candidate_rank<=%s)
            select distinct ch.id as chunk_id,ch.document_id,ch.ordinal,ch.section_label,ch.section_title,
                left(ch.content,%s) as content,length(ch.content) as content_length,
                ch.cik as chunk_cik,ch.accession as chunk_accession,ch.form as chunk_form,
                ch.filing_date as chunk_filing_date,ch.report_date as chunk_report_date,
                d.filename,d.doc_type,d.url,d.content_sha256,d.accession as document_accession,
                f.cik,f.accession,f.form,f.filing_date,f.report_date,'MSFT' as ticker,candidates.candidate_count
            from candidates join chunks ch on ch.document_id=candidates.document_id
                and ch.ordinal between candidates.ordinal-1 and candidates.ordinal+1
            join owned d on d.id=ch.document_id and d.owner_count=1 join selected f on f.accession=d.accession
            where ch.cik=f.cik and ch.accession=f.accession and ch.form=f.form
                and ch.filing_date=f.filing_date and ch.report_date=f.report_date
            order by ch.accession,ch.document_id,ch.ordinal,ch.id
        """, (CIK, ticker, ticker, accessions, PATTERN, MAX_CANDIDATES, MAX_CHARS))


def valid_source(row: dict, versions: dict[str, dict]) -> bool:
    version = versions.get(row.get('accession'))
    if not version or row.get('cik') != CIK or row.get('ticker') != 'MSFT':
        return False
    if (row.get('form'), row.get('doc_type')) not in {('10-K', 'primary'), ('8-K', 'ex99')}:
        return False
    if any(type(row.get(key)) is not int or row[key] < (0 if key == 'ordinal' else 1) for key in ('chunk_id', 'document_id', 'ordinal')):
        return False
    if not re.fullmatch(r'\d{10}-\d{2}-\d{6}', row.get('accession', '')) or not re.fullmatch(r'[A-Za-z0-9_.-]+\.html?', row.get('filename', '')):
        return False
    expected = f"https://www.sec.gov/Archives/edgar/data/{CIK}/{row['accession'].replace('-', '')}/{row['filename']}"
    if row.get('url') != expected or not re.fullmatch(r'[0-9a-f]{64}', row.get('content_sha256', '')):
        return False
    for key in ('form', 'report_date', 'filing_date'):
        if str(row.get(key)) != str(version.get(key)):
            return False
    for key in ('cik', 'accession', 'form', 'report_date', 'filing_date'):
        if str(row.get('chunk_' + key)) != str(row.get(key)):
            return False
    if row.get('document_accession', row['accession']) != row['accession']:
        return False
    try:
        return date.fromisoformat(str(row['report_date'])) <= date.fromisoformat(str(row['filing_date']))
    except (ValueError, TypeError):
        return False


def cached_html(row: dict) -> str | None:
    expected = row.get('content_sha256')
    if not isinstance(expected, str) or not re.fullmatch(r'[0-9a-f]{64}', expected):
        return None
    path = Path(documents.settings.cache_dir) / sha256(row['url'].encode()).hexdigest()
    try:
        if path.stat().st_size > MAX_SOURCE_BYTES:
            return None
        with path.open('rb') as stream:
            raw = stream.read(MAX_SOURCE_BYTES + 1)
        if not raw or len(raw) > MAX_SOURCE_BYTES or sha256(raw).hexdigest() != expected:
            return None
        metadata_path = path.with_name(path.name + '.meta.json')
        if metadata_path.exists():
            if metadata_path.stat().st_size > 65536:
                return None
            metadata = json.loads(metadata_path.read_text())
            if not isinstance(metadata, dict) or metadata.get('url') != row['url'] or metadata.get('status') != 200 or metadata.get('sha256') != expected:
                return None
        return raw.decode('utf-8')
    except (OSError, UnicodeError, ValueError, TypeError):
        return None


def plain(raw: str) -> str:
    return ''.join(html.unescape(re.sub(r'<[^>]*>', '', raw)).split())


def attributes(raw: str) -> dict[str, str]:
    return {key.lower(): html.unescape(value) for key, value in re.findall(r'([\w:.-]+)="([^"]*)"', raw)}


def elements(raw: str, tag: str):
    # Inline nonNumeric declarations can nest (the annual endpoint wraps a
    # fiscal-month/day declaration). Match each complete nested element.
    stack = []
    for token in re.finditer(rf'<(/?){tag}\b[^>]*>', raw, re.I):
        if not token[1]:
            stack.append((token.start(), attributes(token[0])))
        elif stack:
            start, attrs = stack.pop()
            match = re.compile(r'[\s\S]*').match(raw, start, token.end())
            yield match, attrs


def raw_identity(raw: str, row: dict) -> bool:
    if row['form'] == '8-K':
        # An exhibit has no DEI block; its named results opening binds issuer.
        return 'MicrosoftCorp.todayannouncedthefollowingresultsforthequarterended' in plain(raw)
    declarations = {}
    for match, attrs in elements(raw, 'ix:nonNumeric'):
        name = attrs.get('name', '').lower()
        if name in {'dei:entitycentralindexkey', 'dei:documenttype', 'dei:documentperiodenddate'}:
            value = plain(match[0])
            if name == 'dei:documentperiodenddate' and attrs.get('format') == 'ixt:date-monthname-day-year-en':
                try:
                    value = datetime.strptime(value, '%B%d,%Y').date().isoformat()
                except ValueError:
                    return False
            declarations.setdefault(name, set()).add(value)
    return (declarations.get('dei:entitycentralindexkey') == {'0000789019'}
        and declarations.get('dei:documenttype') == {'10-K'}
        and declarations.get('dei:documentperiodenddate') == {str(row['report_date'])})


def money_anchors(raw: str, metric: str, number: Decimal, end: str) -> list[tuple[str, re.Match, str]]:
    """A value, its USD unit and its dimensional context form one owned proof."""
    concept = 'us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax' if metric == 'msft_cloud_revenue' else 'us-gaap:RevenueRemainingPerformanceObligation'
    member = 'msft:MicrosoftCloudMember' if metric == 'msft_cloud_revenue' else 'msft:CommercialCustomersMember'
    dimension = 'msft:ProductsOrServicesSecondaryCategorizationAxis' if metric == 'msft_cloud_revenue' else 'srt:MajorCustomersAxis'
    unit_rows, context_rows = list(elements(raw, 'xbrli:unit')), list(elements(raw, 'xbrli:context'))
    unit_ids = [attrs.get('id') for _, attrs in unit_rows]
    context_ids = [attrs.get('id') for _, attrs in context_rows]
    if len(set(unit_ids)) != len(unit_ids) or len(set(context_ids)) != len(context_ids):
        return []
    units = {attrs.get('id'): match for match, attrs in unit_rows}
    contexts = {attrs.get('id'): match for match, attrs in context_rows}
    if metric == 'msft_cloud_revenue':
        start = f'{date.fromisoformat(end).year - 1}-07-01'
        period = f'<xbrli:startDate>{start}</xbrli:startDate><xbrli:endDate>{end}</xbrli:endDate>'
    else:
        period = f'<xbrli:instant>{end}</xbrli:instant>'
    body = ('<xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">0000789019</xbrli:identifier>'
        f'<xbrli:segment><xbrldi:explicitMember dimension="{dimension}">{member}</xbrldi:explicitMember>'
        f'</xbrli:segment></xbrli:entity><xbrli:period>{period}</xbrli:period>')
    found = []
    for match, attrs in elements(raw, 'ix:nonFraction'):
        if attrs.get('name') != concept:
            continue
        context = contexts.get(attrs.get('contextref'))
        if not context or not re.fullmatch(r'<xbrli:context id="[^"]+">' + re.escape(body) + r'</xbrli:context>', context[0]):
            continue
        unit = units.get(attrs.get('unitref'))
        if (not unit or not re.fullmatch(r'<xbrli:unit id="[^"]+"><xbrli:measure>iso4217:USD</xbrli:measure></xbrli:unit>', unit[0])
                or attrs.get('scale') != '9' or attrs.get('sign') or attrs.get('format') != 'ixt:num-dot-decimal'
                or attrs.get('decimals') != str(-9 + max(0, -number.as_tuple().exponent))):
            return []
        try:
            if Decimal(plain(match[0])) != number:
                return []
        except (InvalidOperation, ValueError):
            return []
        found.append([('unit', match, attrs.get('id', '')), ('unit', unit, attrs['unitref']), ('period', context, attrs['contextref'])])
    return found[0] if found else []

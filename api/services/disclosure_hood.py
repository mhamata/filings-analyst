"""Robinhood's four printed quarterly KPIs, bound to cached DOM and indexed text.

The generic flattened-table parser deliberately remains strict. This adapter
uses real column spans to read the two years and the separate printed change,
then corroborates every selected row with this exact document's indexed text.
It never derives growth, infers USD, or merges the older AUC definition.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
from pathlib import Path
import re
import warnings

from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning

from api.disclosures_schemas import DisclosureCalculation, DisclosureCell, DisclosurePeriod, DisclosureRow, DisclosureTable
from api.grid_schemas import GridEvidenceBundle
from api.schemas import Citation
from api.services import documents
from fa import parse

CIK = 1783879
MAX_VERSIONS = 12
MAX_SOURCE_BYTES = 8_000_000
MAX_CANDIDATES = 32
MAX_CHARS = 20_000
MAX_TABLES = 250
PATTERN = r"funded customers|total platform assets|net deposits|robinhood gold subscribers"
METRICS = {
    "Funded Customers": ("customers", 10**6, "instant"),
    "Total Platform Assets": ("reported dollars", 10**9, "instant"),
    "Net Deposits": ("reported dollars", 10**9, "duration"),
    "Robinhood Gold Subscribers": ("subscribers", 10**6, "instant"),
}
# Complete normalized definitions reviewed against the June 2026 primary filing.
# A familiar label or timing phrase cannot establish unchanged measurement scope.
# New definitions remain readable but require source review before normalization.
REVIEWED_DEFINITIONS = {
    "Funded Customers": "b54d5c2010b19d8ba69530b475677e780c176e82e77b0600f4ce7c3a9649f5e6",
    "Net Deposits": "faa5bacff40d2d99b228bc879c2f8c66da968f5f025ff35dd14894f7fb5fd0de",
    "Total Platform Assets": "73c7fe9c05c438efa3044bbe733de9317c4d7f206246373b907c99dd8e8c85ad",
    "Robinhood Gold Subscribers": "e247b1d1757e168f4be82f9254092818bb8d383716b2adbfea23f6abd76fcfd5",
}
MONTHS = {name: index for index, name in enumerate(("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"), 1)}
SCOPE_NOTE = "Issuer-calculated operating metrics, not independently validated financial statement subtotals. Read the issuer's definitions and scope changes before comparing versions."


def _plain(value: str) -> str:
    return " ".join(value.split())


def read_sources(ticker: str, versions: list[dict]) -> list[dict]:
    """Bounded read-only primary documents and relevant indexed passages."""
    if ticker != "HOOD":
        return []
    accessions = [row["accession"] for row in versions if row["form"] == "10-Q"][:MAX_VERSIONS]
    if not accessions:
        return []
    with documents._connection() as connection:
        sources = documents._query(connection, f"""
            with selected as (
                select f.* from filings f where f.cik=%s and f.cik={documents._COMPANY_CIK}
                    and f.accession=any(%s) and f.form='10-Q' and f.status='ingested'
            ), primaries as (
                select d.*, count(*) over(partition by d.accession) as primary_count
                from documents d join selected f on f.accession=d.accession where d.doc_type='primary'
            )
            select d.id as document_id,d.filename,d.doc_type,d.url,d.content_sha256,
                f.cik,f.accession,f.form,f.filing_date,f.report_date
            from primaries d join selected f on f.accession=d.accession
            where d.primary_count=1 order by f.filing_date desc,f.accession
        """, (CIK, ticker, ticker, accessions))
        if not sources:
            return []
        chunks = documents._query(connection, """
            with ranked as (
                select ch.*,row_number() over(partition by ch.document_id order by
                    case when ch.content ~* 'Key Performance Metrics' and position('|' in ch.content)>0 then 0
                         when ch.content ~* 'We define|Ending Funded Customers|independent third party' then 1 else 2 end,
                    ch.ordinal,ch.id) as candidate_rank
                from chunks ch join documents d on d.id=ch.document_id
                    join filings f on f.accession=d.accession
                where d.id=any(%s) and ch.cik=%s and f.cik=ch.cik and ch.accession=f.accession
                    and ch.form=f.form and ch.report_date=f.report_date and ch.filing_date=f.filing_date
                    and ch.content ~* %s
            )
            select id,document_id,ordinal,cik,accession,form,filing_date,report_date,section_label,
                left(content,%s) as content,length(content) as content_length
            from ranked where candidate_rank<=%s order by document_id,ordinal,id
        """, ([source["document_id"] for source in sources], CIK, PATTERN, MAX_CHARS, MAX_CANDIDATES))
    return [{**source, "chunks": [row for row in chunks if row["document_id"] == source["document_id"]]} for source in sources]


def _cached_html(source: dict) -> str | None:
    """No network fallback: both stored document digest and cache metadata bind bytes."""
    expected = source.get("content_sha256")
    if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
        return None
    path = Path(documents.settings.cache_dir) / sha256(source["url"].encode()).hexdigest()
    try:
        if path.stat().st_size > MAX_SOURCE_BYTES:
            return None
        # Keep the byte cap effective even if a cache entry grows after stat.
        with path.open('rb') as stream:
            raw = stream.read(MAX_SOURCE_BYTES + 1)
        if not raw or len(raw) > MAX_SOURCE_BYTES or sha256(raw).hexdigest() != expected:
            return None
        metadata_path = path.with_name(path.name + ".meta.json")
        if metadata_path.exists():
            if metadata_path.stat().st_size > 65536:
                return None
            metadata = json.loads(metadata_path.read_text())
            if not isinstance(metadata, dict) or metadata.get("url") != source["url"] or metadata.get("status") != 200 or metadata.get("sha256") != expected:
                return None
        return raw.decode("utf-8")
    except (OSError, UnicodeError, ValueError, TypeError):
        return None


def _source_valid(source: dict, versions: dict[str, dict]) -> bool:
    version = versions.get(source.get("accession"))
    if not version or source.get("cik") != CIK or source.get("form") != "10-Q" or source.get("doc_type") != "primary":
        return False
    if type(source.get("document_id")) is not int or source["document_id"] <= 0:
        return False
    accession, filename = source.get("accession", ""), source.get("filename", "")
    if not isinstance(accession, str) or not isinstance(filename, str) or not re.fullmatch(r"\d{10}-\d{2}-\d{6}", accession) or not re.fullmatch(r"[A-Za-z0-9_.-]+\.html?", filename):
        return False
    if source.get("url") != f"https://www.sec.gov/Archives/edgar/data/{CIK}/{accession.replace('-', '')}/{filename}":
        return False
    if any(str(source.get(key)) != str(version.get(key)) for key in ["form", "filing_date", "report_date"]):
        return False
    try:
        return date.fromisoformat(str(source["report_date"])) <= date.fromisoformat(str(source["filing_date"]))
    except (ValueError, TypeError):
        return False


def _chunks(source: dict) -> list[dict]:
    rows = {}
    for row in source.get("chunks", []):
        if any(str(row.get(key)) != str(source.get(key)) for key in ["cik", "document_id", "accession", "form", "filing_date", "report_date"]):
            continue
        text = row.get("content")
        if type(row.get("id")) is not int or row["id"] <= 0 or type(row.get("ordinal")) is not int or row["ordinal"] < 0:
            continue
        if not isinstance(text, str) or not 0 < len(text) <= MAX_CHARS or row.get("content_length", len(text)) != len(text):
            continue
        if row["id"] in rows and rows[row["id"]] != row:
            return []
        rows[row["id"]] = row
    return sorted(rows.values(), key=lambda row: (row["ordinal"], row["id"]))


@dataclass(frozen=True)
class Cell:
    start: int
    end: int
    text: str


def _visible(node) -> bool:
    blocked = {'del', 's', 'strike', 'script', 'style', 'head', 'template', 'noscript', 'ix:hidden'}
    return not any(
        ancestor.name in blocked or ancestor.has_attr('hidden')
        or re.search(r'display\s*:\s*none|visibility\s*:\s*hidden', ancestor.get('style', ''), re.I)
        for ancestor in [node, *node.parents] if hasattr(ancestor, 'has_attr')
    )


def _document_identity_matches(soup, source: dict) -> bool:
    """Bind the cached document's declarations, not only its stored URL/digest."""
    concepts = ['dei:entitycentralindexkey', 'dei:documenttype', 'dei:documentperiodenddate']
    declarations = []
    for concept in concepts:
        matches = soup.find_all('ix:nonnumeric', attrs={'name': re.compile('^'+re.escape(concept)+'$', re.I)})
        # Multiple declarations or contexts need explicit source review, including
        # hidden conflicting metadata. Standard hidden DEI issuer metadata is
        # allowed; the cover's form and reporting date must remain visible.
        if len(matches) != 1 or matches[0].has_attr('xsi:nil'):
            return False
        if concept != concepts[0] and not _visible(matches[0]):
            return False
        declarations.append(matches[0])
    issuer, form, report_end = [_plain(tag.get_text(' ', strip=True)) for tag in declarations]
    if not re.fullmatch(r'0*1783879', issuer) or form != source['form']:
        return False
    match = re.fullmatch(r'('+'|'.join(MONTHS)+r') (\d{1,2}), (20\d{2})', report_end)
    try:
        parsed_end = date(int(match[3]), MONTHS[match[1]], int(match[2])) if match else date.fromisoformat(report_end)
    except ValueError:
        return False
    if str(parsed_end) != str(source['report_date']):
        return False
    context_ids = {tag.get('contextref') for tag in declarations}
    if len(context_ids) != 1 or None in context_ids:
        return False
    contexts = soup.find_all('xbrli:context', id=next(iter(context_ids)))
    if len(contexts) != 1:
        return False
    identifiers = contexts[0].find_all('xbrli:identifier')
    ends = contexts[0].find_all('xbrli:enddate')
    return (len(identifiers) == len(ends) == 1
        and identifiers[0].get('scheme') == 'http://www.sec.gov/CIK'
        and re.fullmatch(r'0*1783879', identifiers[0].get_text(strip=True)) is not None
        and ends[0].get_text(strip=True) == str(source['report_date']))


def _qualifications(soup, chunks: list[dict]) -> list[dict]:
    # A stored digest proves cached bytes, not arbitrary text in an indexed row.
    # Bind the full emitted excerpt and its qualification paragraph to visible
    # HTML, including adjacent text retained by the original chunk boundary.
    phrase = 'have not been validated by any independent third party'
    candidates = [chunk for chunk in chunks if phrase in chunk['content']]
    if not candidates:
        return []
    visible_text = _plain(' '.join(str(node) for node in soup.find_all(string=True) if _visible(node.parent)))
    paragraphs = [
        _plain(node.get_text(' ', strip=True)) for node in soup.find_all(['div', 'p'])
        if not node.find(['div', 'p', 'table']) and _visible(node)
        and all(_visible(child) for child in node.find_all(True))
        and phrase in node.get_text(' ', strip=True)
    ]
    if any(_plain(chunk['content']) not in visible_text or not any(
        paragraph in _plain(chunk['content']) for paragraph in paragraphs
    ) for chunk in candidates):
        return []
    return candidates


def _cited_text_matches(soup, table: DisclosureTable, chunks: list[dict]) -> bool:
    # Use the same table/header normalizer as ingestion, rather than accepting
    # matching numbers while displaying unrelated surrounding indexed prose.
    # Exclude withdrawn or hidden content before reproducing that source text.
    for node in soup.find_all(True):
        if node.name and node.parent is not None and not _visible(node):
            node.decompose()
    normalized = _plain(parse.html_to_text(str(soup)))
    cited_ids = {identifier for citation in table.bundle.citations for identifier in citation.chunk_ids}
    by_id = {chunk['id']: chunk for chunk in chunks}
    return all(identifier in by_id and _plain(by_id[identifier]['content']) in normalized for identifier in cited_ids)


def _geometry(table) -> list[list[Cell]] | None:
    """Read actual spans, never deduplicate identical strings or amounts."""
    if table.find('table') or len(str(table)) > 100_000:
        return None
    if not _visible(table) or any(not _visible(node) for node in table.find_all(True)):
        return None
    rows, width = [], None
    for row in table.find_all('tr'):
        if row.find_parent('table') is not table:
            return None
        cells, start = [], 0
        for cell in row.find_all(['td', 'th'], recursive=False):
            raw_span = str(cell.get('colspan', '1'))
            if not re.fullmatch(r'[1-9]\d?', raw_span) or str(cell.get('rowspan', '1')) != '1':
                return None
            end = start + int(raw_span)
            if end > 48:
                return None
            cells.append(Cell(start, end, _plain(cell.get_text(' ', strip=True))))
            start = end
        if not cells:
            continue
        if width is None:
            width = start
        if start != width:
            return None
        rows.append(cells)
    return rows if 3 <= len(rows) <= 30 else None


def _group(row: list[Cell], start: int, end: int) -> str | None:
    if any(cell.text and cell.start < end and cell.end > start and (cell.start < start or cell.end > end) for cell in row):
        return None
    return ' '.join(cell.text for cell in row if start <= cell.start and cell.end <= end and cell.text)


def _headers(rows: list[list[Cell]], source: dict):
    headers = [row for row in rows if len([c for c in row if re.fullmatch(r'20\d{2}', c.text)]) == 2 and any(c.text == '% Change' for c in row)]
    if len(headers) != 1:
        return None
    header = headers[0]
    columns = [cell for cell in header if cell.text and cell.text != '(in millions)']
    if any(cell.text == '(in millions)' and cell.end > columns[0].start for cell in header):
        return None
    if len(columns) != 3 or columns[-1].text != '% Change' or not all(re.fullmatch(r'20\d{2}', cell.text) for cell in columns[:2]):
        return None
    dated = [cell for row in rows[:rows.index(header)] for cell in row if cell.text]
    if len(dated) != 1:
        return None
    match = re.fullmatch(r'Three Months Ended ('+'|'.join(MONTHS)+r') (\d{1,2}),', dated[0].text)
    if not match or dated[0].start != columns[0].start or dated[0].end != columns[1].end:
        return None
    try:
        ends = [date(int(cell.text), MONTHS[match[1]], int(match[2])) for cell in columns[:2]]
    except ValueError:
        return None
    if ends[1].year != ends[0].year + 1 or str(ends[1]) != str(source['report_date']):
        return None
    return columns, ends, rows[rows.index(header)+1:]


def _metric_label(text: str) -> str:
    return re.sub(r'\s*\(\d+\)', '', re.sub(r'\s*\(in (?:millions|billions)\)$', '', text)).strip()


def _number(printed: str, unit: str, scale: int) -> float | None:
    pattern = r'\$ \d+(?:\.\d+)?' if unit == 'reported dollars' else r'\d+(?:\.\d+)?'
    if not re.fullmatch(pattern, printed):
        return None
    try:
        value = Decimal(printed.removeprefix('$ ')) * scale
        return float(value) if value.is_finite() and 0 <= value <= Decimal(2**53) and value == value.to_integral_value() else None
    except InvalidOperation:
        return None


def _printed_change(printed: str) -> float | None:
    compact = printed.replace(' %', '%').replace('−', '-')
    match = re.fullmatch(r'([+-]?\d+(?:\.\d+)?|\(\d+(?:\.\d+)?\))%', compact)
    if not match:
        return None
    number = match[1]
    value = -Decimal(number[1:-1]) if number.startswith('(') else Decimal(number)
    return float(value) if value.is_finite() and abs(value) <= Decimal(2**53) else None


def _indexed_row(chunks: list[dict], label: str, values: list[str]) -> dict | None:
    # The old text normalizer dropped stand-alone currency symbols. The DOM
    # provides their proof; matching never treats repeated numeric cells alike.
    flattened = [value.removeprefix('$ ').replace(' %', '%') for value in values]
    wanted = ' | '.join([label, *flattened])
    matches = [chunk for chunk in chunks if any(_plain(line) == wanted for line in chunk['content'].splitlines())]
    return matches[0] if matches else None


def _definitions(dom_tables: list, chunks: list[dict]) -> dict[str, tuple[str, dict]]:
    found = defaultdict(list)
    for table in dom_tables:
        rows = _geometry(table)
        if not rows:
            continue
        for row in rows:
            filled = [cell for cell in row if cell.text]
            if len(filled) != 2 or filled[0].text not in METRICS or not filled[1].text.startswith('We define '):
                continue
            definition = filled[1].text
            candidates = [chunk for chunk in chunks if definition in _plain(chunk['content'])]
            # A conflicting DOM definition cannot disappear just because its
            # contradictory text was absent from the bounded indexed selection.
            found[filled[0].text].append((definition, candidates[0] if candidates else None))
    return {label: entries[0] for label, entries in found.items()
        if len({entry[0] for entry in entries}) == 1 and entries[0][1] is not None}


def _citation(identifier: str, source: dict, chunks: list[dict], title: str, **fields) -> Citation:
    distinct = {chunk['id']: chunk for chunk in chunks}
    ordered = sorted(distinct.values(), key=lambda chunk: (chunk['ordinal'], chunk['id']))
    text = '\n\n'.join(chunk['content'] for chunk in ordered)
    # The added definition/limitation excerpts sort earlier in the filing, but
    # opening a value must still target the original numeric table passage.
    primary_chunk_id = chunks[0]['id']
    unit = fields.get('unit')
    unit_note = ('Literal dollar-symbol cells and explicit row scale; no ISO currency is inferred.' if unit == 'reported dollars' else
        'Explicit native count unit and row scale in the original table.' if unit in {'customers', 'subscribers'} else
        'Issuer-printed % Change; not a recomputation from rounded levels.' if unit == 'percent' else None)
    return Citation.model_validate({'n': identifier, 'ticker': 'HOOD', 'company': source['company'], 'cik': CIK,
        'accession': source['accession'], 'form': source['form'], 'filed_date': str(source['filing_date']),
        'document_id': source['document_id'], 'chunk_id': primary_chunk_id, 'chunk_ids': [row['id'] for row in ordered],
        'header': title, 'snippet': text, 'source_url': source['url'], 'url': source['url'],
        'evidence_span': {'kind':'filing_text','text':text,'chunk_id':primary_chunk_id,'chunk_ids':[row['id'] for row in ordered],
            'document_id':source['document_id'],'source_sha256':source['content_sha256'],**({'unit_basis':unit_note} if unit_note else {}), **fields}, **fields})


def _table(source: dict, table, dom_tables: list, chunks: list[dict], qualifiers: list[dict]) -> DisclosureTable | None:
    geometry = _geometry(table)
    parsed = _headers(geometry, source) if geometry else None
    if not parsed:
        return None
    columns, ends, body = parsed
    selected = {}
    for row in body:
        label_cells = [cell for cell in row if cell.text and cell.end <= columns[0].start]
        if len(label_cells) != 1:
            return None
        label = label_cells[0].text
        metric = _metric_label(label)
        values = [_group(row, cell.start, cell.end) for cell in columns]
        if any(value is None for value in values):
            return None
        if any(cell.text and not (cell in label_cells or any(column.start <= cell.start and cell.end <= column.end for column in columns)) for cell in row):
            return None
        if metric not in METRICS:
            if label not in {'Annualized Growth Rate with respect to Net Deposits','ARPU (in dollars)'}:
                return None
            continue
        unit, scale, _kind = METRICS[metric]
        if metric in selected or not label.endswith('(in millions)' if scale == 10**6 else '(in billions)'):
            return None
        indexed = _indexed_row(chunks, label, values)
        if not indexed:
            return None
        selected[metric] = (label, values, indexed, [_number(value, unit, scale) for value in values[:2]])
    if set(selected) != set(METRICS):
        return None
    definitions = _definitions(dom_tables, chunks)
    # The explicit ending-customer row proves stock timing independently of the
    # summary's common three-month header and its rolling eligibility definition.
    customer_basis = None
    conflicting_customer_basis = False
    for other in dom_tables:
        other_rows = _geometry(other)
        other_header = _headers(other_rows, source) if other_rows else None
        if not other_header or other_header[1] != ends:
            continue
        for row in other_header[2]:
            if any(cell.text == 'Ending Funded Customers' for cell in row):
                values = [_group(row, col.start, col.end) for col in other_header[0]]
                if values == selected['Funded Customers'][1]:
                    customer_basis = _indexed_row(chunks, 'Ending Funded Customers', values)
                else:
                    conflicting_customer_basis = True
    if conflicting_customer_basis:
        customer_basis = None
    key = 'hood-kpi-' + sha256(repr((source['accession'],source['document_id'],source['content_sha256'],[(k,v[:2]) for k,v in selected.items()])).encode()).hexdigest()[:16]
    marker = 'T' + key
    periods = [DisclosurePeriod(header=f'Three Months Ended {ends[index].strftime("%B")} {ends[index].day}, {ends[index].year}',end=str(end),months=3,kind='duration') for index,end in enumerate(ends)]
    table_chunks = [entry[2] for entry in selected.values()]
    # Every entry point retains issuer qualifications when copied or saved as a
    # standalone citation; a reader need not discover unrelated bundle entries.
    definition_chunks = [entry[1] for entry in definitions.values()]
    citations = [_citation(marker, source, [*table_chunks, *definition_chunks, *qualifiers], 'Key Performance Metrics')]
    rows = []
    for row_index,(metric,(label,printed,indexed,numbers)) in enumerate(selected.items()):
        unit,_scale,kind = METRICS[metric]
        definition = definitions.get(metric)
        basis = bool(definition) and sha256(definition[0].encode()).hexdigest() == REVIEWED_DEFINITIONS[metric]
        if metric == 'Funded Customers': basis = basis and customer_basis is not None
        elif metric == 'Total Platform Assets': basis = basis and 'as of a stated date or period end' in definition[0]
        elif metric == 'Robinhood Gold Subscribers': basis = basis and 'as of the end of the relevant period' in definition[0]
        elif metric == 'Net Deposits': basis = basis and 'for a stated period' in definition[0]
        definition_id = f'{marker}-r{row_index}-definition' if definition else None
        if definition: citations.append(_citation(definition_id,source,[definition[1],*qualifiers],metric+' definition'))
        cells = []
        for index in range(2):
            cell_id = f'{marker}-r{row_index}-c{index}'
            number = numbers[index] if basis else None
            reason = None if number is not None else 'The exact reviewed definition, stock/flow basis, printed number or native unit could not be established from this source. The printed value and available definition remain readable.'
            evidence_chunks = [indexed, *([definition[1]] if definition else []), *qualifiers] + ([customer_basis] if metric=='Funded Customers' and customer_basis else [])
            period_kind = kind if basis else 'unknown'
            period_label = f'As of {ends[index].strftime("%B")} {ends[index].day}, {ends[index].year}' if period_kind == 'instant' else periods[index].header
            citations.append(_citation(cell_id,source,evidence_chunks,f'{label} | {periods[index].header}',value=number,unit=unit if numbers[index] is not None else None,
                row=label,column=periods[index].header,period_end=str(ends[index]),period_label=period_label,period_kind=period_kind,currency=None))
            growth = DisclosureCalculation(reason='No earlier printed change is supplied for this column.')
            if index == 1:
                change = printed[2].replace(' %','%')
                growth.reason = f'Issuer printed {change}; no calculated growth replaces this source statement.'
                change_value = _printed_change(change)
                if change_value is not None and basis:
                    change_id=f'{cell_id}-printed-change'
                    citations.append(_citation(change_id,source,evidence_chunks,f'{label} | Issuer-reported % Change',value=change_value,unit='percent',row=label,column='% Change',period_end=str(ends[index]),period_label=period_label,period_kind=period_kind))
                    growth=DisclosureCalculation(value=change_value,evidence_id=change_id,reason='Issuer-reported % Change; not recomputed from rounded levels.')
            cells.append(DisclosureCell(printed=printed[index],value=number,unit=unit if numbers[index] is not None else None,evidence_id=cell_id,period_kind=period_kind,reason=reason,
                share=DisclosureCalculation(reason='These operating KPIs are not components of a compatible revenue total.'),growth=growth))
        rows.append(DisclosureRow(label=label,definition=definition[0] if definition else None,definition_evidence_id=definition_id,cells=cells))
    if not qualifiers:
        return None
    for index,chunk in enumerate(qualifiers): citations.append(_citation(f'{marker}-qualification-{index}',source,[chunk],'Issuer operating-metric limitations'))
    identity=documents._identity({'ticker':'HOOD','company':source['company'],**{key:source[key] for key in ['cik','accession','form','filing_date','report_date']}},
        {'id':source['document_id'],'filename':source['filename'],'doc_type':'primary','url':source['url']},synthetic=False)
    context='Key Performance Metrics\n'+periods[0].header+' | '+periods[1].header+' | % Change\n'+'\n'.join(' | '.join([entry[0],*entry[1]]) for entry in selected.values())
    return DisclosureTable(id=key,title='Key Performance Metrics · Robinhood',category='operating_metrics',filing=identity,periods=periods,
        unit_text='Customers and subscribers: in millions. Monetary rows: in billions with their own printed symbols; normalized amounts require explicit symbol support and retain reported dollars, not inferred USD.',
        context=context,layout_verified=True,raw_text='\n\n'.join(dict.fromkeys(chunk['content'] for chunk in table_chunks)),rows=rows,evidence_id=marker,
        bundle=GridEvidenceBundle(id='disclosure-'+key,title='HOOD · Key Performance Metrics',ticker='HOOD',is_synthetic=False,citations=citations),
        notes=[SCOPE_NOTE,'The two dated columns retain the reported prior and current years. For normalized values with reviewed definitions and supported timing, customer, asset and subscriber levels are period-end stocks and Net Deposits is the three-month flow. The separate trailing-twelve-month deposits figure is not substituted.',
            'Year over year shows the issuer\'s printed % Change, not a recomputation from rounded levels. NM remains unavailable. Definitions retain the acquisition and reporting-scope changes stated in this filing; Total Platform Assets is not silently mapped to the former Assets Under Custody measure.',
            'Only these four prototype measures are normalized. The source context retains ARPU and annualized Net Deposits growth without treating those separate figures as the requested KPIs.',
            'Normalization requires the complete definitions reviewed in the June 2026 filing. Changed or unreviewed definitions keep their printed text and an unavailable reason; they do not inherit a previously reviewed stock or flow basis.',
            'Exact table geometry and currency symbols were verified in cached primary HTML SHA-256 '+source['content_sha256']+'. Missing or altered source geometry falls back to existing indexed table text.'])


def build_tables(ticker: str, company: str, versions: list[dict], sources: list[dict]) -> list[DisclosureTable]:
    if ticker != 'HOOD':
        return []
    versions_by_accession={version['accession']:version for version in versions}
    output=[]
    counts=defaultdict(int)
    for source in sources: counts[source.get('accession')]+=1
    for source in sources[:MAX_VERSIONS]:
        if counts[source.get('accession')]!=1 or not _source_valid(source,versions_by_accession):
            continue
        html=_cached_html(source)
        chunks=_chunks(source)
        if not html or not chunks:
            continue
        with warnings.catch_warnings():
            warnings.simplefilter('ignore',XMLParsedAsHTMLWarning)
            soup=BeautifulSoup(html,'lxml')
        if not _document_identity_matches(soup, source):
            continue
        dom_tables=soup.find_all('table')
        if len(dom_tables)>MAX_TABLES:
            continue
        candidates=[table for table in dom_tables if len(str(table))<=100_000 and all(re.search(re.escape(name)+r'(?: \(\d+\))? \(in (?:millions|billions)\)', _plain(table.get_text(' ',strip=True))) for name in METRICS)]
        # Conflicting or malformed duplicate summaries cannot disappear merely
        # because only one of them passes the supported geometry.
        if len(candidates)!=1:
            continue
        qualifiers = _qualifications(soup, chunks)
        if not qualifiers:
            continue
        result=_table({**source,'company':company},candidates[0],dom_tables,chunks,qualifiers)
        if result is not None and _cited_text_matches(soup, result, chunks):
            output.append(result)
    return output

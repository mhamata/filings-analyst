"""Read reported table history without inventing a cross-filing metric series.

The structural parser is reused, but its filing-wide currency/scale inference
and automatic table carry are deliberately not used here. Operating metrics
have issuer-specific units and definitions, and a later filing may restate a
comparative period. Every version remains independently inspectable.
"""
from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from datetime import date

from api import runtime
from api.disclosures_schemas import (CompanyDisclosuresOut, DisclosureCalculation,
    DisclosureCell, DisclosurePeriod, DisclosureRow, DisclosureTable, DisclosureVersion)
from api.grid_schemas import GridEvidenceBundle
from api.schemas import Citation
from api.services import documents, disclosure_meta, disclosure_hood, disclosure_msft
from fa import tables

MAX_REPORTS = 12
MAX_RELEASES = 6
MAX_CANDIDATES = 12
MAX_TABLES = 72
MAX_TABLES_PER_VERSION = 4
PATTERN = (r"segment|disaggregat|operating metrics|key performance|funded customers|"
           r"gold subscribers|daily active|retention|installed base|remaining performance|"
           r"memberships|deliveries|production|platform assets|assets under custody|"
           r"net deposits|average revenue per|revenue growth|cloud revenue|advertising revenue")
_RELEVANT = re.compile(PATTERN, re.I)
_SEGMENT = re.compile(r"segment|disaggregat|geograph|americas|greater china|intelligent cloud|aws", re.I)
_MONTHS = {name: index for index, name in enumerate(("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"), 1)}
_DATE = re.compile(r"\b(" + "|".join(_MONTHS) + r")\s+(\d{1,2}),?\s+(20\d{2})\b", re.I)
_SPAN = re.compile(r"\b(three|six|nine|twelve|3|6|9|12)\s+months?\s+ended\b|\b(?:fiscal\s+)?years?\s+ended\b", re.I)
_SCALES = {"thousand": 1e3, "million": 1e6, "billion": 1e9}
_BASIS_CHANGE = re.compile(r"reclassif|recast|restat|reorganiz|definition.{0,30}chang|starting in|previously reported as", re.I)
_BASE_NOTES = [
    "History is shown inside each as-reported table. Filing versions are never silently stitched together; labels, definitions and classification can change.",
    "Only bounded indexed passages and adjacent context are inspected. A missing row means not found here; it does not establish that the issuer stopped reporting it.",
    "Printed values and headers are preserved. Normalized values require an explicit unit and dated column; ambiguous cells remain source text.",
    "Share uses an explicit compatible total in the same table, never a sum of segments. Year-over-year comparisons use a matching prior-year column in that same version.",
]


def _live_sources(ticker: str) -> tuple[str, list[dict], list[dict]]:
    with documents._connection() as connection:
        company_rows = documents._query(connection, f"""select cik, name from companies
            where cik = {documents._COMPANY_CIK} limit 1""", (ticker, ticker))
        if not company_rows:
            raise LookupError(f"{ticker} is not available in the filing database.")
        company = company_rows[0]
        versions = documents._query(connection, """
            (select accession, form, filing_date, report_date from filings
             where cik = %s and status = 'ingested' and form in ('10-K', '10-Q')
             order by filing_date desc, accession desc limit %s)
            union all
            (select accession, form, filing_date, report_date from filings
             where cik = %s and status = 'ingested' and form = '8-K' and items like '%%2.02%%'
             order by filing_date desc, accession desc limit %s)
            order by filing_date desc, accession desc
        """, (company["cik"], MAX_REPORTS, company["cik"], MAX_RELEASES))
        if not versions:
            return company["name"], [], []
        blocks = documents._query(connection, """
            with ranked_documents as (
                select d.id, row_number() over (partition by d.accession order by
                    case when d.doc_type = 'primary' then 0 else 1 end, d.id) as document_rank
                from documents d where d.accession = any(%s)
            ), ranked as (
                select ch.id, ch.document_id, ch.ordinal,
                    row_number() over (partition by ch.document_id order by
                        case when ch.content ~ '\\|[^|\n]*[0-9]' then 0 else 1 end,
                        ch.ordinal, ch.id) as candidate_rank
                from chunks ch join documents d on d.id = ch.document_id
                    join ranked_documents rd on rd.id = d.id and rd.document_rank <= 3
                where ch.cik = %s and ch.accession = any(%s)
                    and (ch.form != '8-K' or d.doc_type != 'primary')
                    and ch.content ~* %s and position('|' in ch.content) > 0
            ), candidates as (select * from ranked where candidate_rank <= %s)
            select distinct ch.id, ch.document_id, ch.ordinal, ch.content as text,
                ch.accession, ch.form, ch.filing_date, ch.report_date, ch.cik,
                ch.section_label, d.filename, d.doc_type, d.url,
                candidates.id as candidate_id, candidates.ordinal as candidate_ordinal
            from candidates join chunks ch on ch.document_id = candidates.document_id
                and ch.ordinal between candidates.ordinal - 2 and candidates.ordinal + 2
            join documents d on d.id = ch.document_id
            order by ch.filing_date desc, ch.accession, ch.document_id,
                candidates.ordinal, ch.ordinal, ch.id
        """, ([version["accession"] for version in versions], company["cik"], [version["accession"] for version in versions], PATTERN, MAX_CANDIDATES))
        return company["name"], versions, blocks


def _demo_sources(ticker: str) -> tuple[str, list[dict], list[dict]]:
    sources = [source for source in documents._demo_sources() if source[0]["ticker"] == ticker]
    if not sources:
        raise LookupError(f"No synthetic disclosures are available for {ticker}.")
    versions, blocks = [], []
    for filing, document, _text, chunks in sources:
        versions.append(filing)
        for chunk in chunks:
            if "SYNTHETIC DISCLOSURE HISTORY" not in chunk["content"]:
                continue
            blocks.append({**filing, **document, **chunk, "id": chunk["id"],
                "document_id": document["id"], "text": chunk["content"],
                "candidate_id": chunk["id"], "candidate_ordinal": chunk["ordinal"]})
    return sources[0][0]["company"], versions, blocks


def _joined(blocks: list[dict]) -> str:
    """Remove only exact chunk overlap; do not invent text between fragments."""
    result = ""
    for block in sorted(blocks, key=lambda block: (block["ordinal"], block["id"])):
        text = str(block["text"])
        overlap = next((size for size in range(min(len(result), len(text), 500), 29, -1)
                        if result.endswith(text[:size])), 0)
        result += text[overlap:] if overlap else ("\n\n" if result else "") + text
    return result


def _contiguous_window(blocks: list[dict]) -> list[dict]:
    runs: list[list[dict]] = []
    for block in sorted({block["id"]: block for block in blocks}.values(), key=lambda block: (block["ordinal"], block["id"])):
        if not runs or block["ordinal"] != runs[-1][-1]["ordinal"] + 1:
            runs.append([])
        runs[-1].append(block)
    return next((run for run in runs if any(block["id"] == blocks[0]["candidate_id"] for block in run)), [])


def _context(text: str, table: tables.Table) -> str:
    first = table.rows[0]["label"].split(": ")[-1]
    position = text.find(first + " |")
    if position < 0:
        position = text.find(first)
    before = text[max(0, position - 2000):position] if position >= 0 else table.context
    # A prior numeric row belongs to the preceding table. Its unit/header must
    # not be carried into an unrelated table merely because the widths match.
    lines = before.splitlines()
    last_numeric = max((index for index, line in enumerate(lines)
                        if "|" in line and any(tables.parse_number(cell) is not None
                            and not re.fullmatch(r"20\d{2}", cell.strip()) for cell in line.split("|")[1:])), default=-1)
    return "\n".join(lines[last_numeric + 1:]).strip()


def _table_regions(text: str) -> list[str]:
    """Stop at prose or a new group after data instead of guessing table carry.

    These compact regions let the existing parser recognize literal headers
    without applying one table's column dates to the next headerless fragment.
    A cut-off group remains inspectable, with normalization unavailable.
    """
    regions, pending = [], []
    has_data = False
    for line in text.splitlines():
        numeric = "|" in line and any(tables.parse_number(cell) is not None
            and not re.fullmatch(r"20\d{2}", cell.strip()) for cell in line.split("|")[1:])
        if has_data and line.strip() and ("|" not in line or not numeric):
            regions.append("\n".join(pending))
            pending, has_data = [], False
        pending.append(line)
        has_data = has_data or numeric
        if not has_data and sum(map(len, pending)) > 3000:
            pending = pending[-10:]
    if has_data:
        regions.append("\n".join(pending))
    return regions


def _periods(columns: list[str], context: str) -> list[DisclosurePeriod]:
    groups = []
    for line in context.splitlines():
        cells = line.split("|")
        if any(_SPAN.search(cell) for cell in cells):
            groups = cells
    # A merged two-level header is unambiguous only when every group spans the
    # same number of dated columns. Otherwise keep the original printed words.
    groups = [group.strip() for group in groups if group.strip()]
    groups = _collapsed_header(groups, len(columns)) or groups
    durations = []
    for group in groups:
        matches = list(_SPAN.finditer(group))
        if len(matches) != 1:
            durations.append(None)
            continue
        span = matches[0].group(1)
        durations.append({"three": 3, "six": 6, "nine": 9, "twelve": 12}.get((span or "").lower(), int(span) if span and span.isdigit() else 12))
    output = []
    for index, header in enumerate(columns):
        match = _DATE.search(header)
        end = None
        if match:
            try:
                month = next(number for name, number in _MONTHS.items() if name.lower() == match.group(1).lower())
                end = date(int(match.group(3)), month, int(match.group(2))).isoformat()
            except ValueError:
                pass
        own_span = _SPAN.search(header)
        months = None
        if own_span:
            span = own_span.group(1)
            months = {"three": 3, "six": 6, "nine": 9, "twelve": 12}.get((span or "").lower(), int(span) if span and span.isdigit() else 12)
        elif durations and len(columns) % len(durations) == 0:
            months = durations[min(index // (len(columns) // len(durations)), len(durations) - 1)]
        instant = bool(re.search(r"\bas of\b|\bat (?:the )?(?:period|quarter|year)[ -]end\b", header, re.I))
        kind = "duration" if months else "instant" if instant else "unknown"
        reason = None if end and kind != "unknown" else "The excerpt does not establish an exact date and duration or point-in-time basis for this column."
        output.append(DisclosurePeriod(header=header, end=end, months=months, kind=kind, reason=reason))
    return output


def _collapsed_header(cells: list[str], width: int) -> list[str] | None:
    if len(cells) == width:
        return cells
    if not width or len(cells) < width or len(cells) % width:
        return None
    factor = len(cells) // width
    groups = [cells[index:index + factor] for index in range(0, len(cells), factor)]
    return [group[0] for group in groups] if all(len(set(group)) == 1 for group in groups) else None


def _printed_columns(columns: list[str], context: str) -> list[str]:
    # The legacy structural parser recognizes some full-date headers as period
    # phrases but discards their text when there is no separate row of years.
    # Recover only a literal header row of the exact table width.
    for line in reversed(context.splitlines()):
        cells = [cell.strip() for cell in line.split("|")]
        body = cells[1:] if len(cells) == len(columns) + 1 else cells
        body = _collapsed_header(body, len(columns)) or body
        if len(body) == len(columns) and all(_DATE.search(cell) or re.fullmatch(r"20\d{2}", cell) for cell in body):
            return body
    return columns


def _definition_key(label: str) -> str:
    stripped = re.sub(r"\s*\((?:in )?(?:millions|billions|thousands|percentage|%)\)\s*$", "", label.lower())
    return re.sub(r"\s*\(\d+\)\s*$", "", stripped).strip()


def _definitions(blocks: list[dict]) -> dict[tuple[str, str], list[tuple[str, dict]]]:
    output: dict[tuple[str, str], list[tuple[str, dict]]] = {}
    seen = set()
    for block in blocks:
        for line in str(block["text"]).splitlines():
            cells = line.split("|")
            if len(cells) != 2 or not 2 <= len(cells[0].strip()) <= 100:
                continue
            label, definition = (cell.strip() for cell in cells)
            if len(definition) < 35 or tables.parse_number(definition) is not None:
                continue
            identity = (block["accession"], _definition_key(label), definition)
            if identity in seen:
                continue
            seen.add(identity)
            output.setdefault(identity[:2], []).append((definition, block))
    return output


def _unit(label: str, printed: str, context: str) -> tuple[str | None, float]:
    """Accept a cell/row's explicit units; never apply a dollar table scale to a KPI."""
    lower = label.lower()
    if "%" in printed or re.search(r"\bpercent(?:age)?\b|\(\s*%\s*\)", lower):
        return "percent", 1
    row_scale = re.search(r"\b(thousand|million|billion)s?\b", lower)
    scale_match = row_scale or re.search(r"\bin (thousand|million|billion)s\b", context, re.I)
    scale = _SCALES[scale_match.group(1).lower()] if scale_match else 1
    if re.search(r"\bin dollars\b", lower):
        return "reported dollars", 1
    if re.search(r"\bper (?:share|user|customer|subscriber|member|employee|unit|vehicle)\b|\beps\b|\barpu\b", lower):
        return None, 1
    if re.search(r"\bper share\b|\beps\b|\brate\b|\bratio\b|\bmargin\b", lower) and "$" not in printed:
        return None, 1
    for noun in ("customers", "subscribers", "memberships", "users", "accounts", "vehicles", "deliveries", "units", "gwh", "employees", "seats", "stores", "stalls", "headcount"):
        if re.search(rf"\b{noun}\b", lower):
            if row_scale or re.search(rf"\b{noun}\s*\)", lower) or re.search(r"\b(?:number of|count of)\b", lower):
                return "GWh" if noun == "gwh" else noun, _SCALES[row_scale.group(1)] if row_scale else 1
            return None, 1
    # A bare '$' is kept as the issuer's printed dollar unit; do not silently
    # relabel Canadian or other dollar-denominated reporting as US dollars.
    if re.search(r"\bUSD\b|\bU\.?S\.? dollars?\b", label + " " + context, re.I):
        return "USD", scale
    if "$" in printed or "$" in label or re.search(r"\bdollars?\b|\(\s*\$\s+in\b", label + " " + context, re.I):
        return "reported dollars", scale
    return None, 1


def _title(context: str, table: tables.Table) -> str:
    lines = [line.strip() for line in context.splitlines() if line.strip() and "|" not in line]
    selected = next((line for line in reversed(lines) if _RELEVANT.search(line) and len(line) <= 180), None)
    return selected or ("Segment / geographic table" if _SEGMENT.search(" ".join(row["label"] for row in table.rows)) else "Disclosed operating metrics")


def _citation(marker: str, ticker: str, company: str, filing, blocks: list[dict], text: str, title: str, **extra) -> dict:
    chunk_ids = sorted({block["id"] for block in blocks})
    return {"n": marker, "ticker": ticker, "company": company, "cik": filing.cik,
        "header": f"{company} | {filing.form} | {title}", "snippet": text,
        "accession": filing.accession, "form": filing.form, "filed_date": str(filing.filing_date),
        "document_id": filing.document_id, "section": blocks[0].get("section_label"),
        "chunk_ids": chunk_ids, "url": filing.source_url, "source_url": filing.source_url,
        "evidence_span": {"kind": "filing_text", "text": text, "chunk_ids": chunk_ids}, **extra}


def _calculations(table: DisclosureTable, citations: list[dict]) -> None:
    # Only a flat, explicitly named revenue total with revenue-only rows is a
    # defensible denominator. Segment operating profit, eliminations and nested
    # product/geographic classifications must not become invented revenue mix.
    clean = lambda label: re.sub(r"\s+", " ", label.strip().lower())
    totals = [row for row in table.rows if re.fullmatch(r"total (?:net )?(?:sales|revenues?)(?: \([^)]*\))?", clean(row.label))]
    revenue_context = bool(re.search(r"(?:revenue|net sales).{0,40}(?:by|segment|geograph)|(?:segment|geograph).{0,40}(?:revenue|net sales)", table.context, re.I | re.S))
    blocked = any(re.search(r"eliminat|intersegment|operating (?:income|profit|expense)|cost|margin|assets|reconcil", row.label, re.I) for row in table.rows)
    total = totals[0] if len(totals) == 1 and revenue_context and not blocked else None
    for row in table.rows:
        for index, cell in enumerate(row.cells):
            cell.share.reason = "No explicit compatible revenue total is available in this exact table."
            cell.growth.reason = "A comparable dated prior-year column with the same unit and basis is unavailable in this table."
            if cell.value is None or not cell.unit:
                continue
            period = table.periods[index]
            def derived(kind: str, value: float, unit: str, inputs: list[str], formula: str) -> DisclosureCalculation:
                marker = f"{cell.evidence_id}-{kind}"
                citations.append({"n": marker, "ticker": table.filing.ticker, "company": table.filing.company,
                    "header": f"{row.label} | {kind} | {period.header}", "derived": True,
                    "value": value, "unit": unit, "formula": formula, "inputs": inputs,
                    "period_end": period.end, "period_label": period.header,
                    "evidence_span": {"kind": "derived_fact", "value": value, "unit": unit, "formula": formula, "inputs": inputs}})
                return DisclosureCalculation(value=value, unit=unit, evidence_id=marker)
            denominator = total.cells[index] if total else None
            if denominator and cell.unit in {"USD", "reported dollars"} and denominator.unit == cell.unit and denominator.value is not None and denominator.value > 0 and 0 <= cell.value <= denominator.value:
                cell.share = derived("share", cell.value / denominator.value * 100, "percent", [cell.evidence_id, denominator.evidence_id], f"{cell.evidence_id} ÷ {denominator.evidence_id} × 100")
            if _BASIS_CHANGE.search(table.context + " " + (row.definition or "")):
                cell.growth.reason = "This excerpt mentions a reporting-basis change; inspect the original wording before comparing."
                continue
            if not period.end or period.kind == "unknown":
                continue
            end = date.fromisoformat(period.end)
            candidates = [prior_index for prior_index, prior in enumerate(table.periods)
                if prior.end and row.cells[prior_index].period_kind == cell.period_kind
                and (cell.period_kind == "instant" or prior.months == period.months)
                and date.fromisoformat(prior.end).year == end.year - 1
                and date.fromisoformat(prior.end).month == end.month
                and abs(date.fromisoformat(prior.end).day - end.day) <= 7]
            if len(candidates) != 1:
                continue
            prior = row.cells[candidates[0]]
            if prior.unit != cell.unit or prior.value is None or prior.value <= 0:
                continue
            unit = "pp" if cell.unit == "percent" else "percent"
            value = cell.value - prior.value if unit == "pp" else (cell.value / prior.value - 1) * 100
            formula = f"{cell.evidence_id} − {prior.evidence_id}" if unit == "pp" else f"({cell.evidence_id} ÷ {prior.evidence_id} − 1) × 100"
            if math.isfinite(value):
                cell.growth = derived("growth", value, unit, [cell.evidence_id, prior.evidence_id], formula)


def _build_tables(ticker: str, company: str, blocks: list[dict], synthetic: bool, *, preferred_tables: list[DisclosureTable] | None = None) -> list[DisclosureTable]:
    windows: dict[tuple, list[dict]] = {}
    for block in blocks:
        windows.setdefault((block["accession"], block["document_id"], block["candidate_id"]), []).append(block)
    # Verified issuer-specific tables share the existing response bounds; the
    # generic raw fallback is still parsed and remains unchanged on read failure.
    output, seen = list(preferred_tables or []), set()
    preferred_ids = {table.id for table in output}
    definitions = _definitions(blocks)
    for window in windows.values():
        window = _contiguous_window(window)
        if not window:
            continue
        text = _joined(window)
        # No cross-window parser carry: even consecutive filing chunks can hold
        # unrelated tables with identical dimensions and different units.
        # This view preserves printed headers and derives its own exact dates.
        # Live parsing must not introduce synthetic year-ending fiscal labels.
        parsed_regions = [(region, parsed) for region in _table_regions(text)
                          for parsed in tables.parse_tables(region, 1, fiscal_identities=None if synthetic else {})]
        for region, parsed in parsed_regions:
            if not parsed.rows or len(parsed.rows) > 80 or len(parsed.columns) > 12:
                continue
            if len(parsed.rows) == 1 and not _RELEVANT.search(parsed.rows[0]["label"]):
                continue
            context = _context(region, parsed)
            parsed.columns = _printed_columns(parsed.columns, context)
            labels = " ".join(row["label"] for row in parsed.rows)
            if not _RELEVANT.search(context + " " + labels) and not _SEGMENT.search(labels):
                continue
            key = hashlib.sha256(repr((window[0]["accession"], window[0]["document_id"], parsed.columns,
                context, [(row["label"], row["cells"]) for row in parsed.rows])).encode()).hexdigest()[:16]
            if key in seen:
                continue
            seen.add(key)
            identity = documents._identity({"ticker": ticker, "company": company,
                **{field: window[0][field] for field in ("cik", "accession", "form", "filing_date", "report_date")}},
                {"id": window[0]["document_id"], "filename": window[0]["filename"], "doc_type": window[0]["doc_type"], "url": window[0].get("url")}, synthetic=synthetic)
            title = _title(context, parsed)
            category = "segments" if _SEGMENT.search(context + " " + labels) else "operating_metrics"
            periods = _periods(parsed.columns, context)
            layout_verified = all(len(row["cells"]) == len(periods) for row in parsed.rows) and not any(
                re.fullmatch(r"column \d+", period.header) for period in periods)
            # In mixed date/change headers the legacy parser can relabel a
            # percentage-change column with the preceding year. Preserve the
            # original layout until those nested spans can be proved exactly.
            header_lines = "\n".join(line for line in context.splitlines() if "|" in line)
            if re.search(r"%\s*change|percentage change|constant currency|\bY/Y\b|\bYoY\b", header_lines, re.I):
                layout_verified = False
            if len(set(parsed.columns)) != len(parsed.columns) and any(period.reason for period in periods):
                layout_verified = False
            marker = f"T{key}"
            citations = [_citation(marker, ticker, company, identity, window, region, title)]
            rows = []
            for row_index, parsed_row in enumerate(parsed.rows):
                cells = []
                for index, period in enumerate(periods):
                    printed = parsed_row["cells"][index] if index < len(parsed_row["cells"]) else None
                    number = tables.parse_number(printed or "")
                    unit, scale = _unit(parsed_row["label"], printed or "", context)
                    value = number * scale if number is not None and unit and not period.reason and layout_verified else None
                    instant_row = bool(re.search(r"\bat (?:the )?(?:end of (?:the )?period|period end)\b|^ending\b", parsed_row["label"], re.I))
                    beginning_row = bool(re.search(r"^beginning\b|\bat (?:the )?beginning\b", parsed_row["label"], re.I))
                    if beginning_row:
                        value = None
                    if value is not None and not math.isfinite(value):
                        value = None
                    reason = ("The excerpt has ambiguous column alignment; inspect the original source table." if not layout_verified else
                        "A beginning-of-period row cannot use the column's end date as its observation date." if beginning_row else
                        "The printed cell does not contain an unambiguous number; a dash is not zero." if number is None else
                        "The row's unit is not explicit in the available excerpt." if not unit else period.reason if period.reason else
                        "The number is outside the supported finite range." if value is None else None)
                    cell_id = f"{marker}-r{row_index}-c{index}"
                    raw_label = parsed_row["label"].split(": ")[-1]
                    row_text = next((line for line in region.splitlines() if line.split("|")[0].strip() == raw_label), "")
                    excerpt = context[-1000:] + "\n\n" + row_text
                    citations.append(_citation(cell_id, ticker, company, identity, window, excerpt,
                        f"{parsed_row['label']} | {period.header}", value=value, unit=unit,
                        period_end=period.end, period_label=period.header, period_kind="instant" if instant_row else period.kind,
                        row=parsed_row["label"], column=period.header))
                    cells.append(DisclosureCell(printed=printed, value=value, unit=unit, reason=reason, evidence_id=cell_id,
                        period_kind="instant" if instant_row else period.kind))
                definitions_found = definitions.get((identity.accession, _definition_key(parsed_row["label"])), [])
                definition_text, definition_id = None, None
                if definitions_found:
                    definition_text = "\n\n".join(entry[0] for entry in definitions_found)
                    definition_id = f"{marker}-r{row_index}-definition"
                    definition_blocks = list({entry[1]["id"]: entry[1] for entry in definitions_found}.values())
                    # A definition can live in another document of this filing.
                    # Give it that document's identity instead of the table's.
                    same_document = all(block["document_id"] == definition_blocks[0]["document_id"] for block in definition_blocks)
                    if same_document:
                        source = definition_blocks[0]
                        definition_identity = documents._identity({"ticker": ticker, "company": company,
                            **{field: source[field] for field in ("cik", "accession", "form", "filing_date", "report_date")}},
                            {"id": source["document_id"], "filename": source["filename"], "doc_type": source["doc_type"], "url": source.get("url")}, synthetic=synthetic)
                        citations.append(_citation(definition_id, ticker, company, definition_identity, definition_blocks,
                            "\n\n".join(block["text"] for block in definition_blocks), f"{parsed_row['label']} definition"))
                    else:
                        definition_text, definition_id = None, None
                rows.append(DisclosureRow(label=parsed_row["label"], definition=definition_text, definition_evidence_id=definition_id, cells=cells))
            unit_lines = [line.strip() for line in context.splitlines() if re.search(r"\bin (?:millions|thousands|billions)\b|\bUSD\b|\bdollars\b", line, re.I)]
            table = DisclosureTable(id=key, title=title, category=category, filing=identity, periods=periods,
                unit_text="\n".join(unit_lines) or None, context=context, layout_verified=layout_verified,
                raw_text=region, rows=rows, evidence_id=marker,
                bundle=GridEvidenceBundle(id=f"disclosure-{ticker}-{key}", title=f"{ticker} · {title}", ticker=ticker, is_synthetic=synthetic, citations=[]),
                notes=["As reported in this exact filing. Source passages include the adjacent context used to read the table."])
            _calculations(table, citations)
            table.bundle.citations = [Citation.model_validate(citation) for citation in citations]
            output.append(table)
    # Spread the bounded response across filing history instead of allowing
    # many overlapping passages in the latest filing to crowd out older ones.
    chosen = []
    for accession in dict.fromkeys(table.filing.accession for table in output):
        candidates = [table for table in output if table.filing.accession == accession]
        candidates.sort(key=lambda table: (table.id in preferred_ids, bool(re.search(r"key performance|operating metrics|key business", table.title, re.I)),
            table.layout_verified, sum(cell.value is not None for row in table.rows for cell in row.cells), len(table.rows)), reverse=True)
        kept = []
        for table in candidates:
            cells = {(row.label, tuple(cell.printed for cell in row.cells)) for row in table.rows}
            if any(table.context == other.context and table.periods == other.periods and cells <= {(row.label, tuple(cell.printed for cell in row.cells)) for row in other.rows} for other in kept):
                continue
            kept.append(table)
            if len(kept) == MAX_TABLES_PER_VERSION:
                break
        chosen.extend(kept)
    return chosen[:MAX_TABLES]


def disclosures_view(ticker: str) -> CompanyDisclosuresOut:
    status = runtime.runtime_status()
    synthetic = status.effective_mode is runtime.AppMode.DEMO
    if not synthetic and not status.live_ready:
        raise runtime.DataUnavailable("company disclosures", "Live filing disclosures are unavailable. Please retry.")
    try:
        company, versions, blocks = _demo_sources(ticker) if synthetic else _live_sources(ticker)
    except LookupError as error:
        return CompanyDisclosuresOut(ticker=ticker, company=ticker, versions=[], tables=[],
            coverage="synthetic" if synthetic else "indexed_passages", source="DEMO DATA" if synthetic else "SEC · INDEXED DISCLOSURES",
            is_synthetic=synthetic, availability=runtime.Availability.UNAVAILABLE, message=str(error), notes=_BASE_NOTES)
    preferred_tables, issuer_notes = [], []
    if not synthetic and ticker == "HOOD":
        try:
            preferred_tables = disclosure_hood.build_tables(ticker, company, versions, disclosure_hood.read_sources(ticker, versions))
        except runtime.DataUnavailable:
            issuer_notes.append("The additional Robinhood KPI sources could not be read; existing indexed tables remain available.")
        issuer_notes.append("Robinhood KPI coverage: at most 12 selected 10-Q versions, one unique primary document per version, an integrity-checked cached source up to 8 MB, and 32 matching indexed passages per document up to 20,000 characters each. Four measures only; mixed layouts require original column geometry, definitions and indexed corroboration. Missing proof retains the generic table fallback.")
    output = _build_tables(ticker, company, blocks, synthetic, preferred_tables=preferred_tables)
    narrative, narrative_notes = [], []
    if not synthetic and ticker == "META":
        try:
            narrative = disclosure_meta.build_metrics(ticker, company, versions, disclosure_meta.read_sources(ticker, versions))
        except runtime.DataUnavailable:
            narrative_notes.append("The additional indexed narrative passages could not be read; existing tables remain available. Retry to inspect narrative metrics.")
        narrative_notes.append("Meta narrative coverage: at most 12 selected periodic versions, one uniquely identified primary document per version, 24 matching MD&A passages plus immediate neighbors, and 20,000 characters per passage. Single-period printed DAP and advertising measures only; no table delimiter is required.")
    if not synthetic and ticker == "MSFT":
        try:
            narrative = disclosure_msft.build_metrics(ticker, company, versions, disclosure_msft.read_sources(ticker, versions))
        except runtime.DataUnavailable:
            narrative_notes.append("The additional Microsoft narrative sources could not be read; existing indexed tables remain available.")
        narrative_notes.append("Microsoft narrative coverage: at most 18 selected annual or earnings-release versions, one unique primary or EX-99 document per version, 32 matching passages plus immediate neighbors, 20,000 characters per passage and integrity-checked cached HTML up to 12 MB. Reviewed Cloud revenue, Azure and other cloud services reported YoY, and dated commercial backlog source shapes only. Missing or conflicting source context keeps the printed observation unverified; the undated exhibit backlog cannot borrow the annual date.")
    counts = Counter(table.filing.accession for table in output)
    narrative_counts = Counter(metric.filing.accession for metric in narrative)
    version_rows = [DisclosureVersion(accession=version["accession"], form=version["form"],
        filing_date=str(version["filing_date"]), report_date=str(version["report_date"]) if version.get("report_date") else None,
        tables=counts[version["accession"]], narrative_metrics=narrative_counts[version["accession"]],
        message="Indexed table or narrative candidates found." if counts[version["accession"]] or narrative_counts[version["accession"]] else
        "No supported table found in the bounded passages; this does not establish that the filing lacks the disclosure.")
        for version in sorted(versions, key=lambda version: str(version["filing_date"]), reverse=True)]
    return CompanyDisclosuresOut(ticker=ticker, company=company, versions=version_rows, tables=output, narrative_metrics=narrative,
        coverage="synthetic" if synthetic else "indexed_passages", source="DEMO DATA · SYNTHETIC TABLES" if synthetic else "SEC · INDEXED DISCLOSURES",
        is_synthetic=synthetic, availability=runtime.Availability.DEGRADED,
        message=("Synthetic filing tables demonstrate historical comparisons and source navigation. " if synthetic else "") +
            "Choose a filing version to inspect its historical columns. Coverage is partial and ambiguous cells remain as printed.",
        notes=[*_BASE_NOTES, *issuer_notes, *narrative_notes, f"Read limit: {MAX_REPORTS} annual/quarterly reports and {MAX_RELEASES} earnings releases; at most 3 documents per filing, {MAX_CANDIDATES} candidate passages per document, {MAX_TABLES_PER_VERSION} table candidates per filing version and {MAX_TABLES} tables."])

"""A read-only presentation adapter over the existing statement engine.

Canonical XBRL selection, fiscal calendars, year-to-date differencing, Q4
derivation and financial ratios stay in fa.statements and fa.analytics.
This adapter only attaches navigable evidence and the explicit runtime mode.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import date
import hashlib
from typing import Any

from fastapi import Response

from api import runtime
from api.cache import cached
from api.financial_schemas import FinancialCalculation, FinancialCell, FinancialLine, FinancialPeriod, FinancialSource, FinancialStatement, FinancialsOut
from api.services.financial_values import FinancialValueBuilder
from fa import analytics, db, demo_data, demo_financials, facts, fiscal, statements, tables
from fa.edgar_client import EdgarClient
from fa.present.safety import safe_https_url
from fa.statement_coverage import exact_date, read_statement_coverage
from fa import earnings

HORIZON = statements.Horizon(quarters=8, years=5)


def _source_url(cik: int | None, source: dict, synthetic: bool) -> str | None:
    accession = source.get("accession")
    if synthetic or not cik or not accession:
        return None
    filename = source.get("primary_doc") or f"{accession}-index.htm"
    return safe_https_url(EdgarClient.document_url(cik, accession, filename), expected_hosts={"www.sec.gov"})


def _demo_tables(ticker: str) -> tuple[dict, dict[str, dict]]:
    company = demo_data.COMPANIES.get(ticker)
    if company is None:
        raise LookupError(f"No synthetic financials are available for {ticker}.")
    # Shared sample books replace the three-line placeholder so reports and
    # all three statement tabs use the same explicit synthetic source values.
    built = demo_financials.built_statements(ticker, HORIZON)
    return {"ticker": ticker, "company": company.name, "cik": company.cik}, built


def _disclosure_blocks(conn: Any, cik: int) -> list[dict]:
    # Read bounded, source-bearing table passages from the latest filed 10-K
    # and 10-Q. Display their printed cells; do not guess missing KPI units.
    rows = conn.execute(
        """with recent as (
               select distinct on (form) accession from filings
               where cik = %s and form in ('10-K', '10-Q') and status = 'ingested'
               order by form, filing_date desc
           )
           select ch.id, ch.content, ch.accession, ch.form, ch.filing_date,
                  ch.report_date, ch.ordinal, d.url
           from chunks ch join documents d on d.id = ch.document_id
           where ch.cik = %s and ch.accession in (select accession from recent)
             and ch.content ~* '(segment|disaggregat|operating metrics|key performance)'
             and position('|' in ch.content) > 0
           order by ch.filing_date desc, ch.ordinal
           limit 40""", (cik, cik),
    ).fetchall()
    return [{"n": index, "chunk_ids": [row[0]], "text": row[1], "accession": row[2],
             "form": row[3], "filing_date": str(row[4]), "period_end": str(row[5] or ""),
             "ordinal": row[6], "url": safe_https_url(row[7], expected_hosts={"www.sec.gov", "www.annualreports.com"}),
             "cik": cik}
            for index, row in enumerate(rows, 1)]


def _live_tables(ticker: str, *, include_disclosures: bool = True) -> tuple[dict, dict[str, dict], list[dict]]:
    conn = db.connect()
    try:
        conn.execute("set transaction read only")
        conn.execute("set local statement_timeout = '8s'")
        found = facts.lookup_company(conn, ticker)
        if found is None:
            raise LookupError(f"{ticker} is not available in the filing database.")
        cik, company_name, _canonical_ticker = found
        metadata = conn.execute("select fiscal_year_end from companies where cik = %s", (cik,)).fetchone()
        year_end = fiscal.fiscal_year_end_month(metadata[0]) if metadata else None
        built = statements.build_statements(conn, int(cik), list(statements.STATEMENTS), HORIZON,
                                             year_end_month=year_end)
        # Reuse the same issuer metadata snapshot as the statement cells. An
        # empty live map means exact dates, never the legacy fixture calendar.
        blocks = []
        if include_disclosures:
            identities = next((table["fiscal_identities"] for table in built.values()
                               if isinstance(table.get("fiscal_identities"), dict)), {})
            blocks = [{**block, "fiscal_identities": identities}
                      for block in _disclosure_blocks(conn, int(cik))]
        # A newer indexed original can coexist with older normalized facts.
        # Compare each table's observed periods, never one global fact date.
        coverage = read_statement_coverage(conn, ticker, int(cik), {
            scope: max((exact_date(period.get("end")) for period in table["periods"]
                        if exact_date(period.get("end"))), default=None)
            for scope, table in built.items()
        })
        return {"ticker": ticker, "company": company_name, "cik": int(cik),
                "statement_coverage": coverage}, built, blocks
    finally:
        conn.close()


def _identity(source: dict) -> str:
    # Include units, exact numeric identity, and nested calculation identity;
    # an intermediate value is never interchangeable with a filed leaf.
    return facts.source_fingerprint(source)


def _fact_citation(company: dict, source: dict, evidence_id: str, label: str,
                   period: str, unit: str, synthetic: bool) -> dict:
    url = _source_url(company["cik"], source, synthetic)
    # IDs use exact Decimal snapshots; public card values stay numeric through
    # JSON/SSE so source pinning never receives an unexpected decimal string.
    value = float(source["value"])
    return {
        **earnings.earnings_metadata(source),
        "n": evidence_id, **company, "header": f"{company['company']} | {source.get('form') or 'Filing fact'} | {label}",
        "snippet": f"{label}: {source['value']:,} {unit}; {period}; period ended {source['end']}.",
        "url": url, "source_url": url, "form": source.get("form"),
        "filed_date": source.get("filed"), "accession": source.get("accession"),
        "value": value, "unit": unit, "metric": label, "period_end": source["end"], "period_label": period,
        "evidence_span": {"kind": "structured_fact", "concept": source.get("concept"),
                          **earnings.earnings_metadata(source),
                          "value": value, "unit": unit, "start_date": source.get("start"),
                          "period_end": source["end"]},
    }


def _evidence(company: dict, built: dict[str, dict], analysis: analytics.Analysis,
              entries: list[dict], synthetic: bool) -> list[dict]:
    citations: dict[str, dict] = {}
    snapshots, entry_by_id, by_identity = {}, {}, {}
    invalid = set()
    for entry in entries:
        identifier = entry["cell"]["evidence_id"]
        try:
            snapshot = facts.source_snapshot(entry["cell"], entry["cell"]["unit"])
            if not synthetic:
                facts.validate_filed_source_identity(snapshot)
        except (TypeError, ValueError):
            invalid.add(identifier)
            continue
        snapshots[identifier] = snapshot
        entry_by_id[identifier] = entry
        by_identity.setdefault(_identity(snapshot), identifier)
    next_source_id = len(entries) + 1
    visiting: set[str] = set()

    def visit(source: dict, label: str, period: str, identifier: str | None = None) -> str:
        nonlocal next_source_id
        identity = _identity(source)
        if identifier is None:
            identifier = by_identity.get(identity)
        if identifier is None:
            identifier = f"F{next_source_id}"
            next_source_id += 1
            by_identity[identity] = identifier
        if identifier in citations:
            return identifier
        if identifier in visiting or len(visiting) > 16 or len(citations) > 6000:
            raise ValueError("The calculation source graph exceeds its safe bound.")
        registered = entry_by_id.get(identifier)
        if registered:
            label, period = registered["label"], registered["period"]["label"]
        visiting.add(identifier)
        try:
            citation = _fact_citation(company, source, identifier, label, period, source["unit"], synthetic)
            if source["derived"]:
                inputs = [visit(child, f"{label} calculation input", child["end"]) for child in source["derivation_sources"]]
                formula = " − ".join(inputs)
                citation.update(derived=True, form="derived", filed_date=None, accession=None, url=None, source_url=None,
                    header=f"{company['company']} | Derived | {label}", formula=formula, inputs=inputs,
                    evidence_span={"kind": "derived_fact", "concept": source.get("concept"), "formula": formula,
                        **earnings.earnings_metadata(source),
                        "inputs": inputs, "op": "subtract", "value": citation["value"], "unit": source["unit"],
                        "start_date": source["start"], "period_end": source["end"]})
            citations[identifier] = citation
            return identifier
        finally:
            visiting.remove(identifier)

    def filed_leaves(source: dict) -> list[dict]:
        leaves = {}
        def collect(node: dict):
            if not node["derived"]:
                leaves[_identity(node)] = node
            else:
                for child in node["derivation_sources"]:
                    collect(child)
        collect(source)
        return list(leaves.values())

    for entry in entries:
        cell = entry["cell"]
        identifier = cell["evidence_id"]
        if identifier in invalid:
            continue
        cell["source_url"] = _source_url(company["cik"], cell, synthetic)
        try:
            visit(snapshots[identifier], entry["label"], entry["period"]["label"], identifier)
        except (TypeError, ValueError):
            invalid.add(identifier)
            continue
        if cell["derived"]:
            citation = citations[identifier]
            # The public cell keeps only filed leaves in derivation_sources;
            # immediate intermediate formulas remain explicit citation nodes.
            cell.update(formula=citation["formula"], inputs=citation["inputs"],
                        derivation_sources=filed_leaves(snapshots[identifier]))

    if invalid:
        for table in built.values():
            for line in table["lines"]:
                for key, cell in line["cells"].items():
                    if cell and cell["evidence_id"] in invalid:
                        line["cells"][key] = None
                        line.setdefault("missing_reasons", {})[key] = "The complete calculation source graph is unavailable."
                line["tagged"] = any(cell is not None for cell in line["cells"].values())
        entries[:] = [entry for entry in entries if entry["cell"]["evidence_id"] not in invalid]
        analysis.notes.append("Some values were withheld because their full calculation source graph could not be verified.")

    # Derived analytics also disappear if any source was withheld. Resolve
    # dependencies recursively instead of relying on calculation output order.
    calculations = {item["evidence_id"]: item for item in analysis.derived}
    usable: dict[str, bool] = {}
    def complete(identifier: str, path: frozenset[str] = frozenset()) -> bool:
        if identifier in invalid or identifier in path or len(path) > 64:
            return False
        if identifier in citations:
            return True
        if identifier in usable:
            return usable[identifier]
        item = calculations.get(identifier)
        usable[identifier] = bool(item and all(complete(child, path | {identifier}) for child in item["inputs"]))
        return usable[identifier]
    analysis.derived[:] = [item for item in analysis.derived if complete(item["evidence_id"])]
    for calculation in analysis.derived:
        meaning = {key: calculation[key] for key in ('earnings_scope', 'earnings_scope_basis', 'earnings_context') if calculation.get(key) is not None}
        citations[calculation["evidence_id"]] = {
            **meaning,
            "n": calculation["evidence_id"], **company, "derived": True, "form": "derived",
            "header": f"{company['company']} | Derived | {calculation['label']}",
            "snippet": f"{calculation['label']} for {calculation['period_label']}: {calculation['formula']}",
            "value": calculation["value"], "unit": calculation["unit"],
            "formula": calculation["formula"], "inputs": calculation["inputs"],
            "op": calculation["op"], "params": calculation.get("params") or {}, "display": calculation.get("display"),
            "period_label": calculation["period_label"], "period_end": calculation["end"],
            "evidence_span": {"kind": "derived_fact", "formula": calculation["formula"],
                              **meaning,
                              "op": calculation["op"], "params": calculation.get("params") or {}, "display": calculation.get("display"),
                              "start_date": calculation.get("start"), "period_end": calculation["end"],
                              "inputs": calculation["inputs"], "value": calculation["value"], "unit": calculation["unit"]},
        }
    return list(citations.values())


def _disclosures(blocks: list[dict], company: dict, year_end_month: int) -> tuple[list[dict], list[dict]]:
    extracted = tables.extract(blocks, company, year_end_month, "segments") if blocks else None
    if not extracted:
        return [], []
    block_by_id = {block["n"]: block for block in blocks}
    output, citations = [], []
    for index, table in enumerate(extracted["tables"], 1):
        block = block_by_id[table["block"]]
        source_blocks = [source for source in blocks if source["accession"] == block["accession"]]
        marker = f"T{index}"
        output.append({**table, "evidence_id": marker, "accession": block["accession"],
                       "form": block["form"], "filed": block["filing_date"], "period_end": block["period_end"]})
        citations.append({"n": marker, **company, "header": f"{company['company']} | {block['form']} | Filing table",
                          "snippet": block["text"], "url": block["url"], "source_url": block["url"],
                          "accession": block["accession"], "form": block["form"], "filed_date": block["filing_date"],
                          "period_end": block["period_end"],
                          "chunk_ids": [chunk_id for source in source_blocks for chunk_id in source["chunk_ids"]],
                          "evidence_span": {"kind": "filing_text", "text": "\n\n".join(source["text"] for source in source_blocks)}})
    return output, citations


# These are display selections only. Arithmetic and source validation are
# shared with Company Metrics through FinancialValueBuilder.
TTM_METRICS = {
    "income": [("revenue", "revenue_ttm", "Revenue, trailing twelve months"),
               ("net_income", "net_income_ttm", "Net income, trailing twelve months"),
               ("gross_margin", "gross_margin", "Gross margin, trailing twelve months"),
               ("op_margin", "operating_margin", "Operating margin, trailing twelve months"),
               ("net_margin", "net_margin", "Net margin, trailing twelve months")],
    "balance": [("cash_sec", "cash_and_securities", "Cash and securities, at period end"),
                ("debt", "total_debt", "Total debt, at period end"),
                ("net_cash", "net_cash", "Net cash (debt), at period end"),
                ("debt_ebitda", "debt_to_ebitda", "Period-end debt / TTM EBITDA"),
                ("roe", "return_on_equity", "Return on equity, trailing twelve months")],
    "cash_flow": [("ocf", "operating_cash_flow_ttm", "Operating cash flow, trailing twelve months"),
                  ("fcf", "free_cash_flow_ttm", "Free cash flow, trailing twelve months"),
                  ("fcf_margin", "fcf_margin", "Free cash flow margin, trailing twelve months"),
                  ("cash_conv", "cash_conversion", "Cash conversion, trailing twelve months"),
                  ("capex_pct", "capex_to_revenue", "Capex / revenue, trailing twelve months")],
}


def _trailing_cell(builder: FinancialValueBuilder, line: FinancialLine, label: str):
    if line.kind == "instant":
        point = builder.field(line.key, label)
    elif line.unit != "USD":
        point = builder.annual_value(line.key, label)
    else:
        point = builder.flow(line.key, label, "ttm")
    if point.value is None or not point.evidence_id:
        return None, point.reason or "A compatible trailing-year source is unavailable."
    if point.kind == "filed":
        cell = builder.cells.get((line.key, point.period_label))
        return cell.model_copy(deep=True) if cell else None, None
    citation = builder.citations[point.evidence_id]
    sources = builder.sources(citation.inputs or [])
    if sources is None:
        return None, "The complete source chain is unavailable."
    # Include the directly filed leaves in addition to the immediate input IDs.
    # A normalized Q4 can itself depend on annual and prior-quarter facts.
    leaves = [FinancialSource(earnings_scope=(source.evidence_span or {}).get('earnings_scope'),
                             earnings_scope_basis=(source.evidence_span or {}).get('earnings_scope_basis'),
                             concept=(source.evidence_span or {}).get("concept"), value=source.value,
                             start=(source.evidence_span or {}).get("start_date") or "", end=source.period_end,
                             form=source.form, filed=source.filed_date, accession=source.accession)
              for source in sources if not source.derived and source.value is not None and source.period_end]
    return FinancialCell(earnings_scope=point.earnings_scope, earnings_scope_basis=point.earnings_scope_basis,
                         value=point.value, unit=point.unit, start=point.period_start or "", end=point.period_end,
                         evidence_id=point.evidence_id, derived=True, derived_from="trailing_four_quarters",
                         form="derived", formula=citation.formula, inputs=citation.inputs or [], derivation_sources=leaves), None


def _trailing_calculations(builder: FinancialValueBuilder, statement: str, label: str, period: FinancialPeriod) -> list[FinancialCalculation]:
    output = []
    for metric, key, title in TTM_METRICS[statement]:
        point = builder.point(metric, label, "ttm")
        if point.value is None or not point.evidence_id or builder.sources([point.evidence_id]) is None:
            continue
        source = builder.citations[point.evidence_id]
        original = next((item for item in builder.data.calculations if item.evidence_id == point.evidence_id), None)
        op = (source.evidence_span or {}).get("op") or (original.op if original else None)
        if not op or not source.formula or not source.inputs:
            continue
        output.append(FinancialCalculation(earnings_scope=point.earnings_scope, earnings_scope_basis=point.earnings_scope_basis,
            earnings_context=point.earnings_context, note=point.earnings_context.note if point.earnings_context else None,
            evidence_id=point.evidence_id, key=key, label=title, kind="ttm",
            value=point.value, unit=point.unit, formula=source.formula, op=op, inputs=source.inputs,
            period_key=period.key, period_label=period.label, start=point.period_start, end=point.period_end,
            display="multiple" if metric in {"debt_ebitda", "cash_conv"} else "percent" if point.unit == "ratio" else "amount"))
    return output


def _with_trailing_statements(data: FinancialsOut) -> FinancialsOut:
    builder = FinancialValueBuilder(data)
    output, calculations = [], []
    for table in data.statements:
        quarters = sorted((period for period in table.periods if period.kind == "quarter"), key=lambda period: period.end)
        if not quarters:
            continue
        latest = quarters[-1]
        period = FinancialPeriod(key=f"TTM:{latest.end}", kind="ttm", end=latest.end,
            start=None if table.statement == "balance" else builder.trailing_start(latest.label),
            label=f"Latest · {latest.label}" if table.statement == "balance" else f"TTM · {latest.label}")
        lines = []
        for line in table.lines:
            cell, reason = _trailing_cell(builder, line, latest.label)
            lines.append(line.model_copy(update={"cells": {period.key: cell}, "missing_reasons": {period.key: reason} if reason else {}}))
        output.append(FinancialStatement(statement=table.statement, label=table.label, cik=table.cik,
            year_end_month=table.year_end_month, periods=[period], lines=lines, flags=table.flags))
        calculations.extend(_trailing_calculations(builder, table.statement, latest.label, period))
    return data.model_copy(update={"ttm_statements": output, "ttm_calculations": calculations,
        "citations": list(builder.citations.values()), "notes": [*data.notes,
            "Annual + TTM shows the latest trailing period beside directly filed fiscal years. USD flows require four contiguous compatible quarters, including any explicitly derived quarters. Balances remain at the latest period end.",
            "TTM EPS and weighted-average shares require a directly filed annual value with exactly matching start and end dates. Quarterly per-share and weighted-average share values are never summed or reconstructed; missing trailing values remain unavailable."]})


def _statement_snapshot(ticker: str, *, include_disclosures: bool) -> FinancialsOut:
    """Share normalization, analytics and source closure across both consumers."""
    ticker = facts.normalize_ticker(ticker)
    status = runtime.runtime_status()
    synthetic = status.effective_mode is runtime.AppMode.DEMO
    if synthetic:
        company, built = _demo_tables(ticker)
        blocks = []
    else:
        if not status.live_ready:
            raise runtime.DataUnavailable("financials", "Live financial statements are unavailable. Check the filing database and retry.")
        try:
            company, built, blocks = (_live_tables(ticker) if include_disclosures
                                     else _live_tables(ticker, include_disclosures=False))
        except LookupError:
            raise
        except Exception as error:
            raise runtime.DataUnavailable("financials", "Financial statements could not be read from the filing database. Please retry.") from error
    # Presentation annotations and public filed-leaf lists must not overwrite
    # the engine's nested source tree in a reused read-only backend result.
    company = dict(company)
    coverage = company.pop("statement_coverage", None)
    built = deepcopy(built)
    entries = statements.number_cells(built)
    analysis = analytics.analyze(built)
    citations = _evidence(company, built, analysis, entries, synthetic)
    if coverage is not None:
        # The optional observation travels with the saved source graph; it
        # does not replace a cell's value, source identity or fiscal period.
        for citation in citations:
            citation["evidence_span"] = {**(citation.get("evidence_span") or {}),
                                         "statement_coverage": deepcopy(coverage)}
    disclosures, table_citations = (_disclosures(blocks, company, built["income"]["year_end_month"])
                                    if include_disclosures else ([], []))
    notes = list(analysis.notes)
    notes.append("Unavailable means no matching tagged fact was found; it does not mean zero. Amounts retain their filed units and fiscal periods.")
    if include_disclosures and not disclosures:
        notes.append("Segment and operating-metric tables are unavailable in the readable filing passages for this company.")
    if synthetic:
        notes.append("Synthetic sample books supply eight calendar quarters and five calendar years across income, balance sheet and cash flow. These illustrative calendars and amounts are not the issuers' reported fiscal results. Industry-specific lines without an example remain unavailable.")
    return FinancialsOut(
        **company, statement_coverage=coverage, source="DEMO · SYNTHETIC" if synthetic else "SEC XBRL · FILED FACTS",
        is_synthetic=synthetic, availability=runtime.Availability.HEALTHY if entries else runtime.Availability.UNAVAILABLE,
        message=("Synthetic examples from the existing demo. These figures are not company-reported or verified filing evidence." if synthetic
                 else "Filed XBRL facts, normalized by the existing statement engine. Derived values identify their formulas and source inputs."),
        statements=list(built.values()), calculations=analysis.derived, citations=citations + table_citations,
        disclosed_tables=disclosures, notes=notes,
    )


def statement_snapshot(ticker: str) -> FinancialsOut:
    """Return normalized statements, analytics and their complete source graph.

This lean read retains issuer identity and the current runtime mode boundary.
Disclosure passages and presentation-only trailing statements are not loaded;
downstream metric builders can calculate just the requested trailing values.
"""
    return _statement_snapshot(ticker, include_disclosures=False)


def financials_view(ticker: str) -> FinancialsOut:
    """Keep the full Financials presentation over the shared statement core."""
    # Cached per runtime mode like the overview, so a demo-to-live recovery
    # never serves a stale table. Callers receive their own copy to mutate.
    return _financials_for_mode(ticker, runtime.runtime_status().effective_mode).model_copy(deep=True)


@cached(ttl=300)
def _financials_for_mode(ticker: str, mode: runtime.AppMode) -> FinancialsOut:
    return _with_trailing_statements(_statement_snapshot(ticker, include_disclosures=True))


@cached(ttl=300)
def _financials_payload(ticker: str, mode: runtime.AppMode) -> tuple[bytes, str]:
    """The serialized view and its entity tag, built once per cache lifetime."""
    body = _financials_for_mode(ticker, mode).model_dump_json().encode("utf-8")
    return body, '"' + hashlib.sha256(body).hexdigest()[:32] + '"'


def financials_response(ticker: str, *, if_none_match: str | None = None) -> Response:
    """Serve the cached JSON bytes directly: no per-request model copy,
    re-validation or re-serialization of a multi-megabyte body. Browsers
    revalidate with the entity tag and get an empty 304 while it is unchanged."""
    body, etag = _financials_payload(ticker, runtime.runtime_status().effective_mode)
    headers = {"ETag": etag, "Cache-Control": "private, no-cache", "Vary": "Accept-Encoding"}
    if if_none_match and etag in {tag.strip() for tag in if_none_match.split(",")}:
        return Response(status_code=304, headers=headers)
    return Response(content=body, media_type="application/json", headers=headers)


def clear_caches() -> None:
    """Forget cached financial views (tests and operator tooling)."""
    _financials_for_mode.clear()
    _financials_payload.clear()

"""A read-only presentation adapter over the existing statement engine.

Canonical XBRL selection, fiscal calendars, year-to-date differencing, Q4
derivation and financial ratios stay in fa.statements and fa.analytics.
This adapter only attaches navigable evidence and the explicit runtime mode.
"""
from __future__ import annotations

import calendar
from datetime import date
from typing import Any

from api import runtime
from api.financial_schemas import FinancialsOut
from fa import analytics, db, demo_data, facts, fiscal, statements, tables
from fa.edgar_client import EdgarClient
from fa.present.safety import safe_https_url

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
    rows = []
    # Demo labels already use calendar quarters. Reuse these existing series,
    # leaving every unsupported line and annual period genuinely unavailable.
    for metric, line in (("revenue", "revenue"), ("net_income", "net_income"), ("eps", "eps_diluted")):
        item = statements.line_item(line)
        for label, value in zip(demo_data.QUARTERS, demo_data.series(ticker, metric)):
            quarter, year = int(label[1]), int(label.split()[1])
            month = quarter * 3
            rows.append({
                "concept": item.concepts[0], "unit": item.unit,
                "val": value * 1e9 if item.unit == "USD" else value,
                "start_date": date(year, month - 2, 1),
                "end_date": date(year, month, calendar.monthrange(year, month)[1]),
                "frame": None, "form": "SYNTHETIC", "filed": None,
                "accession": None, "primary_doc": None,
            })
    built = {kind: statements.build_from_rows(rows, kind, HORIZON, cik=company.cik, year_end_month=12)
             for kind in statements.STATEMENTS}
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


def _live_tables(ticker: str) -> tuple[dict, dict[str, dict], list[dict]]:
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
        blocks = _disclosure_blocks(conn, int(cik))
        return {"ticker": ticker, "company": company_name, "cik": int(cik)}, built, blocks
    finally:
        conn.close()


def _identity(source: dict) -> tuple:
    return tuple(source.get(key) for key in ("concept", "start", "end", "accession", "value"))


def _fact_citation(company: dict, source: dict, evidence_id: str, label: str,
                   period: str, unit: str, synthetic: bool) -> dict:
    url = _source_url(company["cik"], source, synthetic)
    return {
        "n": evidence_id, **company, "header": f"{company['company']} | {source.get('form') or 'Filing fact'} | {label}",
        "snippet": f"{label}: {source['value']:,} {unit}; {period}; period ended {source['end']}.",
        "url": url, "source_url": url, "form": source.get("form"),
        "filed_date": source.get("filed"), "accession": source.get("accession"),
        "value": source["value"], "unit": unit, "period_end": source["end"], "period_label": period,
        "evidence_span": {"kind": "structured_fact", "concept": source.get("concept"),
                          "value": source["value"], "unit": unit, "start_date": source.get("start"),
                          "period_end": source["end"]},
    }


def _evidence(company: dict, built: dict[str, dict], analysis: analytics.Analysis,
              entries: list[dict], synthetic: bool) -> list[dict]:
    citations = []
    by_identity = {_identity(entry["cell"]): entry["cell"]["evidence_id"] for entry in entries}
    next_source_id = len(entries) + 1
    for entry in entries:
        cell = entry["cell"]
        cell["source_url"] = _source_url(company["cik"], cell, synthetic)
        citation = _fact_citation(company, cell, cell["evidence_id"], entry["label"], entry["period"]["label"], cell["unit"], synthetic)
        if cell["derived"]:
            inputs = []
            for source in cell["derivation_sources"]:
                identity = _identity(source)
                input_id = by_identity.get(identity)
                if input_id is None:
                    input_id = f"F{next_source_id}"
                    next_source_id += 1
                    by_identity[identity] = input_id
                    citations.append(_fact_citation(company, source, input_id,
                                                    f"{entry['label']} calculation input", source["end"], cell["unit"], synthetic))
                inputs.append(input_id)
            formula = " − ".join(inputs)
            cell.update(formula=formula, inputs=inputs)
            citation.update(derived=True, formula=formula, inputs=inputs,
                            evidence_span={"kind": "derived_fact", "formula": formula,
                                           "inputs": inputs, "value": cell["value"], "unit": cell["unit"]})
        citations.append(citation)
    for calculation in analysis.derived:
        citations.append({
            "n": calculation["evidence_id"], **company, "derived": True, "form": "derived",
            "header": f"{company['company']} | Derived | {calculation['label']}",
            "snippet": f"{calculation['label']} for {calculation['period_label']}: {calculation['formula']}",
            "value": calculation["value"], "unit": calculation["unit"],
            "formula": calculation["formula"], "inputs": calculation["inputs"],
            "period_label": calculation["period_label"], "period_end": calculation["end"],
            "evidence_span": {"kind": "derived_fact", "formula": calculation["formula"],
                              "inputs": calculation["inputs"], "value": calculation["value"], "unit": calculation["unit"]},
        })
    return citations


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


def financials_view(ticker: str) -> FinancialsOut:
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
            company, built, blocks = _live_tables(ticker)
        except LookupError:
            raise
        except Exception as error:
            raise runtime.DataUnavailable("financials", "Financial statements could not be read from the filing database. Please retry.") from error
    entries = statements.number_cells(built)
    analysis = analytics.analyze(built)
    citations = _evidence(company, built, analysis, entries, synthetic)
    disclosures, table_citations = _disclosures(blocks, company, built["income"]["year_end_month"])
    notes = list(analysis.notes)
    notes.append("Unavailable means no matching tagged fact was found; it does not mean zero. Amounts retain their filed units and fiscal periods.")
    if not disclosures:
        notes.append("Segment and operating-metric tables are unavailable in the readable filing passages for this company.")
    if synthetic:
        notes.append("The existing demo supplies quarterly revenue, net income and EPS only. Annual, balance-sheet and cash-flow fixtures have not been supplied.")
    return FinancialsOut(
        **company, source="DEMO · SYNTHETIC" if synthetic else "SEC XBRL · FILED FACTS",
        is_synthetic=synthetic, availability=runtime.Availability.HEALTHY if entries else runtime.Availability.UNAVAILABLE,
        message=("Synthetic examples from the existing demo. These figures are not company-reported or verified filing evidence." if synthetic
                 else "Filed XBRL facts, normalized by the existing statement engine. Derived values identify their formulas and source inputs."),
        statements=list(built.values()), calculations=analysis.derived, citations=citations + table_citations,
        disclosed_tables=disclosures, notes=notes,
    )

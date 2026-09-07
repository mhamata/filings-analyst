"""Compose fixed, source-bound cells from existing read-only filing adapters.

No generated questions are started. Missing values stay unavailable, and a
derived cell only opens when every transitive input remains in its bundle.
"""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import math

from api import runtime
from api.financial_schemas import FinancialCalculation, FinancialCell, FinancialPeriod, FinancialsOut
from api.grid_schemas import GridCell, GridColumn, GridEvidenceBundle, GridOut, GridRow
from api.schemas import Citation
from api.services import changes, financials
from api.services.financial_values import FinancialValueBuilder
from fa import analytics

COLUMNS = [GridColumn(key="revenue", label="Revenue, latest quarter"),
           GridColumn(key="gross_margin", label="Gross margin"),
           GridColumn(key="net_cash_debt", label="Net cash or net debt"),
           GridColumn(key="added_risk", label="Added risk-heading wording")]
LABELS = {column.key: column.label for column in COLUMNS}


def _missing(key: str, reason: str, period: FinancialPeriod | None = None) -> GridCell:
    return GridCell(key=key, label=LABELS[key], status="unavailable", kind="missing", reason=reason,
                    period_start=period.start if period else None, period_end=period.end if period else None,
                    period_label=period.label if period else None)


def _bundle(ticker: str, key: str, root_id: str, citations: list[Citation], synthetic: bool) -> GridEvidenceBundle | None:
    by_id = {str(citation.n): citation for citation in citations}
    if len(by_id) != len(citations):
        return None
    selected: list[Citation] = []
    visited, visiting = set(), set()

    def visit(identifier: str) -> bool:
        if identifier in visiting:
            return False
        if identifier in visited:
            return True
        if len(selected) >= 256:
            return False
        citation = by_id.get(identifier)
        if citation is None:
            return False
        visiting.add(identifier)
        selected.append(citation)
        inputs = (citation.evidence_span or {}).get("inputs")
        if inputs is None:
            inputs = citation.inputs or []
        if not all(visit(str(child)) for child in inputs):
            return False
        visiting.remove(identifier)
        visited.add(identifier)
        return True

    if not visit(root_id):
        return None
    digest = hashlib.sha256(json.dumps([citation.model_dump(mode="json") for citation in selected], sort_keys=True).encode()).hexdigest()[:16]
    return GridEvidenceBundle(id=f"grid-{ticker}-{key}-{digest}", title=f"{ticker} · {LABELS[key]}",
                              ticker=ticker, is_synthetic=synthetic, citations=selected)


def _period(data: FinancialsOut, statement: str, quarterly: bool = True) -> FinancialPeriod | None:
    table = next((table for table in data.statements if table.statement == statement), None)
    periods = [period for period in table.periods if not quarterly or period.kind == "quarter"] if table else []
    return max(periods, key=lambda period: (period.end, period.kind == "quarter"), default=None)


def _calculation_cell(data: FinancialsOut, key: str, calculation: FinancialCalculation | None,
                      period: FinancialPeriod, missing: str) -> GridCell:
    if calculation is None:
        return _missing(key, missing, period)
    values = {str(citation.n): citation.value for citation in data.citations if citation.value is not None}
    recomputed = analytics.recompute(calculation.model_dump(), values)
    bundle = _bundle(data.ticker, key, calculation.evidence_id, data.citations, data.is_synthetic)
    if recomputed is None or not math.isfinite(recomputed) or not math.isclose(recomputed, calculation.value, rel_tol=1e-9, abs_tol=1e-6) or bundle is None:
        return _missing(key, "The formula could not be verified against its complete source inputs.", period)
    root = bundle.citations[0]
    if root.value != calculation.value or root.unit != calculation.unit or root.period_end != calculation.end or calculation.end != period.end:
        return _missing(key, "The formula's value or fiscal date does not match its source evidence.", period)
    return GridCell(key=key, label=calculation.label.capitalize() if key == "net_cash_debt" else LABELS[key],
                    status="available", kind="derived", value=calculation.value, unit=calculation.unit,
                    period_start=calculation.start, period_end=calculation.end, period_label=calculation.period_label,
                    note=calculation.note or calculation.formula, evidence_id=calculation.evidence_id, bundle=bundle)


def _revenue_verified(cell: FinancialCell, bundle: GridEvidenceBundle) -> bool:
    sources = {str(citation.n): citation for citation in bundle.citations}
    root = sources.get(cell.evidence_id)
    if root is None or root.value != cell.value or root.unit != cell.unit or root.period_end != cell.end:
        return False
    if not cell.derived:
        return True
    # The statement engine reconstructs YTD/Q4 quarters by subtracting the
    # preceding source periods from the cumulative/annual source amount.
    inputs = [sources[identifier].value for identifier in cell.inputs if identifier in sources]
    if len(inputs) != len(cell.inputs) or not inputs or any(value is None for value in inputs):
        return False
    return math.isclose(inputs[0] - sum(inputs[1:]), cell.value, rel_tol=1e-9, abs_tol=1e-6)


def _gross_margin_cell(data: FinancialsOut, period: FinancialPeriod) -> GridCell:
    """Use the same sourced margin as Metrics without fabricating a filed subtotal."""
    builder = FinancialValueBuilder(data)
    point = builder.point("gross_margin", period.label, "quarterly")
    if (point.value is None or not point.evidence_id or point.kind != "derived"
            or point.unit != "ratio" or point.period_start != period.start
            or point.period_end != period.end):
        return _missing("gross_margin", point.reason or "Compatible gross-profit or revenue-and-cost sources are unavailable.", period)

    # A missing presentation calculation can be rebuilt from verified inputs.
    # A present contradictory calculation remains a source-integrity failure.
    calculations = [item for item in data.calculations
                    if item.key == "gross_margin" and item.period_key == period.key]
    if len(calculations) > 1:
        return _missing("gross_margin", "The source contains ambiguous gross-margin calculations for this period.", period)
    if calculations:
        calculation = calculations[0]
        root = builder.citations.get(calculation.evidence_id)
        span = (root.evidence_span or {}) if root else {}
        expected_span = {"kind": "derived_fact", "value": calculation.value, "unit": calculation.unit,
                         "formula": calculation.formula, "inputs": calculation.inputs}
        optional_span = {"ticker": data.ticker, "cik": data.cik, "start_date": calculation.start,
                         "period_end": calculation.end, "op": calculation.op}
        if (root is None or root.derived is not True or root.form != "derived"
                or root.formula != calculation.formula or root.inputs != calculation.inputs
                or root.period_label != calculation.period_label or calculation.op != "ratio"
                or calculation.inputs != builder.citations[point.evidence_id].inputs
                or builder.sources([calculation.evidence_id]) is None
                or isinstance(root.value, bool) or isinstance(span.get("value"), bool)
                or isinstance(span.get("cik"), bool)
                or any(span.get(key) != value for key, value in expected_span.items())
                or any(key in span and span[key] != value for key, value in optional_span.items())):
            return _missing("gross_margin", "The existing gross-margin source has conflicting calculation or issuer details.", period)
        existing = _calculation_cell(data, "gross_margin", calculation, period, "Gross margin is unavailable.")
        if existing.status != "available":
            return existing
        if ((existing.unit, existing.period_start, existing.period_end) != (point.unit, point.period_start, point.period_end)
                or not math.isclose(existing.value, point.value, rel_tol=1e-9, abs_tol=1e-6)):
            return _missing("gross_margin", "The existing gross-margin calculation disagrees with its verified inputs.", period)

    bundle = builder.bundle([point.evidence_id], f"{data.ticker} · Gross margin")
    if not bundle.citations:
        return _missing("gross_margin", "The complete gross-margin source chain is unavailable.", period)
    root = builder.citations[point.evidence_id]
    return GridCell(key="gross_margin", label=LABELS["gross_margin"], status="available", kind="derived",
                    value=point.value, unit=point.unit, period_start=point.period_start,
                    period_end=point.period_end, period_label=point.period_label,
                    note=root.formula, evidence_id=point.evidence_id, bundle=bundle)


def _financial_cells(data: FinancialsOut) -> list[GridCell]:
    quarter = _period(data, "income")
    if quarter is None:
        revenue = _missing("revenue", "No indexed quarterly revenue period is available.")
        margin = _missing("gross_margin", "No indexed quarterly income period is available.")
    else:
        income = next(table for table in data.statements if table.statement == "income")
        line = next((line for line in income.lines if line.key == "revenue"), None)
        cell = line.cells.get(quarter.key) if line else None
        bundle = _bundle(data.ticker, "revenue", cell.evidence_id, data.citations, data.is_synthetic) if cell else None
        if cell is None or bundle is None or not _revenue_verified(cell, bundle):
            revenue = _missing("revenue", "No tagged revenue with complete source evidence is available for the latest quarter.", quarter)
        else:
            revenue = GridCell(key="revenue", label=LABELS["revenue"], status="available", kind="derived" if cell.derived else "filed",
                value=cell.value, unit=cell.unit, period_start=cell.start, period_end=cell.end, period_label=quarter.label,
                note=f"Derived from {cell.derived_from} source periods." if cell.derived else None,
                evidence_id=cell.evidence_id, bundle=bundle)
        # The shared resolver replaces the tagged-subtotal-only path so a
        # source-backed revenue-minus-cost margin agrees with Company Metrics.
        margin = _gross_margin_cell(data, quarter)
    balance_date = _period(data, "balance", quarterly=False)
    if balance_date is None:
        net = _missing("net_cash_debt", "No indexed balance-sheet date is available.")
    else:
        calculation = next((item for item in data.calculations if item.key in {"net_cash", "net_debt"} and item.period_key == balance_date.key), None)
        net = _calculation_cell(data, "net_cash_debt", calculation, balance_date,
            "The latest balance date lacks the compatible cash, securities or debt inputs needed for a net position.")
    return [revenue, margin, net]


def _risk_cell(ticker: str, synthetic: bool) -> tuple[GridCell, str | None]:
    try:
        comparison = changes.changes_view(ticker)
    except (runtime.DataUnavailable, LookupError):
        return _missing("added_risk", "The indexed risk-heading comparison is unavailable. Retry the grid to refresh its sources."), None
    if comparison.is_synthetic != synthetic:
        raise runtime.DataUnavailable("grid", "Workspace mode changed while loading the grid. Please refresh.")
    company = comparison.latest.company if comparison.latest else None
    if not comparison.comparison_available:
        return _missing("added_risk", comparison.message), company
    added = next((row.latest for row in comparison.rows if row.status == "added" and row.latest), None)
    if added is None:
        return _missing("added_risk", "No added heading candidates were detected in the two latest indexed 10-K fiscal periods. This does not establish that no new risks exist."), company
    filing = comparison.latest
    citation = Citation(n="P1", ticker=ticker, company=company, cik=filing.cik,
        header=f"{company} | 10-K | Added Item 1A heading candidate", snippet=added.text,
        accession=added.accession, document_id=added.document_id, chunk_ids=[added.chunk_id],
        form="10-K", filed_date=filing.filing_date.isoformat(), period_end=filing.report_date.isoformat() if filing.report_date else None, section=added.item,
        url=added.source_url, source_url=added.source_url,
        evidence_span={"kind": "filing_text", "text": added.text, "chunk_ids": [added.chunk_id]})
    bundle = _bundle(ticker, "added_risk", "P1", [citation], synthetic)
    return GridCell(key="added_risk", label=LABELS["added_risk"], status="available", kind="passage", text=added.text,
        period_end=filing.report_date.isoformat() if filing.report_date else None, period_label="Latest 10-K", evidence_id="P1", bundle=bundle,
        prior_filing=comparison.prior,
        note="First added heading candidate in filing order. This is an indexed wording comparison, not a complete assessment of new risks."), company


def _row(ticker: str, synthetic: bool) -> GridRow:
    company = ticker
    try:
        data = financials.financials_view(ticker)
    except (runtime.DataUnavailable, LookupError):
        cells = [_missing(key, "Filed financial data is unavailable for this company. Retry the grid to refresh its sources.")
                 for key in ("revenue", "gross_margin", "net_cash_debt")]
    else:
        if data.is_synthetic != synthetic:
            raise runtime.DataUnavailable("grid", "Workspace mode changed while loading the grid. Please refresh.")
        company, cells = data.company, _financial_cells(data)
    risk, risk_company = _risk_cell(ticker, synthetic)
    return GridRow(ticker=ticker, company=risk_company or company, cells=cells + [risk])


def grid_view(tickers: list[str]) -> GridOut:
    status = runtime.runtime_status()
    synthetic = status.effective_mode is runtime.AppMode.DEMO
    if not synthetic and not status.live_ready:
        raise runtime.DataUnavailable("grid", "Live filing data is unavailable. Check the filing database and retry.")
    # Each company is independent, with at most three concurrent local reads.
    if tickers:
        with ThreadPoolExecutor(max_workers=min(3, len(tickers))) as executor:
            rows = list(executor.map(lambda ticker: _row(ticker, synthetic), tickers))
    else:
        rows = []
    degraded = any(cell.status == "unavailable" for row in rows for cell in row.cells)
    return GridOut(tickers=tickers, columns=COLUMNS, rows=rows, is_synthetic=synthetic,
        source="DEMO · SYNTHETIC" if synthetic else "SEC · FILED FACTS AND INDEXED HEADINGS",
        availability=runtime.Availability.DEGRADED if degraded else runtime.Availability.HEALTHY,
        message=("Synthetic examples only; these are not company-reported figures or real risk changes. " if synthetic else "") +
                "Companies may report on different fiscal dates. Revenue and gross margin share each company's latest quarter; net position uses its latest balance date. Missing does not mean zero. Browsing uses no question.")

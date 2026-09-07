"""Verified financial values shared by metrics and trailing statement views.

Normalization stays in the statement engine. This adapter validates source
closure and compatible dates before using its existing analytics operations.
"""
from datetime import date, timedelta
import hashlib
import json
import math

from api.financial_schemas import FinancialsOut
from api.grid_schemas import GridEvidenceBundle
from api.metrics_schemas import MetricChange, MetricPoint
from api.schemas import Citation
from fa import analytics


def trailing_year_start(ranges: list[tuple[str | None, str | None]]) -> str | None:
    """Require four contiguous source ranges spanning a complete fiscal year."""
    if len(ranges) != 4 or any(not start or not end for start, end in ranges):
        return None
    try:
        dates = [(date.fromisoformat(start), date.fromisoformat(end)) for start, end in ranges]
    except ValueError:
        return None
    if (any(end < start for start, end in dates)
            or any(dates[index][0] != dates[index - 1][1] + timedelta(days=1) for index in range(1, 4))
            or not 350 <= (dates[-1][1] - dates[0][0]).days + 1 <= 380):
        return None
    return ranges[0][0]


class FinancialValueBuilder:
    def __init__(self, data: FinancialsOut):
        self.data = data
        self.citations = {str(citation.n): citation for citation in data.citations}
        self.periods = {}
        for table in data.statements:
            for period in table.periods:
                # Preserve the income duration when a balance column has the
                # same label but correctly has no start date of its own.
                self.periods.setdefault(period.label, period)
        income = next((table for table in data.statements if table.statement == "income"), None)
        self.quarters = sorted([period for period in income.periods if period.kind == "quarter"], key=lambda period: period.end) if income else []
        self.cells = {(line.key, period.label): line.cells.get(period.key)
                      for table in data.statements for line in table.lines for period in table.periods}
        self.units = {line.key: line.unit for table in data.statements for line in table.lines}
        self.calculations = {(calculation.key, calculation.period_label): calculation for calculation in data.calculations}
        self.cache: dict[tuple[str, str, str], MetricPoint] = {}

    def missing(self, unit: str, label: str | None, reason: str) -> MetricPoint:
        period = self.periods.get(label)
        return MetricPoint(unit=unit, period_label=label, period_start=period.start if period else None,
                           period_end=period.end if period else None, reason=reason)

    def sources(self, identifiers: list[str]) -> list[Citation] | None:
        collected: dict[str, Citation] = {}
        visiting: set[str] = set()
        def visit(identifier: str) -> bool:
            if identifier in visiting:
                return False
            if identifier in collected:
                return True
            source = self.citations.get(identifier)
            if (source is None or source.ticker != self.data.ticker
                    or source.cik != self.data.cik or len(collected) > 1500):
                return False
            visiting.add(identifier)
            inputs = (source.evidence_span or {}).get("inputs")
            if inputs is None:
                inputs = source.inputs or []
            if not isinstance(inputs, list) or any(isinstance(child, bool) or not isinstance(child, (str, int)) for child in inputs):
                return False
            if not all(visit(str(child)) for child in inputs):
                return False
            visiting.remove(identifier)
            collected[identifier] = source
            return True
        return list(collected.values()) if all(visit(identifier) for identifier in identifiers) else None

    def bundle(self, identifiers: list[str], title: str) -> GridEvidenceBundle:
        sources = self.sources(list(dict.fromkeys(identifiers))) or []
        digest = hashlib.sha256(json.dumps([source.model_dump(mode="json") for source in sources], sort_keys=True).encode()).hexdigest()[:16]
        return GridEvidenceBundle(id=f"metrics-{self.data.ticker}-{digest}", title=title, ticker=self.data.ticker,
                                  is_synthetic=self.data.is_synthetic, citations=sources)

    def field(self, key: str, label: str) -> MetricPoint:
        cell = self.cells.get((key, label))
        unit = self.units.get(key, "USD")
        period = self.periods.get(label)
        if cell is None or period is None or cell.end != period.end or cell.unit != unit:
            return self.missing(unit, label, "No compatible directly filed or normalized statement value is available for this period.")
        source = self.citations.get(cell.evidence_id)
        if source is None or source.value != cell.value or source.unit != cell.unit or self.sources([cell.evidence_id]) is None:
            return self.missing(unit, label, "The complete filing source is unavailable for this value.")
        if cell.derived:
            values = [self.citations[identifier].value for identifier in cell.inputs if identifier in self.citations]
            if not values or len(values) != len(cell.inputs) or any(value is None for value in values) or not math.isclose(values[0] - sum(values[1:]), cell.value, rel_tol=1e-9, abs_tol=1e-6):
                return self.missing(unit, label, "The normalized quarter could not be recomputed from its cumulative source periods.")
        return MetricPoint(value=cell.value, unit=cell.unit, period_label=label, period_start=cell.start or None,
                           period_end=cell.end, evidence_id=cell.evidence_id, kind="derived" if cell.derived else "filed")

    def derive(self, key: str, label: str, mode: str, unit: str, formula: str, op: str,
               points: list[MetricPoint], *, positive_denominator: bool = False, start: str | None = None) -> MetricPoint:
        if any(point.value is None or not point.evidence_id for point in points):
            return self.missing(unit, label, "A required source input or compatible period is unavailable.")
        if positive_denominator and points[-1].value <= 0:
            return self.missing(unit, label, "The denominator is zero or negative, so this measure is unavailable.")
        inputs = [point.evidence_id for point in points]
        value = analytics.recompute({"op": op, "inputs": inputs}, {point.evidence_id: point.value for point in points})
        if value is None or not math.isfinite(value):
            return self.missing(unit, label, "The formula could not be recomputed from its source inputs.")
        period = self.periods.get(label)
        identifier = f"DM-{key}-{mode}-{label.replace(' ', '-')}"
        period_start = start if start is not None else next((point.period_start for point in points if point.period_start), None)
        # Formulas retain the issuer identity of their verified input graph;
        # otherwise a ratio loses the identity needed for peer deduplication.
        self.citations[identifier] = Citation(n=identifier, ticker=self.data.ticker, company=self.data.company, cik=self.data.cik,
            header=f"{self.data.company} | Derived | {formula}", snippet=f"{formula}; {label}; value {value} {unit}.",
            value=value, unit=unit, derived=True, formula=formula, inputs=inputs, form="derived", period_label=label,
            period_end=period.end if period else None,
            evidence_span={"kind": "derived_fact", "value": value, "unit": unit, "formula": formula,
                           "inputs": inputs, "op": op, "start_date": period_start, "period_end": period.end if period else None})
        return MetricPoint(value=value, unit=unit, period_label=label, period_start=period_start,
                           period_end=period.end if period else None, evidence_id=identifier, kind="derived")

    def window(self, label: str) -> list[str] | None:
        labels = [label]
        while len(labels) < 4:
            prior = analytics.prior_quarter_label(labels[-1])
            if prior not in self.periods:
                return None
            labels.append(prior)
        return list(reversed(labels))

    def trailing_start(self, label: str) -> str | None:
        labels = self.window(label)
        return trailing_year_start([(self.periods[each].start, self.periods[each].end) for each in labels]) if labels else None

    def annual_value(self, line: str, label: str) -> MetricPoint:
        period = self.periods.get(label)
        start = self.trailing_start(label)
        annual = next((candidate for candidate in self.periods.values()
                       if candidate.kind == "annual" and period and start
                       and candidate.end == period.end and candidate.start == start), None)
        point = self.field(line, annual.label) if annual else None
        if point is None or point.kind != "filed" or point.period_start != start or point.period_end != period.end:
            return self.missing(self.units.get(line, "USD/shares"), label,
                "No directly filed annual value matches this complete trailing window. Per-share figures and weighted-average shares are not added or subtracted.")
        return point

    def flow(self, line: str, label: str, mode: str) -> MetricPoint:
        if mode == "quarterly":
            return self.field(line, label)
        labels = self.window(label)
        if labels is None:
            return self.missing("USD", label, "Four consecutive compatible quarters are unavailable.")
        points = [self.field(line, period) for period in labels]
        if any(point.value is None or point.unit != "USD" or not point.period_start or not point.period_end for point in points):
            return self.missing("USD", label, "Four complete compatible currency-flow quarters are required; missing periods are not estimated.")
        start = trailing_year_start([(point.period_start, point.period_end) for point in points])
        if start is None:
            return self.missing("USD", label, "The available quarter dates do not form a complete compatible trailing year.")
        return self.derive(f"{line}-sum", label, mode, "USD", f"Sum of four normalized {line.replace('_', ' ')} quarters", "sum", points, start=start)

    def existing(self, key: str, label: str) -> MetricPoint:
        calculation = self.calculations.get((key, label))
        if calculation is None or label not in self.periods or calculation.end != self.periods[label].end:
            return self.missing("ratio" if key in {"debt_to_ebitda", "roe"} else "USD", label, "The statement engine has no complete compatible inputs for this measure.")
        values = {identifier: source.value for identifier, source in self.citations.items() if source.value is not None}
        value = analytics.recompute(calculation.model_dump(), values)
        source = self.citations.get(calculation.evidence_id)
        if value is None or not math.isfinite(value) or not math.isclose(value, calculation.value, rel_tol=1e-9, abs_tol=1e-6) or self.sources([calculation.evidence_id]) is None or source is None or source.value != value:
            return self.missing(calculation.unit, label, "The formula could not be verified against its filing evidence.")
        balance = key in {"cash_and_securities", "total_debt"}
        if balance and any(source.unit != "USD" or source.period_end != calculation.end for source in self.sources([calculation.evidence_id]) or []):
            return self.missing("USD", label, "Balance inputs must use the same currency and exact period-end date.")
        return MetricPoint(value=value, unit=calculation.unit, period_label=label, period_start=None if balance else calculation.start,
                           period_end=calculation.end, evidence_id=calculation.evidence_id, kind="derived")

    def point(self, key: str, label: str, mode: str) -> MetricPoint:
        cache_key = (key, label, mode)
        if cache_key in self.cache:
            return self.cache[cache_key]
        point = self._point(key, label, mode)
        self.cache[cache_key] = point
        return point

    def _point(self, key: str, label: str, mode: str) -> MetricPoint:
        if key in {"revenue", "net_income", "ocf"}:
            return self.flow("operating_cash_flow" if key == "ocf" else key, label, mode)
        if key == "eps":
            if mode == "quarterly":
                return self.field("eps_diluted", label)
            return self.annual_value("eps_diluted", label)
        if key == "shares":
            return self.field("shares_diluted", label)
        if key in {"cash_sec", "debt"}:
            return self.existing({"cash_sec": "cash_and_securities", "debt": "total_debt"}[key], label)
        if key == "debt_ebitda":
            ebitda = self.derive("metric-ebitda", label, "ttm", "USD", "TTM operating income + depreciation and amortization", "sum",
                [self.flow(line, label, "ttm") for line in ("operating_income", "depreciation_amortization")])
            return self.derive(key, label, mode, "ratio", "Period-end debt ÷ positive TTM EBITDA", "ratio", [self.point("debt", label, mode), ebitda], positive_denominator=True, start=ebitda.period_start)
        if key == "net_cash":
            return self.derive(key, label, mode, "USD", "Cash and securities − total debt", "diff", [self.point("cash_sec", label, mode), self.point("debt", label, mode)])
        if key in {"fcf", "buyback"}:
            lines = ("operating_cash_flow", "capex") if key == "fcf" else ("share_repurchases", "dividends_paid")
            return self.derive(key, label, mode, "USD", "Operating cash flow − capital expenditures" if key == "fcf" else "Repurchases + dividends", "diff" if key == "fcf" else "sum", [self.flow(line, label, mode) for line in lines])
        if key == "roe":
            prior = analytics.year_ago_label(label)
            equity = [self.field("stockholders_equity", each) for each in (label, prior)] if prior else []
            if len(equity) != 2 or any(point.value is None for point in equity) or sum(point.value for point in equity) <= 0:
                return self.missing("ratio", label, "Positive average equity from the current and year-ago balance dates is required.")
            income = self.flow("net_income", label, "ttm")
            return self.derive(key, label, mode, "ratio", "TTM net income ÷ average current and year-ago shareholders' equity", "ratio_to_avg", [income, *equity], start=income.period_start)
        numerators = {"gross_margin": "gross_profit", "op_margin": "operating_income", "net_margin": "net_income", "cash_conv": "operating_cash_flow", "capex_pct": "capex", "sbc_pct": "share_based_compensation"}
        top = self.point("fcf", label, mode) if key == "fcf_margin" else self.flow(numerators[key], label, mode)
        bottom = self.flow("net_income" if key == "cash_conv" else "revenue", label, mode)
        numerator = "free cash flow" if key == "fcf_margin" else numerators[key].replace("_", " ")
        denominator = "net income" if key == "cash_conv" else "revenue"
        return self.derive(key, label, mode, "ratio", f"{mode.upper() if mode == 'ttm' else 'Quarterly'} {numerator} ÷ {denominator}", "ratio", [top, bottom], positive_denominator=True)

    def change(self, key: str, latest: MetricPoint, prior: MetricPoint | None, mode: str, *, display: str) -> MetricChange:
        unit = "pp" if display == "percent" else "multiple" if display == "multiple" else "ratio"
        if prior is None or latest.value is None or prior.value is None:
            return MetricChange(unit=unit, reason="The matching year-ago metric is unavailable.")
        if unit == "ratio" and prior.value == 0:
            return MetricChange(unit=unit, reason="Year-ago value is zero; a growth rate is not meaningful.")
        op = "pp_change" if unit == "pp" else "diff" if unit == "multiple" else "growth"
        point = self.derive(f"{key}-yoy", latest.period_label, mode, unit,
            "Year-over-year percentage-point change" if unit == "pp" else "Year-over-year multiple change" if unit == "multiple" else "(Current − year ago) ÷ absolute year-ago value",
            op, [latest, prior])
        return MetricChange(value=point.value, unit=unit, evidence_id=point.evidence_id, reason=point.reason)

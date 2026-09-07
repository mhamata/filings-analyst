"""Source-bearing metric definitions over the existing normalized statements.

No generated text or inferred share counts enter this adapter. A missing
period, incompatible unit, denominator or source dependency stays unavailable.
"""
from concurrent.futures import ThreadPoolExecutor
import calendar
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import math
from statistics import median
from threading import Lock

from api import runtime
from api.financial_schemas import FinancialsOut
from api.grid_schemas import GridEvidenceBundle
from api.metrics_schemas import (CompanyMetricRow, CompanyMetricsOut, MetricChange,
                                 MetricMedian, MetricMode, MetricPeer, MetricPoint,
                                 MarketObservation, PerformanceRow, ValuationFigure,
                                 ValuationInput, ValuationPerformanceOut)
from api.schemas import Citation
from api.services import charts, financials, market
from fa import analytics

# Definitions are product copy; their arithmetic is backed by filed cells.
DEFINITIONS = [
    ("revenue", "Revenue", "Growth and scale", "amount", "Revenue for the selected period, in filed currency units."),
    ("net_income", "Net income", "Growth and scale", "amount", "Net income attributable to the company for the selected period."),
    ("gross_margin", "Gross margin", "Profitability", "percent", "Gross profit divided by revenue; TTM uses sums of compatible flows, not an average of quarterly margins."),
    ("op_margin", "Operating margin", "Profitability", "percent", "Operating income divided by revenue for the same period."),
    ("net_margin", "Net margin", "Profitability", "percent", "Net income divided by revenue for the same period."),
    ("ocf", "Operating cash flow", "Cash generation", "amount", "Net cash from operating activities for the selected period."),
    ("fcf", "Free cash flow", "Cash generation", "amount", "Operating cash flow minus capital expenditures; capex follows the statement engine's outflow convention."),
    ("fcf_margin", "FCF margin", "Cash generation", "percent", "Free cash flow divided by revenue for the same period."),
    ("cash_conv", "Cash conversion", "Cash generation", "multiple", "Operating cash flow divided by positive net income. Zero or negative earnings make this ratio unavailable."),
    ("capex_pct", "Capex / revenue", "Cash generation", "percent", "Capital expenditures divided by revenue for the same period."),
    ("sbc_pct", "Stock comp / revenue", "Cash generation", "percent", "Filed share-based compensation divided by revenue for the same period."),
    ("cash_sec", "Cash and securities", "Balance sheet", "amount", "Cash and equivalents plus the current and non-current marketable-securities components available to the statement engine, at period end."),
    ("debt", "Total debt", "Balance sheet", "amount", "The statement engine's source-backed short- and long-term borrowing components, at period end."),
    ("net_cash", "Net cash (debt)", "Balance sheet", "amount", "Cash and marketable securities minus total debt. A negative value is net debt; balances are never summed in TTM mode."),
    ("debt_ebitda", "Debt / EBITDA", "Balance sheet", "multiple", "Period-end debt divided by positive TTM operating income plus depreciation and amortization, using the engine's EBITDA definition."),
    ("eps", "Diluted EPS", "Per share and capital return", "per_share", "Directly filed diluted EPS. Per-share facts are not added or subtracted; a TTM value requires a filed annual period matching the complete trailing window."),
    ("shares", "Diluted shares", "Per share and capital return", "shares", "Directly filed quarterly weighted-average diluted shares, not period-end shares or income divided by EPS. This quarterly measure remains unchanged in TTM mode."),
    ("buyback", "Repurchases + dividends", "Per share and capital return", "amount", "Cash share repurchases plus dividends paid over the selected period; both inputs must be available."),
    ("roe", "Return on equity (TTM)", "Returns", "percent", "TTM net income divided by average shareholders' equity at the current and year-ago ends. The average equity denominator must be positive."),
]
DEFINITION_BY_KEY = {item[0]: item for item in DEFINITIONS}
PEER_CONVENTION = "Same metric definition and period mode; other watchlist companies with fiscal period ends within 45 days. No missing values or invalid denominators are included."


class _MetricBuilder:
    def __init__(self, data: FinancialsOut):
        self.data = data
        self.citations = {str(citation.n): citation for citation in data.citations}
        self.periods = {period.label: period for table in data.statements for period in table.periods}
        income = next((table for table in data.statements if table.statement == "income"), None)
        self.quarters = sorted([period for period in income.periods if period.kind == "quarter"], key=lambda period: period.end) if income else []
        self.cells = {(line.key, period.label): line.cells.get(period.key)
                      for table in data.statements for line in table.lines for period in table.periods}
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
            if source is None or source.ticker != self.data.ticker or len(collected) > 1500:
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
        unit = "USD/shares" if key == "eps_diluted" else "shares" if key == "shares_diluted" else "USD"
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
        self.citations[identifier] = Citation(n=identifier, ticker=self.data.ticker, company=self.data.company,
            header=f"{self.data.company} | Derived | {formula}", snippet=f"{formula}; {label}; value {value} {unit}.",
            value=value, unit=unit, derived=True, formula=formula, inputs=inputs, form="derived", period_label=label,
            period_end=period.end if period else None,
            evidence_span={"kind": "derived_fact", "value": value, "unit": unit, "formula": formula,
                           "inputs": inputs, "start_date": period_start, "period_end": period.end if period else None})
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

    def flow(self, line: str, label: str, mode: str) -> MetricPoint:
        if mode == "quarterly":
            return self.field(line, label)
        labels = self.window(label)
        if labels is None:
            return self.missing("USD", label, "Four consecutive compatible quarters are unavailable.")
        points = [self.field(line, period) for period in labels]
        if any(point.value is None or point.unit != "USD" or not point.period_start or not point.period_end for point in points):
            return self.missing("USD", label, "Four complete compatible currency-flow quarters are required; missing periods are not estimated.")
        dates = [(date.fromisoformat(point.period_start), date.fromisoformat(point.period_end)) for point in points]
        if any(dates[index][0] != dates[index - 1][1] + timedelta(days=1) for index in range(1, 4)) or not 350 <= (dates[-1][1] - dates[0][0]).days + 1 <= 380:
            return self.missing("USD", label, "The available quarter dates do not form a complete compatible trailing year.")
        return self.derive(f"{line}-sum", label, mode, "USD", f"Sum of four filed {line.replace('_', ' ')} quarters", "sum", points, start=points[0].period_start)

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
            period = self.periods.get(label)
            window = self.window(label)
            start = self.periods[window[0]].start if window else None
            annual = next((annual for annual in self.periods.values() if annual.kind == "annual" and period and annual.end == period.end and start and annual.start == start), None)
            return self.field("eps_diluted", annual.label) if annual else self.missing("USD/shares", label, "No directly filed annual EPS matches this trailing window. Per-share values are not added or subtracted.")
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

    def change(self, key: str, latest: MetricPoint, prior: MetricPoint | None, mode: str) -> MetricChange:
        display = DEFINITION_BY_KEY[key][3]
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


def _builder(ticker: str, synthetic: bool) -> _MetricBuilder:
    data = financials.financials_view(ticker)
    if data.is_synthetic != synthetic:
        raise runtime.DataUnavailable("company metrics", "Workspace mode changed. Refresh the metrics to reload their sources.")
    return _MetricBuilder(data)


def metrics_view(ticker: str, mode: MetricMode = "quarterly", peers: list[str] | None = None) -> CompanyMetricsOut:
    synthetic = runtime.runtime_status().effective_mode is runtime.AppMode.DEMO
    builder = _builder(ticker, synthetic)
    requested_peers = list(dict.fromkeys(peer for peer in peers or [] if peer != ticker))[:4]
    def peer_builder(symbol: str):
        try:
            return _builder(symbol, synthetic)
        except (LookupError, runtime.DataUnavailable):
            return None
    with ThreadPoolExecutor(max_workers=max(1, min(3, len(requested_peers)))) as executor:
        peer_builders = [peer for peer in executor.map(peer_builder, requested_peers) if peer is not None]
    latest_period = builder.quarters[-1] if builder.quarters else None
    rows, identifiers = [], []
    for key, label, group, display, definition in DEFINITIONS:
        unit = "ratio" if display in {"percent", "multiple"} else "USD/shares" if display == "per_share" else "shares" if display == "shares" else "USD"
        latest = builder.point(key, latest_period.label, mode) if latest_period else builder.missing(unit, None, "No indexed quarterly period is available.")
        prior_label = analytics.year_ago_label(latest_period.label) if latest_period else None
        prior = builder.point(key, prior_label, mode) if prior_label in builder.periods else None
        history = [builder.point(key, period.label, mode) for period in (builder.quarters[-5:] if mode == "ttm" else builder.quarters[-8:])]
        change = builder.change(key, latest, prior, mode)
        identifiers.extend(point.evidence_id for point in [latest, *history, *([prior] if prior else [])] if point.evidence_id)
        if change.evidence_id:
            identifiers.append(change.evidence_id)
        peer_median = None
        if display in {"percent", "multiple"}:
            members = []
            for peer in peer_builders:
                if not peer.quarters or not latest_period:
                    continue
                point = peer.point(key, peer.quarters[-1].label, mode)
                if point.value is None or not point.period_end or not point.evidence_id or point.unit != unit or abs((date.fromisoformat(point.period_end) - date.fromisoformat(latest_period.end)).days) > 45:
                    continue
                bundle = peer.bundle([point.evidence_id], f"{peer.data.ticker} · {label} · {mode}")
                if not bundle.citations:
                    continue
                members.append(MetricPeer(ticker=peer.data.ticker, value=point.value, period_end=point.period_end, evidence_id=point.evidence_id, bundle=bundle))
            peer_median = MetricMedian(value=median(member.value for member in members) if members else None,
                                       count=len(members), convention=PEER_CONVENTION, members=members)
        rows.append(CompanyMetricRow(key=key, label=label, group=group, definition=definition, display=display,
                                      latest=latest, prior=prior, yoy=change, history=history, median=peer_median))
    return CompanyMetricsOut(ticker=ticker, company=builder.data.company, mode=mode, rows=rows,
        bundle=builder.bundle(identifiers, f"{ticker} · {mode} filed metrics"), peer_tickers=requested_peers,
        source=builder.data.source, is_synthetic=synthetic,
        availability=runtime.Availability.DEGRADED if any(row.latest.value is None for row in rows) else runtime.Availability.HEALTHY,
        message="Synthetic demo figures; not actual financial evidence." if synthetic else "Filed statement values and explicit formulas. Missing inputs stay unavailable; these are descriptive measures, not recommendations.",
        notes=["TTM flows require four consecutive compatible quarters; balances remain at period end.",
               "EPS and weighted-average shares are not added or subtracted. Quarterly shares remain a quarterly average in both views.",
               "Year-over-year currency/share growth uses the absolute prior value; ratios use percentage-point or multiple changes.", PEER_CONVENTION])


# yfinance's existing summary API does not expose a per-call timeout. Keep its
# work off request threads, cap outstanding requests, and reuse pending work.
_QUOTE_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="valuation-quote")
_QUOTE_LOCK = Lock()
_QUOTE_PENDING: dict = {}
QUOTE_WAIT_SECONDS = 8


def _bounded_stats(ticker: str) -> dict | None:
    with _QUOTE_LOCK:
        future = _QUOTE_PENDING.get(ticker)
        for symbol in list(_QUOTE_PENDING):
            if symbol != ticker and _QUOTE_PENDING[symbol].done():
                del _QUOTE_PENDING[symbol]
        if future is None:
            if len(_QUOTE_PENDING) >= 2:
                return None
            future = _QUOTE_EXECUTOR.submit(market.stats, ticker)
            _QUOTE_PENDING[ticker] = future
    try:
        result = future.result(timeout=QUOTE_WAIT_SECONDS)
    except Exception:
        return None
    finally:
        if future.done():
            with _QUOTE_LOCK:
                if _QUOTE_PENDING.get(ticker) is future:
                    del _QUOTE_PENDING[ticker]
    return result


def _observation(ticker: str, synthetic: bool) -> MarketObservation:
    if synthetic:
        now = datetime.now(timezone.utc)
        return MarketObservation(price=market.demo_quote(ticker)["price"], market_cap=(sum(map(ord, ticker)) + 200) * 1e9,
            currency="USD", observed_at=now, retrieved_at=now, source="Synthetic demo market inputs",
            message="Illustrative price and market-cap fixtures, not actual observations or filing evidence.")
    data = _bounded_stats(ticker)
    raw = data.get("observation") if isinstance(data, dict) else None
    if not raw:
        return MarketObservation(source="Yahoo Finance delayed quote summary", message="A timestamped market observation is unavailable. No formatted statistic or share-count estimate is substituted.")
    return MarketObservation.model_validate(raw)


def _filed_input(label: str, point: MetricPoint) -> ValuationInput:
    return ValuationInput(label=label, value=point.value, unit=point.unit,
        source_kind="derived" if point.kind == "derived" else "filed", evidence_id=point.evidence_id,
        period_start=point.period_start, period_end=point.period_end)


def _valuation_figures(builder: _MetricBuilder, observation: MarketObservation) -> tuple[list[ValuationFigure], GridEvidenceBundle]:
    label = builder.quarters[-1].label if builder.quarters else None
    def point(key: str) -> MetricPoint:
        return builder.point(key, label, "ttm") if label else builder.missing("USD", None, "No compatible filing period is available.")
    price = ValuationInput(label="Observed share price", value=observation.price, unit=observation.currency or "Unknown currency",
        source_kind="market", observed_at=observation.observed_at, source_url=observation.source_url)
    cap = price.model_copy(update={"label": "Provider market capitalization", "value": observation.market_cap})
    revenue, eps, fcf = point("revenue"), point("eps"), point("fcf")
    cash, debt = point("cash_sec"), point("debt")
    dividends = builder.flow("dividends_paid", label, "ttm") if label else builder.missing("USD", None, "No filing period.")
    # Build EBITDA from the same four compatible flow quarters as other TTM
    # figures; a quarterly EBITDA or annualized quarter is never substituted.
    ebitda = builder.derive("valuation-ebitda", label, "ttm", "USD", "TTM operating income + depreciation and amortization", "sum",
        [builder.flow(line, label, "ttm") for line in ("operating_income", "depreciation_amortization")]) if label else builder.missing("USD", None, "No filing period.")
    figures = [
        ("pe", "P/E", "multiple", "Observed share price ÷ directly filed matching annual diluted EPS", [price, _filed_input("Filed annual diluted EPS", eps)], lambda v: v[0] / v[1]),
        ("ps", "Price / sales", "multiple", "Provider market capitalization ÷ TTM revenue", [cap, _filed_input("TTM revenue", revenue)], lambda v: v[0] / v[1]),
        ("ev_ebitda", "EV / EBITDA", "multiple", "(Market capitalization + debt − cash and securities) ÷ TTM EBITDA", [cap, _filed_input("Period-end total debt", debt), _filed_input("Period-end cash and securities", cash), _filed_input("TTM EBITDA", ebitda)], lambda v: (v[0] + v[1] - v[2]) / v[3]),
        ("fcf_yield", "FCF yield", "percent", "TTM free cash flow ÷ market capitalization", [_filed_input("TTM free cash flow", fcf), cap], lambda v: v[0] / v[1]),
        ("earnings_yield", "Earnings yield", "percent", "Directly filed matching annual diluted EPS ÷ observed share price", [_filed_input("Filed annual diluted EPS", eps), price], lambda v: v[0] / v[1]),
        ("dividend_yield", "Cash dividend yield", "percent", "TTM cash dividends paid ÷ market capitalization; not a forward dividend yield", [_filed_input("TTM cash dividends paid", dividends), cap], lambda v: v[0] / v[1]),
    ]
    output, identifiers = [], []
    for key, name, display, formula, inputs, calculate in figures:
        ids = [item.evidence_id for item in inputs if item.evidence_id]
        identifiers.extend(ids)
        sources = builder.sources(ids)
        reason, value = None, None
        if any(item.value is None for item in inputs):
            reason = "A required timestamped market input or compatible filing value is unavailable. Missing EPS is never reconstructed from income or share counts."
        elif observation.price is None or observation.price <= 0:
            reason = "A valid regular-session price from the same quote observation is unavailable."
        elif any(item.source_kind == "market" and item.value <= 0 for item in inputs):
            reason = "A required market price or capitalization is zero or negative."
        elif observation.currency != "USD":
            reason = "Market currency must match the USD filing inputs; no currency conversion is estimated."
        elif observation.observed_at is None:
            reason = "The market quote has no valid provider observation time."
        elif sources is None or not ids:
            reason = "The complete filing-source dependency chain is unavailable."
        elif any(item.period_end and item.period_end > observation.observed_at.date().isoformat() for item in inputs) or any(source.filed_date and source.filed_date > observation.observed_at.date().isoformat() for source in sources):
            reason = "The market observation predates a required filing period or filing date."
        elif inputs[-1].value <= 0 or (key == "earnings_yield" and inputs[0].value <= 0):
            reason = "A required price, capitalization or earnings denominator is zero or negative."
        elif key == "ev_ebitda" and (cash.period_end != debt.period_end or cash.period_end != ebitda.period_end):
            reason = "The enterprise-value balance inputs and EBITDA period ends do not match."
        else:
            computed = calculate([item.value for item in inputs])
            if math.isfinite(computed):
                value = computed
            else:
                reason = "The formula did not produce a finite value."
        output.append(ValuationFigure(key=key, label=name, display=display, formula=formula, inputs=inputs, value=value, reason=reason))
    return output, builder.bundle(identifiers, f"{builder.data.ticker} · valuation filing inputs")


def _months_before(day: date, months: int) -> date:
    month_index = day.year * 12 + day.month - 1 - months
    year, month = divmod(month_index, 12)
    return date(year, month + 1, min(day.day, calendar.monthrange(year, month + 1)[1]))


PERFORMANCE_LABELS = ("1 week", "1 month", "3 months", "Year to date", "1 year", "5 years")


def _performance_rows(company, benchmark) -> list[PerformanceRow]:
    stock = {bar.session_date: bar.close for bar in company.bars if math.isfinite(bar.close) and bar.close > 0}
    base = {bar.session_date: bar.close for bar in benchmark.bars if math.isfinite(bar.close) and bar.close > 0}
    common = sorted(stock.keys() & base.keys())
    if not common or company.currency != benchmark.currency or company.currency is None:
        return [PerformanceRow(label=label, reason="Matching observed sessions and compatible market currencies are unavailable.") for label in PERFORMANCE_LABELS]
    end = common[-1]
    targets = [end - timedelta(days=7), _months_before(end, 1), _months_before(end, 3), date(end.year - 1, 12, 31), _months_before(end, 12), _months_before(end, 60)]
    rows = []
    for label, target in zip(PERFORMANCE_LABELS, targets):
        candidates = [day for day in common if day <= target]
        start = candidates[-1] if candidates else common[0]
        if abs((target - start).days) > 7 or start >= end:
            rows.append(PerformanceRow(label=label, end_date=end.isoformat(), reason="Available matching sessions do not cover this window; a shorter return is not substituted."))
            continue
        company_return, benchmark_return = stock[end] / stock[start] - 1, base[end] / base[start] - 1
        if not all(math.isfinite(value) for value in (company_return, benchmark_return, (company_return - benchmark_return) * 100)):
            rows.append(PerformanceRow(label=label, reason="The observed prices do not produce finite returns."))
            continue
        rows.append(PerformanceRow(label=label, company_return=company_return, benchmark_return=benchmark_return,
            relative_pp=(company_return - benchmark_return) * 100, start_date=start.isoformat(), end_date=end.isoformat(),
            company_start=stock[start], company_end=stock[end], benchmark_start=base[start], benchmark_end=base[end]))
    return rows


def valuation_performance_view(ticker: str) -> ValuationPerformanceOut:
    synthetic = runtime.runtime_status().effective_mode is runtime.AppMode.DEMO
    builder = _builder(ticker, synthetic)
    with ThreadPoolExecutor(max_workers=3) as executor:
        quote = executor.submit(_observation, ticker, synthetic)
        company = executor.submit(charts.chart_view, ticker, "5Y", "1d", "splits")
        benchmark = executor.submit(charts.chart_view, "SPY", "5Y", "1d", "splits")
        observation, stock_chart, benchmark_chart = quote.result(), company.result(), benchmark.result()
    if any(chart.is_synthetic != synthetic for chart in (stock_chart, benchmark_chart)):
        raise runtime.DataUnavailable("company market context", "Workspace mode changed. Refresh this company's sources.")
    figures, bundle = _valuation_figures(builder, observation)
    performance = _performance_rows(stock_chart, benchmark_chart)
    shared_end = next((row.end_date for row in performance if row.start_date), None)
    shared_stamps = [bar.timestamp for chart in (stock_chart, benchmark_chart) for bar in chart.bars if bar.session_date.isoformat() == shared_end]
    return ValuationPerformanceOut(ticker=ticker, market=observation, valuations=figures, performance=performance,
        benchmark="SPY · S&P 500 ETF", performance_source=stock_chart.source,
        performance_source_url=stock_chart.source_url, benchmark_source_url=benchmark_chart.source_url,
        performance_as_of=min(shared_stamps) if shared_stamps else None, performance_retrieved_at=stock_chart.retrieved_at,
        benchmark_retrieved_at=benchmark_chart.retrieved_at, filing_bundle=bundle, is_synthetic=synthetic,
        performance_note="Price returns use daily split-adjusted closes on matching observed sessions. Dividends are excluded; these are not total returns. SPY is an ETF benchmark, not the cash S&P 500 index. Actual start and end dates are shown; nearest shared session within seven days is used at a window boundary. The latest daily bar may still be in progress. A daily-bar timestamp labels the bar, not the time of its final closing trade; retrieval times are separate.",
        availability=runtime.Availability.DEGRADED if any(item.value is None for item in figures) or any(row.company_return is None for row in performance) else runtime.Availability.HEALTHY,
        message="Synthetic demo market context and filing inputs." if synthetic else "Delayed market context is shown separately from filing evidence; observation and filing dates can differ.")

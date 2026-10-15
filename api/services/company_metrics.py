"""Source-bearing metric definitions over the existing normalized statements.

No generated text or inferred share counts enter this adapter. A missing
period, incompatible unit, denominator or source dependency stays unavailable.
"""
from concurrent.futures import ThreadPoolExecutor
import calendar
from datetime import date, datetime, timedelta, timezone
import math
from statistics import median
from threading import Lock

from api import runtime
from api.grid_schemas import GridEvidenceBundle
from api.metrics_schemas import (CompanyMetricRow, CompanyMetricsOut,
                                 MetricMedian, MetricMode, MetricPeer, MetricPeerExclusion, MetricPeerStatus, MetricPoint,
                                 MarketObservation, PerformanceRow, ValuationFigure,
                                 ValuationInput, ValuationPerformanceOut)
from api.services import charts, financials, market, metric_snapshots
from api.services.peer_earnings import EARNINGS_PEER_KEYS, assess_peer_earnings
from fa import analytics, earnings, valuation

# Definitions are product copy; their arithmetic is backed by filed cells.
DEFINITIONS = [
    ("revenue", "Revenue", "Growth and scale", "amount", "Revenue for the selected period, in filed currency units."),
    ("net_income", "Net income", "Growth and scale", "amount", "The earnings amount identified by the original source concept for the selected period."),
    ("gross_margin", "Gross margin", "Profitability", "percent", "Gross profit divided by positive revenue. If a subtotal is absent, matching revenue less cost of revenue can supply an explicit calculation; separately reported financial activity prevents that fallback. Issuers classify costs differently, so this is a descriptive comparison. TTM sums compatible quarterly subtotals and revenue rather than averaging margins."),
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
PEER_CONVENTION = "Same metric definition and period mode; other watchlist companies with fiscal period ends within 45 days. No missing values or invalid denominators are included."


def _scoped_definition(key: str, default: str, latest: MetricPoint) -> str:
    """Definitions describe the latest verified basis; each older point keeps its own."""
    if key not in ('net_income', 'net_margin', 'cash_conv', 'roe'):
        return default
    context = latest.earnings_context
    scope = latest.earnings_scope if key == 'net_income' else context.scope if context else None
    if latest.value is None or scope not in earnings.KNOWN:
        return default + ' The latest earnings attribution is unavailable or unassessed; no parent, consolidated, or common-stockholder basis is inferred.'
    label = earnings.LABELS[scope]
    if key == 'net_income':
        return f'{label[:1].upper() + label[1:]} for the selected period. Attribution follows the original US GAAP concept and all derived inputs; it is not a quotation of the issuer’s printed row label. Earlier observations retain their own basis.'
    formula = (f'Consolidated operating cash flow divided by positive {label}. Zero or negative earnings make this ratio unavailable.' if key == 'cash_conv' else
               f'{label[:1].upper() + label[1:]} divided by revenue for the same period.' if key == 'net_margin' else
               f'TTM {label} divided by average shareholders’ equity of the same attribution at the current and year-ago ends. The average equity denominator must be positive.')
    return formula + ' ' + context.note + ' Earlier observations retain their own basis.'


# Shared source/date validation now also powers Financials' TTM columns;
# keeping one builder prevents the two views from diverging numerically.
from api.services.financial_values import FinancialValueBuilder as _MetricBuilder


def _builder(ticker: str, synthetic: bool) -> _MetricBuilder:
    data = financials.financials_view(ticker)
    if data.is_synthetic != synthetic:
        raise runtime.DataUnavailable("company metrics", "Workspace mode changed. Refresh the metrics to reload their sources.")
    return _MetricBuilder(data)


MAX_PEERS_PER_REQUEST = 20


def _issuer_cik(value) -> int | None:
    # Alias symbols must resolve to a real issuer before they can add weight
    # to a median. A missing identity never becomes a ticker-derived identity.
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def _peer_builders(symbols, snapshots, primary, synthetic):
    builders, statuses = {}, []
    issuers = {primary.cik: primary.ticker}
    for symbol in symbols:
        snapshot = snapshots.get(symbol)
        if snapshot is None or snapshot.data is None:
            statuses.append(MetricPeerStatus(ticker=symbol,
                status="unassessed" if snapshot is None or snapshot.retryable else "unavailable",
                reason=snapshot.reason if snapshot and snapshot.reason else "This company's statements could not be assessed. Retry the outstanding peers."))
            continue
        data = snapshot.data
        cik = _issuer_cik(data.cik)
        if data.ticker != symbol or data.is_synthetic != synthetic or cik is None or snapshot.retrieved_at is None:
            statuses.append(MetricPeerStatus(ticker=symbol, status="unavailable",
                reason="The company's statement identity and source mode could not be verified."))
            continue
        if cik in issuers:
            statuses.append(MetricPeerStatus(ticker=symbol, cik=cik, status="duplicate", snapshot_at=snapshot.retrieved_at,
                reason=f"Same issuer as {issuers[cik]}; each company counts once, and the selected company is excluded."))
            continue
        issuers[cik] = symbol
        builders[symbol] = _MetricBuilder(data)
        statuses.append(MetricPeerStatus(ticker=symbol, cik=cik, status="available", snapshot_at=snapshot.retrieved_at))
    return builders, statuses


def _peer_reading(builder, key, mode, unit, reference_period, *, retain_unaligned=False):
    if reference_period is None and not retain_unaligned:
        return None, "The selected company has no verified quarterly period for comparison."
    if not builder.quarters:
        return None, "No indexed quarterly period is available for this company."
    point = builder.point(key, builder.quarters[-1].label, mode)
    if point.value is None or not point.evidence_id:
        return None, point.reason or "The metric's complete filed inputs are unavailable."
    if point.unit != unit:
        return None, "The metric's units are not compatible with this comparison."
    if reference_period is None:
        return point, "The selected company has no verified quarterly period for comparison."
    try:
        difference = abs((date.fromisoformat(point.period_end) - date.fromisoformat(reference_period.end)).days)
    except (TypeError, ValueError):
        return None, "The metric's exact fiscal period end could not be verified."
    if difference > 45:
        return point if retain_unaligned else None, "The fiscal period ends more than 45 days from the selected company's period."
    return point, None


SELECTED_EARNINGS_UNVERIFIED = "Comparison unassessed: the selected company’s complete source-supported earnings basis is unavailable."


def _peer_median(key, label, mode, unit, reference_period, builders, statuses, *,
                 selected_point=None, selected_bundle=None, selected_cik=None):
    # A median is conditional on the actual selected observation, never on a
    # convenient basis discovered in the peer pool. Exclusions retain valid
    # original observations so a withheld comparison does not erase research.
    sensitive = key in EARNINGS_PEER_KEYS
    selected_context = None
    if sensitive and selected_point is not None and selected_bundle is not None and selected_cik is not None:
        selected_context = assess_peer_earnings(key, selected_point, selected_bundle,
            ticker=selected_bundle.ticker, cik=selected_cik, synthetic=selected_bundle.is_synthetic, mode=mode).context
    selected_reason = SELECTED_EARNINGS_UNVERIFIED if sensitive and selected_context is None else None
    members, excluded = [], []
    for status in statuses:
        if status.status != "available":
            excluded.append(MetricPeerExclusion(ticker=status.ticker, reason=status.reason or "The company's statements are unavailable."))
            continue
        peer = builders[status.ticker]
        point, period_reason = _peer_reading(peer, key, mode, unit, reference_period, retain_unaligned=sensitive)
        if point is None:
            excluded.append(MetricPeerExclusion(ticker=status.ticker, reason=period_reason))
            continue
        bundle = peer.bundle([point.evidence_id], f"{peer.data.ticker} · {label} · {mode}")
        if (not bundle.citations or bundle.ticker != status.ticker
                or bundle.is_synthetic != peer.data.is_synthetic
                or any(source.cik != status.cik for source in bundle.citations)):
            excluded.append(MetricPeerExclusion(ticker=status.ticker,
                reason="The full calculation sources do not identify this same company."))
            continue
        assessment = assess_peer_earnings(key, point, bundle, ticker=status.ticker,
            cik=status.cik, synthetic=peer.data.is_synthetic, mode=mode) if sensitive else None
        if assessment is not None and not assessment.observation_verified:
            excluded.append(MetricPeerExclusion(ticker=status.ticker, reason=assessment.reason))
            continue
        observation = MetricPeer(ticker=status.ticker, cik=status.cik, snapshot_at=status.snapshot_at,
            value=point.value, period_end=point.period_end, evidence_id=point.evidence_id, bundle=bundle,
            earnings_context=assessment.context if assessment else None)
        reason = selected_reason or period_reason or (assessment.reason if assessment else None)
        if reason is None and sensitive and (assessment.context.scope, assessment.context.role) != (selected_context.scope, selected_context.role):
            reason = (f"Different earnings basis: the selected company uses {selected_context.label} as the {selected_context.role}; "
                      f"this peer uses {assessment.context.label} as the {assessment.context.role}. The original observation is retained outside the median.")
        if reason:
            excluded.append(MetricPeerExclusion(ticker=status.ticker, reason=reason, observation=observation))
        else:
            members.append(observation)
    convention = PEER_CONVENTION + (" Earnings-sensitive ratios also require the same verified earnings attribution and ratio role as the selected company." if sensitive else "")
    return MetricMedian(value=median(member.value for member in members) if members else None,
        count=len(members), convention=convention, members=members, excluded=excluded,
        earnings_context=selected_context, reason=selected_reason)


def metrics_view(ticker: str, mode: MetricMode = "quarterly", peers: list[str] | None = None) -> CompanyMetricsOut:
    ticker = ticker.strip().upper()
    requested_peers = list(dict.fromkeys(peer.strip().upper() for peer in peers or [] if peer.strip().upper() != ticker))
    if len(requested_peers) > MAX_PEERS_PER_REQUEST:
        raise ValueError("A metric comparison request accepts at most 20 peers; larger watchlists load in batches.")
    # The loader includes readiness in its deadline. Only inspect the cheap
    # configured mode here; a cold health probe must not escape that bound.
    requested_mode = runtime.configured_mode()
    # One shared loader bounds total work across concurrent clients. Reusing
    # source snapshots removes repeated active-company and disclosure reads.
    snapshots = metric_snapshots.load_snapshots([ticker, *requested_peers])
    primary = snapshots.get(ticker)
    if (primary is None or primary.data is None or primary.data.ticker != ticker
            or requested_mode is not runtime.configured_mode()
            or requested_mode is runtime.AppMode.DEMO and not primary.data.is_synthetic
            or requested_mode is runtime.AppMode.LIVE and primary.data.is_synthetic
            or _issuer_cik(primary.data.cik) is None
            or primary.retrieved_at is None):
        raise runtime.DataUnavailable("company metrics", "This company's verified statements could not be loaded. Please retry.")
    synthetic = primary.data.is_synthetic
    builder = _MetricBuilder(primary.data)
    peers_by_symbol, statuses = _peer_builders(requested_peers, snapshots, primary.data, synthetic)
    latest_period = builder.quarters[-1] if builder.quarters else None
    rows, identifiers = [], []
    for key, label, group, display, definition in DEFINITIONS:
        unit = "ratio" if display in {"percent", "multiple"} else "USD/shares" if display == "per_share" else "shares" if display == "shares" else "USD"
        latest = builder.point(key, latest_period.label, mode) if latest_period else builder.missing(unit, None, "No indexed quarterly period is available.")
        prior_label = analytics.year_ago_label(latest_period.label) if latest_period else None
        prior = builder.point(key, prior_label, mode) if prior_label in builder.periods else None
        history = [builder.point(key, period.label, mode) for period in (builder.quarters[-5:] if mode == "ttm" else builder.quarters[-8:])]
        change = builder.change(key, latest, prior, mode, display=display)
        identifiers.extend(point.evidence_id for point in [latest, *history, *([prior] if prior else [])] if point.evidence_id)
        if change.evidence_id:
            identifiers.append(change.evidence_id)
        peer_median = _peer_median(key, label, mode, unit, latest_period, peers_by_symbol, statuses,
            selected_point=latest, selected_cik=builder.data.cik,
            selected_bundle=builder.bundle([latest.evidence_id], f"{ticker} · {label} · {mode}") if latest.evidence_id and key in EARNINGS_PEER_KEYS else None
        ) if display in {"percent", "multiple"} else None
        rows.append(CompanyMetricRow(key=key, label=label, group=group, definition=_scoped_definition(key, definition, latest), display=display,
                                      latest=latest, prior=prior, yoy=change, history=history, median=peer_median))
    return CompanyMetricsOut(ticker=ticker, company=builder.data.company, cik=builder.data.cik,
        statement_coverage=builder.data.statement_coverage,
        snapshot_at=primary.retrieved_at, peer_reference_period_end=latest_period.end if latest_period else None,
        mode=mode, rows=rows, bundle=builder.bundle(identifiers, f"{ticker} · {mode} filed metrics"),
        peer_tickers=requested_peers, peer_statuses=statuses, source=builder.data.source, is_synthetic=synthetic,
        availability=runtime.Availability.DEGRADED if any(row.latest.value is None for row in rows) or any(status.status != "available" for status in statuses) else runtime.Availability.HEALTHY,
        message="Synthetic demo figures; not actual financial evidence." if synthetic else "Filed statement values and explicit formulas. Missing inputs stay unavailable; these are descriptive measures, not recommendations.",
        notes=["TTM flows require four consecutive compatible quarters; balances remain at period end.",
               "EPS and weighted-average shares are not added or subtracted. Quarterly shares remain a quarterly average in both views.",
               "Year-over-year currency/share growth uses the absolute prior value; ratios use percentage-point or multiple changes.", PEER_CONVENTION,
               "Each verified issuer counts at most once. Share-class aliases and the selected company's issuer are excluded.",
               "Statement snapshots may be reused for up to 60 seconds. Read timestamps are separate from filing dates and fiscal periods."])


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
        ("ev_ebitda", "EV / EBITDA", "multiple", "(Market capitalization + debt − cash and securities) ÷ TTM EBITDA", [cap, _filed_input("Period-end total debt", debt), _filed_input("Period-end cash and securities", cash), _filed_input("TTM EBITDA", ebitda)], None),  # computed by valuation.ev_to_ebitda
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
        if key == "ev_ebitda":
            # The EV/EBITDA guard order and arithmetic live in fa.valuation as a
            # pure function over plain values (shared with the Rust core and
            # its golden cases). Inputs are [cap, debt, cash, EBITDA].
            cap_input, debt_input, cash_input, ebitda_input = inputs
            value, reason = valuation.ev_to_ebitda(
                cap_input.value, debt_input.value, cash_input.value, ebitda_input.value,
                price=observation.price, currency=observation.currency,
                observed_on=observation.observed_at.date().isoformat() if observation.observed_at is not None else None,
                debt_period_end=debt_input.period_end, cash_period_end=cash_input.period_end,
                ebitda_period_end=ebitda_input.period_end,
                sources_complete=sources is not None and bool(ids),
                source_filed_dates=[source.filed_date for source in sources or []])
        elif any(item.value is None for item in inputs):
            reason = valuation.MISSING_INPUT
        elif observation.price is None or observation.price <= 0:
            reason = valuation.INVALID_PRICE
        elif any(item.source_kind == "market" and item.value <= 0 for item in inputs):
            reason = valuation.NONPOSITIVE_MARKET_INPUT
        elif observation.currency != "USD":
            reason = valuation.CURRENCY_MISMATCH
        elif observation.observed_at is None:
            reason = valuation.MISSING_OBSERVATION_TIME
        elif sources is None or not ids:
            reason = valuation.INCOMPLETE_SOURCES
        elif any(item.period_end and item.period_end > observation.observed_at.date().isoformat() for item in inputs) or any(source.filed_date and source.filed_date > observation.observed_at.date().isoformat() for source in sources):
            reason = valuation.OBSERVATION_PREDATES_FILING
        elif inputs[-1].value <= 0 or (key == "earnings_yield" and inputs[0].value <= 0):
            reason = valuation.NONPOSITIVE_DENOMINATOR
        else:
            computed = calculate([item.value for item in inputs])
            if math.isfinite(computed):
                value = computed
            else:
                reason = valuation.NOT_FINITE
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
        start = candidates[-1] if candidates else None
        if start is None or (target - start).days > 7 or start >= end:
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
        performance_note="Price returns use daily split-adjusted closes on matching observed sessions. Dividends are excluded; these are not total returns. SPY is an ETF benchmark, not the cash S&P 500 index. Actual start and end dates are shown; the nearest shared session on or before the window boundary is used, at most seven days earlier. Missing start history stays unavailable. The latest daily bar may still be in progress. A daily-bar timestamp labels the bar, not the time of its final closing trade; retrieval times are separate.",
        availability=runtime.Availability.DEGRADED if any(item.value is None for item in figures) or any(row.company_return is None for row in performance) else runtime.Availability.HEALTHY,
        message="Synthetic demo market context and filing inputs." if synthetic else "Delayed market context is shown separately from filing evidence; observation and filing dates can differ.")

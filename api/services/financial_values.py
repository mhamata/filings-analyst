"""Verified financial values shared by metrics and trailing statement views.

Normalization stays in the statement engine. This adapter validates source
closure and compatible dates before using its existing analytics operations.
"""
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import math
import re

from api.financial_schemas import FinancialsOut
from api.grid_schemas import GridEvidenceBundle
from api.metrics_schemas import MetricChange, MetricPoint
from api.schemas import Citation
from fa import analytics, statements, earnings
from fa.core_backend import dispatch


@dispatch("financial_values.trailing_year_start")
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
        # (line, quarter label) -> the year mismatch of the window ending at
        # that quarter, computed once for every later window that includes it.
        self.year_mismatches: dict[tuple[str, str], tuple | None] = {}

    def earnings_attribution(self, identifiers: list[str]) -> str | None:
        """Read every original leaf; caller annotations never establish scope."""
        scopes = set()
        for source in self.sources(identifiers) or []:
            span = source.evidence_span or {}
            if span.get('inputs') or source.inputs:
                continue
            concept = earnings.concept({'concept': span.get('concept') or getattr(source, 'concept', None)})
            declared = span.get('earnings_scope') or getattr(source, 'earnings_scope', None)
            if concept in earnings.SCOPES or declared is not None or source.metric == 'Net income':
                actual = earnings.SCOPES.get(concept, 'unknown')
                scopes.add(actual if declared is None or declared == actual else 'unknown')
        if not scopes:
            return None
        return next(iter(scopes)) if len(scopes) == 1 else 'mixed'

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
        # Coverage is a dated observation beside the evidence. Its read clock
        # must not rename otherwise identical source values or their bundle.
        identities = [source.model_dump(mode="json") for source in sources]
        for identity in identities:
            if isinstance(identity.get("evidence_span"), dict):
                identity["evidence_span"].pop("statement_coverage", None)
        digest = hashlib.sha256(json.dumps(identities, sort_keys=True).encode()).hexdigest()[:16]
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
        meaning = {}
        if key == 'net_income':
            scope = self.earnings_attribution([cell.evidence_id]) or 'unknown'
            if cell.derived and scope not in earnings.KNOWN:
                return self.missing(unit, label, 'The original earnings derivation has unknown or mixed attribution.')
            meaning = {'earnings_scope': scope, 'earnings_scope_basis': 'unknown' if scope not in earnings.KNOWN else 'same_scope_inputs' if cell.derived else 'us_gaap_concept'}
        return MetricPoint(**meaning, value=cell.value, unit=cell.unit, period_label=label, period_start=cell.start or None,
                           period_end=cell.end, evidence_id=cell.evidence_id, kind="derived" if cell.derived else "filed")

    def derive(self, key: str, label: str, mode: str, unit: str, formula: str, op: str,
               points: list[MetricPoint], *, positive_denominator: bool = False, start: str | None = None) -> MetricPoint:
        if any(point.value is None or not point.evidence_id for point in points):
            return self.missing(unit, label, "A required source input or compatible period is unavailable.")
        if positive_denominator and points[-1].value <= 0:
            return self.missing(unit, label, "The denominator is zero or negative, so this measure is unavailable.")
        inputs = [point.evidence_id for point in points]
        if self.sources(inputs) is None:
            return self.missing(unit, label, 'The complete original input graph is unavailable.')
        scope = self.earnings_attribution(inputs)
        if scope is not None and scope not in earnings.KNOWN or any(point.earnings_scope in ('unknown', 'mixed') for point in points):
            return self.missing(unit, label, 'The original earnings inputs have unknown or mixed attribution; a comparable calculation is unavailable.')
        meaning = {}
        if scope in earnings.KNOWN:
            if key.startswith('net_income'):
                meaning = {'earnings_scope': scope, 'earnings_scope_basis': 'same_scope_inputs'}
            if key in ('cash_conv', 'net_margin', 'roe'):
                context = earnings.ratio_context(scope, 'denominator' if key == 'cash_conv' else 'numerator', cash_conversion=key == 'cash_conv')
                meaning['earnings_context'] = context
                formula = formula.replace('net income', context['label'])
            if key == 'roe':
                equity = [source for source in self.sources(inputs) or [] if earnings.equity_scope({'concept': (source.evidence_span or {}).get('concept')}) in earnings.KNOWN]
                if len(equity) < 2 or any(earnings.equity_scope({'concept': (source.evidence_span or {}).get('concept')}) != scope for source in equity):
                    return self.missing(unit, label, 'Earnings and both equity observations must have the same known attribution.')
        value = analytics.recompute({"op": op, "inputs": inputs}, {point.evidence_id: point.value for point in points})
        if value is None or not math.isfinite(value):
            return self.missing(unit, label, "The formula could not be recomputed from its source inputs.")
        period = self.periods.get(label)
        identifier = f"DM-{key}-{mode}-{label.replace(' ', '-')}"
        period_start = start if start is not None else next((point.period_start for point in points if point.period_start), None)
        # Formulas retain the issuer identity of their verified input graph;
        # otherwise a ratio loses the identity needed for peer deduplication.
        self.citations[identifier] = Citation(**meaning, n=identifier, ticker=self.data.ticker, company=self.data.company, cik=self.data.cik,
            header=f"{self.data.company} | Derived | {formula}", snippet=f"{formula}; {label}; value {value} {unit}.",
            value=value, unit=unit, derived=True, formula=formula, inputs=inputs, form="derived", period_label=label,
            period_end=period.end if period else None,
            evidence_span={"kind": "derived_fact", "value": value, "unit": unit, "formula": formula,
                           **meaning,
                           "inputs": inputs, "op": op, "start_date": period_start, "period_end": period.end if period else None,
                           **({"statement_coverage": self.data.statement_coverage.model_dump(mode="json")}
                              if self.data.statement_coverage is not None else {})})
        return MetricPoint(**meaning, value=value, unit=unit, period_label=label, period_start=period_start,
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
        unreconciled = self._unreconciled_year(line, label, labels, points, start)
        if unreconciled is not None:
            return self.missing("USD", label, unreconciled)
        included = self._unreconciled_quarter(line, label, labels)
        if included is not None:
            return self.missing("USD", label, included)
        return self.derive(f"{line}-sum", label, mode, "USD", f"Sum of four normalized {line.replace('_', ' ')} quarters", "sum", points, start=start)

    def _year_mismatch(self, line: str, points: list[MetricPoint], start: str) -> tuple | None:
        """(total, window, annual period, annual cell) when four complete
        quarters closing a fiscal year do not equal the line's filed annual
        amount over the same dates, exactly; None otherwise."""
        end = points[-1].period_end
        year = next((period for period in self.periods.values()
                     if period.kind == "annual" and period.end == end), None)
        annual = self.cells.get((line, year.label)) if year is not None else None
        if annual is None:
            return None
        identifiers = [point.evidence_id for point in points]
        total = analytics.recompute({"op": "sum", "inputs": identifiers},
                                    {point.evidence_id: point.value for point in points})
        if total is None or ((annual.start, annual.end) == (start, end) and total == annual.value):
            return None
        return total, (start, end), year, annual

    def _unreconciled_year(self, line: str, label: str, labels: list[str], points: list[MetricPoint],
                           start: str) -> str | None:
        """Why four quarters closing a fiscal year are withheld, or None.

        The rule and note are analytics.ttm_facts': at a fiscal year end the
        sum must equal the line's filed annual amount over the same dates,
        exactly, or the trailing figure and everything built on it is
        unavailable (earnings attribution decision, 2026-09-08). The filed
        quarters and year stay visible."""
        mismatch = self._year_mismatch(line, points, start)
        if mismatch is None:
            return None
        total, window, year, annual = mismatch
        quarters = [self.cells.get((line, each)) for each in labels]
        return analytics.reconciliation_note(
            statements.line_item(line).label, "USD", label, total, window, year.label,
            annual.model_dump(), [analytics.source_text(cell.model_dump() if cell else {}) for cell in quarters])

    def _unreconciled_quarter(self, line: str, label: str, labels: list[str]) -> str | None:
        """Why a trailing window that includes an earlier quarter closing an
        unreconciled fiscal year is withheld, or None.

        The rule and note are analytics.ttm_facts' (S4.8): the year's own
        window is evaluated with the steps flow takes for it, and the first
        such quarter, oldest first, is named."""
        for quarter in labels[:-1]:
            mismatch = self._closing_year_mismatch(line, quarter)
            if mismatch is not None:
                total, year_window, year, annual = mismatch
                return analytics.unreconciled_quarter_note(
                    statements.line_item(line).label, "USD", label, quarter, total, year_window, year.label,
                    annual.model_dump())
        return None

    def _closing_year_mismatch(self, line: str, quarter: str) -> tuple | None:
        """_year_mismatch for the window ending at `quarter`, taken through
        flow's own steps; None at once when no annual column ends there."""
        key = (line, quarter)
        if key not in self.year_mismatches:
            self.year_mismatches[key] = None
            end = self.periods[quarter].end
            window = self.window(quarter) if any(period.kind == "annual" and period.end == end
                                                 for period in self.periods.values()) else None
            points = [self.field(line, period) for period in window] if window else []
            if points and all(point.value is not None and point.unit == "USD" and point.period_start
                              and point.period_end for point in points):
                start = trailing_year_start([(point.period_start, point.period_end) for point in points])
                if start is not None:
                    self.year_mismatches[key] = self._year_mismatch(line, points, start)
        return self.year_mismatches[key]

    def _income_quarter(self, label: str):
        """A derived subtotal requires an unambiguous actual quarterly spine."""
        tables = [table for table in self.data.statements if table.statement == "income"]
        if (len(tables) != 1 or isinstance(self.data.cik, bool)
                or not isinstance(self.data.cik, int) or self.data.cik <= 0
                or tables[0].cik != self.data.cik):
            return None
        periods = [period for period in tables[0].periods if period.label == label]
        if len(periods) != 1:
            return None
        period = periods[0]
        try:
            duration = (date.fromisoformat(period.end) - date.fromisoformat(period.start)).days
        except (ValueError, TypeError):
            return None
        if (period.kind != "quarter" or not 80 <= duration <= 100
                or sum(other.key == period.key for other in tables[0].periods) != 1
                or self.periods.get(label) is not period):
            return None
        return period

    def _income_line(self, key: str):
        lines = [(table, line) for table in self.data.statements for line in table.lines if line.key == key]
        if (len(lines) != 1 or lines[0][0].statement != "income"
                or lines[0][1].kind != "duration" or lines[0][1].unit != "USD"):
            return None
        return lines[0][1]

    def _currency_source_graph(self, identifier: str) -> bool:
        """Verify normalized flow roots without mistaking a Q4 for its annual input.

        Existing statement quarters may contain cumulative subtraction nodes.
        Their leaves have different dates, but must exactly partition the
        aggregate into the displayed residual quarter, with one concept/unit.
        The new cross-concept gross-profit subtraction is created only after
        these original statement graphs have passed this check.
        """
        sources = self.sources([identifier])
        if not sources or len(sources) > 256:
            return False
        original_ids = [str(source.n) for source in self.data.citations]
        known, bounds = {}, {}
        for source in sources:
            key, span = str(source.n), source.evidence_span or {}
            inputs = span.get("inputs", [])
            if (original_ids.count(key) != 1 or source.unit != "USD" or span.get("unit") != "USD"
                    or source.value is None or isinstance(source.value, bool) or not math.isfinite(source.value)
                    or isinstance(span.get("value"), bool) or span.get("value") != source.value
                    or not span.get("concept") or source.period_end != span.get("period_end")
                    or "ticker" in span and span["ticker"] != source.ticker
                    or "cik" in span and (isinstance(span["cik"], bool) or span["cik"] != source.cik)
                    or not isinstance(inputs, list) or inputs != (source.inputs or [])
                    or len(set(inputs)) != len(inputs)):
                return False
            try:
                start, end = date.fromisoformat(span.get("start_date")), date.fromisoformat(source.period_end)
            except (TypeError, ValueError):
                return False
            if start > end:
                return False
            if source.derived:
                if (span.get("kind") != "derived_fact" or span.get("op") != "subtract"
                        or len(inputs) < 2 or any(child not in known for child in inputs)
                        or source.formula != span.get("formula") or source.formula != " − ".join(inputs)
                        or any((known[child].evidence_span or {}).get("concept") != span["concept"] for child in inputs)):
                    return False
                aggregate_start, aggregate_end = bounds[inputs[0]]
                cursor = aggregate_start
                for child in inputs[1:]:
                    child_start, child_end = bounds[child]
                    if child_start != cursor or child_end >= aggregate_end:
                        return False
                    cursor = child_end + timedelta(days=1)
                values = [known[child].value for child in inputs]
                if ((start, end) != (cursor, aggregate_end) or not 80 <= (end - start).days <= 100
                        or not math.isclose(values[0] - sum(values[1:]), source.value, rel_tol=1e-9, abs_tol=1e-6)):
                    return False
            elif span.get("kind") != "structured_fact" or inputs:
                return False
            elif not self.data.is_synthetic:
                try:
                    filed = date.fromisoformat(source.filed_date)
                except (TypeError, ValueError):
                    return False
                if (not source.accession or not re.fullmatch(r"\d{10}-\d{2}-\d{6}", source.accession)
                        or source.form not in {"10-K", "10-Q", "10-K/A", "10-Q/A"}
                        or not end <= filed <= datetime.now(timezone.utc).date()):
                    return False
                url = source.source_url or source.url
                prefix = f"https://www.sec.gov/Archives/edgar/data/{self.data.cik}/{source.accession.replace('-', '')}/"
                if (not isinstance(url, str) or not url.startswith(prefix)
                        or source.url and source.source_url and source.url != source.source_url):
                    return False
                document = url[len(prefix):]
                if (document in {"", ".", ".."} or any(character in document for character in "/\\?#")
                        or any(character.isspace() for character in document)):
                    return False
            known[key], bounds[key] = source, (start, end)
        return True

    def _currency_quarter(self, key: str, label: str) -> MetricPoint:
        period, line = self._income_quarter(label), self._income_line(key)
        missing = self.missing("USD", label, "The quarter's exact currency period and complete filing sources could not be verified.")
        if (period is None or line is None or period.key not in line.cells
                or line.missing_reasons.get(period.key)):
            return missing
        cell = line.cells.get(period.key)
        if cell is None or self.cells.get((key, label)) is not cell:
            return missing
        point = self.field(key, label)
        source = self.citations.get(point.evidence_id)
        span = (source.evidence_span or {}) if source else {}
        if (point.value is None or point.unit != "USD" or source is None
                or (point.period_start, point.period_end) != (period.start, period.end)
                or (span.get("start_date"), span.get("period_end")) != (period.start, period.end)
                or span.get("concept") != cell.concept or bool(source.derived) != cell.derived
                or cell.concept not in statements.line_concepts(statements.line_item(key))
                or not self._currency_source_graph(point.evidence_id)):
            return missing
        if cell.derived:
            if (cell.inputs != source.inputs or cell.formula != source.formula
                    or cell.derived_from not in {"annual", "year_to_date"}):
                return missing
        elif (cell.accession, cell.form, cell.filed) != (source.accession, source.form, source.filed_date):
            return missing
        elif not self.data.is_synthetic:
            document = cell.primary_doc or f"{cell.accession}-index.htm"
            expected_url = f"https://www.sec.gov/Archives/edgar/data/{self.data.cik}/{cell.accession.replace('-', '')}/{document}"
            if ((source.source_url or source.url) != expected_url
                    or cell.source_url is not None and cell.source_url != expected_url):
                return missing
        return point

    def _gross_profit_scope_reason(self, period) -> str | None:
        """Financing activity can make total revenue and sales costs differ in scope.

        A zero reported credit amount still identifies a separate activity.
        Absent markers do not prove universal comparability; the resulting
        subtotal remains explicitly calculated using the issuer's categories.
        """
        for key in statements.GROSS_PROFIT_SCOPE_LINES:
            line = self._income_line(key)
            if line is None or period.key not in line.cells:
                return "The statement's financing-activity scope could not be verified."
            if line.missing_reasons.get(period.key):
                return "The statement's financing-activity scope could not be verified."
            if line.cells[period.key] is not None:
                if self._currency_quarter(key, period.label).value is None:
                    return "The statement's financing-activity scope could not be verified."
                return statements.GROSS_PROFIT_SCOPE_REASON
        return None

    def gross_profit(self, label: str, mode: str) -> MetricPoint:
        """Prefer filed subtotals; only genuine absence permits revenue less cost.

        Resolve each quarter first so a TTM window can mix filed subtotals and
        explicit calculations without replacing available filed values. This
        never adds a fabricated GrossProfit fact to the statement cells.
        """
        if mode == "quarterly":
            period, line = self._income_quarter(label), self._income_line("gross_profit")
            if period is None or line is None or period.key not in line.cells:
                return self.missing("USD", label, "An unambiguous quarterly gross-profit line is unavailable.")
            if line.cells.get(period.key) is not None or line.missing_reasons.get(period.key):
                return self._currency_quarter("gross_profit", label)
            scope_reason = self._gross_profit_scope_reason(period)
            if scope_reason:
                return self.missing("USD", label, scope_reason)
            revenue, cost = [self._currency_quarter(key, label) for key in ("revenue", "cost_of_revenue")]
            return self.derive("gross-profit-from-cost", label, mode, "USD", "Revenue − cost of revenue", "diff",
                               [revenue, cost], start=period.start)
        labels = self.window(label) if mode == "ttm" else None
        if labels is None:
            return self.missing("USD", label, "Four consecutive compatible gross-profit quarters are unavailable.")
        points = [self.gross_profit(quarter, "quarterly") for quarter in labels]
        start = trailing_year_start([(point.period_start, point.period_end) for point in points])
        unavailable = next((point for point in points if point.value is None), None)
        if unavailable is not None:
            return self.missing("USD", label, f"{unavailable.period_label}: {unavailable.reason}")
        if any(point.unit != "USD" for point in points) or start is None:
            return self.missing("USD", label, "Four verified contiguous gross-profit quarters are required; missing inputs are not estimated.")
        return self.derive("gross_profit-sum", label, mode, "USD", "Sum of four verified gross-profit quarters", "sum", points, start=start)

    def _gross_margin(self, label: str, mode: str) -> MetricPoint:
        gross = self.gross_profit(label, mode)
        if gross.value is None:
            return self.missing("ratio", label, gross.reason or "A verified gross-profit subtotal is unavailable.")
        labels = [label] if mode == "quarterly" else self.window(label) if mode == "ttm" else None
        revenues = [self._currency_quarter("revenue", quarter) for quarter in labels or []]
        if not revenues or any(point.value is None for point in revenues):
            return self.missing("ratio", label, "The matching revenue quarters and filing sources are unavailable.")
        revenue = self.flow("revenue", label, mode)
        if (gross.period_start, gross.period_end) != (revenue.period_start, revenue.period_end):
            return self.missing("ratio", label, "Gross profit and revenue must cover the same exact period.")
        return self.derive("gross_margin", label, mode, "ratio", f"{mode.upper() if mode == 'ttm' else 'Quarterly'} gross profit ÷ revenue",
                           "ratio", [gross, revenue], positive_denominator=True, start=gross.period_start)

    def existing(self, key: str, label: str) -> MetricPoint:
        calculation = self.calculations.get((key, label))
        if calculation is None or label not in self.periods or calculation.end != self.periods[label].end:
            return self.missing("ratio" if key in {"debt_to_ebitda", "roe"} else "USD", label, "The statement engine has no complete compatible inputs for this measure.")
        values = {identifier: source.value for identifier, source in self.citations.items() if source.value is not None}
        value = analytics.recompute(calculation.model_dump(), values)
        source = self.citations.get(calculation.evidence_id)
        scope = self.earnings_attribution([calculation.evidence_id])
        if scope is not None and scope not in earnings.KNOWN:
            return self.missing(calculation.unit, label, 'The original earnings inputs have unknown or mixed attribution.')
        if value is None or not math.isfinite(value) or not math.isclose(value, calculation.value, rel_tol=1e-9, abs_tol=1e-6) or self.sources([calculation.evidence_id]) is None or source is None or source.value != value:
            return self.missing(calculation.unit, label, "The formula could not be verified against its filing evidence.")
        balance = key in {"cash_and_securities", "total_debt"}
        if balance and any(source.unit != "USD" or source.period_end != calculation.end for source in self.sources([calculation.evidence_id]) or []):
            return self.missing("USD", label, "Balance inputs must use the same currency and exact period-end date.")
        return MetricPoint(earnings_scope=calculation.earnings_scope, earnings_scope_basis=calculation.earnings_scope_basis,
                           earnings_context=calculation.earnings_context, value=value, unit=calculation.unit, period_label=label, period_start=None if balance else calculation.start,
                           period_end=calculation.end, evidence_id=calculation.evidence_id, kind="derived")

    def point(self, key: str, label: str, mode: str) -> MetricPoint:
        cache_key = (key, label, mode)
        if cache_key in self.cache:
            return self.cache[cache_key]
        point = self._point(key, label, mode)
        self.cache[cache_key] = point
        return point

    def _point(self, key: str, label: str, mode: str) -> MetricPoint:
        if key == "gross_margin":
            return self._gross_margin(label, mode)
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

"""Deterministic analytics over built statements. No model, no database.

Every computed figure is a derived fact with an evidence id (D1, D2, ...),
a value, a unit, the formula in words, a machine operation, and the ids of
the facts it was computed from, so a sentence can cite [D7] the way it cites
[F3] and the verifier can recompute D7 from its inputs before accepting it.

Kinds of derived fact:
- growth: year over year and quarter over quarter change of a line, and the
  compound annual growth rate across the annual columns (unit: ratio)
- margin / expense_ratio / rate / conversion / leverage / liquidity: one line
  divided by another for the same period (unit: ratio, written as a percent
  or as a multiple)
- amount: free cash flow, total debt, capital returned (unit: USD)
- change: a margin's move in percentage points against the year-ago period
  (unit: pp), and growth acceleration against the prior quarter
- streak / inflection: consecutive year-over-year rises or falls, and the
  quarter where the sign of growth last changed (unit: periods / ratio)
- seasonality: each fiscal quarter's share of the latest complete fiscal
  year (unit: ratio)
- amount, trailing four quarters: operating cash flow, capital expenditures,
  net income, buybacks, and dividends summed over the quarter and the three
  before it, so a balance-sheet date can be read against a year of cash
  generation (unit: USD)
- amount: net cash (cash and investments minus total debt) or net debt when
  the debt is larger, and working capital (unit: USD)
- coverage: cash and investments to total debt, operating cash flow to total
  debt (unit: ratio, displayed as a multiple)
- roll-forward: the year's change in shareholders' equity and the part of it
  that net income, buybacks, and dividends do not explain (unit: USD)
- change: one line's growth minus another's, in percentage points (gross
  profit versus revenue, operating expenses versus revenue, EPS versus net
  income), the arithmetic behind operating leverage and buyback effects

Ratios that read as multiples (current ratio, coverage, cash conversion)
carry display="multiple"; margins, growth, and expense ratios read as
percentages. The prompt and the report card format from that flag.

The data-quality flags the builder computed become plain-language notes the
report must carry. Headline rows and chart series for the report card are
built here too, from the same cells, so the prompt, the verifier, and the
UI read one source.
"""
from __future__ import annotations

import re
import math
from datetime import date, timedelta
from dataclasses import dataclass, field
from typing import Any, Callable

from fa.statements import LINE_ITEMS, STATEMENTS, line_item
from fa import earnings
from fa.core_backend import dispatch

_LINE_KEYS = {item.key for item in LINE_ITEMS}

_LABEL_RE = re.compile(r"^(?:Q(?P<q>[1-4]) (?P<qy>\d{4})|FY(?P<fy>\d{4}))$")

# Lines whose growth the report cares about (in prompt order).
GROWTH_LINES = (
    "revenue", "gross_profit", "operating_income", "net_income", "eps_diluted",
    "operating_cash_flow", "capex", "rnd", "sga", "total_operating_expenses",
    "shares_diluted", "net_interest_income", "cash", "total_assets",
    "total_liabilities", "long_term_debt", "stockholders_equity",
)
QOQ_LINES = ("revenue", "operating_income", "net_income", "eps_diluted",
             "operating_cash_flow")
MARGINS = (
    ("gross_margin", "gross margin", "gross_profit", ("gross margin", "gross profit margin")),
    ("operating_margin", "operating margin", "operating_income",
     ("operating margin", "operating profit margin")),
    ("net_margin", "net margin", "net_income",
     ("net margin", "net income margin", "net profit margin")),
)
EXPENSE_RATIOS = (
    ("rnd_to_revenue", "R&D as a share of revenue", "rnd",
     ("r&d as a share of revenue", "r&d as a percentage of revenue", "r&d intensity",
      "research and development as a share of revenue", "r&d to revenue",
      "r&d as a percent of revenue", "r&d as a percentage of sales")),
    ("sga_to_revenue", "SG&A as a share of revenue", "sga",
     ("sg&a as a share of revenue", "sg&a as a percentage of revenue", "sg&a to revenue",
      "sg&a as a percent of revenue", "selling, general and administrative as a share of revenue")),
    ("opex_to_revenue", "operating expenses as a share of revenue", "total_operating_expenses",
     ("operating expenses as a share of revenue", "opex as a share of revenue",
      "operating expenses as a percentage of revenue", "opex ratio",
      "operating expense ratio")),
    ("capex_to_revenue", "capital expenditures as a share of revenue", "capex",
     ("capex as a share of revenue", "capital expenditures as a share of revenue",
      "capex as a percentage of revenue", "capex intensity", "capex to revenue")),
)
GROWTH_GAPS = (
    ("gross_profit_vs_revenue_growth", "gross_profit", "revenue",
     ("faster than revenue", "slower than revenue", "outpaced revenue", "outgrew revenue",
      "lagged revenue", "than revenue", "ahead of revenue", "behind revenue", "operating leverage",
      "points faster", "points slower", "than sales", "gap")),
    ("operating_income_vs_revenue_growth", "operating_income", "revenue",
     ("faster than revenue", "slower than revenue", "outpaced revenue", "outgrew revenue",
      "lagged revenue", "than revenue", "ahead of revenue", "behind revenue", "operating leverage",
      "points faster", "points slower", "than sales", "gap")),
    ("opex_vs_revenue_growth", "total_operating_expenses", "revenue",
     ("faster than revenue", "slower than revenue", "outpaced revenue", "outgrew revenue",
      "lagged revenue", "than revenue", "ahead of revenue", "behind revenue", "cost discipline",
      "points faster", "points slower", "than sales", "gap")),
    ("eps_vs_net_income_growth", "eps_diluted", "net_income",
     ("faster than net income", "than net income", "ahead of net income", "buyback effect",
      "share count", "fewer shares", "points faster", "points slower", "gap", "per-share")),
)
HEADLINE_ROWS = (
    ("revenue", "Revenue"), ("gross_margin", "Gross margin"),
    ("operating_income", "Operating income"), ("net_income", "Net income"),
    ("eps_diluted", "Diluted EPS"), ("operating_cash_flow", "Operating cash flow"),
    ("free_cash_flow", "Free cash flow"), ("cash", "Cash and equivalents"),
    ("long_term_debt", "Long-term debt"), ("stockholders_equity", "Shareholders' equity"),
)
SERIES_LINES = {
    "income": ("revenue", "gross_profit", "operating_income", "net_income"),
    "margins": ("gross_margin", "operating_margin", "net_margin"),
    "balance": ("cash", "total_assets", "total_liabilities", "long_term_debt",
                "stockholders_equity"),
    "cash_flow": ("operating_cash_flow", "capex", "free_cash_flow", "share_repurchases",
                  "dividends_paid"),
}

OPS: dict[str, Callable[[list[float], dict], float]] = {
    "ratio": lambda v, p: v[0] / v[1],
    "diff": lambda v, p: v[0] - v[1],
    "sum": lambda v, p: sum(v),
    "growth": lambda v, p: (v[0] - v[1]) / abs(v[1]),
    "cagr": lambda v, p: (v[0] / v[1]) ** (1.0 / p["years"]) - 1,
    "pp_change": lambda v, p: (v[0] - v[1]) * 100,
    "sum_ratio": lambda v, p: (v[0] + v[1]) / v[2],
    "share_of_sum": lambda v, p: v[0] / sum(v[1:]),
    "count": lambda v, p: float(len(v)),
    "first": lambda v, p: v[0],
    # (equity now − equity then) − (net income − buybacks − dividends): what
    # the three cash-flow lines leave unexplained in a year's equity move.
    "residual": lambda v, p: (v[0] - v[1]) - (v[2] - v[3] - v[4]),
    # A component's contribution to a line's change: sign × (later − earlier).
    "signed_diff": lambda v, p: p["sign"] * (v[0] - v[1]),
    # What the components leave unexplained: the change minus their sum.
    "residual_sum": lambda v, p: v[0] - sum(v[1:]),
    # ---- analytical review
    "product": lambda v, p: v[0] * v[1],
    # (end − begin) − (added − removed): a balance roll-forward's residual.
    "rollforward": lambda v, p: (v[0] - v[1]) - (v[2] - v[3]),
    # balance ÷ flow × days in the period: days of sales, inventory, payables.
    "days": lambda v, p: v[0] / v[1] * p["days"],
    # (a ÷ b) ÷ (c ÷ d): a ratio's move against its year-ago value.
    "ratio_of_ratios": lambda v, p: (v[0] / v[1]) / (v[2] / v[3]),
    # asset quality index: (1 − (current assets + PP&E) ÷ total assets) now over then.
    "aqi": lambda v, p: (1 - (v[0] + v[1]) / v[2]) / (1 - (v[3] + v[4]) / v[5]),
    # depreciation index: (dep ÷ (dep + PP&E)) then over now.
    "depi": lambda v, p: (v[0] / (v[0] + v[1])) / (v[2] / (v[2] + v[3])),
    # leverage index: ((long-term debt + current liabilities) ÷ assets) now over then.
    "lvgi": lambda v, p: ((v[0] + v[1]) / v[2]) / ((v[3] + v[4]) / v[5]),
    # the Beneish M-score: intercept + Σ weight × index, weights in params.
    "beneish": lambda v, p: p["intercept"] + sum(w * x for w, x in zip(p["weights"], v)),
    # (a − b) ÷ c: the accruals ratio, (net income − operating cash flow) ÷ assets.
    "diff_over": lambda v, p: (v[0] - v[1]) / v[2],
    # days sales + (days inventory) − days payables.
    "ccc": lambda v, p: (v[0] + v[1] - v[2]) if p.get("with_inventory") else (v[0] - v[1]),
    # A published constant a report compares against (the Beneish threshold).
    "constant": lambda v, p: p["value"],
    # ---- returns, credit, allocation
    # flow ÷ average of two balances: return on equity, return on assets, turnover.
    "ratio_to_avg": lambda v, p: v[0] / ((v[1] + v[2]) / 2),
    # after-tax operating income ÷ invested capital (equity + debt): v0 × (1 − v1) ÷ (v2 + v3).
    # Subtracting cash would leave a cash-rich filer with almost no capital
    # and a return in the hundreds of percent, which no reader can use.
    "roic": lambda v, p: v[0] * (1 - v[1]) / (v[2] + v[3]),
    # DuPont: margin × turnover × leverage.
    "product3": lambda v, p: v[0] * v[1] * v[2],
    # (a + b) ÷ (c + d): the equity multiplier on average balances.
    "ratio_sums": lambda v, p: (v[0] + v[1]) / (v[2] + v[3]),
}

# Lines summed over the trailing four quarters.
TTM_LINES = ("operating_cash_flow", "capex", "net_income", "share_repurchases", "dividends_paid",
             "revenue", "operating_income", "depreciation_amortization", "interest_expense", "income_tax",
             "pretax_income")
_TTM_ALIASES = ("trailing four quarters", "last four quarters", "past four quarters",
                "trailing twelve months", "trailing 12 months", "ttm", "over the past year",
                "over the last year", "over the last twelve months", "four-quarter",
                "twelve-month", "12-month", "annualized")
# Ratios a reader expects as a multiple (1.0x), not a percentage.
MULTIPLE_KEYS = frozenset({"current_ratio", "cash_to_debt", "ocf_to_debt", "cash_conversion", "asset_turnover",
                           "equity_multiplier", "net_debt_to_ebitda", "debt_to_ebitda", "interest_coverage",
                           "reinvestment_rate", "dividend_coverage"})


@dataclass
class DerivedFact:
    key: str
    label: str
    kind: str
    value: float
    unit: str
    formula: str
    op: str
    inputs: list[str]
    period_key: str
    end: str
    period_label: str
    start: str | None = None
    line: str | None = None
    note: str | None = None
    aliases: tuple[str, ...] = ()
    params: dict = field(default_factory=dict)
    evidence_id: str = ""
    display: str = "percent"     # how a ratio reads: percent | multiple
    earnings_scope: str | None = None
    earnings_scope_basis: str | None = None
    earnings_context: dict | None = None
    # Internal admission only; never serialized as a source claim.
    valid_period: bool = True

    def to_dict(self) -> dict:
        return {
            "evidence_id": self.evidence_id, "key": self.key, "label": self.label,
            "kind": self.kind, "value": self.value, "unit": self.unit,
            "formula": self.formula, "op": self.op, "inputs": list(self.inputs),
            "period_key": self.period_key, "end": self.end, "start": self.start,
            "period_label": self.period_label, "line": self.line, "note": self.note,
            "aliases": list(self.aliases), "params": dict(self.params), "derived": True,
            "display": self.display,
            **({"earnings_scope": self.earnings_scope, "earnings_scope_basis": self.earnings_scope_basis} if self.earnings_scope else {}),
            **({"earnings_context": self.earnings_context} if self.earnings_context else {}),
        }


@dataclass
class Analysis:
    derived: list[dict]
    notes: list[str]
    movers: list[str]
    headline: list[dict]
    series: dict[str, dict]


@dispatch("analytics.recompute")
def recompute(fact: dict, values: dict[str, float]) -> float | None:
    """Recompute a derived fact from the values of its inputs (by evidence
    id). None when an input is missing or the formula cannot be evaluated."""
    op = OPS.get(str(fact.get("op") or ""))
    if op is None:
        return None
    try:
        inputs = [float(values[input_id]) for input_id in fact.get("inputs") or []]
        return float(op(inputs, fact.get("params") or {}))
    except (KeyError, TypeError, ValueError, ZeroDivisionError, OverflowError):
        return None


# ----------------------------------------------------------------- periods --

@dispatch("analytics.parse_label")
def parse_label(label: str) -> tuple[int, int | None] | None:
    """"Q3 2026" -> (2026, 3); "FY2025" -> (2025, None)."""
    match = _LABEL_RE.match(label or "")
    if not match:
        return None
    if match.group("fy"):
        return int(match.group("fy")), None
    return int(match.group("qy")), int(match.group("q"))


@dispatch("analytics.year_ago_label")
def year_ago_label(label: str) -> str | None:
    parsed = parse_label(label)
    if not parsed:
        return None
    year, quarter = parsed
    return f"FY{year - 1}" if quarter is None else f"Q{quarter} {year - 1}"


@dispatch("analytics.prior_quarter_label")
def prior_quarter_label(label: str) -> str | None:
    parsed = parse_label(label)
    if not parsed or parsed[1] is None:
        return None
    year, quarter = parsed
    return f"Q{quarter - 1} {year}" if quarter > 1 else f"Q4 {year - 1}"


def _axis_statement(tables: dict[str, dict]) -> str | None:
    """The statement whose columns are the analysis axis: the first built
    statement, in STATEMENTS order, with at least one column named by fiscal
    period ("Q3 2026", "FY2025"); else the first built statement.

    The income statement is first and keeps the axis whenever it has one such
    column. When its spine has no periods, or only exact-date labels, the
    balance sheet's columns carry the balance-sheet and cash-flow figures
    instead of an empty axis."""
    built = [statement for statement in STATEMENTS if tables.get(statement)]
    return next((statement for statement in built
                 if any(parse_label(period["label"])
                        for period in tables[statement].get("periods", []))),
                built[0] if built else None)


class _Grid:
    """Cells across every built statement, addressed by line and period label."""

    def __init__(self, tables: dict[str, dict], start: int = 1):
        self.tables = tables
        self.counter = start
        self.cells: dict[tuple[str, str], dict] = {}
        self.periods: dict[str, dict] = {}     # label -> period dict
        # One note per fiscal-year TTM withheld because its quarters do not
        # reconcile to the filed year, and one per later TTM withheld because
        # its window includes that year's last quarter (ttm_facts); analyze
        # reports them.
        self.reconciliation_notes: list[str] = []
        # (line, label of the quarter that closes the fiscal year) -> the
        # unreconciled year's amounts, recorded by ttm_facts in label order.
        self.unreconciled_years: dict[tuple[str, str], dict] = {}
        for statement in STATEMENTS:
            table = tables.get(statement)
            if not table:
                continue
            for period in table["periods"]:
                self.periods.setdefault(period["label"], period)
            for line in table["lines"]:
                for period in table["periods"]:
                    cell = line["cells"].get(period["key"])
                    if cell is not None and cell.get("evidence_id"):
                        self.cells[(line["key"], period["label"])] = cell
        # One axis for every chart and comparison: the income statement's
        # columns when it has a fiscal-period column, else the next
        # statement's that does (_axis_statement). A line from another
        # statement is read at the same labels.
        axis = _axis_statement(tables)
        labels = [p["label"] for p in (tables[axis] if axis else {}).get("periods", [])]
        self.quarters = sorted(
            (label for label in labels if parse_label(label) and parse_label(label)[1]),
            key=lambda label: (parse_label(label)[0], parse_label(label)[1]))
        self.years = sorted(
            (label for label in labels if parse_label(label) and not parse_label(label)[1]),
            key=lambda label: parse_label(label)[0])

    def cell(self, line: str, label: str) -> dict | None:
        return self.cells.get((line, label))

    def value(self, line: str, label: str) -> float | None:
        cell = self.cell(line, label)
        return None if cell is None else float(cell["value"])

    def period(self, label: str) -> dict:
        return self.periods[label]

    def next_id(self) -> str:
        evidence_id = f"D{self.counter}"
        self.counter += 1
        return evidence_id


def _fact(grid: _Grid, key: str, label: str, kind: str, value: float, unit: str,
          formula: str, op: str, inputs: list[str], period_label: str, *,
          line: str | None = None, note: str | None = None,
          aliases: tuple[str, ...] = (), params: dict | None = None,
          start: str | None = None, valid_period: bool = True) -> DerivedFact:
    period = grid.period(period_label)
    return DerivedFact(key=key, label=label, kind=kind, value=value, unit=unit,
                       formula=formula, op=op, inputs=list(inputs),
                       period_key=period["key"], end=period["end"], start=start if start is not None else period.get("start"),
                       valid_period=valid_period,
                       period_label=period_label, line=line, note=note,
                       aliases=aliases, params=params or {}, evidence_id=grid.next_id(),
                       display="multiple" if key in MULTIPLE_KEYS else "percent")


def trailing_labels(grid: _Grid, label: str, count: int = 4) -> list[str] | None:
    """The quarter and the (count − 1) before it, newest first, when every
    one of them is a column; None otherwise."""
    labels = [label]
    while len(labels) < count:
        prior = prior_quarter_label(labels[-1])
        if prior is None or prior not in grid.periods:
            return None
        labels.append(prior)
    return labels


@dispatch("analytics.trailing_window")
def trailing_window(cells: list[dict]) -> tuple[str, str] | None:
    """Four selected normalized currency quarters, in chronological order.

    A Q4 may itself subtract cumulative originals; its own normalized interval
    defines its place here. Cumulative leaf starts cannot define the TTM start.
    """
    if len(cells) != 4 or any(not isinstance(cell, dict) or cell.get('unit') != 'USD'
            or isinstance(cell.get('value'), bool) or not isinstance(cell.get('value'), (int, float))
            or not math.isfinite(cell['value']) for cell in cells):
        return None
    try:
        ranges = [(date.fromisoformat(cell['start']), date.fromisoformat(cell['end'])) for cell in cells]
    except (KeyError, TypeError, ValueError):
        return None
    if (any((start.isoformat(), end.isoformat()) != (cell['start'], cell['end']) for cell, (start, end) in zip(cells, ranges))
            or any(not 80 <= (end - start).days + 1 <= 100 for start, end in ranges)
            or any(left[1] + timedelta(days=1) != right[0] for left, right in zip(ranges, ranges[1:]))
            or not 350 <= (ranges[-1][1] - ranges[0][0]).days + 1 <= 380):
        return None
    if any(earnings.is_earnings(cell) for cell in cells) and not earnings.compatible_earnings(cells):
        return None
    return ranges[0][0].isoformat(), ranges[-1][1].isoformat()


def fiscal_year_mismatch(grid: _Grid, line: str, window: tuple[str, str],
                         total: float) -> tuple[str, dict] | None:
    """The annual column and the line's filed amount there when a trailing
    window closing at that fiscal year end does not reconcile to it.

    Earnings attribution (DECISIONS, 2026-09-08) lets a derived amount stand
    only on complete, compatible inputs. Four quarters ending on a fiscal year
    end describe that year; when their sum differs from the year's filed
    amount, or the filed year covers other dates, the quarters and the year
    came from inconsistent sources (recast or as-filed comparatives, another
    concept or form). Values are compared exactly, as floats; the analysis has
    no tolerance convention. None when no annual column ends at the window's
    end, the line has no amount there, or the two agree exactly.
    """
    year = next((label for label, period in grid.periods.items()
                 if period.get("kind") == "annual" and period.get("end") == window[1]), None)
    if year is None:
        return None
    annual = grid.cell(line, year)
    if annual is None:
        return None
    if (annual.get("start"), annual.get("end")) == window and float(annual["value"]) == total:
        return None
    return year, annual


def source_text(cell: dict) -> str:
    """A cell's filing as a note names it: the accession and its form."""
    accession, form = cell.get("accession"), cell.get("form")
    if not isinstance(accession, str) or not accession:
        return "an unrecorded source"
    return f"{accession} ({form})" if isinstance(form, str) and form else accession


def _date_text(value: Any) -> str:
    return value if isinstance(value, str) and value else "an unstated date"


def _joined(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _reconciliation_amounts(quarters: str, unit: str, total: float, window: tuple[str, str],
                            year: str, annual: dict) -> str:
    """Both amounts of a fiscal year that does not reconcile, and both
    windows when the dates differ. `quarters` names the four quarters."""
    amount = float(annual["value"])
    if (annual.get("start"), annual.get("end")) == window:
        return (f"{quarters} sum to {total:,.0f} {unit}, but the filed {year} amount is "
                f"{amount:,.0f} {unit}")
    return (f"{quarters} sum to {total:,.0f} {unit} over {window[0]} to {window[1]}, but the "
            f"filed {year} amount is {amount:,.0f} {unit} over {_date_text(annual.get('start'))} to "
            f"{_date_text(annual.get('end'))}")


def reconciliation_note(line_label: str, unit: str, label: str, total: float, window: tuple[str, str],
                        year: str, annual: dict, quarter_sources: list[str]) -> str:
    """Why a fiscal-year TTM is withheld: the line, the period, both amounts,
    and the filings the quarters and the year come from."""
    amounts = _reconciliation_amounts("the four quarters", unit, total, window, year, annual)
    return (f"{line_label}, trailing four quarters, for {label} is withheld: {amounts}. The quarters come "
            f"from {_joined(list(dict.fromkeys(quarter_sources)))}; the year comes from {source_text(annual)}. "
            f"The trailing figure and every calculation that uses it are not shown.")


def unreconciled_quarter_note(line_label: str, unit: str, label: str, quarter: str, total: float,
                              window: tuple[str, str], year: str, annual: dict) -> str:
    """Why a later TTM is withheld: its window includes the quarter that
    closes a fiscal year whose four quarters do not reconcile to the filed
    year, so that quarter is not shown to be compatible with the year."""
    amounts = _reconciliation_amounts(f"the four quarters ending with {quarter}", unit, total, window,
                                      year, annual)
    return (f"{line_label}, trailing four quarters, for {label} is withheld because it includes {quarter}, "
            f"a quarter that does not reconcile to its filed year: {amounts}. The trailing figure and every "
            f"calculation that uses it are not shown.")


def unreconciled_quarter(grid: _Grid, line: str, labels: list[str]) -> str | None:
    """The first of a window's earlier quarters (chronological `labels`, the
    window's own quarter last) that closes a fiscal year whose trailing sum
    ttm_facts found not to reconcile; None when there is none."""
    return next((each for each in labels[:-1] if (line, each) in grid.unreconciled_years), None)


def _matching_windows(*facts: DerivedFact) -> bool:
    return bool(facts) and all(fact.valid_period and fact.start and
        (fact.start, fact.end) == (facts[0].start, facts[0].end) for fact in facts)


def ttm_facts(grid: _Grid) -> tuple[list[DerivedFact], dict[tuple[str, str], DerivedFact]]:
    """Trailing-four-quarter sums for the cash flow and income lines a
    balance-sheet date is read against; indexed by (key, label).

    Under ``FA_CORE=rust`` or ``shadow`` the whole call goes to the Rust core
    once (``ttm_facts_state``); in python mode this is ``_ttm_facts_python``.
    """
    if ttm_facts_state is _ttm_effects_python:
        return _ttm_facts_python(grid)
    notes_before = len(grid.reconciliation_notes)
    facts, index, notes, counter, unreconciled = ttm_facts_state(grid)
    # Rust leaves the grid untouched and reports what Python would change;
    # after a Python answer (fallback or shadow) these assignments are no-ops.
    grid.reconciliation_notes[notes_before:] = notes
    grid.counter = counter
    for line, label, total, window, year in unreconciled:
        grid.unreconciled_years[(line, label)] = {
            "total": total, "window": window, "year": year, "annual": grid.cell(line, year)}
    return facts, index


def _ttm_effects_python(grid: _Grid) -> tuple[list[DerivedFact], dict[tuple[str, str], DerivedFact],
                                              list[str], int, list[tuple]]:
    """``_ttm_facts_python(grid)`` with the grid changes it made: the
    reconciliation notes it appended, the counter afterwards and the
    ``(line, label, total, window, year)`` unreconciled years it recorded.
    This is the result shape the Rust ``ttm_facts_state`` returns, so shadow
    mode compares facts and grid effects together."""
    notes_before = len(grid.reconciliation_notes)
    years_before = len(grid.unreconciled_years)
    facts, index = _ttm_facts_python(grid)
    unreconciled = [(line, label, entry["total"], entry["window"], entry["year"])
                    for (line, label), entry in list(grid.unreconciled_years.items())[years_before:]]
    return facts, index, grid.reconciliation_notes[notes_before:], grid.counter, unreconciled


ttm_facts_state = dispatch("analytics.ttm_facts", "ttm_facts_state")(_ttm_effects_python)


def _ttm_facts_python(grid: _Grid) -> tuple[list[DerivedFact], dict[tuple[str, str], DerivedFact]]:
    """The Python ``ttm_facts``."""
    out: list[DerivedFact] = []
    index: dict[tuple[str, str], DerivedFact] = {}
    for label in grid.quarters:
        latest_first = trailing_labels(grid, label)
        if latest_first is None:
            continue
        labels = list(reversed(latest_first))
        for line in TTM_LINES:
            item = line_item(line)
            cells = [grid.cell(line, each) for each in labels]
            if any(cell is None for cell in cells):
                continue
            window = trailing_window(cells)
            valid = (window is not None and window[1] == grid.period(label)["end"]
                     and (line != "net_income" or earnings.compatible_earnings(cells)))
            # Keep the existing native summation order (and floating value);
            # the displayed source list and formula are chronological.
            total = sum(float(cell["value"]) for cell in reversed(cells))
            # At a fiscal year end the four quarters must reconcile to the
            # filed year; otherwise the TTM and its dependents are withheld
            # (period_safe_facts) and the filed amounts remain.
            mismatch = fiscal_year_mismatch(grid, line, window, total) if valid else None
            if mismatch is not None:
                valid = False
                grid.reconciliation_notes.append(reconciliation_note(
                    item.label, item.unit, label, total, window, *mismatch,
                    [source_text(cell) for cell in cells]))
                grid.unreconciled_years[(line, label)] = {
                    "total": total, "window": window, "year": mismatch[0], "annual": mismatch[1]}
            # A later window that includes that year's last quarter uses a
            # quarter shown to be incompatible with its filed year; it is
            # withheld the same way. Labels run oldest first, so the year's
            # own window has always been checked already.
            quarter = unreconciled_quarter(grid, line, labels) if valid else None
            if quarter is not None:
                valid = False
                year = grid.unreconciled_years[(line, quarter)]
                grid.reconciliation_notes.append(unreconciled_quarter_note(
                    item.label, item.unit, label, quarter, year["total"], year["window"],
                    year["year"], year["annual"]))
            fact = _fact(grid, f"{line}_ttm", f"{item.label}, trailing four quarters", "amount",
                         total, item.unit,
                         f"{item.label} {labels[0]} + {labels[1]} + {labels[2]} + {labels[3]}",
                         "sum", [cell["evidence_id"] for cell in cells], label,
                         line=line, aliases=item.aliases + _TTM_ALIASES,
                         start=window[0] if valid else None, valid_period=valid)
            out.append(fact)
            index[(f"{line}_ttm", label)] = fact
        ocf, capex = index.get(("operating_cash_flow_ttm", label)), index.get(("capex_ttm", label))
        if ocf is not None and capex is not None:
            fact = _fact(grid, "free_cash_flow_ttm", "free cash flow, trailing four quarters",
                         "amount", ocf.value - capex.value, "USD",
                         "operating cash flow (trailing four quarters) − capital expenditures "
                         "(trailing four quarters)", "diff", [ocf.evidence_id, capex.evidence_id],
                         label, aliases=("free cash flow", "fcf") + _TTM_ALIASES,
                         start=ocf.start, valid_period=_matching_windows(ocf, capex))
            out.append(fact)
            index[("free_cash_flow_ttm", label)] = fact
        buybacks = index.get(("share_repurchases_ttm", label))
        dividends = index.get(("dividends_paid_ttm", label))
        if buybacks is not None and dividends is not None:
            fact = _fact(grid, "capital_returned_ttm",
                         "capital returned to shareholders, trailing four quarters", "amount",
                         buybacks.value + dividends.value, "USD",
                         "share repurchases (trailing four quarters) + dividends paid (trailing "
                         "four quarters)", "sum", [buybacks.evidence_id, dividends.evidence_id],
                         label, aliases=("capital returned", "capital returned to shareholders",
                                         "shareholder returns", "buybacks and dividends",
                                         "repurchases and dividends", "returned to shareholders",
                                         "to shareholders", "capital return") + _TTM_ALIASES,
                         start=buybacks.start, valid_period=_matching_windows(buybacks, dividends))
            out.append(fact)
            index[("capital_returned_ttm", label)] = fact
    return out, index


# ------------------------------------------------------------ computations --

def growth_facts(grid: _Grid) -> list[DerivedFact]:
    out: list[DerivedFact] = []
    for line in GROWTH_LINES:
        item = line_item(line)
        for label in grid.quarters:
            base = year_ago_label(label)
            now, then = grid.cell(line, label), grid.cell(line, base) if base else None
            if now is None or then is None or not float(then["value"]):
                continue
            value = (float(now["value"]) - float(then["value"])) / abs(float(then["value"]))
            out.append(_fact(grid, f"{line}_yoy", f"{item.label} growth, year over year",
                             "growth", value, "ratio",
                             f"({item.label} {label} − {item.label} {base}) ÷ |{item.label} {base}|",
                             "growth", [now["evidence_id"], then["evidence_id"]], label,
                             line=line, aliases=item.aliases))
        if line in QOQ_LINES:
            for label in grid.quarters:
                prior = prior_quarter_label(label)
                now, then = grid.cell(line, label), grid.cell(line, prior) if prior else None
                if now is None or then is None or not float(then["value"]):
                    continue
                value = (float(now["value"]) - float(then["value"])) / abs(float(then["value"]))
                out.append(_fact(grid, f"{line}_qoq", f"{item.label} growth, quarter over quarter",
                                 "growth", value, "ratio",
                                 f"({item.label} {label} − {item.label} {prior}) ÷ |{item.label} {prior}|",
                                 "growth", [now["evidence_id"], then["evidence_id"]], label,
                                 line=line, aliases=item.aliases))
        for label in grid.years:
            base = year_ago_label(label)
            now, then = grid.cell(line, label), grid.cell(line, base) if base else None
            if now is None or then is None or not float(then["value"]):
                continue
            value = (float(now["value"]) - float(then["value"])) / abs(float(then["value"]))
            out.append(_fact(grid, f"{line}_yoy", f"{item.label} growth, year over year",
                             "growth", value, "ratio",
                             f"({item.label} {label} − {item.label} {base}) ÷ |{item.label} {base}|",
                             "growth", [now["evidence_id"], then["evidence_id"]], label,
                             line=line, aliases=item.aliases))
        if len(grid.years) >= 2:
            first, last = grid.years[0], grid.years[-1]
            start, end = grid.cell(line, first), grid.cell(line, last)
            years = parse_label(last)[0] - parse_label(first)[0]
            if (start is not None and end is not None and years > 0
                    and float(start["value"]) > 0 and float(end["value"]) > 0):
                value = (float(end["value"]) / float(start["value"])) ** (1.0 / years) - 1
                out.append(_fact(grid, f"{line}_cagr",
                                 f"{item.label} compound annual growth rate, {first} to {last}",
                                 "growth", value, "ratio",
                                 f"({item.label} {last} ÷ {item.label} {first}) ^ (1 ÷ {years}) − 1",
                                 "cagr", [end["evidence_id"], start["evidence_id"]], last,
                                 line=line, aliases=item.aliases + ("compound annual growth rate", "cagr"),
                                 params={"years": years, "from": first}))
    return out


def _ratio_facts(grid: _Grid, key: str, label: str, kind: str, numerator: str,
                 denominator: str, aliases: tuple[str, ...], unit: str = "ratio",
                 formula_words: str | None = None) -> list[DerivedFact]:
    out = []
    top_label = line_item(numerator).label if numerator in _LINE_KEYS else numerator
    bottom_label = line_item(denominator).label if denominator in _LINE_KEYS else denominator
    for period_label in grid.quarters + grid.years:
        top, bottom = grid.cell(numerator, period_label), grid.cell(denominator, period_label)
        if top is None or bottom is None or not float(bottom["value"]) or key == 'cash_conversion' and float(bottom['value']) <= 0:
            continue
        out.append(_fact(grid, key, label, kind, float(top["value"]) / float(bottom["value"]),
                         unit, formula_words or f"{top_label} ÷ {bottom_label}", "ratio",
                         [top["evidence_id"], bottom["evidence_id"]], period_label,
                         line=numerator, aliases=aliases))
    return out



def margin_facts(grid: _Grid) -> list[DerivedFact]:
    out = []
    for key, label, line, aliases in MARGINS:
        out.extend(_ratio_facts(grid, key, label, "margin", line, "revenue", aliases))
    return out


def expense_ratio_facts(grid: _Grid) -> list[DerivedFact]:
    out = []
    for key, label, line, aliases in EXPENSE_RATIOS:
        out.extend(_ratio_facts(grid, key, label, "expense_ratio", line, "revenue", aliases))
    return out


def tax_rate_facts(grid: _Grid) -> list[DerivedFact]:
    return _ratio_facts(grid, "effective_tax_rate", "effective tax rate", "rate",
                        "income_tax", "pretax_income",
                        ("effective tax rate", "tax rate", "effective income tax rate"))


def _amount_facts(grid: _Grid) -> tuple[list[DerivedFact], dict[tuple[str, str], DerivedFact]]:
    """Free cash flow, total debt, capital returned: USD amounts other
    derived facts build on. Returns them and an index by (key, label)."""
    out: list[DerivedFact] = []
    index: dict[tuple[str, str], DerivedFact] = {}
    for period_label in grid.quarters + grid.years:
        ocf, capex = grid.cell("operating_cash_flow", period_label), grid.cell("capex", period_label)
        if ocf is not None and capex is not None:
            fact = _fact(grid, "free_cash_flow", "free cash flow", "amount",
                         float(ocf["value"]) - float(capex["value"]), "USD",
                         "operating cash flow − capital expenditures", "diff",
                         [ocf["evidence_id"], capex["evidence_id"]], period_label,
                         aliases=("free cash flow", "fcf"))
            out.append(fact)
            index[("free_cash_flow", period_label)] = fact
        buybacks = grid.cell("share_repurchases", period_label)
        dividends = grid.cell("dividends_paid", period_label)
        if buybacks is not None and dividends is not None:
            fact = _fact(grid, "capital_returned", "capital returned to shareholders", "amount",
                         float(buybacks["value"]) + float(dividends["value"]), "USD",
                         "share repurchases + dividends paid", "sum",
                         [buybacks["evidence_id"], dividends["evidence_id"]], period_label,
                         aliases=("capital returned", "capital returned to shareholders",
                                  "shareholder returns", "buybacks and dividends",
                                  "repurchases and dividends", "capital return",
                                  "returned to shareholders", "to shareholders"))
            out.append(fact)
            index[("capital_returned", period_label)] = fact
        cash, securities = grid.cell("cash", period_label), grid.cell("marketable_securities", period_label)
        noncurrent = grid.cell("marketable_securities_noncurrent", period_label)
        if cash is not None and securities is not None:
            parts = [cash, securities] + ([noncurrent] if noncurrent is not None else [])
            fact = _fact(grid, "cash_and_securities", "cash and marketable securities", "amount",
                         sum(float(cell["value"]) for cell in parts), "USD",
                         "cash and cash equivalents + marketable securities (current)"
                         + (" + marketable securities (non-current)" if noncurrent is not None else ""),
                         "sum", [cell["evidence_id"] for cell in parts], period_label,
                         aliases=("cash and marketable securities", "cash and securities",
                                  "cash plus marketable securities", "cash and investments",
                                  "total cash and investments", "cash and equivalents and securities",
                                  "cash, cash equivalents and marketable securities",
                                  "cash and equivalents plus marketable securities",
                                  "liquid funds", "liquidity balances", "cash and short-term investments",
                                  "cash pile", "cash holdings", "cash reserves", "liquid assets",
                                  "cash and investment"))
            out.append(fact)
            index[("cash_and_securities", period_label)] = fact
        current_assets = grid.cell("total_current_assets", period_label)
        current_liabilities = grid.cell("total_current_liabilities", period_label)
        if current_assets is not None and current_liabilities is not None:
            fact = _fact(grid, "working_capital", "working capital", "amount",
                         float(current_assets["value"]) - float(current_liabilities["value"]), "USD",
                         "total current assets − total current liabilities", "diff",
                         [current_assets["evidence_id"], current_liabilities["evidence_id"]],
                         period_label, aliases=("working capital", "net working capital",
                                                "current assets minus current liabilities",
                                                "current assets exceed current liabilities",
                                                "current liabilities exceed current assets"))
            out.append(fact)
            index[("working_capital", period_label)] = fact
        long_term, current = grid.cell("long_term_debt", period_label), grid.cell("debt_current", period_label)
        paper = grid.cell("commercial_paper", period_label)
        parts = [cell for cell in (long_term, current, paper) if cell is not None]
        if long_term is not None and len(parts) >= 2:
            fact = _fact(grid, "total_debt", "total debt", "amount",
                         sum(float(cell["value"]) for cell in parts), "USD",
                         " + ".join(line_item(name).label for name, cell in
                                    (("long_term_debt", long_term), ("debt_current", current),
                                     ("commercial_paper", paper)) if cell is not None),
                         "sum", [cell["evidence_id"] for cell in parts], period_label,
                         aliases=("total debt", "debt", "total borrowings", "gross debt",
                                  "borrowings", "debt load"))
            out.append(fact)
            index[("total_debt", period_label)] = fact
        liquid = index.get(("cash_and_securities", period_label))
        debt = index.get(("total_debt", period_label))
        if liquid is not None and debt is not None:
            # Two facts, never one with a sign to guess: a sentence says "net
            # cash of $X" or "net debt of $X" with a positive figure either way.
            if liquid.value >= debt.value:
                fact = _fact(grid, "net_cash", "net cash", "amount", liquid.value - debt.value, "USD",
                             "cash and marketable securities − total debt", "diff",
                             [liquid.evidence_id, debt.evidence_id], period_label,
                             aliases=("net cash", "net cash position", "cash net of debt",
                                      "more cash than debt", "cash exceeds debt", "exceeds its debt",
                                      "cash in excess of debt", "excess of cash over debt",
                                      "net of debt"))
                index[("net_cash", period_label)] = fact
            else:
                fact = _fact(grid, "net_debt", "net debt", "amount", debt.value - liquid.value, "USD",
                             "total debt − cash and marketable securities", "diff",
                             [debt.evidence_id, liquid.evidence_id], period_label,
                             aliases=("net debt", "net debt position", "debt net of cash",
                                      "more debt than cash", "debt exceeds cash",
                                      "debt in excess of cash", "excess of debt over cash",
                                      "net of cash"))
                index[("net_debt", period_label)] = fact
            out.append(fact)
    return out, index


def _value_by_id(grid: _Grid, index: dict[tuple[str, str], DerivedFact], evidence_id: str) -> float:
    """The value behind an evidence id, whether a cell (F) or a derived fact (D)."""
    for fact in index.values():
        if fact.evidence_id == evidence_id:
            return fact.value
    for cell in grid.cells.values():
        if cell.get("evidence_id") == evidence_id:
            return float(cell["value"])
    raise KeyError(evidence_id)


def _dependent_ratio_facts(grid: _Grid, index: dict[tuple[str, str], DerivedFact]
                           ) -> list[DerivedFact]:
    """Ratios whose numerator or denominator is itself a derived amount, and
    the solvency facts a balance-sheet date is read against: coverage of the
    debt by cash and by a year of operating cash flow, capital returned as a
    share of free cash flow, and the equity roll-forward."""
    out: list[DerivedFact] = []
    for period_label in grid.quarters + grid.years:
        is_quarter = period_label in grid.quarters
        liquid = index.get(("cash_and_securities", period_label))
        debt = index.get(("total_debt", period_label))
        if liquid is not None and debt is not None and debt.value:
            out.append(_fact(grid, "cash_to_debt", "cash and investments to total debt", "coverage",
                             liquid.value / debt.value, "ratio",
                             "cash and marketable securities ÷ total debt", "ratio",
                             [liquid.evidence_id, debt.evidence_id], period_label,
                             aliases=("cash and investments to total debt", "cash to debt",
                                      "cash relative to debt", "cash coverage of debt",
                                      "times its debt", "times total debt", "times the debt",
                                      "covers its debt", "cover its debt", "covers the debt",
                                      "cover the debt", "coverage", "cash covers")))
        # A year of cash generation against the debt: the fiscal year's own
        # operating cash flow at a year end, the trailing four quarters at a
        # quarter end.
        ocf_year = (index.get(("operating_cash_flow_ttm", period_label)) if is_quarter
                    else grid.cell("operating_cash_flow", period_label))
        if ocf_year is not None and debt is not None and debt.value:
            ocf_value = ocf_year.value if isinstance(ocf_year, DerivedFact) else float(ocf_year["value"])
            ocf_id = ocf_year.evidence_id if isinstance(ocf_year, DerivedFact) else ocf_year["evidence_id"]
            basis = "trailing four quarters" if is_quarter else "fiscal year"
            out.append(_fact(grid, "ocf_to_debt", "operating cash flow to total debt", "coverage",
                             ocf_value / debt.value, "ratio",
                             f"operating cash flow ({basis}) ÷ total debt", "ratio",
                             [ocf_id, debt.evidence_id], period_label,
                             aliases=("operating cash flow to total debt", "operating cash flow to debt",
                                      "cash flow relative to debt", "cash flow coverage of debt",
                                      "debt coverage", "covered by operating cash flow",
                                      "cash from operations relative to debt",
                                      "operating cash flow covers", "times its debt",
                                      "times total debt", "of its debt", "cash generation against debt",
                                      "year of operating cash flow", "years of operating cash flow")))
        fcf_year = (index.get(("free_cash_flow_ttm", period_label)) if is_quarter
                    else index.get(("free_cash_flow", period_label)))
        returned_year = (index.get(("capital_returned_ttm", period_label)) if is_quarter
                         else index.get(("capital_returned", period_label)))
        if fcf_year is not None and returned_year is not None and fcf_year.value > 0:
            basis = "trailing four quarters" if is_quarter else "fiscal year"
            out.append(_fact(grid, "capital_returned_to_fcf",
                             "capital returned as a share of free cash flow", "conversion",
                             returned_year.value / fcf_year.value, "ratio",
                             f"capital returned ({basis}) ÷ free cash flow ({basis})", "ratio",
                             [returned_year.evidence_id, fcf_year.evidence_id], period_label,
                             aliases=("capital returned as a share of free cash flow",
                                      "of free cash flow", "of its free cash flow",
                                      "share of free cash flow", "payout of free cash flow",
                                      "returned to shareholders relative to free cash flow",
                                      "buybacks and dividends relative to free cash flow")))
        # Equity roll-forward: the year's change in equity, and what net
        # income less buybacks and dividends leaves unexplained.
        equity_now = grid.cell("stockholders_equity", period_label)
        base = year_ago_label(period_label)
        equity_then = grid.cell("stockholders_equity", base) if base else None
        if equity_now is not None and equity_then is not None:
            change = _fact(grid, "equity_change", "change in shareholders' equity, year over year",
                           "amount", float(equity_now["value"]) - float(equity_then["value"]), "USD",
                           f"shareholders' equity {period_label} − shareholders' equity {base}", "diff",
                           [equity_now["evidence_id"], equity_then["evidence_id"]], period_label,
                           line="stockholders_equity",
                           aliases=("change in equity", "equity rose", "equity fell", "equity grew",
                                    "equity increased", "equity declined", "added to equity",
                                    "equity was up", "equity was down", "equity moved", "book value rose",
                                    "book value fell", "equity growth", "rebuilt equity", "equity rebuilt"))
            out.append(change)
            index[("equity_change", period_label)] = change
            if is_quarter:
                income = index.get(("net_income_ttm", period_label))
                buybacks = index.get(("share_repurchases_ttm", period_label))
                dividends = index.get(("dividends_paid_ttm", period_label))
                parts = [(income, "net income"), (buybacks, "share repurchases"),
                         (dividends, "dividends paid")]
                ids = [fact.evidence_id if fact is not None else None for fact, _ in parts]
                basis = "trailing four quarters"
            else:
                cells = [grid.cell("net_income", period_label), grid.cell("share_repurchases", period_label),
                         grid.cell("dividends_paid", period_label)]
                ids = [cell["evidence_id"] if cell is not None else None for cell in cells]
                basis = "fiscal year"
            if all(ids):
                out.append(_fact(grid, "equity_other_movements",
                                 "other movements in equity (share-based compensation, other "
                                 "comprehensive income and similar)", "amount",
                                 OPS["residual"]([float(equity_now["value"]), float(equity_then["value"]),
                                                  *(index_value for index_value in (
                                                      _value_by_id(grid, index, ids[0]),
                                                      _value_by_id(grid, index, ids[1]),
                                                      _value_by_id(grid, index, ids[2])))], {}),
                                 "USD",
                                 f"change in equity − (net income − share repurchases − dividends paid), "
                                 f"{basis}", "residual",
                                 [equity_now["evidence_id"], equity_then["evidence_id"], *ids],
                                 period_label, line="stockholders_equity",
                                 aliases=("other movements", "other items", "unexplained",
                                          "residual", "share-based compensation and other",
                                          "other comprehensive income", "other equity movements",
                                          "the rest of the move", "the remainder", "everything else")))
        # Growth of the derived balances a report compares: total debt and
        # the cash pile, year over year.
        for key, label_text, aliases in (
                ("total_debt", "total debt", ("total debt", "debt", "borrowings", "debt load")),
                ("cash_and_securities", "cash and marketable securities",
                 ("cash and marketable securities", "cash and investments", "cash and securities",
                  "cash pile", "cash holdings", "liquid assets", "cash reserves"))):
            now, then = index.get((key, period_label)), index.get((key, base)) if base else None
            if now is not None and then is not None and then.value:
                out.append(_fact(grid, f"{key}_yoy", f"{label_text} growth, year over year", "growth",
                                 (now.value - then.value) / abs(then.value), "ratio",
                                 f"({label_text} {period_label} − {label_text} {base}) ÷ |{label_text} {base}|",
                                 "growth", [now.evidence_id, then.evidence_id], period_label,
                                 aliases=aliases))
        fcf = index.get(("free_cash_flow", period_label))
        revenue = grid.cell("revenue", period_label)
        if fcf is not None and revenue is not None and float(revenue["value"]):
            out.append(_fact(grid, "fcf_margin", "free cash flow margin", "margin",
                             fcf.value / float(revenue["value"]), "ratio",
                             "free cash flow ÷ revenue", "ratio",
                             [fcf.evidence_id, revenue["evidence_id"]], period_label,
                             aliases=("free cash flow margin", "fcf margin",
                                      "free cash flow as a share of revenue")))
        returned = index.get(("capital_returned", period_label))
        ocf = grid.cell("operating_cash_flow", period_label)
        if returned is not None and ocf is not None and float(ocf["value"]):
            out.append(_fact(grid, "capital_returned_to_ocf",
                             "capital returned as a share of operating cash flow", "conversion",
                             returned.value / float(ocf["value"]), "ratio",
                             "capital returned ÷ operating cash flow", "ratio",
                             [returned.evidence_id, ocf["evidence_id"]], period_label,
                             aliases=("capital returned as a share of operating cash flow",
                                      "shareholder returns as a share of operating cash flow",
                                      "capital returned relative to operating cash flow",
                                      "payout of operating cash flow")))
        debt = index.get(("total_debt", period_label))
        equity = grid.cell("stockholders_equity", period_label)
        assets = grid.cell("total_assets", period_label)
        if debt is not None and equity is not None and float(equity["value"]):
            out.append(_fact(grid, "debt_to_equity", "debt to equity", "leverage",
                             debt.value / float(equity["value"]), "ratio",
                             "total debt ÷ shareholders' equity", "ratio",
                             [debt.evidence_id, equity["evidence_id"]], period_label,
                             aliases=("debt to equity", "debt-to-equity", "debt/equity",
                                      "leverage", "debt relative to equity")))
        if debt is not None and assets is not None and float(assets["value"]):
            out.append(_fact(grid, "debt_to_assets", "debt to assets", "leverage",
                             debt.value / float(assets["value"]), "ratio",
                             "total debt ÷ total assets", "ratio",
                             [debt.evidence_id, assets["evidence_id"]], period_label,
                             aliases=("debt to assets", "debt-to-assets", "debt/assets",
                                      "debt as a share of assets", "debt relative to assets")))
    return out


def _roe_window(income: DerivedFact, current: dict, prior: dict) -> bool:
    """ROE describes the earnings duration, bracketed by two equity instants."""
    if any(isinstance(row.get('value'), bool) or not isinstance(row.get('value'), (int, float))
            or not math.isfinite(row['value']) for row in (current, prior)):
        return False
    try:
        dates = [date.fromisoformat(row['end']) for row in (current, prior)]
        return (all(parsed.isoformat() == row['end'] for parsed, row in zip(dates, (current, prior)))
            and current.get('unit') == prior.get('unit') == 'USD'
            and current.get('start') in (None, '') and prior.get('start') in (None, '')
            and current.get('end') == income.end
            and dates[1] + timedelta(days=1) == date.fromisoformat(income.start)
            and current['value'] + prior['value'] > 0)
    except (KeyError, TypeError, ValueError):
        return False


def returns_and_credit_facts(grid: _Grid, index: dict[tuple[str, str], DerivedFact]) -> list[DerivedFact]:
    """Returns on capital, the credit view of the debt, and how cash is
    allocated between reinvestment and shareholders. Flows are the fiscal
    year's at a year end and the trailing four quarters' at a quarter end;
    balances are averaged with the year-ago balance."""
    out: list[DerivedFact] = []

    def flow(key: str, label: str):
        if label in grid.quarters:
            fact = index.get((f"{key}_ttm", label))
            return (fact.evidence_id, fact.value, "trailing four quarters") if fact is not None else (None, None, "")
        cell = grid.cell(key, label)
        return (cell["evidence_id"], float(cell["value"]), "fiscal year") if cell is not None else (None, None, "")

    for label in grid.quarters + grid.years:
        base = year_ago_label(label)
        if not base or base not in grid.periods:
            continue
        ni_id, ni, basis = flow("net_income", label)
        rev_id, rev, _b = flow("revenue", label)
        oi_id, oi, _b = flow("operating_income", label)
        eq_now, eq_then = grid.cell("stockholders_equity", label), grid.cell("stockholders_equity", base)
        as_now, as_then = grid.cell("total_assets", label), grid.cell("total_assets", base)
        if ni_id and eq_now is not None and eq_then is not None and (float(eq_now["value"]) + float(eq_then["value"])):
            income = index.get(("net_income_ttm", label)) if label in grid.quarters else None
            valid = True
            if label in grid.quarters:
                valid = income is not None and income.valid_period and _roe_window(income, eq_now, eq_then)
            out.append(_fact(grid, "roe", "return on equity", "returns",
                             ni / ((float(eq_now["value"]) + float(eq_then["value"])) / 2), "ratio",
                             f"net income ({basis}) ÷ average shareholders' equity", "ratio_to_avg",
                             [ni_id, eq_now["evidence_id"], eq_then["evidence_id"]], label,
                             start=income.start if income else None, valid_period=valid,
                             aliases=("return on equity", "roe", "return on shareholders' equity", "earned on equity")))
        if ni_id and as_now is not None and as_then is not None:
            out.append(_fact(grid, "roa", "return on assets", "returns",
                             ni / ((float(as_now["value"]) + float(as_then["value"])) / 2), "ratio",
                             f"net income ({basis}) ÷ average total assets", "ratio_to_avg",
                             [ni_id, as_now["evidence_id"], as_then["evidence_id"]], label,
                             aliases=("return on assets", "roa", "earned on assets")))
        if rev_id and as_now is not None and as_then is not None:
            turnover = _fact(grid, "asset_turnover", "asset turnover", "returns",
                             rev / ((float(as_now["value"]) + float(as_then["value"])) / 2), "ratio",
                             f"revenue ({basis}) ÷ average total assets", "ratio_to_avg",
                             [rev_id, as_now["evidence_id"], as_then["evidence_id"]], label,
                             aliases=("asset turnover", "turnover", "revenue per dollar of assets",
                                      "sales to assets"))
            out.append(turnover)
            if eq_now is not None and eq_then is not None and ni_id:
                multiplier = _fact(grid, "equity_multiplier", "equity multiplier (average assets ÷ average equity)",
                                   "returns", (float(as_now["value"]) + float(as_then["value"]))
                                   / (float(eq_now["value"]) + float(eq_then["value"])), "ratio",
                                   "average total assets ÷ average shareholders' equity", "ratio",
                                   [as_now["evidence_id"], eq_now["evidence_id"]], label,
                                   aliases=("equity multiplier", "financial leverage", "assets to equity",
                                            "balance sheet leverage"))
                # The multiplier's exact value is (A_now + A_then) ÷ (E_now + E_then); the
                # marker binds that value, computed here with four inputs.
                multiplier.op = "ratio_sums"
                multiplier.inputs = [as_now["evidence_id"], as_then["evidence_id"], eq_now["evidence_id"], eq_then["evidence_id"]]
                out.append(multiplier)
                margin = ni / rev if rev else None
                if margin is not None:
                    net_margin = _fact(grid, "net_margin_period", f"net margin ({basis})", "returns", margin, "ratio",
                                       f"net income ({basis}) ÷ revenue ({basis})", "ratio", [ni_id, rev_id], label,
                                       aliases=("net margin", "profit margin", "margin on sales"))
                    out.append(net_margin)
                    out.append(_fact(grid, "dupont_roe", "return on equity by DuPont (margin × turnover × leverage)",
                                     "returns", margin * turnover.value * multiplier.value, "ratio",
                                     "net margin × asset turnover × equity multiplier", "product3",
                                     [net_margin.evidence_id, turnover.evidence_id, multiplier.evidence_id], label,
                                     aliases=("dupont", "du pont", "margin times turnover times leverage",
                                              "decomposition of return on equity")))
        tax = index.get(("effective_tax_rate", label))
        debt = index.get(("total_debt", label))
        liquid = index.get(("cash_and_securities", label))
        if oi_id and tax is not None and eq_now is not None and debt is not None:
            invested = float(eq_now["value"]) + debt.value
            if invested > 0 and 0 <= tax.value < 1:
                out.append(_fact(grid, "roic", "return on invested capital (equity plus debt)", "returns",
                                 oi * (1 - tax.value) / invested, "ratio",
                                 f"operating income ({basis}) × (1 − effective tax rate) ÷ (shareholders' equity + total debt)",
                                 "roic", [oi_id, tax.evidence_id, eq_now["evidence_id"], debt.evidence_id],
                                 label, aliases=("return on invested capital", "roic", "return on capital",
                                                 "after-tax return on capital", "return on capital employed")))
        da_id, da, _b = flow("depreciation_amortization", label)
        if oi_id and da_id:
            ebitda = _fact(grid, "ebitda", "EBITDA (operating income plus depreciation and amortization)", "amount",
                           oi + da, "USD", f"operating income + depreciation and amortization ({basis})", "sum",
                           [oi_id, da_id], label, aliases=("ebitda", "operating income plus depreciation",
                                                           "earnings before interest, tax, depreciation and amortization"))
            out.append(ebitda)
            index[("ebitda", label)] = ebitda
            if debt is not None and ebitda.value > 0:
                out.append(_fact(grid, "debt_to_ebitda", "total debt to EBITDA", "credit", debt.value / ebitda.value,
                                 "ratio", "total debt ÷ EBITDA", "ratio", [debt.evidence_id, ebitda.evidence_id], label,
                                 aliases=("debt to ebitda", "debt/ebitda", "gross leverage", "times ebitda",
                                          "turns of ebitda", "years of ebitda")))
                net_debt = index.get(("net_debt", label))
                if net_debt is not None:
                    out.append(_fact(grid, "net_debt_to_ebitda", "net debt to EBITDA", "credit",
                                     net_debt.value / ebitda.value, "ratio", "net debt ÷ EBITDA", "ratio",
                                     [net_debt.evidence_id, ebitda.evidence_id], label,
                                     aliases=("net debt to ebitda", "net debt/ebitda", "net leverage",
                                              "times ebitda", "turns of ebitda")))
        int_id, interest, _b = flow("interest_expense", label)
        if oi_id and int_id and interest and interest > 0:
            out.append(_fact(grid, "interest_coverage", "interest coverage (operating income ÷ interest expense)",
                             "credit", oi / interest, "ratio", f"operating income ({basis}) ÷ interest expense ({basis})",
                             "ratio", [oi_id, int_id], label,
                             aliases=("interest coverage", "times interest earned", "covers interest",
                                      "interest cover", "times its interest expense", "times interest expense")))
        capex_id, capex, _b = flow("capex", label)
        if capex_id and da_id and da:
            out.append(_fact(grid, "reinvestment_rate", "reinvestment rate (capital expenditures ÷ depreciation)",
                             "allocation", capex / da, "ratio",
                             f"capital expenditures ÷ depreciation and amortization ({basis})", "ratio",
                             [capex_id, da_id], label,
                             aliases=("reinvestment rate", "capex to depreciation", "capex relative to depreciation",
                                      "times depreciation", "replacing its assets", "reinvesting")))
        ocf_id, ocf, _b = flow("operating_cash_flow", label)
        if capex_id and ocf_id and ocf:
            out.append(_fact(grid, "capex_to_ocf", "capital expenditures as a share of operating cash flow",
                             "allocation", capex / ocf, "ratio",
                             f"capital expenditures ÷ operating cash flow ({basis})", "ratio", [capex_id, ocf_id],
                             label, aliases=("capex as a share of operating cash flow", "capex to operating cash flow",
                                             "of operating cash flow went to capex", "reinvested share",
                                             "share of operating cash flow reinvested")))
        fcf = index.get(("free_cash_flow_ttm" if label in grid.quarters else "free_cash_flow", label))
        div_id, dividends, _b = flow("dividends_paid", label)
        if fcf is not None and div_id and dividends and dividends > 0:
            out.append(_fact(grid, "dividend_coverage", "dividend coverage (free cash flow ÷ dividends paid)",
                             "allocation", fcf.value / dividends, "ratio",
                             f"free cash flow ÷ dividends paid ({basis})", "ratio", [fcf.evidence_id, div_id], label,
                             aliases=("dividend coverage", "covers the dividend", "covers its dividend",
                                      "times the dividend", "times dividends", "dividend cover")))
        # Banks and brokers: the efficiency ratio and the credit-loss burden.
        nie_id, nie = None, None
        cell = grid.cell("noninterest_expense", label)
        if cell is not None:
            nie_id, nie = cell["evidence_id"], float(cell["value"])
        if nie_id and rev_id and rev:
            out.append(_fact(grid, "efficiency_ratio", "efficiency ratio (non-interest expense ÷ net revenues)",
                             "expense_ratio", nie / rev, "ratio", f"non-interest expense ÷ revenue ({basis})", "ratio",
                             [nie_id, rev_id], label, aliases=("efficiency ratio", "cost to income", "cost-to-income",
                                                              "expense ratio", "non-interest expense as a share of revenue")))
        prov = grid.cell("provision_for_credit_losses", label) or grid.cell("provision_credit_losses", label)
        if prov is not None and rev_id and rev:
            out.append(_fact(grid, "provision_to_revenue", "provision for credit losses as a share of revenue",
                             "expense_ratio", float(prov["value"]) / rev, "ratio",
                             f"provision for credit losses ÷ revenue ({basis})", "ratio", [prov["evidence_id"], rev_id],
                             label, aliases=("provision for credit losses as a share of revenue", "credit-loss provision",
                                             "provision relative to revenue", "provision ratio")))
    return out


def conversion_and_liquidity_facts(grid: _Grid) -> list[DerivedFact]:
    out = _ratio_facts(grid, "cash_conversion", "cash conversion", "conversion",
                       "operating_cash_flow", "net_income",
                       ("cash conversion", "operating cash flow relative to net income",
                        "operating cash flow as a share of net income",
                        "operating cash flow to net income", "cash conversion ratio",
                        "operating cash flow as a multiple of net income", "times net income",
                        "times its net income", "of net income", "of reported net income",
                        "converted into cash", "converts into cash"))
    out += _ratio_facts(grid, "current_ratio", "current ratio", "liquidity",
                        "total_current_assets", "total_current_liabilities",
                        ("current ratio", "current assets relative to current liabilities",
                         "current assets to current liabilities", "times current liabilities",
                         "times its current liabilities", "current assets cover",
                         "covers current liabilities", "cover current liabilities"))
    return out


def _by_key(facts: list[DerivedFact]) -> dict[tuple[str, str], DerivedFact]:
    return {(fact.key, fact.period_label): fact for fact in facts}


def change_facts(grid: _Grid, facts: list[DerivedFact]) -> list[DerivedFact]:
    """Margin moves in percentage points against the year-ago period, and
    growth acceleration against the prior quarter."""
    out: list[DerivedFact] = []
    index = _by_key(facts)
    for key, label, _line, aliases in MARGINS + tuple(
            (k, l, ln, a) for k, l, ln, a in EXPENSE_RATIOS):
        for period_label in grid.quarters + grid.years:
            now = index.get((key, period_label))
            base = year_ago_label(period_label)
            then = index.get((key, base)) if base else None
            if now is None or then is None:
                continue
            out.append(_fact(grid, f"{key}_change", f"{label} change, year over year", "change",
                             (now.value - then.value) * 100, "pp",
                             f"({label} {period_label} − {label} {base}) × 100", "pp_change",
                             [now.evidence_id, then.evidence_id], period_label,
                             line=now.line, aliases=aliases))
    # Growth gaps: the arithmetic behind operating leverage (gross profit
    # or operating income outgrowing revenue), cost discipline (operating
    # expenses versus revenue), and the buyback effect (EPS versus net
    # income). Positive means the first line grew faster.
    for key, first, second, aliases in GROWTH_GAPS:
        first_item, second_item = line_item(first), line_item(second)
        for period_label in grid.quarters + grid.years:
            now = index.get((f"{first}_yoy", period_label))
            base = index.get((f"{second}_yoy", period_label))
            if now is None or base is None:
                continue
            out.append(_fact(grid, key,
                             f"{first_item.label} growth minus {second_item.label.lower()} growth, "
                             f"year over year", "change", (now.value - base.value) * 100, "pp",
                             f"({first_item.label} growth {period_label} − {second_item.label} growth "
                             f"{period_label}) × 100", "pp_change", [now.evidence_id, base.evidence_id],
                             period_label, line=first,
                             aliases=first_item.aliases + aliases))
    for line in ("revenue", "net_income", "operating_income", "eps_diluted"):
        item = line_item(line)
        for period_label in grid.quarters:
            prior = prior_quarter_label(period_label)
            now = index.get((f"{line}_yoy", period_label))
            then = index.get((f"{line}_yoy", prior)) if prior else None
            if now is None or then is None:
                continue
            out.append(_fact(grid, f"{line}_acceleration",
                             f"{item.label} growth acceleration versus the prior quarter", "change",
                             (now.value - then.value) * 100, "pp",
                             f"({item.label} growth {period_label} − {item.label} growth {prior}) × 100",
                             "pp_change", [now.evidence_id, then.evidence_id], period_label,
                             line=line, aliases=item.aliases + ("acceleration", "deceleration")))
    return out


def streak_and_inflection_facts(grid: _Grid, facts: list[DerivedFact]) -> list[DerivedFact]:
    out: list[DerivedFact] = []
    index = _by_key(facts)
    if not grid.quarters:
        return out
    latest = grid.quarters[-1]
    for line in ("revenue", "net_income", "eps_diluted", "operating_income"):
        item = line_item(line)
        growths = [(label, index.get((f"{line}_yoy", label))) for label in grid.quarters]
        growths = [(label, fact) for label, fact in growths if fact is not None]
        if not growths:
            continue
        direction = growths[-1][1].value >= 0
        streak: list[DerivedFact] = []
        for label, fact in reversed(growths):
            if (fact.value >= 0) != direction:
                break
            streak.append(fact)
        if len(streak) >= 2:
            word = "growth" if direction else "decline"
            out.append(_fact(grid, f"{line}_streak",
                             f"consecutive quarters of year-over-year {item.label.lower()} {word}",
                             "streak", float(len(streak)), "periods",
                             f"count of consecutive quarters through {latest} with "
                             f"year-over-year {word}", "count",
                             [fact.evidence_id for fact in streak], latest,
                             line=line, aliases=item.aliases + ("consecutive", "streak", "straight")))
        inflection = None
        for (_prev_label, prev), (label, fact) in zip(growths, growths[1:]):
            if (prev.value >= 0) != (fact.value >= 0):
                inflection = (label, fact, prev)
        if inflection is None:
            continue
        label, fact, prev = inflection
        turned = "positive" if fact.value >= 0 else "negative"
        out.append(_fact(grid, f"{line}_inflection",
                         f"{item.label} growth turned {turned}", "inflection", fact.value, "ratio",
                         f"year-over-year {item.label.lower()} growth in {label}, the quarter its "
                         f"sign changed", "first", [fact.evidence_id, prev.evidence_id], label,
                         line=line, aliases=item.aliases + ("turned", "inflection", "swung",
                                                             "returned to", "flipped")))
    return out


def seasonality_facts(grid: _Grid) -> list[DerivedFact]:
    """Each fiscal quarter's share of the latest fiscal year whose four
    quarters are all in the columns."""
    out: list[DerivedFact] = []
    years = sorted({parse_label(label)[0] for label in grid.quarters}, reverse=True)
    for year in years:
        labels = [f"Q{q} {year}" for q in (1, 2, 3, 4)]
        cells = [grid.cell("revenue", label) for label in labels]
        if any(cell is None for cell in cells):
            continue
        total = sum(float(cell["value"]) for cell in cells)
        if not total:
            continue
        for label, cell in zip(labels, cells):
            out.append(_fact(grid, "revenue_quarter_share",
                             f"share of fiscal {year} revenue earned in {label}", "seasonality",
                             float(cell["value"]) / total, "ratio",
                             f"revenue {label} ÷ (revenue Q1 + Q2 + Q3 + Q4 {year})", "share_of_sum",
                             [cell["evidence_id"]] + [c["evidence_id"] for c in cells], label,
                             line="revenue", aliases=("share of", "seasonality", "seasonal",
                                                      "of fiscal", "of the year's revenue",
                                                      "of full-year revenue", "of annual revenue")))
        break
    return out


def largest_movers(grid: _Grid, facts: list[DerivedFact], limit: int = 4) -> list[str]:
    """Evidence ids of the latest quarter's largest year-over-year moves."""
    if not grid.quarters:
        return []
    latest = grid.quarters[-1]
    candidates = [fact for fact in facts
                  if fact.key.endswith("_yoy") and fact.period_label == latest
                  and fact.line not in ("shares_diluted",)]
    candidates.sort(key=lambda fact: abs(fact.value), reverse=True)
    return [fact.evidence_id for fact in candidates[:limit]]


# ------------------------------------------------------------------- notes --

# The line whose periods are each statement's columns (fa/statements.py).
_SPINE_LINES = {item.statement: item.key for item in LINE_ITEMS if item.spine}
# More days than one fiscal quarter (13 or 14 weeks) between the income
# statement's latest column and the balance sheet's.
_TRUNCATION_DAYS = 100


def _iso_date(value: Any) -> date | None:
    """An exact YYYY-MM-DD string as a date; None for anything else."""
    if not isinstance(value, str):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.isoformat() == value else None


def _latest_column(table: dict) -> date | None:
    ends = [_iso_date(period.get("end")) for period in table["periods"]]
    return max((end for end in ends if end is not None), default=None)


def _unshown_note(table: dict, statement: str, unshown: list[str]) -> str | None:
    """Why lines the filer reports are missing from a statement: its spine has
    no column for the periods they are filed for. None when every untagged
    line is untagged in the facts read."""
    if not unshown:
        return None
    name = table["label"].lower()
    spine = line_item(_SPINE_LINES[statement]).label.lower()
    lines = ", ".join(unshown)
    if not table["periods"]:
        return (f"The {name} has no columns: the catalog finds no quarterly or annual {spine} "
                "figure under a concept it recognises in the periods read. These lines are filed "
                f"but not shown, and figures derived from them are not computed: {lines}.")
    latest = _latest_column(table)
    when = f" ({latest.isoformat()})" if latest else ""
    return (f"Filed for periods after the {name}'s latest column{when} but not shown, because "
            f"the catalog finds no quarterly or annual {spine} figure for those periods: {lines}.")


def _truncation_note(tables: dict[str, dict]) -> str | None:
    """The income statement's columns stop more than a quarter before the
    balance sheet's: later income periods are missing, not unreported."""
    income, balance = tables.get("income"), tables.get("balance")
    if not income or not balance:
        return None
    income_end, balance_end = _latest_column(income), _latest_column(balance)
    if income_end is None or balance_end is None:
        return None
    if (balance_end - income_end).days <= _TRUNCATION_DAYS:
        return None
    name = income["label"].lower()
    spine = line_item(_SPINE_LINES["income"]).label.lower()
    end = income_end.isoformat()
    note = (f"The {name}'s latest column ends {end} but the {balance['label'].lower()}'s ends "
            f"{balance_end.isoformat()}: the catalog finds no quarterly or annual {spine} figure "
            f"after {end}, so later {name} periods are not shown.")
    axis = _axis_statement(tables)
    if axis == "income":
        return note + f" Derived figures follow the {name}'s columns and do not extend past {end}."
    return note + (f" Derived figures use the {tables[axis]['label'].lower()}'s columns, so no "
                   f"{name} figure is derived after {end}.")


def data_notes(tables: dict[str, dict]) -> list[str]:
    notes: list[str] = []
    derived_annual: list[str] = []
    derived_ytd: list[str] = []
    not_tagged: list[str] = []
    coverage: list[str] = []
    for statement in STATEMENTS:
        table = tables.get(statement)
        if not table:
            continue
        flags = table["flags"]
        tagged_lines = [line["key"] for line in table["lines"] if line["tagged"]]
        for source, bucket in (("annual", derived_annual), ("year_to_date", derived_ytd)):
            entries = [entry for entry in flags["derived_quarters"] if entry.get("from") == source]
            if not entries:
                continue
            lines = sorted({entry["line"] for entry in entries})
            periods = {entry["period"] for entry in entries}
            labels = [p["label"] for p in table["periods"] if p["key"] in periods]
            if tagged_lines and len(lines) >= 0.7 * len(tagged_lines):
                which = f"every {table['label'].lower()} line"
            else:
                which = (f"{table['label'].lower()}: "
                         + ", ".join(line_item(line).label.lower() for line in lines))
            bucket.append(f"{which} for {', '.join(labels)}")
        # A line the filer reports for periods the columns do not reach is not
        # "not tagged"; it gets its own note naming why it is not shown.
        filed = flags.get("filed_after_columns") or []
        not_tagged.extend(line_item(line).label.lower() for line in flags["not_tagged"]
                          if not line_item(line).optional and line not in filed)
        unshown = sorted({line_item(line).label.lower() for line in filed
                          if not line_item(line).optional})
        note = _unshown_note(table, statement, unshown)
        if note:
            coverage.append(note)
        for entry in flags["missing_quarters"]:
            labels = [p["label"] for p in table["periods"] if p["key"] in entry["periods"]]
            notes.append(f"{line_item(entry['line']).label} is not tagged for "
                         f"{', '.join(labels)}.")
        # A fourth quarter withheld because its year was restated after its
        # quarters (facts.restated_after_quarters) is filed, not untagged; the
        # statement builder wrote its note.
        notes.extend(entry["note"] for entry in flags.get("withheld_quarters") or [])
        for entry in flags["restatements"]:
            label = next((p["label"] for p in table["periods"] if p["key"] == entry["period"]),
                         entry["period"])
            versions = "; ".join(f"{v['value']:,.0f} filed {v['filed']}" for v in entry["values"])
            notes.append(f"{line_item(entry['line']).label} for {label} was restated in a later "
                         f"filing ({versions}); the latest filed value is used.")
        for entry in flags["unit_changes"]:
            notes.append(f"{line_item(entry['line']).label} is also tagged in "
                         f"{', '.join(entry['units'])}; only {line_item(entry['line']).unit} "
                         "values are used.")
    if derived_ytd:
        notes.insert(0, "Quarterly figures are derived from the year-to-date amounts the filer "
                        "reports (" + "; ".join(derived_ytd) + ").")
    if derived_annual:
        notes.insert(0, "Fourth-quarter figures are derived as the fiscal year minus the first "
                        "three quarters (" + "; ".join(derived_annual) + ").")
    if not_tagged:
        notes.append("Not tagged by the filer in these statements: "
                     + ", ".join(sorted(set(not_tagged))) + ".")
    truncation = _truncation_note(tables)
    if truncation:
        notes.append(truncation)
    return notes + coverage


# ------------------------------------------------------------- report card --

def _cell_summary(cell: dict | None, unit: str, label: str) -> dict | None:
    if cell is None:
        return None
    return {"value": float(cell["value"]), "unit": unit, "period_label": label,
            "evidence_id": cell.get("evidence_id")}


def headline(grid: _Grid, facts: list[DerivedFact]) -> list[dict]:
    """Latest quarter, the year-ago quarter, and the change, per headline row."""
    if not grid.quarters:
        return []
    latest = grid.quarters[-1]
    prior = year_ago_label(latest)
    if prior not in grid.periods:
        prior = grid.quarters[-2] if len(grid.quarters) > 1 else None
    index = _by_key(facts)
    rows = []
    for key, label in HEADLINE_ROWS:
        if key in _LINE_KEYS:
            unit = line_item(key).unit
            now = _cell_summary(grid.cell(key, latest), unit, latest)
            then = _cell_summary(grid.cell(key, prior), unit, prior) if prior else None
        else:
            now_fact, then_fact = index.get((key, latest)), index.get((key, prior)) if prior else None
            now = ({"value": now_fact.value, "unit": now_fact.unit, "period_label": latest,
                    "evidence_id": now_fact.evidence_id} if now_fact else None)
            then = ({"value": then_fact.value, "unit": then_fact.unit, "period_label": prior,
                     "evidence_id": then_fact.evidence_id} if then_fact else None)
        if now is None:
            continue
        change = None
        if then is not None:
            if now["unit"] == "ratio":
                change = {"value": (now["value"] - then["value"]) * 100, "unit": "pp"}
            elif then["value"]:
                change = {"value": (now["value"] - then["value"]) / abs(then["value"]), "unit": "ratio"}
        rows.append({"key": key, "label": label, "latest": now, "prior": then, "change": change})
    return rows


def series(grid: _Grid, facts: list[DerivedFact]) -> dict[str, dict]:
    """Quarterly values per chart, in column order, None where untagged."""
    index = _by_key(facts)
    charts: dict[str, dict] = {}
    for chart, keys in SERIES_LINES.items():
        lines = []
        for key in keys:
            if key in _LINE_KEYS:
                values = [grid.value(key, label) for label in grid.quarters]
                unit, label = line_item(key).unit, line_item(key).label
            else:
                found = [index.get((key, label)) for label in grid.quarters]
                values = [fact.value if fact else None for fact in found]
                unit = next((fact.unit for fact in found if fact), "ratio")
                label = next((fact.label for fact in found if fact), key.replace("_", " "))
            if any(value is not None for value in values):
                lines.append({"key": key, "label": label, "unit": unit, "values": values})
        if lines:
            charts[chart] = {"periods": list(grid.quarters), "lines": lines}
    return charts


# --------------------------------------------------------------- entrypoint --

def bridge_facts(grid: _Grid, index: dict[tuple[str, str], DerivedFact], line: str,
                 earlier: str, later: str) -> list[DerivedFact]:
    """The change in `line` between two periods and each component's
    contribution to it, as recomputable facts, with the residual the
    components leave unexplained. Components come from fa.bridge."""
    from fa import bridge as bridges
    spec = bridges.BRIDGES.get(line)
    if spec is None:
        return []

    def lookup(key: str, label: str):
        fact = index.get((key, label))
        if fact is not None:
            return fact.evidence_id, fact.value
        cell = grid.cell(key, label)
        if cell is not None:
            return cell["evidence_id"], float(cell["value"])
        return None, None

    out: list[DerivedFact] = []
    later_id, later_value = lookup(line, later)
    earlier_id, earlier_value = lookup(line, earlier)
    if later_id is None or earlier_id is None:
        return out
    label_text = bridges.component_label(line).lower() if line in _LINE_KEYS else line.replace("_", " ")
    change = _fact(grid, f"{line}_change", f"change in {label_text}, {earlier} to {later}", "bridge",
                   later_value - earlier_value, "USD", f"{label_text} {later} − {label_text} {earlier}",
                   "diff", [later_id, earlier_id], later, line=line if line in _LINE_KEYS else None,
                   aliases=(label_text, "change", "fell", "rose", "dropped", "declined", "increased",
                            "decreased", "swing", "moved", "the drop", "the decline", "the increase"),
                   params={"from": earlier})
    out.append(change)
    components: list[DerivedFact] = []
    for key, sign in spec["components"]:
        a_id, a_value = lookup(key, later)
        b_id, b_value = lookup(key, earlier)
        if a_id is None or b_id is None:
            continue
        name = bridges.component_label(key).lower() if key in _LINE_KEYS else key.replace("_", " ")
        item_aliases = tuple(line_item(key).aliases) if key in _LINE_KEYS else ()
        fact = _fact(grid, f"{key}_bridge", f"{name}: contribution to the change in {label_text}, "
                     f"{earlier} to {later}", "bridge", sign * (a_value - b_value), "USD",
                     f"{'+' if sign > 0 else '−'}({name} {later} − {name} {earlier})", "signed_diff",
                     [a_id, b_id], later, line=key if key in _LINE_KEYS else None,
                     aliases=item_aliases + (name, "added", "took", "swing", "contribution", "drag",
                                             "boost", "offset", "helped", "hurt", "weighed"),
                     params={"sign": sign, "from": earlier})
        components.append(fact)
    out.extend(components)
    if components:
        out.append(_fact(grid, f"{line}_bridge_other", f"other items: the part of the change in {label_text} "
                         f"the listed components do not explain, {earlier} to {later}", "bridge",
                         change.value - sum(fact.value for fact in components), "USD",
                         "change − sum of the listed components", "residual_sum",
                         [change.evidence_id] + [fact.evidence_id for fact in components], later,
                         aliases=("other items", "everything else", "the rest", "unexplained",
                                  "other movements", "remainder", "residual"),
                         params={"from": earlier}))
    return out


def period_safe_facts(grid: _Grid, candidates: list[DerivedFact]) -> tuple[list[DerivedFact], int]:
    """Withhold invalid windows and every dependent while preserving stable IDs.

    Allocation precedes this gate, as it does for earnings attribution. Skipping
    candidate creation would renumber unrelated, already-supported observations.
    """
    known = {cell['evidence_id'] for cell in grid.cells.values()}
    accepted = []
    for fact in candidates:
        if fact.valid_period and all(identifier in known for identifier in fact.inputs):
            known.add(fact.evidence_id)
            accepted.append(fact)
    return accepted, len(candidates) - len(accepted)


def attribution_safe_facts(grid: _Grid, candidates: list[DerivedFact]) -> tuple[list[DerivedFact], int]:
    """Validate the complete dependency graph before exposing any analytics.

    Invalid earnings growth cannot survive through acceleration, inflections,
    EPS comparisons or a later cash ratio. Other independent facts stay useful.
    """
    cells = {cell['evidence_id']: (line, cell) for (line, _), cell in grid.cells.items()}
    leaves = {identifier: {identifier} for identifier in cells}
    out = []
    for fact in candidates:
        if any(identifier not in leaves for identifier in fact.inputs):
            continue
        roots = set().union(*(leaves[identifier] for identifier in fact.inputs))
        earning_rows = [cell for identifier in roots for line, cell in [cells[identifier]] if line == 'net_income']
        scope = None
        if earning_rows:
            if not earnings.compatible_earnings(earning_rows):
                continue
            scope = earnings.source_earnings_scope(earning_rows[0])
            if fact.key in ('roe', 'dupont_roe'):
                equity = [cell for identifier in roots for line, cell in [cells[identifier]] if line == 'stockholders_equity']
                if not equity or any(earnings.equity_scope(cell) != scope for cell in equity):
                    continue
            if fact.line == 'net_income' and fact.kind in ('amount', 'growth', 'change', 'streak', 'inflection'):
                fact.earnings_scope, fact.earnings_scope_basis = scope, 'same_scope_inputs'
                fact.label = re.sub(r'(?i)\bnet income\b', earnings.LABELS[scope], fact.label)
                fact.formula = re.sub(r'(?i)\bnet income\b', earnings.LABELS[scope], fact.formula)
            if fact.key in ('cash_conversion', 'net_margin', 'net_margin_period', 'roe', 'dupont_roe'):
                role = 'denominator' if fact.key == 'cash_conversion' else 'numerator'
                fact.earnings_context = earnings.ratio_context(scope, role, cash_conversion=fact.key == 'cash_conversion')
                fact.note = fact.earnings_context['note']
                fact.formula = re.sub(r'(?i)\bnet income\b', earnings.LABELS[scope], fact.formula)
            elif not fact.earnings_scope:
                fact.note = (fact.note + ' ' if fact.note else '') + f'The earnings inputs use {earnings.LABELS[scope]}; no common-stockholder earnings numerator is inferred.'
        leaves[fact.evidence_id] = roots
        out.append(fact)
    return out, len(candidates) - len(out)


@dispatch("analytics.analyze")
def analyze(tables: dict[str, dict], start: int = 1,
            change: tuple[str, str, str] | None = None, review: bool = False) -> Analysis:
    """Every derived fact for the built statements, numbered D{start}...,
    plus notes, movers, headline rows, and chart series. `change` names a
    line and two period labels whose bridge facts are added last; `review`
    adds the analytical review's tie-outs, indicators, and screens."""
    grid = _Grid(tables, start)
    facts: list[DerivedFact] = []
    facts += growth_facts(grid)
    facts += margin_facts(grid)
    facts += expense_ratio_facts(grid)
    facts += tax_rate_facts(grid)
    amounts, index = _amount_facts(grid)
    facts += amounts
    ttm, ttm_index = ttm_facts(grid)
    facts += ttm
    index.update(ttm_index)
    facts += _dependent_ratio_facts(grid, index)
    index.update(_by_key(facts))
    facts += returns_and_credit_facts(grid, index)
    facts += conversion_and_liquidity_facts(grid)
    facts += change_facts(grid, facts)
    facts += streak_and_inflection_facts(grid, facts)
    facts += seasonality_facts(grid)
    if change is not None:
        line, earlier, later = change
        full_index = dict(index)
        full_index.update(_by_key(facts))
        facts += bridge_facts(grid, full_index, line, earlier, later)
    if review:
        from fa import review as reviews
        full_index = dict(index)
        full_index.update(_by_key(facts))
        facts += reviews.review_facts(grid, full_index)
    facts, unavailable_period_count = period_safe_facts(grid, facts)
    facts, unavailable_scope_count = attribution_safe_facts(grid, facts)
    # Ids are assigned at creation, so a derived fact built on another
    # derived fact always references an id that already exists.
    return Analysis(
        derived=[fact.to_dict() for fact in facts],
        notes=data_notes(grid.tables) + grid.reconciliation_notes + ([f'{unavailable_period_count} dependent calculations are unavailable because a complete, consecutive trailing currency-flow window, compatible earnings attribution or matching equity dates could not be established' + (', or a fiscal-year trailing sum does not reconcile to the filed year' if grid.reconciliation_notes else '') + '.'] if unavailable_period_count else []) + ([f'{unavailable_scope_count} dependent calculations are unavailable because complete, compatible earnings attribution or required source inputs could not be established.'] if unavailable_scope_count else []),
        movers=largest_movers(grid, facts),
        headline=headline(grid, facts),
        series=series(grid, facts),
    )

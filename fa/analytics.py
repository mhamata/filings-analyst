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

The data-quality flags the builder computed become plain-language notes the
report must carry. Headline rows and chart series for the report card are
built here too, from the same cells, so the prompt, the verifier, and the
UI read one source.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable

from fa.statements import LINE_ITEMS, STATEMENTS, line_item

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
}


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

    def to_dict(self) -> dict:
        return {
            "evidence_id": self.evidence_id, "key": self.key, "label": self.label,
            "kind": self.kind, "value": self.value, "unit": self.unit,
            "formula": self.formula, "op": self.op, "inputs": list(self.inputs),
            "period_key": self.period_key, "end": self.end, "start": self.start,
            "period_label": self.period_label, "line": self.line, "note": self.note,
            "aliases": list(self.aliases), "params": dict(self.params), "derived": True,
        }


@dataclass
class Analysis:
    derived: list[dict]
    notes: list[str]
    movers: list[str]
    headline: list[dict]
    series: dict[str, dict]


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

def parse_label(label: str) -> tuple[int, int | None] | None:
    """"Q3 2026" -> (2026, 3); "FY2025" -> (2025, None)."""
    match = _LABEL_RE.match(label or "")
    if not match:
        return None
    if match.group("fy"):
        return int(match.group("fy")), None
    return int(match.group("qy")), int(match.group("q"))


def year_ago_label(label: str) -> str | None:
    parsed = parse_label(label)
    if not parsed:
        return None
    year, quarter = parsed
    return f"FY{year - 1}" if quarter is None else f"Q{quarter} {year - 1}"


def prior_quarter_label(label: str) -> str | None:
    parsed = parse_label(label)
    if not parsed or parsed[1] is None:
        return None
    year, quarter = parsed
    return f"Q{quarter - 1} {year}" if quarter > 1 else f"Q4 {year - 1}"


class _Grid:
    """Cells across every built statement, addressed by line and period label."""

    def __init__(self, tables: dict[str, dict], start: int = 1):
        self.tables = tables
        self.counter = start
        self.cells: dict[tuple[str, str], dict] = {}
        self.periods: dict[str, dict] = {}     # label -> period dict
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
        # columns when it was built, else the first statement's. A line from
        # another statement is read at the same labels.
        primary = next((tables[s] for s in STATEMENTS if tables.get(s)), None)
        labels = [p["label"] for p in (primary or {}).get("periods", [])]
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
          aliases: tuple[str, ...] = (), params: dict | None = None) -> DerivedFact:
    period = grid.period(period_label)
    return DerivedFact(key=key, label=label, kind=kind, value=value, unit=unit,
                       formula=formula, op=op, inputs=list(inputs),
                       period_key=period["key"], end=period["end"], start=period.get("start"),
                       period_label=period_label, line=line, note=note,
                       aliases=aliases, params=params or {}, evidence_id=grid.next_id())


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
        if top is None or bottom is None or not float(bottom["value"]):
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
                                  "returned to shareholders"))
            out.append(fact)
            index[("capital_returned", period_label)] = fact
        cash, securities = grid.cell("cash", period_label), grid.cell("marketable_securities", period_label)
        if cash is not None and securities is not None:
            fact = _fact(grid, "cash_and_securities", "cash and marketable securities", "amount",
                         float(cash["value"]) + float(securities["value"]), "USD",
                         "cash and cash equivalents + marketable securities (current)", "sum",
                         [cash["evidence_id"], securities["evidence_id"]], period_label,
                         aliases=("cash and marketable securities", "cash and securities",
                                  "cash plus marketable securities", "cash and investments",
                                  "cash, cash equivalents and marketable securities",
                                  "cash and equivalents plus marketable securities",
                                  "liquid funds", "liquidity balances", "cash and short-term investments"))
            out.append(fact)
            index[("cash_and_securities", period_label)] = fact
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
                         aliases=("total debt", "debt", "total borrowings", "gross debt"))
            out.append(fact)
            index[("total_debt", period_label)] = fact
    return out, index


def _dependent_ratio_facts(grid: _Grid, index: dict[tuple[str, str], DerivedFact]
                           ) -> list[DerivedFact]:
    """Ratios whose numerator or denominator is itself a derived amount."""
    out: list[DerivedFact] = []
    for period_label in grid.quarters + grid.years:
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


def conversion_and_liquidity_facts(grid: _Grid) -> list[DerivedFact]:
    out = _ratio_facts(grid, "cash_conversion", "cash conversion", "conversion",
                       "operating_cash_flow", "net_income",
                       ("cash conversion", "operating cash flow relative to net income",
                        "operating cash flow as a share of net income",
                        "operating cash flow to net income", "cash conversion ratio",
                        "operating cash flow as a multiple of net income"))
    out += _ratio_facts(grid, "current_ratio", "current ratio", "liquidity",
                        "total_current_assets", "total_current_liabilities",
                        ("current ratio", "current assets relative to current liabilities",
                         "current assets to current liabilities"))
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

def data_notes(tables: dict[str, dict]) -> list[str]:
    notes: list[str] = []
    derived_annual: list[str] = []
    derived_ytd: list[str] = []
    not_tagged: list[str] = []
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
        not_tagged.extend(line_item(line).label.lower() for line in flags["not_tagged"]
                          if not line_item(line).optional)
        for entry in flags["missing_quarters"]:
            labels = [p["label"] for p in table["periods"] if p["key"] in entry["periods"]]
            notes.append(f"{line_item(entry['line']).label} is not tagged for "
                         f"{', '.join(labels)}.")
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
    return notes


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

def analyze(tables: dict[str, dict], start: int = 1) -> Analysis:
    """Every derived fact for the built statements, numbered D{start}...,
    plus notes, movers, headline rows, and chart series."""
    grid = _Grid(tables, start)
    facts: list[DerivedFact] = []
    facts += growth_facts(grid)
    facts += margin_facts(grid)
    facts += expense_ratio_facts(grid)
    facts += tax_rate_facts(grid)
    amounts, index = _amount_facts(grid)
    facts += amounts
    facts += _dependent_ratio_facts(grid, index)
    facts += conversion_and_liquidity_facts(grid)
    facts += change_facts(grid, facts)
    facts += streak_and_inflection_facts(grid, facts)
    facts += seasonality_facts(grid)
    # Ids are assigned at creation, so a derived fact built on another
    # derived fact always references an id that already exists.
    return Analysis(
        derived=[fact.to_dict() for fact in facts],
        notes=data_notes(grid.tables),
        movers=largest_movers(grid, facts),
        headline=headline(grid, facts),
        series=series(grid, facts),
    )

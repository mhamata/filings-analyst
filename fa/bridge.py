"""Change bridges: why a line moved between two periods, as checked facts.

"Why did operating cash flow drop from $3.5 billion to $720 million?" is not
a report question; it asks for one line's change decomposed into the lines
that make it up, plus management's account of the period. This module holds
the pure pieces: which component lines bridge which line and with what sign,
how the two periods are read from the question (the figures the user quotes
are matched against the statement's own cells, so "3.5B" and "720 Mill"
name Q2 2025 and Q2 2026 without a date), and the plain words for each
component's swing. The derived facts themselves are created by
`fa.analytics.analyze(..., change=...)` so they carry D ids and recompute.
"""
from __future__ import annotations

import re

from fa import analytics
from fa.statements import LINE_ITEMS, LINE_ITEMS_BY_KEY, items_for

# line -> components as (component key, sign of its contribution to the line).
# Reconciliation components are read from the catalog's bridge roles.
_RECONCILIATION = [("net_income", 1)] + [
    (item.key, 1 if item.bridge in ("addback", "liability_change") else -1)
    for item in items_for("cash_flow") if item.bridge]
BRIDGES: dict[str, dict] = {
    "operating_cash_flow": {"components": _RECONCILIATION,
                            "topics": ("operating activities", "cash provided by operating",
                                       "working capital", "receivables", "payables", "segregated",
                                       "securities borrowed", "securities loaned", "customer",
                                       "timing", "net income")},
    "net_income": {"components": [("revenue", 1), ("cost_of_revenue", -1), ("total_operating_expenses", -1),
                                  ("nonoperating_income", 1), ("income_tax", -1)],
                   "topics": ("net income", "revenue", "expenses", "tax rate", "provision for income taxes",
                              "other income", "margin")},
    "operating_income": {"components": [("revenue", 1), ("cost_of_revenue", -1),
                                        ("total_operating_expenses", -1)],
                         "topics": ("operating income", "operating expenses", "revenue", "cost of",
                                    "margin", "headcount")},
    "gross_profit": {"components": [("revenue", 1), ("cost_of_revenue", -1)],
                     "topics": ("gross margin", "cost of sales", "mix", "pricing", "revenue")},
    "free_cash_flow": {"components": [("operating_cash_flow", 1), ("capex", -1)],
                       "topics": ("operating activities", "capital expenditures", "purchases of property",
                                  "investment", "free cash flow")},
    "stockholders_equity": {"components": [("net_income", 1), ("share_repurchases", -1), ("dividends_paid", -1)],
                            "topics": ("repurchase", "dividend", "equity", "buyback")},
}
# Ratios and derived amounts the user may name resolve to a bridgeable line.
_ALIASES_TO_LINE = {"free_cash_flow": "free_cash_flow", "ocf": "operating_cash_flow",
                    "gross_margin": "gross_profit", "operating_margin": "operating_income",
                    "net_margin": "net_income"}

_AMOUNT_RE = re.compile(
    r"(?<![\w.])\$?\s*(?P<number>\d{1,3}(?:,\d{3})*(?:\.\d+)?|\d+(?:\.\d+)?)\s*"
    r"(?P<scale>trillion|tn|billion|bn|b|million|mm|mil|mill|m|thousand|k)\b", re.IGNORECASE)
_SCALES = {"trillion": 1e12, "tn": 1e12, "billion": 1e9, "bn": 1e9, "b": 1e9, "million": 1e6,
           "mm": 1e6, "mil": 1e6, "mill": 1e6, "m": 1e6, "thousand": 1e3, "k": 1e3}
_CHANGE_WORDS_RE = re.compile(
    r"\b(?:drop(?:ped|s)?|fell|fall(?:en|s)?|declin\w*|decreas\w*|down|lower|rose|rise|risen|"
    r"increas\w*|jump\w*|surg\w*|grew|grow\w*|shrank|shrink\w*|swing\w*|swung|chang\w*|mov\w*|"
    r"widen\w*|narrow\w*|expand\w*|contract\w*|compress\w*|improv\w*|deteriorat\w*|erod\w*|"
    r"climb\w*|slipp?\w*|soften\w*|strengthen\w*|weaken\w*|recover\w*|rebound\w*|collaps\w*|"
    r"went\s+from|from\s+\S+\s+to)\b", re.IGNORECASE)


def bridgeable_line(focus_metrics: list[str]) -> str | None:
    """The first metric the user named that a bridge explains."""
    for key in focus_metrics or []:
        line = _ALIASES_TO_LINE.get(key, key)
        if line in BRIDGES:
            return line
    return None


def amounts_in(question: str) -> list[float]:
    values: list[float] = []
    for match in _AMOUNT_RE.finditer(question or ""):
        number = float(match.group("number").replace(",", ""))
        values.append(number * _SCALES[match.group("scale").lower()])
    return values


def is_change_question(question: str) -> bool:
    return bool(_CHANGE_WORDS_RE.search(question or ""))


def _value_of(grid: analytics._Grid, line: str, label: str, derived_index: dict | None) -> float | None:
    if derived_index is not None and (line, label) in derived_index:
        return float(derived_index[(line, label)]["value"])
    return grid.value(line, label)


def change_periods(question: str, grid: analytics._Grid, line: str,
                   derived_index: dict | None = None) -> tuple[str, str]:
    """The two periods a change question compares, oldest first. Figures
    quoted in the question are matched against the line's own cells (within
    2 percent); else explicit quarter or year labels; else the latest
    quarter against a year earlier; else the last two fiscal years."""
    labels = list(grid.quarters) + list(grid.years)
    quoted = amounts_in(question)
    matched: list[str] = []
    for amount in quoted:
        for label in labels:
            value = _value_of(grid, line, label, derived_index)
            if value is None or label in matched:
                continue
            if abs(abs(value) - amount) <= 0.02 * max(abs(value), 1.0):
                matched.append(label)
                break
    if len(matched) >= 2:
        ordered = sorted(matched[:2], key=lambda l: (analytics.parse_label(l)[0], analytics.parse_label(l)[1] or 0))
        return ordered[0], ordered[1]
    explicit = [f"Q{q} {y}" for y, q in sorted(set(re.findall(r"\bQ([1-4])\s*-?\s*(20\d{2})\b", question or "", re.IGNORECASE)) and
                {(int(y), int(q)) for q, y in re.findall(r"\bQ([1-4])\s*-?\s*(20\d{2})\b", question or "", re.IGNORECASE)})]
    explicit = [l for l in explicit if l in grid.periods]
    if len(explicit) >= 2:
        return explicit[0], explicit[1]
    years = sorted({int(y) for y in re.findall(r"\b(20\d{2})\b", question or "")})
    fy = [f"FY{y}" for y in years if f"FY{y}" in grid.periods]
    if len(fy) >= 2:
        return fy[0], fy[1]
    if len(matched) == 1 and grid.quarters:
        # One quoted figure fixes one period; compare it with a year earlier.
        later = matched[0]
        earlier = analytics.year_ago_label(later)
        if earlier in grid.periods:
            return earlier, later
    if grid.quarters:
        latest = grid.quarters[-1]
        earlier = analytics.year_ago_label(latest)
        if earlier in grid.periods:
            return earlier, latest
        if len(grid.quarters) >= 2:
            return grid.quarters[-2], latest
    if len(grid.years) >= 2:
        return grid.years[-2], grid.years[-1]
    raise ValueError("no two periods to compare")


def component_label(key: str) -> str:
    item = LINE_ITEMS_BY_KEY.get(key)
    return item.label if item else key.replace("_", " ")


def swing_words(delta: float, sign: int) -> str:
    """How a component's swing reads: a positive delta of a positive
    component adds to the line; a negative one takes from it."""
    return "added" if delta >= 0 else "took"

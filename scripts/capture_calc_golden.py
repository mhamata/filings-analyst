#!/usr/bin/env python3
"""Capture exact reference outputs (fa-golden-v1) for the Python calculation core.

Every verified Python calculation gets a committed, exact reference output in
tests/golden/calc/<group>.json, so neither a Python change nor the Rust port
(rust/fa-core) can silently change a number. The format is defined in
docs/rust/PHASE1-SPEC.md ("Golden format"); docs/rust/GOLDEN-CAPTURE.md lists
the groups, their inputs and the one format extension used here ("$ref").

Usage (from the repository root):

    python scripts/capture_calc_golden.py              # rewrite every group
    python scripts/capture_calc_golden.py --check      # exit 1 naming each group that differs
    python scripts/capture_calc_golden.py --groups fiscal,labels
    python scripts/capture_calc_golden.py --corpus     # re-read the local corpus copy (read-only)
    python scripts/capture_calc_golden.py --out DIR    # write elsewhere (version comparison)

Without --corpus no database is touched: the corpus statement tables and the
bounded corpus raw-row samples are recorded inputs in the committed golden
files, and every result is recomputed from them.

How a case is produced: the arguments are built as Python objects, encoded to
JSON, decoded again and passed to the function, so the stored result is what
anyone replaying the JSON gets. The same call is also made with the original
Python objects; a disagreement aborts the capture because the JSON encoding
would have lost information.
"""
from __future__ import annotations

import argparse
import calendar
from collections import Counter
from collections.abc import Callable, Iterable
import copy
import dataclasses
from datetime import date, datetime, timedelta
from decimal import Decimal
import fnmatch
import json
import math
import os
from pathlib import Path
import platform
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from api.services import financial_values  # noqa: E402
from fa import (analytics, demo_data, demo_financials, earnings, facts, fiscal,  # noqa: E402
                fiscal_identity, statements, valuation)

SCHEMA = "fa-golden-v1"
GENERATED_BY = "scripts/capture_calc_golden.py"
GOLDEN_DIR = ROOT / "tests" / "golden" / "calc"
APPLE_FIXTURE = "tests/fixtures/apple_facts.json"
ISSUER_COVERAGE = "docs/research-benchmark/ISSUER-COVERAGE-2026-09-08.json"
ANALYSIS_FIXTURES = "eval/analysis_fixtures.jsonl"
# The 20 benchmark issuers (spec "Golden inputs" item 4), in coverage-file order.
CORPUS_TICKERS = ("AAPL", "AMZN", "F", "GOLD", "GOOGL", "GS", "HOOD", "META", "MSFT", "MU",
                  "NVDA", "TSLA", "LULU", "HPE", "LOW", "HD", "JNJ", "JPM", "XOM", "DHI")
# Coverage issuers pinned for statement analysis only (statements_ and analytics_
# groups, not periods_corpus): two utilities (DTE, XEL) whose revenue the
# catalog reads from its fallback concept, RegulatedAndUnregulatedOperatingRevenue
# (docs/coverage/S4.2-REPORT.md), and a consumer bank (SYF) whose income
# statement has no revenue column, so the analysis axis falls back to the
# balance sheet (docs/coverage/S4.1-REPORT.md). Two more pin docs/coverage/
# S4.7-REPORT.md: Seagate (STX), whose year ended 2025-06-27 is filed as fiscal
# 2027 and is withheld as out of sequence, and NiSource (NI), whose fiscal-year
# revenue TTM does not reconcile to the filed year and is withheld.
COVERAGE_TICKERS = ("DTE", "SYF", "XEL", "STX", "NI")
# Corpus statements use the app's look-back window measured from this fixed
# date instead of date.today(), so a recapture on another day reads the same rows.
CORPUS_AS_OF = date(2026, 10, 14)
# Bounded raw-row samples for pick_canonical / derive_q4 (live Decimal lane).
CORPUS_SAMPLE_METRICS = ("revenue", "net_income")
CORPUS_SAMPLE_QUARTERS_FROM = date(2023, 6, 1)
CORPUS_SAMPLE_ANNUALS_FROM = date(2024, 6, 1)
# The app's statement horizon (api/services/financials.py HORIZON).
HORIZON = {"quarters": 8, "years": 5}
# One demo book carries full analytics; every demo book feeds the Decimal-lane
# derive_q4 / pick_canonical cases (the books share one generator).
DEMO_ANALYTICS_TICKERS = ("AAPL",)
# The bridge the tests exercise (tests/test_change_bridge.py).
APPLE_BRIDGE = ("operating_cash_flow", "Q3 2025", "Q3 2026")
# Python modules whose behaviour the goldens record (for source_commit).
CAPTURED_PATHS = ("fa/fiscal.py", "fa/fiscal_identity.py", "fa/earnings.py", "fa/facts.py",
                  "fa/statements.py", "fa/analytics.py", "fa/review.py", "fa/bridge.py",
                  "fa/valuation.py", "fa/demo_financials.py", "fa/demo_data.py",
                  "api/services/financial_values.py", "scripts/capture_calc_golden.py",
                  APPLE_FIXTURE)


class GoldenError(Exception):
    """The capture cannot produce a faithful golden case."""


# ------------------------------------------------------------------ codec --

def encode(value):
    """Python value -> JSON-ready value, per the fa-golden-v1 rules."""
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if math.isfinite(value):
            return value
        return {"$float": "nan" if math.isnan(value) else ("inf" if value > 0 else "-inf")}
    if isinstance(value, Decimal):
        return {"$decimal": str(value)}
    if isinstance(value, datetime):
        raise GoldenError("datetime values have no golden encoding; pass an ISO date")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Ref):
        return {"$ref": value.target}
    if isinstance(value, (list, tuple)):
        return [encode(item) for item in value]
    if isinstance(value, dict):
        encoded = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise GoldenError(f"non-string mapping key {key!r} has no JSON encoding")
            encoded[key] = encode(item)
        return encoded
    if isinstance(value, analytics.Analysis):
        return {field.name: encode(getattr(value, field.name)) for field in dataclasses.fields(value)}
    raise GoldenError(f"no golden encoding for {type(value).__name__}")


def decode(value):
    """JSON value -> Python value. Dates stay strings; adapters convert them."""
    if isinstance(value, list):
        return [decode(item) for item in value]
    if isinstance(value, dict):
        if len(value) == 1:
            ((key, item),) = value.items()
            if key == "$float":
                return float(item)
            if key == "$decimal":
                return Decimal(item)
        return {key: decode(item) for key, item in value.items()}
    return value


def dumps(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


@dataclasses.dataclass
class Ref:
    """An argument stored elsewhere: "<group>#<case id>" names that case's result."""
    target: str
    value: object


def resolve_refs(value, lookup: Callable[[str, str], dict]):
    """Replace {"$ref": "<group>#<case id>"[, "field": f, "take": n]} by the
    referenced case's result (or result[field][:n])."""
    if isinstance(value, list):
        return [resolve_refs(item, lookup) for item in value]
    if isinstance(value, dict):
        if "$ref" in value:
            group, _, case_id = value["$ref"].partition("#")
            target = lookup(group, case_id)["result"]
            if "field" in value:
                target = target[value["field"]][:value["take"]]
            return resolve_refs(target, lookup)
        return {key: resolve_refs(item, lookup) for key, item in value.items()}
    return value


def first_difference(expected, actual, path: str = "$") -> str | None:
    """Exact comparison of encoded values: same types, same key order, floats
    equal by value and sign of zero (NaN is encoded, so it compares as text)."""
    if type(expected) is not type(actual):
        return f"{path}: expected {type(expected).__name__} {expected!r:.80}, got {type(actual).__name__} {actual!r:.80}"
    if isinstance(expected, float):
        if expected == actual and math.copysign(1.0, expected) == math.copysign(1.0, actual):
            return None
        return f"{path}: expected {expected!r}, got {actual!r}"
    if isinstance(expected, dict):
        if list(expected) != list(actual):
            return f"{path}: expected keys {list(expected)}, got {list(actual)}"
        for key in expected:
            difference = first_difference(expected[key], actual[key], f"{path}.{key}")
            if difference:
                return difference
        return None
    if isinstance(expected, list):
        if len(expected) != len(actual):
            return f"{path}: expected {len(expected)} items, got {len(actual)}"
        for index, (left, right) in enumerate(zip(expected, actual)):
            difference = first_difference(left, right, f"{path}[{index}]")
            if difference:
                return difference
        return None
    return None if expected == actual else f"{path}: expected {expected!r:.80}, got {actual!r:.80}"


# --------------------------------------------------------------- registry --

def _date_or_value(value):
    return date.fromisoformat(value) if isinstance(value, str) else value


def _row_dates(row):
    """Fact rows carry date objects in start_date / end_date / filed (as the
    database and the test fixtures provide them); nested sources keep strings."""
    if not isinstance(row, dict):
        return row
    return {key: _date_or_value(item) if key in ("start_date", "end_date", "filed") else item
            for key, item in row.items()}


def _adapt_period_end(args):
    return {**args, "period_end": _date_or_value(args["period_end"])}


def _adapt_rows(args):
    return {**args, "rows": [_row_dates(row) for row in args["rows"]]}


def _adapt_q4(args):
    adapted = {**args, "annual": _row_dates(args["annual"]),
               "quarters": [_row_dates(row) for row in args["quarters"]]}
    if "original" in args:   # S4.9 cases only: the year's first as-filed row
        adapted["original"] = _row_dates(args["original"])
    return adapted


def _adapt_analyze(args):
    change = args.get("change")
    return {**args, "change": tuple(change) if change is not None else None}


def _apple_rows() -> list[dict]:
    """The Apple fixture rows exactly as tests/test_analytics.py loads them."""
    rows = json.loads((ROOT / APPLE_FIXTURE).read_text())
    return [_row_dates(row) for row in rows]


def statement_tables(source: str, horizon: dict, ticker: str | None = None,
                     path: str | None = None, **recorded) -> dict:
    """The three statements, numbered, as the app hands them to analyze.

    build_from_rows for income, balance and cash_flow, then number_cells
    (start=1), as api/services/financials.py does. "fixture" rows come from
    the Apple fixture (no cik, year-end inferred, legacy labels, as
    tests/test_analytics.py builds them); "demo" uses
    demo_financials.built_statements. "corpus" tables are recorded inputs read
    from the local corpus copy by --corpus and cannot be rebuilt offline.
    """
    built_horizon = statements.Horizon(**horizon)
    if source == "fixture":
        rows = [_row_dates(row) for row in json.loads((ROOT / path).read_text())]
        tables = {kind: statements.build_from_rows(rows, kind, built_horizon) for kind in statements.STATEMENTS}
    elif source == "demo":
        tables = demo_financials.built_statements(ticker, built_horizon)
    else:
        raise GoldenError(f"{source} statement tables are recorded inputs; rebuild them with --corpus")
    statements.number_cells(tables)
    return tables


@dataclasses.dataclass(frozen=True)
class Fn:
    call: Callable
    adapt: Callable[[dict], dict] = staticmethod(lambda args: args)


REGISTRY: dict[str, dict[str, Fn]] = {
    "fiscal": {
        "fiscal_year_end_month": Fn(fiscal.fiscal_year_end_month),
        "nominal_year_month": Fn(fiscal.nominal_year_month, _adapt_period_end),
        "fiscal_label": Fn(fiscal.fiscal_label, _adapt_period_end),
        "in_fiscal_quarter": Fn(fiscal.in_fiscal_quarter, _adapt_period_end),
        "in_fiscal_year": Fn(fiscal.in_fiscal_year, _adapt_period_end),
        "label_is_calendar": Fn(fiscal.label_is_calendar),
        "fiscal_year_bounds": Fn(fiscal.fiscal_year_bounds),
    },
    "labels": {
        "parse_label": Fn(analytics.parse_label),
        "year_ago_label": Fn(analytics.year_ago_label),
        "prior_quarter_label": Fn(analytics.prior_quarter_label),
    },
    "ops": {"recompute": Fn(analytics.recompute)},
    "fiscal_identity": {
        "_date": Fn(fiscal_identity._date),
        "_cik": Fn(fiscal_identity._cik),
        "resolve_identities": Fn(fiscal_identity.resolve_identities),
        "label": Fn(fiscal_identity.label),
    },
    "earnings": {
        "concept": Fn(earnings.concept),
        "is_earnings": Fn(earnings.is_earnings),
        "source_earnings_scope": Fn(earnings.source_earnings_scope),
        "compatible_earnings": Fn(earnings.compatible_earnings),
        "earnings_metadata": Fn(earnings.earnings_metadata),
        "ratio_context": Fn(earnings.ratio_context),
        "equity_scope": Fn(earnings.equity_scope),
        "comparable_headline_periods": Fn(earnings.comparable_headline_periods),
    },
    "periods": {
        "trailing_window": Fn(analytics.trailing_window),
        "trailing_year_start": Fn(financial_values.trailing_year_start),
        "pick_canonical": Fn(facts.pick_canonical, _adapt_rows),
        "derive_q4": Fn(facts.derive_q4, _adapt_q4),
    },
    "valuation": {"ev_to_ebitda": Fn(valuation.ev_to_ebitda)},
    "statements": {"statement_tables": Fn(statement_tables)},
    "analytics": {"analyze": Fn(analytics.analyze, _adapt_analyze)},
}


def family(group: str) -> str:
    """Registry family of a group file name."""
    if group == "periods_corpus":
        return "periods"
    for prefix in ("statements", "analytics"):
        if group.startswith(prefix + "_"):
            return prefix
    return group


def invoke(fn: Fn, args: dict):
    """(result, None) or (None, exception class name)."""
    try:
        return fn.call(**fn.adapt(copy.deepcopy(args))), None
    except Exception as error:  # the class name is the recorded outcome
        return None, type(error).__name__


def replay(group: str, case: dict, lookup: Callable[[str, str], dict]) -> tuple[object, str | None]:
    """Recompute one stored case from its JSON arguments: (encoded result, error)."""
    fn = REGISTRY[family(group)][case["fn"]]
    args = decode(resolve_refs(case["args"], lookup))
    result, error = invoke(fn, args)
    return encode(result), error


def _unref(value):
    if isinstance(value, Ref):
        return value.value
    if isinstance(value, dict):
        return {key: _unref(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_unref(item) for item in value]
    return value


def run_case(group: str, case_id: str, fn_name: str, args: dict,
             lookup: Callable[[str, str], dict]) -> dict:
    fn = REGISTRY[family(group)][fn_name]
    encoded_args = encode(args)
    case = {"id": case_id, "fn": fn_name, "args": encoded_args}
    result, error = replay(group, case, lookup)
    direct, direct_error = invoke(fn, _unref(args))
    difference = first_difference(encode(direct), result) if error == direct_error else f"error {direct_error} != {error}"
    if difference:
        raise GoldenError(f"{group} {case_id}: the JSON arguments do not reproduce the Python call ({difference})")
    case.update(result=result, error=error)
    return case


class Cases:
    """Ordered (case id, fn, args) triples; ids are "<fn>/<seq>[-<tag>]"."""

    def __init__(self):
        self.items: list[tuple[str, str, dict]] = []
        self.counts: Counter = Counter()

    def add(self, fn: str, tag: str | None = None, **args) -> str:
        self.counts[fn] += 1
        case_id = f"{fn}/{self.counts[fn]:04d}" + (f"-{tag}" if tag else "")
        self.items.append((case_id, fn, args))
        return case_id


# ------------------------------------------------------------ tier 1 data --

def _month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def _issuers() -> list[tuple[str, str]]:
    issuers = json.loads((ROOT / ISSUER_COVERAGE).read_text())["issuers"]
    return [(issuer["ticker"], issuer["fiscal_year_end_metadata"]) for issuer in issuers]


# Real 52/53-week (and other early-month) period ends, with each issuer's
# nominal year-end month: Apple (Sep), Micron (Aug, ends spill into Sep),
# lululemon / Lowe's / Home Depot / NVIDIA (Jan, spill into Feb), J&J (Dec,
# spills into Jan).
SPILL_ENDS = (
    ("AAPL", 9, ("2022-09-24", "2022-12-31", "2023-04-01", "2023-07-01", "2023-09-30",
                 "2024-09-28", "2025-09-27", "2025-12-27", "2026-06-27")),
    ("MU", 8, ("2020-09-03", "2021-09-02", "2022-09-01", "2023-08-31", "2024-08-29",
               "2025-08-28", "2025-11-27", "2026-02-26", "2026-05-28")),
    ("LULU", 1, ("2024-01-28", "2025-02-02", "2026-02-01", "2025-05-04", "2025-08-03", "2025-11-02")),
    ("LOW", 1, ("2024-02-02", "2025-01-31", "2026-01-30", "2025-05-02")),
    ("HD", 1, ("2024-01-28", "2025-02-02", "2026-02-01", "2025-05-04")),
    ("NVDA", 1, ("2024-01-28", "2025-01-26", "2026-01-25", "2025-04-27", "2025-07-27", "2025-10-26")),
    ("JNJ", 12, ("2023-12-31", "2024-12-29", "2026-01-03", "2025-03-30", "2025-06-29", "2025-09-28")),
    ("HPE", 10, ("2024-10-31", "2025-10-31", "2026-01-31")),
)


def fiscal_cases() -> tuple[str, Cases]:
    cases = Cases()
    real = _issuers()
    for ticker, mmdd in real:
        cases.add("fiscal_year_end_month", ticker.lower(), mmdd=mmdd)
    for tag, mmdd in [("none", None), ("empty", ""), ("trailing-space", "0926 "), ("leading-space", " 0926"),
                      ("trailing-newline", "0926\n"), ("feb-31", "0231"), ("feb-30", "0230"), ("month-13", "1301"),
                      ("zeros", "0000"), ("day-0", "0100"), ("day-32", "0132"), ("day-20", "0120"), ("day-21", "0121"),
                      ("jan-1", "0101"), ("dec-20", "1220"), ("dec-21", "1221"), ("three-digits", "092"),
                      ("five-digits", "09260"), ("letters", "abcd"), ("dashed", "09-26"), ("signed", "+926"),
                      ("arabic-indic", "١٢٣١"), ("fullwidth", "１２３１"),
                      ("int-1231", 1231), ("int-926", 926), ("int-0", 0)]:
        cases.add("fiscal_year_end_month", tag, mmdd=mmdd)

    year_end_months = sorted({fiscal.fiscal_year_end_month(mmdd) for _, mmdd in real})
    dense: list[tuple[date, int]] = []
    for month in year_end_months:
        for year in (2023, 2024, 2025, 2026):
            end = _month_end(year, month)
            dense.extend((end + timedelta(days=offset), month) for offset in range(-3, 25))
    for period_end in sorted({day for day, _ in dense}):
        cases.add("nominal_year_month", period_end=period_end)
    for extreme in (date(1, 1, 15), date(1, 1, 21), date(9999, 12, 31), date(2024, 2, 29), date(2000, 3, 1)):
        cases.add("nominal_year_month", "extreme", period_end=extreme)
    for period_end, month in dense:
        cases.add("fiscal_label", "dense", period_end=period_end, year_end_month=month)
    for year_end_month in range(1, 13):
        for month in range(1, 13):
            for day in (1, 20, 21, calendar.monthrange(2025, month)[1]):
                cases.add("fiscal_label", "all-months", period_end=date(2025, month, day), year_end_month=year_end_month)
    for ticker, month, ends in SPILL_ENDS:
        for end in ends:
            cases.add("fiscal_label", f"spill-{ticker.lower()}", period_end=date.fromisoformat(end), year_end_month=month)
    for period_end, month in ((date(1, 1, 15), 12), (date(9999, 12, 31), 12), (date(9999, 12, 31), 6)):
        cases.add("fiscal_label", "extreme", period_end=period_end, year_end_month=month)

    for ticker, month, ends in SPILL_ENDS:
        for end in ends:
            period_end = date.fromisoformat(end)
            year, quarter = fiscal.fiscal_label(period_end, month)
            for fy, q in ((year, quarter), (year - 1, quarter), (year, quarter % 4 + 1)):
                cases.add("in_fiscal_quarter", f"spill-{ticker.lower()}", period_end=period_end,
                          year_end_month=month, fiscal_year=fy, quarter=q)
            for fy in (year, year + 1):
                cases.add("in_fiscal_year", f"spill-{ticker.lower()}", period_end=period_end,
                          year_end_month=month, fiscal_year=fy)
    apple_q4 = date(2025, 9, 27)
    for tag, fy, q in [("str-year", "2025", 4), ("float-year", 2025.0, 4), ("fractional-year", 2025.9, 4.7),
                       ("str-quarter", 2025, "4"), ("label-year", "FY2025", 4), ("none-year", None, 4)]:
        cases.add("in_fiscal_quarter", tag, period_end=apple_q4, year_end_month=9, fiscal_year=fy, quarter=q)
        cases.add("in_fiscal_year", tag, period_end=apple_q4, year_end_month=9, fiscal_year=fy)

    questions = ["calendar Q3 2025", "What was revenue in Calendar 2025?", "CALENDAR year 2024", "calendars",
                 "calendarQ3", "the calendar-year view", "calendar_year", "fiscal Q3 2025", "", None,
                 "Calendrier 2025", "ｃａｌｅｎｄａｒ 2025", "calendär 2025",
                 "(calendar) 2025", "calendar\n2025", "Q3 2025 on a calendar basis"]
    for line in (ROOT / ANALYSIS_FIXTURES).read_text().splitlines():
        if line.strip():
            questions.append(json.loads(line)["question"])
    for question in questions:
        cases.add("label_is_calendar", question=question)

    for year_end_month in range(1, 13):
        for fiscal_year in (2000, 2024, 2025, 2100):
            cases.add("fiscal_year_bounds", year_end_month=year_end_month, fiscal_year=fiscal_year)
    for tag, year_end_month, fiscal_year in [("year-1", 1, 1), ("year-2", 12, 2), ("year-9999", 12, 9999),
                                              ("month-0", 0, 2025), ("month-13", 13, 2025),
                                              ("str-month", "6", 2025), ("float-month", 6.0, 2025)]:
        cases.add("fiscal_year_bounds", tag, year_end_month=year_end_month, fiscal_year=fiscal_year)
    return ("20 real MMDD year-ends from " + ISSUER_COVERAGE + "; dense period-end grids (month end -3..+24 days, "
            "2023-2026) for each real year-end month; every month x day 1/20/21/last x year-end month for 2025; real "
            "52/53-week and early-month period ends (AAPL MU LULU LOW HD NVDA JNJ HPE); malformed MMDD strings; "
            "questions from " + ANALYSIS_FIXTURES + " plus synthetic calendar wording"), cases


LABELS = ["Q1 2026", "Q2 2026", "Q3 2026", "Q4 2026", "FY2025", "FY2026", "Q1 2000", "Q4 9999", "FY0000",
          "Q1 0000", "FY9999", "Q0 2025", "Q5 2025", "q3 2025", "fy2025", "Q3 2025\n", "FY2025\n",
          "Q3 2025\n\n", "Q3 2025\r", "Q3 2025 ", " Q3 2025", "Q3  2025", "Q32025", "FY 2025", "FY25",
          "FY02025", "Q3 202", "Q3 ٢٠٢٥", "FY٢٠٢٥",
          "FY２０２５", "Q３ 2025", "", None, "Quarter ended 2025-06-30",
          "Year ended 2025-06-30", "Q3 2025 restated", "H1 2025", 2025]


def labels_cases() -> tuple[str, Cases]:
    cases = Cases()
    for name in ("parse_label", "year_ago_label", "prior_quarter_label"):
        for label in LABELS:
            cases.add(name, label=label)
    return ("synthetic period labels: valid quarters and years, boundaries (Q1 wrap, year 0000/9999), malformed, "
            "lowercase, trailing newline and carriage return, non-ASCII (Arabic-Indic and fullwidth) digits, "
            "exact-end fallback labels, None and a non-string"), cases


BENEISH_WEIGHTS = [0.920, 0.528, 0.404, 0.892, 0.115, -0.172, 4.679, -0.327]
OPS_NORMAL: dict[str, list[tuple[list, dict]]] = {
    "ratio": [([0.3, 0.7], {}), ([45.9e9, 124.3e9], {})],
    "diff": [([0.3, 0.1], {}), ([94.93e9, 85.78e9], {})],
    "sum": [([0.1, 0.2, 0.3], {}), ([0.1] * 10, {}), ([1e16, 1.0, -1e16], {}), ([1e100, 1.0, -1e100, 1e-3], {})],
    "growth": [([123.4, -98.7], {}), ([94.93e9, 85.78e9], {}), ([-5.0, -10.0], {})],
    "cagr": [([394.3e9, 274.5e9], {"years": 3}), ([2.0, 1.0], {"years": 4}), ([1.0, 3.0], {"years": 2.5}),
             ([-8.0, 1.0], {"years": 1})],
    "pp_change": [([0.4621, 0.4413], {}), ([0.1, 0.3], {})],
    "sum_ratio": [([0.1, 0.2, 0.3], {})],
    "share_of_sum": [([0.25, 0.1, 0.2, 0.3, 0.4], {}), ([124.3e9, 124.3e9, 95.4e9, 94.0e9, 102.5e9], {})],
    "count": [([1.0, 2.0, 3.0], {}), ([], {})],
    "first": [([42.5, 1.0], {})],
    "residual": [([5.0, 3.0, 1.7, 0.4, 0.2], {})],
    "signed_diff": [([10.5, 3.25], {"sign": -1}), ([10.5, 3.25], {"sign": 1.0})],
    "residual_sum": [([1e16, 1.0, -1e16, 0.5], {}), ([0.3, 0.1, 0.1, 0.1], {})],
    "product": [([1.1, 3.3], {})],
    "rollforward": [([10.0, 4.0, 3.3, 1.1], {})],
    "days": [([29.7e9, 94.9e9], {"days": 91.25}), ([29.7e9, 391.0e9], {"days": 365.0})],
    "ratio_of_ratios": [([1.0, 3.0, 2.0, 7.0], {})],
    "aqi": [([152.9e9, 45.7e9, 364.98e9, 143.6e9, 43.7e9, 352.58e9], {})],
    "depi": [([11.4e9, 45.7e9, 11.5e9, 43.7e9], {})],
    "lvgi": [([85.75e9, 176.39e9, 364.98e9, 95.28e9, 145.3e9, 352.58e9], {})],
    "beneish": [([1.031, 0.962, 1.02, 1.17, 0.96, 1.05, -0.02, 1.0],
                 {"intercept": -4.84, "weights": BENEISH_WEIGHTS})],
    "diff_over": [([93.7e9, 118.3e9, 364.98e9], {})],
    "ccc": [([45.2, 8.1, 105.3], {"with_inventory": True}), ([45.2, 105.3], {"with_inventory": False}),
            ([45.2, 105.3], {})],
    "constant": [([], {"value": -1.78}), ([], {"value": 3})],
    "ratio_to_avg": [([96.995e9, 56.95e9, 74.1e9], {})],
    "roic": [([123.2e9, 0.147, 56.95e9, 96.7e9], {})],
    "product3": [([0.24, 1.1, 5.2], {})],
    "ratio_sums": [([364.98e9, 352.58e9, 56.95e9, 62.15e9], {})],
}
# Inputs that make each op divide by zero (Python raises; recompute returns None).
OPS_ZERO_DIVISION = {
    "ratio": ([1.0, 0.0], {}), "growth": ([1.0, 0.0], {}), "cagr": ([1.0, 0.0], {"years": 2}),
    "sum_ratio": ([1.0, 1.0, 0.0], {}), "share_of_sum": ([1.0, 2.0, -2.0], {}), "days": ([1.0, 0.0], {"days": 91.25}),
    "ratio_of_ratios": ([1.0, 2.0, 0.0, 3.0], {}), "aqi": ([1.0, 1.0, 2.0, 1.0, 1.0, 2.0], {}),
    "depi": ([0.0, 0.0, 1.0, 1.0], {}), "lvgi": ([1.0, 1.0, 2.0, 0.0, 0.0, 2.0], {}),
    "diff_over": ([1.0, 2.0, 0.0], {}), "ratio_to_avg": ([1.0, 1.0, -1.0], {}),
    "roic": ([1.0, 0.2, 1.0, -1.0], {}), "ratio_sums": ([1.0, 1.0, 1.0, -1.0], {}),
}


def _recompute(cases: Cases, op, values: list, params, tag: str | None = None, inputs: list | None = None):
    ids = inputs if inputs is not None else [f"F{index}" for index in range(1, len(values) + 1)]
    fact = {"op": op, "inputs": ids, "params": params}
    cases.add("recompute", tag, fact=fact, values=dict(zip([f"F{index}" for index in range(1, len(values) + 1)], values)))


def ops_cases() -> tuple[str, Cases]:
    if set(OPS_NORMAL) != set(analytics.OPS):
        raise GoldenError(f"OPS changed; cover every op: {sorted(set(analytics.OPS) ^ set(OPS_NORMAL))}")
    cases = Cases()
    for op, examples in OPS_NORMAL.items():
        for values, params in examples:
            _recompute(cases, op, values, params, op)
    for op, (values, params) in OPS_ZERO_DIVISION.items():
        _recompute(cases, op, values, params, f"{op}-zero-division")
    _recompute(cases, "cagr", [2.0, 1.0], {"years": 0}, "cagr-zero-years")
    _recompute(cases, "ratio", [float("nan"), 0.0], {}, "ratio-nan-over-zero")
    _recompute(cases, "ratio", [1.0, -0.0], {}, "ratio-over-negative-zero")
    # Negative base with a fractional exponent: Python returns a complex number,
    # which float() rejects (TypeError).
    _recompute(cases, "cagr", [-1.0, 2.0], {"years": 2}, "cagr-negative-fractional-power")
    _recompute(cases, "cagr", [-8.0, 1.0], {"years": 3}, "cagr-negative-cube-root")
    # ** overflow raises; * and + overflow to inf silently.
    _recompute(cases, "cagr", [1e300, 1.0], {"years": 0.5}, "cagr-power-overflow")
    _recompute(cases, "product", [1e200, 1e200], {}, "product-overflow-inf")
    _recompute(cases, "sum", [1.7e308, 1.7e308], {}, "sum-overflow-inf")
    _recompute(cases, "sum", [1.7e308, 1.7e308, -1.7e308], {}, "sum-overflow-then-back")
    _recompute(cases, "pp_change", [1.7e308, -1.7e308], {}, "pp-change-overflow-inf")
    _recompute(cases, "ratio", [float("inf"), float("inf")], {}, "ratio-inf-over-inf")
    _recompute(cases, "diff", [float("inf"), float("inf")], {}, "diff-inf-minus-inf")
    _recompute(cases, "growth", [float("-inf"), 1.0], {}, "growth-negative-inf")
    _recompute(cases, "sum", [float("inf"), float("-inf")], {}, "sum-inf-minus-inf")
    _recompute(cases, "sum", [float("nan"), 1.0], {}, "sum-nan")
    # Signed zeros.
    _recompute(cases, "ratio", [0.0, -5.0], {}, "ratio-negative-zero")
    _recompute(cases, "diff", [-0.0, 0.0], {}, "diff-negative-zero")
    _recompute(cases, "product", [-1.0, 0.0], {}, "product-negative-zero")
    _recompute(cases, "sum", [-0.0, -0.0], {}, "sum-negative-zeros")
    _recompute(cases, "sum", [], {}, "sum-empty")
    _recompute(cases, "first", [-0.0], {}, "first-negative-zero")
    # Missing ids, missing params and non-numeric values.
    _recompute(cases, "ratio", [1.0, 2.0], {}, "missing-input-id", inputs=["F1", "F9"])
    _recompute(cases, "ratio", [1.0, 2.0], {}, "no-inputs", inputs=[])
    cases.add("recompute", "inputs-key-absent", fact={"op": "ratio"}, values={"F1": 1.0})
    cases.add("recompute", "inputs-none", fact={"op": "sum", "inputs": None}, values={})
    _recompute(cases, "cagr", [2.0, 1.0], {}, "cagr-missing-years")
    _recompute(cases, "signed_diff", [2.0, 1.0], {}, "signed-diff-missing-sign")
    _recompute(cases, "days", [2.0, 1.0], None, "days-params-none")
    _recompute(cases, "constant", [], {}, "constant-missing-value")
    _recompute(cases, "constant", [], {"value": "x"}, "constant-non-numeric")
    _recompute(cases, "beneish", [1.0, 2.0, 3.0], {"intercept": 1.0, "weights": [0.5, 0.25]}, "beneish-short-weights")
    _recompute(cases, "beneish", [1.0], {"intercept": 1.0, "weights": ["w"]}, "beneish-non-numeric-weight")
    for tag, value in [("str-number", "1.5"), ("str-underscore", "1_000"), ("str-padded", " 2.5\n"),
                       ("str-arabic-indic", "١٢"), ("str-nan", "nan"), ("str-infinity", "-Infinity"),
                       ("str-negative-zero", "-0"), ("bool", True), ("int", 7), ("str-garbage", "abc"),
                       ("none", None), ("list", [1.0]), ("dict", {"value": 1.0}), ("empty-str", "")]:
        _recompute(cases, "ratio", [value, 4.0], {}, f"value-{tag}")
    for tag, op in [("unknown", "median"), ("none", None), ("empty", ""), ("int", 1)]:
        cases.add("recompute", f"op-{tag}", fact={"op": op, "inputs": ["F1"]}, values={"F1": 1.0})
    cases.add("recompute", "empty-fact", fact={}, values={})
    return ("all 28 analytics.OPS through analytics.recompute: realistic magnitudes, compensated-sum "
            "cancellation, every zero-division trigger, negative fractional power, ** overflow, silent * / + "
            "overflow, inf/NaN, signed zeros, missing ids/params, numeric strings and non-numeric values"), cases


def _anchor(end="2026-08-02", *, year=2026, focus="Q2", form="10-Q",
            accession="0001397187-26-000127", cik=1397187, **changes):
    return {"cik": cik, "filing_cik": cik, "accession": accession, "filing_accession": accession,
            "end_date": end, "report_date": end, "form": form, "filing_form": form,
            "fy": year, "fp": focus, **changes}


def fiscal_identity_cases() -> tuple[str, Cases]:
    cases = Cases()
    for value in ["2025-03-31", "20250331", "2025-W13-1", "2025-03-31T00:00", "2025-3-31", "2025-02-29",
                  "2024-02-29", "0001-01-01", "9999-12-31", " 2025-03-31", "2025-03-31\n",
                  "٢٠٢٥-٠٣-٣١", "", None, 20250331]:
        cases.add("_date", value=value)
    for value in [1, 320193, 9_999_999_999, 10_000_000_000, 0, -1, True, False, 1.0, "320193", None]:
        cases.add("_cik", value=value)

    lulu = _anchor()
    lulu_fy = _anchor("2026-02-01", year=2025, focus="FY", form="10-K")
    nvda_fy = _anchor("2026-01-25", year=2026, focus="FY", form="10-K", cik=1045810)
    nvda_q = _anchor("2026-07-26", year=2027, cik=1045810)
    aapl_q = _anchor("2026-06-27", year=2026, focus="Q3", cik=320193)
    msft_fy = _anchor("2026-06-30", year=2026, focus="FY", form="10-K", cik=789019, accession="0001193125-26-323660")
    mixed_issuers = [lulu, lulu_fy, nvda_fy, nvda_q, aapl_q, msft_fy]
    scenarios = {
        "single-quarter": [lulu], "single-annual": [lulu_fy], "issuers": mixed_issuers,
        "amendment-agrees": [lulu, _anchor(form="10-Q/A", accession="0001397187-26-000200")],
        "amendment-disagrees": [lulu, _anchor(year=2027, form="10-Q/A", accession="0001397187-26-000200")],
        "comparative-ignored": [lulu, _anchor("2025-08-03", report_date="2026-08-02")],
        "invalid-focus-poisons": [lulu, _anchor(focus="Q5", accession="0001397187-26-000300")],
        "annual-focus-on-10q": [_anchor(focus="FY")],
        "form-kind-mismatch": [_anchor(form="10-K")],
        "year-out-of-range": [_anchor(year=1899), _anchor("2025-08-03", year=2201)],
        "bool-year": [_anchor(year=True)],
        "str-year": [_anchor(year="2026")],
        "unknown-filing-form": [_anchor(filing_form="8-K", form="8-K")],
        "cik-mismatch": [_anchor(filing_cik=1)],
        "accession-mismatch": [_anchor(filing_accession="0001397187-26-999999")],
        "blank-accession": [_anchor(accession=" ", filing_accession=" ")],
        "compact-date": [_anchor("20260802")],
        "date-mismatch": [_anchor(report_date="2026-08-03")],
        "duplicate-name-withheld": [_anchor("2026-08-02"), _anchor("2026-08-09", accession="0001397187-26-000400")],
        "transition-years": [_anchor("2025-12-31", year=2025, focus="FY", form="10-K"),
                             _anchor("2026-01-31", year=2025, focus="FY", form="10-K", accession="0001397187-26-000500")],
        "q4-annual-and-quarter": [_anchor("2026-01-31", year=2025, focus="FY", form="10-K"),
                                  _anchor("2025-10-31", year=2025, focus="Q3")],
        "empty": [],
    }
    for tag, rows in scenarios.items():
        cases.add("resolve_identities", tag, rows=rows)
    cases.add("resolve_identities", "cap-2000-rows", rows=[lulu] + [{}] * 1999)
    cases.add("resolve_identities", "cap-2001-rows", rows=[lulu] + [{}] * 2000)
    # Appended after the original cases so their ids stay stable (S4.7).
    for tag, rows in _sequence_scenarios().items():
        cases.add("resolve_identities", tag, rows=rows)

    identities = fiscal_identity.resolve_identities(mixed_issuers + [_anchor("2025-11-02", year=2025, focus="Q3")])
    for kind, end in [("quarter", "2026-08-02"), ("annual", "2026-02-01"), ("quarter", "2026-02-01"),
                      ("annual", "2026-08-02"), ("annual", "2026-01-25"), ("quarter", "2026-07-26"),
                      ("quarter", "2026-06-27"), ("annual", "2026-06-30"), ("quarter", "2025-11-02"),
                      ("quarter", "2026-03-31"), ("annual", "2026-03-31"), ("quarter", "20260802"),
                      ("bogus", "2026-08-02"), ("quarter", "not-a-date"), ("quarter", None), ("annual", "")]:
        cases.add("label", kind=kind, end=end, identities=identities)
    cases.add("label", "empty-identities", kind="quarter", end="2026-08-02", identities={})
    return ("synthetic SEC own-period identity rows modelled on tests/test_fiscal_identity.py anchors "
            "(lululemon, NVIDIA, Apple, Microsoft): amendments, comparatives, poisoned endpoints, duplicate names, "
            "the 2000-row cap; strict ISO date and CIK guards; proven and fallback labels; the naming-sequence "
            "rule on real issuers' ends and names (Seagate, Kroger, Ferguson, CrowdStrike, PPL shapes, a "
            "two-name change, an even split, mixed issuers)"), cases


def _own(end: str, year: int, focus: str, cik: int) -> dict:
    """An own-period identity row: a 10-K for FY, a 10-Q otherwise."""
    return _anchor(end, year=year, focus=focus, form="10-K" if focus == "FY" else "10-Q",
                   accession=f"{cik}-{end}", cik=cik)


def _sequence_scenarios() -> dict[str, list[dict]]:
    """The fixtures of tests/test_fiscal_identity_sequence.py (corpus ends and names)."""
    def issuer(cik: int, names: list[tuple[str, int, str]]) -> list[dict]:
        return [_own(end, year, focus, cik) for end, year, focus in names]
    stx = issuer(1137789, [("2023-06-30", 2023, "FY"), ("2023-09-29", 2024, "Q1"), ("2023-12-29", 2024, "Q2"),
                           ("2024-03-29", 2024, "Q3"), ("2024-06-28", 2024, "FY"), ("2024-09-27", 2025, "Q1"),
                           ("2024-12-27", 2025, "Q2"), ("2025-03-28", 2025, "Q3"), ("2025-06-27", 2027, "FY"),
                           ("2025-10-03", 2026, "Q1"), ("2026-01-02", 2026, "Q2"), ("2026-04-03", 2026, "Q3"),
                           ("2026-07-03", 2026, "FY")])
    kroger = issuer(56873, [("2023-01-28", 2022, "FY"), ("2023-05-20", 2023, "Q1"), ("2023-08-12", 2023, "Q2"),
                            ("2023-11-04", 2023, "Q3"), ("2024-02-03", 2023, "FY"), ("2024-05-25", 2024, "Q1"),
                            ("2024-08-17", 2024, "Q2"), ("2024-11-09", 2024, "Q3")])
    ferguson = issuer(2011641, [("2024-07-31", 2024, "FY"), ("2024-10-31", 2025, "Q1"), ("2025-01-31", 2025, "Q2"),
                                ("2025-04-30", 2025, "Q3"), ("2025-07-31", 2025, "FY"), ("2025-10-31", 2026, "Q1"),
                                ("2026-03-31", 2026, "Q1"), ("2026-06-30", 2026, "Q2")])
    crowdstrike = issuer(1535527, [("2021-07-31", 2021, "Q2"), ("2021-10-31", 2021, "Q3"), ("2022-01-31", 2022, "FY"),
                                   ("2022-04-30", 2023, "Q1"), ("2022-07-31", 2023, "Q2"), ("2022-10-31", 2023, "Q3")])
    ppl = issuer(922224, [(end, 2022, "Q3") for end in ("2022-09-30", "2023-03-31", "2023-06-30", "2023-09-30", "2024-03-31")]
                 + [(end, 2021, "FY") for end in ("2021-12-31", "2022-12-31", "2023-12-31")]
                 + [("2022-03-31", 2022, "Q1"), ("2022-06-30", 2022, "Q2"), ("2025-03-31", 2025, "Q1"),
                    ("2025-06-30", 2025, "Q2"), ("2025-09-30", 2025, "Q3")])
    split = issuer(9, [("2024-03-31", 2024, "Q1"), ("2024-06-30", 2024, "Q2"), ("2024-09-30", 2023, "Q3"),
                       ("2024-12-31", 2023, "FY")])
    nvidia = issuer(1045810, [("2025-01-26", 2025, "FY"), ("2025-04-27", 2026, "Q1")])
    return {
        "sequence-year-named-out-of-order": stx,
        "sequence-16-12-week-consistent": kroger,
        "sequence-calendar-change": ferguson,
        "sequence-wrong-head-run": crowdstrike,
        "sequence-repeats-do-not-vote": ppl,
        "sequence-two-names-no-majority": issuer(9, [("2025-09-30", 2025, "FY"), ("2026-12-31", 2026, "FY")]),
        "sequence-even-split": split,
        "sequence-per-issuer": split + nvidia,
        "sequence-reversed-row-order": list(reversed(stx)),
    }


def _leaf(concept, **extra):
    return {"concept": concept, "value": 1.0, **extra}


def _derived(concept, children, **extra):
    return {"concept": concept, "value": 1.0, "derived": True, "derivation_sources": children, **extra}


def _chain(depth: int) -> dict:
    """A derived NetIncomeLoss row nested `depth` levels deep."""
    node = _leaf("NetIncomeLoss")
    for _ in range(depth):
        node = _derived("NetIncomeLoss", [_leaf("NetIncomeLoss"), node])
    return node


def earnings_cases() -> tuple[str, Cases]:
    cases = Cases()
    rows = {
        "parent": _leaf("NetIncomeLoss"), "prefixed": _leaf("us-gaap:NetIncomeLoss"),
        "consolidated": _leaf("ProfitLoss"), "common": _leaf("NetIncomeLossAvailableToCommonStockholdersBasic"),
        "revenue": _leaf("Revenues"), "metric-net-income": {"concept": "Revenues", "metric": "net_income"},
        "scope-marked": {"concept": "IssuerEarnings", "earnings_scope": "unknown"},
        "scope-none": {"concept": "Revenues", "earnings_scope": None}, "no-concept": {}, "int-concept": {"concept": 5},
        "not-a-dict": "NetIncomeLoss", "none": None,
        "derived-parent": _derived("NetIncomeLoss", [_leaf("NetIncomeLoss"), _leaf("NetIncomeLoss")]),
        "derived-mixed": _derived("NetIncomeLoss", [_leaf("NetIncomeLoss"), _leaf("ProfitLoss")]),
        "derived-own-differs": _derived("ProfitLoss", [_leaf("NetIncomeLoss"), _leaf("NetIncomeLoss")]),
        "derived-unknown-children": _derived("NetIncomeLoss", [_leaf("Revenues"), _leaf("Revenues")]),
        "derived-unknown-own": _derived("IssuerEarnings", [_leaf("ProfitLoss"), _leaf("ProfitLoss")]),
        "derived-one-child": _derived("NetIncomeLoss", [_leaf("NetIncomeLoss")]),
        "derived-256-children": _derived("NetIncomeLoss", [_leaf("NetIncomeLoss")] * 256),
        "derived-257-children": _derived("NetIncomeLoss", [_leaf("NetIncomeLoss")] * 257),
        "derived-children-not-list": _derived("NetIncomeLoss", {"a": _leaf("NetIncomeLoss")}),
        "derived-non-dict-child": _derived("NetIncomeLoss", [_leaf("NetIncomeLoss"), "x"]),
        "derived-nested-mixed": _derived("NetIncomeLoss", [_leaf("NetIncomeLoss"),
                                         _derived("NetIncomeLoss", [_leaf("NetIncomeLoss"), _leaf("ProfitLoss")])]),
        "filed-with-children": {**_leaf("NetIncomeLoss"), "derivation_sources": [_leaf("ProfitLoss")] * 2},
        "depth-16": _chain(16), "depth-17": _chain(17),
        # 1 + 256 + 256 x 4 = 1281 visits: the shared 1024-visit budget runs out.
        "budget-exceeded": _derived("NetIncomeLoss", [_derived("NetIncomeLoss", [_leaf("NetIncomeLoss")] * 4)] * 256),
        "budget-within": _derived("NetIncomeLoss", [_derived("NetIncomeLoss", [_leaf("NetIncomeLoss")] * 2)] * 256),
    }
    # The large trees matter only to the functions that walk derivation_sources.
    walkers = ("source_earnings_scope", "earnings_metadata")
    large = ("derived-256-children", "derived-257-children", "depth-16", "depth-17", "budget-exceeded", "budget-within")
    for name in ("concept", "is_earnings", "source_earnings_scope", "earnings_metadata", "equity_scope"):
        for tag, row in rows.items():
            if name == "equity_scope" and tag not in ("parent", "revenue", "no-concept", "not-a-dict"):
                continue
            if name not in walkers and tag in large:
                continue
            cases.add(name, tag, row=row)
    for tag, concept in [("parent", "StockholdersEquity"), ("prefixed", "us-gaap:StockholdersEquity"),
                         ("consolidated", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"),
                         ("common", "CommonStockholdersEquity")]:
        cases.add("equity_scope", tag, row={"concept": concept})
    for tag, group in [("same-parent", ["parent", "derived-parent"]), ("parent-and-consolidated", ["parent", "consolidated"]),
                       ("unknown", ["revenue"]), ("mixed-derived", ["derived-mixed"]), ("empty", []),
                       ("all-consolidated", ["consolidated", "consolidated"]), ("common", ["common"]),
                       ("budget-exceeded", ["budget-exceeded"])]:
        cases.add("compatible_earnings", tag, rows=[rows[key] for key in group])
    for scope in ("parent", "consolidated", "common_stockholders", "unknown", "mixed", "bogus"):
        for role in ("numerator", "denominator"):
            for cash_conversion in (False, True):
                cases.add("ratio_context", scope=scope, role=role, cash_conversion=cash_conversion)

    def period(label, start, end):
        return {"period": label, "period_start": start, "period_end": end}
    current, prior = period("Q3 2026", "2026-03-29", "2026-06-27"), period("Q3 2025", "2025-03-30", "2025-06-28")
    headline = {
        "apple": (current, prior),
        "first-79-days": (period("Q3 2026", "2026-04-10", "2026-06-27"), prior),
        "first-80-days": (period("Q3 2026", "2026-04-09", "2026-06-27"), prior),
        "first-100-days": (period("Q3 2026", "2026-03-20", "2026-06-27"), prior),
        "first-101-days": (period("Q3 2026", "2026-03-19", "2026-06-27"), prior),
        "ends-349-days": (period("Q3 2026", "2026-03-29", "2026-06-12"), period("Q3 2025", "2025-03-30", "2025-06-28")),
        "ends-350-days": (period("Q3 2026", "2026-03-29", "2026-06-13"), period("Q3 2025", "2025-03-30", "2025-06-28")),
        "ends-380-days": (period("Q3 2026", "2026-04-15", "2026-07-13"), period("Q3 2025", "2025-03-30", "2025-06-28")),
        "ends-381-days": (period("Q3 2026", "2026-04-16", "2026-07-14"), period("Q3 2025", "2025-03-30", "2025-06-28")),
        "different-quarter": (period("Q2 2026", "2026-03-29", "2026-06-27"), prior),
        "two-years-apart": (current, period("Q3 2024", "2024-03-31", "2024-06-29")),
        "fy-labels": (period("FY2026", "2026-03-29", "2026-06-27"), period("FY2025", "2025-03-30", "2025-06-28")),
        "compact-dates": (period("Q3 2026", "20260329", "20260627"), period("Q3 2025", "20250330", "20250628")),
        "missing-start": ({"period": "Q3 2026", "period_end": "2026-06-27"}, prior),
        "none-start": (period("Q3 2026", None, "2026-06-27"), prior),
        "bad-date": (period("Q3 2026", "2026-02-30", "2026-06-27"), prior),
        "label-not-str": (period(2026, "2026-03-29", "2026-06-27"), prior),
        "arabic-indic-year": (period("Q3 ٢٠٢٦", "2026-03-29", "2026-06-27"), prior),
    }
    for tag, (now, then) in headline.items():
        cases.add("comparable_headline_periods", tag, current=now, prior=then)
    return ("synthetic earnings rows and derivation trees: each attribution scope, derived merges, child-count "
            "bounds (1/2/256/257), depth 16/17, the shared 1024-visit budget, every ratio_context, headline "
            "period proofs at the 79/80/100/101 and 349/350/380/381 day boundaries"), cases


# ------------------------------------------------------------- period data --

def _quarter_cells(lengths=(91, 91, 91, 91), start="2025-04-01", concept="NetIncomeLoss"):
    """tests/test_ttm_periods.py quarters(): `lengths` are inclusive day counts."""
    cursor = date.fromisoformat(start)
    cells = []
    for index, length in enumerate(lengths):
        end = cursor + timedelta(days=length - 1)
        cells.append(dict(start=cursor.isoformat(), end=end.isoformat(), value=index + 1, unit="USD",
                          concept=concept, evidence_id=f"F{index + 1}"))
        cursor = end + timedelta(days=1)
    return cells


def _row(end, val=100.0, start=None, frame=None, filed=None, concept="Revenues", accession="acc", **extra):
    """tests/test_facts_logic.py row()."""
    return {"concept": concept, "val": val, "start_date": start, "end_date": end, "frame": frame,
            "filed": filed, "form": "10-Q", "accession": accession, **extra}


def _q4_book(lengths=(90, 90, 90), remainder=90, start=date(2024, 9, 29), values=(120.0, 95.0, 90.0),
             annual_value=400.0, concept="Revenues", gaps=(0, 0, 0)):
    """An annual row and its three quarters; lengths are (end - start).days."""
    quarters, cursor = [], start
    for length, value, gap in zip(lengths, values, gaps):
        cursor = cursor + timedelta(days=gap)
        end = cursor + timedelta(days=length)
        quarters.append(_row(end, value, cursor, concept=concept, filed=end + timedelta(days=35)))
        cursor = end + timedelta(days=1)
    annual_end = cursor + timedelta(days=remainder)
    annual = _row(annual_end, annual_value, start, concept=concept, filed=annual_end + timedelta(days=40), form="10-K")
    return annual, quarters


def _ytd_rows(value_type=Decimal):
    """tests/test_source_provenance.py ytd_rows(): cumulative amounts from Jan 1."""
    return [{"concept": "Revenues", "unit": "USD", "val": value_type(value), "start_date": date(2025, 1, 1),
             "end_date": date.fromisoformat(end), "filed": date(2026, 2, 15), "form": "10-K" if index == 4 else "10-Q",
             "accession": f"0000000001-25-00000{index}", "primary_doc": f"source-{index}.htm"}
            for index, (end, value) in enumerate([("2025-03-31", "10"), ("2025-06-30", "35"),
                                                  ("2025-09-30", "77"), ("2025-12-31", "140")], 1)]


def _metric_rows(rows: list[dict], metric: str, period: str) -> list[dict]:
    """The rows facts._fetch would return for one metric, from in-memory rows."""
    concepts = facts.METRICS[metric]
    unit = facts.default_unit(metric)
    out = []
    for row in rows:
        if row.get("concept") not in concepts or row.get("unit", unit) != unit:
            continue
        if period == "instant":
            if row.get("start_date") is None:
                out.append(row)
            continue
        low, high = facts._DURATION_DAYS[period]
        if row.get("start_date") is not None and low <= (row["end_date"] - row["start_date"]).days <= high:
            out.append(row)
    return out


def _q4_window(annual: dict, quarters: list[dict]) -> list[dict]:
    """Canonical quarters near one annual (inside it plus neighbours), so each
    derive_q4 case stays bounded while still exercising the inside filter."""
    low = (annual.get("start_date") or annual["end_date"]) - timedelta(days=120)
    high = annual["end_date"] + timedelta(days=120)
    return [row for row in quarters if low <= row["end_date"] <= high]


def _metric_period_cases(cases: Cases, rows: list[dict], tag: str, metrics: Iterable[str]):
    for metric in metrics:
        concepts = facts.METRICS[metric]
        instant = metric in facts.INSTANT_METRICS
        quarter_rows = _metric_rows(rows, metric, "instant" if instant else "quarter")
        cases.add("pick_canonical", f"{tag}-{metric}-{'instant' if instant else 'quarter'}",
                  rows=quarter_rows, concepts=concepts)
        if instant:
            continue
        annual_rows = _metric_rows(rows, metric, "annual")
        cases.add("pick_canonical", f"{tag}-{metric}-annual", rows=annual_rows, concepts=concepts)
        if facts.default_unit(metric) != "USD" or metric in ("eps_diluted", "eps_basic", "shares_diluted"):
            continue
        canonical_quarters = facts.pick_canonical(quarter_rows, concepts)
        for annual in facts.pick_canonical(annual_rows, concepts):
            cases.add("derive_q4", f"{tag}-{metric}", annual=annual, quarters=_q4_window(annual, canonical_quarters))


def periods_cases() -> tuple[str, Cases]:
    cases = Cases()
    # ---- trailing_window: inclusive (end - start).days + 1 day counts.
    for tag, lengths in [("91-91-91-91", (91, 91, 91, 91)), ("98-91-91-91", (98, 91, 91, 91)),
                         ("91-92-92-90", (91, 92, 92, 90)), ("84-91-91-98", (84, 91, 91, 98)),
                         ("quarter-79-days", (79, 91, 91, 91)), ("quarter-80-days", (80, 91, 91, 91)),
                         ("quarter-99-days", (99, 91, 91, 91)), ("quarter-100-days", (100, 91, 91, 91)),
                         ("quarter-101-days", (101, 91, 91, 91)), ("span-349-days", (80, 90, 90, 89)),
                         ("span-350-days", (80, 90, 90, 90)), ("span-380-days", (95, 95, 95, 95)),
                         ("span-381-days", (95, 95, 95, 96))]:
        cases.add("trailing_window", tag, cells=_quarter_cells(lengths))
    mutations = {
        "missing-start": lambda cells: cells[0].update(start=None),
        "gap": lambda cells: cells[1].update(start=(date.fromisoformat(cells[1]["start"]) + timedelta(days=1)).isoformat()),
        "overlap": lambda cells: cells[1].update(start=(date.fromisoformat(cells[1]["start"]) - timedelta(days=1)).isoformat()),
        "reverse": lambda cells: cells.reverse(),
        "missing-quarter": lambda cells: cells.pop(),
        "fifth-quarter": lambda cells: cells.append(dict(cells[-1])),
        "mixed-unit": lambda cells: cells[0].update(unit="EUR"),
        "unknown-unit": lambda cells: cells[0].update(unit=None),
        "unknown-scope": lambda cells: cells[0].update(concept="IssuerUnknownEarnings", earnings_scope="unknown"),
        "mixed-scope": lambda cells: cells[0].update(concept="ProfitLoss"),
        "all-consolidated": lambda cells: [cell.update(concept="ProfitLoss") for cell in cells],
        "non-earnings": lambda cells: [cell.update(concept="Revenues") for cell in cells],
        "boolean": lambda cells: cells[0].update(value=True),
        "infinite": lambda cells: cells[0].update(value=float("inf")),
        "nan": lambda cells: cells[0].update(value=float("nan")),
        "float-value": lambda cells: cells[0].update(value=1.5),
        "decimal-value": lambda cells: cells[0].update(value=Decimal("1.5")),
        "string-value": lambda cells: cells[0].update(value="1.5"),
        "compact-date": lambda cells: cells[0].update(start=cells[0]["start"].replace("-", "")),
        "week-date": lambda cells: cells[0].update(start="2025-W14-2"),
        "datetime-string": lambda cells: cells[0].update(start=cells[0]["start"] + "T00:00"),
        "missing-end-key": lambda cells: cells[0].pop("end"),
        "non-dict-cell": lambda cells: cells.__setitem__(0, "F1"),
        "int-start": lambda cells: cells[0].update(start=20250401),
    }
    for tag, mutate in mutations.items():
        cells = _quarter_cells()
        mutate(cells)
        cases.add("trailing_window", tag, cells=cells)

    # ---- financial_values.trailing_year_start: same +1 convention, lenient parsing.
    def ranges(lengths, start="2025-04-01", overrides=()):
        cells = _quarter_cells(lengths, start)
        out = [[cell["start"], cell["end"]] for cell in cells]
        for index, position, value in overrides:
            out[index][position] = value
        return out
    for tag, lengths in [("91-91-91-91", (91, 91, 91, 91)), ("98-91-91-91", (98, 91, 91, 91)),
                         ("span-349-days", (80, 90, 90, 89)), ("span-350-days", (80, 90, 90, 90)),
                         ("span-380-days", (95, 95, 95, 95)), ("span-381-days", (95, 95, 95, 96)),
                         ("short-quarter-accepted", (30, 120, 120, 90))]:
        cases.add("trailing_year_start", tag, ranges=ranges(lengths))
    for tag, overrides in [("gap", [(1, 0, "2025-07-02")]), ("overlap", [(1, 0, "2025-06-30")]),
                           ("end-before-start", [(0, 1, "2025-03-31")]), ("none-start", [(0, 0, None)]),
                           ("empty-end", [(3, 1, "")]), ("compact-first-start", [(0, 0, "20250401")]),
                           ("week-date", [(0, 0, "2025-W14-2")]), ("bad-date", [(0, 0, "2025-02-30")]),
                           ("int-start", [(0, 0, 20250401)])]:
        cases.add("trailing_year_start", tag, ranges=ranges((91, 91, 91, 91), overrides=overrides))
    cases.add("trailing_year_start", "three-ranges", ranges=ranges((91, 91, 91, 91))[:3])
    cases.add("trailing_year_start", "empty", ranges=[])

    # ---- pick_canonical: priority and tie rules (tests/test_facts_logic.py).
    concepts = facts.METRICS["revenue"]
    end = date(2026, 6, 27)
    synthetic_picks = {
        "bank-net-revenues-lose": [_row(end, 94.0, frame="CY2026Q2", concept="RevenuesNetOfInterestExpense"),
                                   _row(end, 90.0, frame="CY2026Q2")],
        "frame-beats-later-filing": [_row(end, 94.0, filed=date(2026, 10, 30)),
                                     _row(end, 94.0, frame="CY2026Q2", filed=date(2026, 7, 31))],
        "latest-filing-wins": [_row(end, 93.9, filed=date(2026, 7, 31)), _row(end, 94.1, filed=date(2026, 10, 30))],
        "accession-tie-break": [_row(end, 1.0, filed=date(2026, 7, 31), accession="0000000001-26-000001"),
                                _row(end, 2.0, filed=date(2026, 7, 31), accession="0000000001-26-000002")],
        "exact-tie-keeps-input-order": [_row(end, 1.0, filed=date(2026, 7, 31)), _row(end, 2.0, filed=date(2026, 7, 31))],
        "exact-tie-reversed": [_row(end, 2.0, filed=date(2026, 7, 31)), _row(end, 1.0, filed=date(2026, 7, 31))],
        "unfiled-loses": [_row(end, 1.0, filed=None), _row(end, 2.0, filed=date(2020, 1, 1))],
        "missing-accession": [_row(end, 1.0, accession=None), _row(end, 2.0, accession="")],
        "unknown-concept-rank-0": [_row(end, 1.0, concept="Other"), _row(end, 2.0, concept="SalesRevenueNet")],
        "distinct-ends-newest-first": [_row(date(2026, 3, 28)), _row(date(2026, 6, 27)), _row(date(2025, 12, 27))],
        "empty": [],
    }
    for tag, rows in synthetic_picks.items():
        cases.add("pick_canonical", tag, rows=rows, concepts=concepts)
    cases.add("pick_canonical", "no-concepts", rows=synthetic_picks["unknown-concept-rank-0"], concepts=None)
    cases.add("pick_canonical", "frame-key-absent",
              rows=[{k: v for k, v in _row(end, 1.0).items() if k != "frame"}, _row(end, 2.0, frame=None)], concepts=concepts)

    # ---- derive_q4: structural proof, both lanes.
    for lane, cast in (("float", float), ("decimal", lambda value: Decimal(str(value)))):
        def book(**kwargs):
            annual, quarters = _q4_book(**kwargs)
            for row in [annual, *quarters]:
                row["val"] = cast(row["val"])
            return annual, quarters
        base_annual, base_quarters = book()
        cases.add("derive_q4", f"{lane}-base", annual=base_annual, quarters=base_quarters)
        for position in range(3):
            for days in (79, 80, 100, 101):
                lengths = [90, 90, 90]
                lengths[position] = days
                annual, quarters = book(lengths=tuple(lengths))
                cases.add("derive_q4", f"{lane}-q{position + 1}-{days}-days", annual=annual, quarters=quarters)
        for days in (79, 80, 100, 101):
            annual, quarters = book(remainder=days)
            cases.add("derive_q4", f"{lane}-remainder-{days}-days", annual=annual, quarters=quarters)
        for tag, kwargs in [("53-week-first-quarter", dict(lengths=(97, 90, 90), remainder=90)),
                            ("52-week", dict(lengths=(90, 90, 90), remainder=90)),
                            ("gap", dict(gaps=(0, 1, 0))), ("overlap", dict(gaps=(0, -1, 0))),
                            ("late-first-start", dict(gaps=(1, 0, 0))),
                            ("negative-q4", dict(annual_value=100.0)),
                            ("fractional", dict(values=(0.1, 0.2, 0.3), annual_value=1.0))]:
            annual, quarters = book(**kwargs)
            cases.add("derive_q4", f"{lane}-{tag}", annual=annual, quarters=quarters)
        annual, quarters = book()
        cases.add("derive_q4", f"{lane}-two-quarters", annual=annual, quarters=quarters[:2])
        prior = _row(date(2024, 6, 29), cast(80.0), date(2024, 3, 31))
        cases.add("derive_q4", f"{lane}-prior-year-quarter-excluded", annual=annual, quarters=[prior, *quarters])
        extra = _row(date(2025, 9, 20), cast(1.0), date(2025, 7, 1))
        cases.add("derive_q4", f"{lane}-four-inside", annual=annual, quarters=[*quarters, extra])
        cases.add("derive_q4", f"{lane}-annual-without-start", annual={**annual, "start_date": None}, quarters=quarters)
        cases.add("derive_q4", f"{lane}-unordered-input", annual=annual, quarters=list(reversed(quarters)))
        cases.add("derive_q4", f"{lane}-quarter-without-start",
                  annual=annual, quarters=[{**quarters[0], "start_date": None}, *quarters[1:]])
        for tag, concepts_used in [("earnings-parent", ("NetIncomeLoss",) * 4),
                                   ("earnings-consolidated", ("ProfitLoss",) * 4),
                                   ("earnings-mixed", ("NetIncomeLoss", "NetIncomeLoss", "ProfitLoss", "NetIncomeLoss"))]:
            annual, quarters = book(concept=concepts_used[0])
            for row, concept in zip(quarters, concepts_used[1:]):
                row["concept"] = concept
            cases.add("derive_q4", f"{lane}-{tag}", annual=annual, quarters=quarters)
        annual, quarters = book()
        cases.add("derive_q4", f"{lane}-unit-mismatch", annual={**annual, "unit": "USD"},
                  quarters=[{**quarters[0], "unit": "EUR"}, *quarters[1:]])
        cases.add("derive_q4", f"{lane}-bool-quarter", annual=annual, quarters=[{**quarters[0], "val": True}, *quarters[1:]])
        ytd = _ytd_rows(Decimal if lane == "decimal" else float)
        series = statements.canonical_series(statements.line_item("revenue"), ytd)
        ytd_annual = series["annual"][0]
        ytd_quarters = [row for row in series["quarter"] if row["end_date"] < ytd_annual["end_date"]]
        cases.add("derive_q4", f"{lane}-ytd-derived-inputs", annual=ytd_annual, quarters=ytd_quarters)
        tampered = [dict(row) for row in ytd_quarters]
        tampered[-1]["val"] = tampered[-1]["val"] + cast(1)
        cases.add("derive_q4", f"{lane}-ytd-derived-input-does-not-recompute", annual=ytd_annual, quarters=tampered)
    annual, quarters = _q4_book()
    cases.add("derive_q4", "float-infinite-annual", annual={**annual, "val": float("inf")}, quarters=quarters)
    cases.add("derive_q4", "float-nan-quarter", annual=annual, quarters=[{**quarters[0], "val": float("nan")}, *quarters[1:]])
    cases.add("derive_q4", "mixed-lanes-decimal-annual-float-quarters",
              annual={**annual, "val": Decimal("400")}, quarters=quarters)
    cases.add("derive_q4", "decimal-28-digits",
              annual={**annual, "val": Decimal("1234567890123456789012345678")},
              quarters=[{**row, "val": Decimal("123456789012345678901234567.8")} for row in quarters])

    # ---- real rows: Apple fixture (float lane) and the demo books (Decimal lane).
    _metric_period_cases(cases, _apple_rows(), "apple", facts.METRICS)
    for ticker in sorted(demo_data.COMPANIES):
        _metric_period_cases(cases, demo_financials.raw_rows(ticker), f"demo-{ticker.lower()}", ("revenue", "net_income"))
    # ---- derive_q4 with the year's first as-filed row (S4.9), appended so
    # every earlier case keeps its id. The book's quarters are filed before
    # its year; the original is the year as first filed, before the annual row.
    for lane, cast in (("float", float), ("decimal", lambda value: Decimal(str(value)))):
        annual, quarters = _q4_book()
        annual["val"] = cast(annual["val"])
        for row in quarters:
            row["val"] = cast(row["val"])
        original = {**annual, "val": cast(410.0), "filed": annual["filed"] - timedelta(days=300),
                    "accession": "0000000000-00-000009"}
        cases.add("derive_q4", f"{lane}-restated-year-after-quarters", annual=annual, quarters=quarters, original=original)
        cases.add("derive_q4", f"{lane}-year-equal-to-original", annual=annual, quarters=quarters,
                  original={**original, "val": annual["val"]})
        cases.add("derive_q4", f"{lane}-quarters-in-the-restating-filing",
                  annual=annual, quarters=[{**row, "filed": annual["filed"]} for row in quarters], original=original)
        cases.add("derive_q4", f"{lane}-one-quarter-filed-before-the-year",
                  annual=annual, quarters=[quarters[0], *({**row, "filed": annual["filed"]} for row in quarters[1:])],
                  original=original)
        cases.add("derive_q4", f"{lane}-original-none", annual=annual, quarters=quarters, original=None)
        cases.add("derive_q4", f"{lane}-annual-without-filed", annual={**annual, "filed": None}, quarters=quarters,
                  original=original)
        cases.add("derive_q4", f"{lane}-quarters-without-filed", annual=annual,
                  quarters=[{**row, "filed": None} for row in quarters], original=original)
        cases.add("derive_q4", f"{lane}-restated-but-structurally-invalid", annual=annual, quarters=quarters[:2],
                  original=original)
    return ("trailing windows and Q4 derivation: tests/test_ttm_periods.py quarters() at the 79/80/99/100/101 and "
            "349/350/380/381 day boundaries, 52/53-week mixes, gaps, overlaps and invalid cells; "
            "tests/test_facts_logic.py priority rules; synthetic Q4 books in the float and Decimal lanes (incl. YTD-"
            "derived inputs, earnings attribution, mixed lanes); every metric of " + APPLE_FIXTURE + " (float lane, "
            "rows filtered as facts._fetch would, fixture order); revenue and net income of every "
            "fa/demo_financials.py book (Decimal lane). derive_q4 quarters are the canonical quarters within 120 days "
            "of the annual"), cases


def valuation_cases() -> tuple[str, Cases]:
    cases = Cases()
    base = dict(market_cap=3e12, total_debt=1e11, cash_and_securities=2e11, ttm_ebitda=1.5e11, price=200.0,
                currency="USD", observed_on="2026-09-04", debt_period_end="2026-06-27", cash_period_end="2026-06-27",
                ebitda_period_end="2026-06-27", sources_complete=True, source_filed_dates=["2026-08-01", "2025-10-31"])
    variants = {
        "base": {}, "apple-scale": dict(market_cap=3.0e12, total_debt=101.698e9, cash_and_securities=133.0e9,
                                        ttm_ebitda=143.67e9),
        "fractions": dict(market_cap=0.1, total_debt=0.2, cash_and_securities=0.3, ttm_ebitda=0.7),
        "net-cash-negative-multiple": dict(market_cap=1e9, total_debt=0.0, cash_and_securities=5e9, ttm_ebitda=1e9),
        "int-inputs": dict(market_cap=3, total_debt=1, cash_and_securities=2, ttm_ebitda=1, price=200),
        "missing-cap": dict(market_cap=None), "missing-debt": dict(total_debt=None),
        "missing-cash": dict(cash_and_securities=None), "missing-ebitda": dict(ttm_ebitda=None),
        "missing-all": dict(market_cap=None, total_debt=None, cash_and_securities=None, ttm_ebitda=None,
                            price=None, currency=None, observed_on=None),
        "price-none": dict(price=None), "price-zero": dict(price=0.0), "price-negative": dict(price=-1.0),
        "price-nan": dict(price=float("nan")),
        "cap-zero": dict(market_cap=0.0), "cap-negative": dict(market_cap=-5.0), "cap-negative-zero": dict(market_cap=-0.0),
        "currency-eur": dict(currency="EUR"), "currency-gbp-pence": dict(currency="GBp"),
        "currency-lowercase": dict(currency="usd"), "currency-none": dict(currency=None),
        "undated": dict(observed_on=None), "sources-incomplete": dict(sources_complete=False),
        "debt-after-observation": dict(debt_period_end="2026-09-05"),
        "ebitda-after-observation": dict(ebitda_period_end="2026-12-31"),
        "filing-after-observation": dict(source_filed_dates=["2026-08-01", "2026-09-05"]),
        "filing-on-observation-day": dict(source_filed_dates=["2026-09-04"]),
        "unpadded-period-end-string-order": dict(debt_period_end="2026-9-30"),
        "none-filed-dates-skipped": dict(source_filed_dates=[None, ""]),
        "no-filed-dates": dict(source_filed_dates=[]),
        "ebitda-zero": dict(ttm_ebitda=0.0), "ebitda-negative": dict(ttm_ebitda=-1.0),
        "ebitda-negative-zero": dict(ttm_ebitda=-0.0),
        "cash-period-differs": dict(cash_period_end="2026-03-28"),
        "ebitda-period-differs": dict(ebitda_period_end="2026-03-28"),
        "debt-period-none": dict(debt_period_end=None),
        "all-period-ends-none": dict(debt_period_end=None, cash_period_end=None, ebitda_period_end=None),
        "overflow": dict(market_cap=1.7e308, total_debt=1.7e308, cash_and_securities=0.0, ttm_ebitda=1.0),
        "cap-nan": dict(market_cap=float("nan")), "ebitda-nan": dict(ttm_ebitda=float("nan")),
        "debt-inf": dict(total_debt=float("inf")), "ebitda-inf": dict(ttm_ebitda=float("inf")),
        "order-missing-before-price": dict(market_cap=None, price=0.0, currency="EUR"),
        "order-price-before-cap": dict(market_cap=-1.0, price=0.0),
        "order-cap-before-currency": dict(market_cap=-1.0, currency="EUR"),
        "order-currency-before-time": dict(currency="EUR", observed_on=None),
        "order-time-before-sources": dict(observed_on=None, sources_complete=False),
        "order-sources-before-dates": dict(sources_complete=False, debt_period_end="2026-12-31"),
        "order-dates-before-ebitda": dict(ttm_ebitda=-1.0, ebitda_period_end="2026-12-31"),
        "order-ebitda-before-period-match": dict(ttm_ebitda=0.0, cash_period_end="2026-03-28"),
    }
    for tag, change in variants.items():
        cases.add("ev_to_ebitda", tag, **{**base, **change})
    return ("fa/valuation.py ev_to_ebitda: realistic and fractional inputs, every guard and each adjacent pair of "
            "guards in order, string date comparison, non-finite inputs"), cases


# ------------------------------------------------------------- corpus I/O --

def _env_file() -> Path | None:
    """The main checkout's .env (worktrees share its git common dir)."""
    candidates = [ROOT / ".env"]
    try:
        common = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=ROOT,
                                capture_output=True, text=True, check=True).stdout.strip()
        candidates.append(Path(common).parent / ".env")
    except (OSError, subprocess.CalledProcessError):
        pass
    return next((path for path in candidates if path.is_file()), None)


def corpus_connection(env_file: Path | None):
    """A read-only connection to the local corpus copy. Never prints the URL."""
    from urllib.parse import urlparse

    from dotenv import dotenv_values
    import psycopg

    path = env_file or _env_file()
    url = (dotenv_values(path).get("DATABASE_URL") if path else None) or os.environ.get("DATABASE_URL")
    if not url:
        raise GoldenError("DATABASE_URL is not set in the main checkout's .env")
    if urlparse(url).hostname not in ("127.0.0.1", "localhost", "::1"):
        raise GoldenError("--corpus reads only the local corpus copy; DATABASE_URL is not a local host")
    return psycopg.connect(url, options="-c default_transaction_read_only=on", connect_timeout=10)


def corpus_snapshot(conn) -> dict:
    companies = conn.execute("select count(*) from companies").fetchone()[0]
    fact_count, max_filed = conn.execute("select count(*), max(filed) from facts").fetchone()
    return {"companies": companies, "facts": fact_count, "max_filed": max_filed.isoformat() if max_filed else None}


def _snapshot_words(snapshot: dict) -> str:
    return (f"local corpus copy (read-only, 127.0.0.1:5433/postgres): {snapshot['companies']} companies, "
            f"{snapshot['facts']} facts, max filed {snapshot['max_filed']}")


def corpus_tables(conn, ticker: str) -> tuple[dict, dict]:
    """The app's statement load (api/services/financials.py _live_tables via
    statements.build_statements), with the look-back measured from CORPUS_AS_OF."""
    cik, _name, _canonical = facts.lookup_company(conn, ticker)
    fiscal_year_end = conn.execute("select fiscal_year_end from companies where cik = %s", (cik,)).fetchone()[0]
    year_end = fiscal.fiscal_year_end_month(fiscal_year_end)
    wanted = statements.statements_for(list(statements.STATEMENTS))
    since = CORPUS_AS_OF - timedelta(days=statements._LOOKBACK_DAYS)
    rows = statements.fetch_statement_rows(conn, int(cik), wanted, since=since)
    identities = fiscal_identity.load_identities(conn, int(cik))
    tables = {kind: statements.build_from_rows(rows, kind, statements.Horizon(**HORIZON), cik=int(cik),
                                               year_end_month=year_end, fiscal_identities=identities)
              for kind in wanted}
    statements.number_cells(tables)
    max_filed = max((row["filed"] for row in rows if row.get("filed")), default=None)
    recorded = {"source": "corpus", "horizon": HORIZON, "ticker": ticker, "cik": int(cik),
                "fiscal_year_end": fiscal_year_end, "year_end_month": year_end, "as_of": CORPUS_AS_OF,
                "since": since, "row_count": len(rows), "max_filed": max_filed, "identity_count": len(identities)}
    return recorded, tables


def corpus_sample_rows(conn, ticker: str) -> list[tuple[str, str, list[dict]]]:
    """Bounded raw rows (Decimal values) per sample metric, via facts._fetch."""
    cik = int(facts.lookup_company(conn, ticker)[0])
    out = []
    for metric in CORPUS_SAMPLE_METRICS:
        for period, since in (("quarter", CORPUS_SAMPLE_QUARTERS_FROM), ("annual", CORPUS_SAMPLE_ANNUALS_FROM)):
            rows = facts._fetch(conn, cik, facts.METRICS[metric], facts.default_unit(metric), period, None)
            out.append((metric, period, [row for row in rows if row["end_date"] >= since]))
    return out


# ---------------------------------------------------------------- groups --

@dataclasses.dataclass
class Group:
    name: str
    inputs: str
    cases: list[dict]


class Workspace:
    """Generated groups in this run, falling back to committed golden files."""

    def __init__(self, source_dir: Path):
        self.source_dir = source_dir
        self.generated: dict[str, Group] = {}
        self._loaded: dict[str, dict] = {}

    def file(self, group: str) -> dict:
        if group not in self._loaded:
            path = self.source_dir / f"{group}.json"
            if not path.exists():
                raise GoldenError(f"{path} is missing; run with --corpus to capture corpus inputs")
            self._loaded[group] = json.loads(path.read_text())
        return self._loaded[group]

    def lookup(self, group: str, case_id: str) -> dict:
        cases = self.generated[group].cases if group in self.generated else self.file(group)["cases"]
        for case in cases:
            if case["id"] == case_id:
                return case
        raise GoldenError(f"{group} has no case {case_id}")

    def build(self, name: str, inputs: str, cases: Cases) -> Group:
        group = Group(name, inputs, [])
        self.generated[name] = group
        group.cases = [run_case(name, case_id, fn, args, self.lookup) for case_id, fn, args in cases.items]
        return group


TIER1 = (("fiscal", fiscal_cases), ("labels", labels_cases), ("ops", ops_cases),
         ("fiscal_identity", fiscal_identity_cases), ("earnings", earnings_cases),
         ("periods", periods_cases), ("valuation", valuation_cases))


def _source_names() -> list[str]:
    return (["apple_fixture"] + [f"demo_{ticker.lower()}" for ticker in DEMO_ANALYTICS_TICKERS]
            + [ticker.lower() for ticker in CORPUS_TICKERS + COVERAGE_TICKERS])


def all_group_names() -> list[str]:
    names = [name for name, _ in TIER1] + ["periods_corpus"]
    names += [f"statements_{source}" for source in _source_names()]
    names += [f"analytics_{source}" for source in _source_names()]
    return names


def build_periods_corpus(workspace: Workspace, conn, snapshot: dict | None) -> Group:
    """Corpus raw-row cases: from the database under --corpus, otherwise
    replayed from the committed file's recorded arguments."""
    if conn is None:
        stored = workspace.file("periods_corpus")
        group = Group("periods_corpus", stored["inputs"], [])
        workspace.generated["periods_corpus"] = group
        for case in stored["cases"]:
            result, error = replay("periods_corpus", case, workspace.lookup)
            group.cases.append({"id": case["id"], "fn": case["fn"], "args": case["args"], "result": result, "error": error})
        return group
    cases = Cases()
    for ticker in CORPUS_TICKERS:
        for metric, period, rows in corpus_sample_rows(conn, ticker):
            concepts = facts.METRICS[metric]
            tag = f"{ticker.lower()}-{metric}-{period}"
            cases.add("pick_canonical", tag, rows=rows, concepts=concepts)
            if period == "quarter":
                canonical_quarters = facts.pick_canonical(rows, concepts)
            else:
                for annual in facts.pick_canonical(rows, concepts):
                    cases.add("derive_q4", f"{ticker.lower()}-{metric}", annual=annual,
                              quarters=_q4_window(annual, canonical_quarters))
    inputs = (_snapshot_words(snapshot) + f"; facts._fetch rows (Decimal values, SQL order) for "
              f"{', '.join(CORPUS_SAMPLE_METRICS)} of the 20 benchmark issuers, quarters ending on or after "
              f"{CORPUS_SAMPLE_QUARTERS_FROM}, annuals on or after {CORPUS_SAMPLE_ANNUALS_FROM}; derive_q4 quarters "
              "are the canonical quarters within 120 days of the annual")
    return workspace.build("periods_corpus", inputs, cases)


def build_statements_group(workspace: Workspace, source: str, conn, snapshot: dict | None) -> Group | None:
    name = f"statements_{source}"
    cases = Cases()
    if source == "apple_fixture":
        cases.add("statement_tables", "apple-fixture", source="fixture", horizon=HORIZON, path=APPLE_FIXTURE)
        return workspace.build(name, f"{APPLE_FIXTURE} rows (float lane), statements.Horizon(8, 5), legacy labels "
                               "(no cik, year end inferred), numbered with statements.number_cells", cases)
    if source.startswith("demo_"):
        ticker = source.removeprefix("demo_").upper()
        cases.add("statement_tables", f"demo-{ticker.lower()}", source="demo", horizon=HORIZON, ticker=ticker)
        return workspace.build(name, f"fa/demo_financials.py built_statements({ticker!r}, Horizon(8, 5)) (Decimal-lane "
                               "rows), numbered with statements.number_cells", cases)
    if conn is None:
        return None  # a recorded input: the committed file stays as it is
    recorded, tables = corpus_tables(conn, source.upper())
    case_id = cases.add("statement_tables", f"corpus-{source}", **recorded)
    group = Group(name, "", [])
    workspace.generated[name] = group
    group.inputs = (_snapshot_words(snapshot) + f"; {source.upper()} cik {recorded['cik']}, fiscal_year_end "
                    f"{recorded['fiscal_year_end']} -> year_end_month {recorded['year_end_month']}, "
                    f"{recorded['row_count']} statement rows since {recorded['since']} (as of {CORPUS_AS_OF}), "
                    f"{recorded['identity_count']} fiscal identities; loader statements.fetch_rows + "
                    "fiscal_identity.load_identities + statements.build_from_rows(Horizon(8, 5)) + "
                    "statements.number_cells, as api/services/financials.py builds them; recorded input, not "
                    "rebuilt offline")
    group.cases = [{"id": case_id, "fn": "statement_tables", "args": encode(recorded), "result": encode(tables), "error": None}]
    return group


def build_analytics_group(workspace: Workspace, source: str) -> Group:
    name = f"analytics_{source}"
    statements_group = f"statements_{source}"
    statements_case = workspace.lookup(statements_group, workspace_case_id(workspace, statements_group))
    tables = Ref(f"{statements_group}#{statements_case['id']}", decode(statements_case["result"]))
    cases = Cases()
    off = cases.add("analyze", "review-off", tables=tables, start=1, change=None, review=False)
    on = cases.add("analyze", "review-on", tables=tables, start=1, change=None, review=True)
    if source == "apple_fixture":
        cases.add("analyze", "change-operating-cash-flow-q3", tables=tables, start=1, change=list(APPLE_BRIDGE), review=False)
    group = workspace.build(name, f"analytics.analyze over the tables of {statements_group} (args.tables is a $ref "
                            "to that case's result); review off and on" + ("; the change bridge "
                            f"{APPLE_BRIDGE} that tests/test_change_bridge.py exercises" if source == "apple_fixture" else "")
                            + "; the review-off derived list is stored as a $ref prefix of the review-on list "
                            "when it is one", cases)
    # Store the review-off derived facts as a reference to the identical
    # leading facts of the review-on result (they are allocated first).
    by_id = {case["id"]: case for case in group.cases}
    derived_off, derived_on = by_id[off]["result"]["derived"], by_id[on]["result"]["derived"]
    if (by_id[off]["error"] is None and by_id[on]["error"] is None
            and first_difference(derived_off, derived_on[:len(derived_off)]) is None):
        by_id[off]["result"]["derived"] = {"$ref": f"{name}#{on}", "field": "derived", "take": len(derived_off)}
    return group


def workspace_case_id(workspace: Workspace, group: str) -> str:
    cases = workspace.generated[group].cases if group in workspace.generated else workspace.file(group)["cases"]
    return cases[0]["id"]


# ----------------------------------------------------------------- output --

def source_commit() -> str:
    try:
        sha = subprocess.run(["git", "log", "-1", "--format=%H", "--", *CAPTURED_PATHS], cwd=ROOT,
                             capture_output=True, text=True, check=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--", *CAPTURED_PATHS], cwd=ROOT,
                               capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return (sha or "unknown") + ("+dirty" if dirty else "")


METADATA_KEYS = ("python", "source_commit")


def render(group: Group, commit: str) -> str:
    head = {"schema": SCHEMA, "group": group.name, "generated_by": GENERATED_BY,
            "python": platform.python_version(), "source_commit": commit, "inputs": group.inputs}
    lines = ["{"] + [f" {json.dumps(key)}: {dumps(value)}," for key, value in head.items()] + [' "cases": [']
    body = ",\n".join(dumps(case) for case in group.cases)
    return "\n".join(lines) + "\n" + (body + "\n" if body else "") + " ]\n}\n"


def _comparable(text: str) -> str:
    """File text without the provenance lines (interpreter and commit)."""
    return "\n".join(line for line in text.splitlines()
                     if not any(line.startswith(f' "{key}": ') for key in METADATA_KEYS))


def describe_difference(old_text: str, new_text: str) -> str:
    try:
        old, new = json.loads(old_text), json.loads(new_text)
    except json.JSONDecodeError as error:
        return f"unreadable file ({error})"
    if old.get("inputs") != new.get("inputs"):
        return "inputs line changed"
    old_cases = {case["id"]: case for case in old["cases"]}
    new_ids = [case["id"] for case in new["cases"]]
    if list(old_cases) != new_ids:
        missing = [case_id for case_id in old_cases if case_id not in new_ids][:3]
        added = [case_id for case_id in new_ids if case_id not in old_cases][:3]
        return f"case list changed (removed {missing}, added {added})"
    for case in new["cases"]:
        difference = first_difference(old_cases[case["id"]], case)
        if difference:
            return f"case {case['id']}: {difference}"
    return "formatting differs"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--check", action="store_true", help="compare with the committed files; write nothing")
    parser.add_argument("--corpus", action="store_true", help="re-read corpus inputs from the local corpus copy")
    parser.add_argument("--groups", default="*", help="comma-separated group names or shell patterns")
    parser.add_argument("--out", type=Path, default=GOLDEN_DIR, help="output directory (default tests/golden/calc)")
    parser.add_argument("--env-file", type=Path, default=None, help="file holding DATABASE_URL (default: main checkout .env)")
    options = parser.parse_args(argv)
    patterns = [pattern.strip() for pattern in options.groups.split(",") if pattern.strip()]
    wanted = [name for name in all_group_names() if any(fnmatch.fnmatchcase(name, pattern) for pattern in patterns)]
    if not wanted:
        parser.error(f"no group matches {options.groups!r}; groups: {', '.join(all_group_names())}")

    workspace = Workspace(GOLDEN_DIR)
    conn = corpus_connection(options.env_file) if options.corpus else None
    snapshot = corpus_snapshot(conn) if conn is not None else None
    groups: list[Group] = []
    try:
        for name, builder in TIER1:
            if name in wanted:
                inputs, cases = builder()
                groups.append(workspace.build(name, inputs, cases))
        if "periods_corpus" in wanted:
            groups.append(build_periods_corpus(workspace, conn, snapshot))
        for source in _source_names():
            name = f"statements_{source}"
            if name in wanted or f"analytics_{source}" in wanted:
                # Corpus tables without --corpus are recorded inputs: None keeps the committed file.
                group = build_statements_group(workspace, source, conn, snapshot)
                if group is not None and name in wanted:
                    groups.append(group)
        for source in _source_names():
            if f"analytics_{source}" in wanted:
                groups.append(build_analytics_group(workspace, source))
    finally:
        if conn is not None:
            conn.close()

    commit = source_commit()
    failures = []
    for group in groups:
        text = render(group, commit)
        path = options.out / f"{group.name}.json"
        if options.check:
            if not path.exists():
                failures.append(f"{group.name}: missing {path}")
            elif _comparable(path.read_text()) != _comparable(text):
                failures.append(f"{group.name}: {describe_difference(path.read_text(), text)}")
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    if options.check:
        for failure in failures:
            print(f"golden mismatch: {failure}", file=sys.stderr)
        print(f"checked {len(groups)} groups, {sum(len(group.cases) for group in groups)} cases: "
              f"{len(failures)} differ", file=sys.stderr if failures else sys.stdout)
        return 1 if failures else 0
    print(f"wrote {len(groups)} groups, {sum(len(group.cases) for group in groups)} cases to {options.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

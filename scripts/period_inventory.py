#!/usr/bin/env python3
"""Read-only period and TTM inventory over the declared universe (phase 4, C4).

For every company in the local corpus ``companies`` table:

* every statement period (income, balance sheet, cash flow columns built by
  the ``corpus_tables`` loader the golden and shadow scripts use) with its
  label and fiscal-identity status: proven, or withheld with the exact rule
  from ``fa.fiscal_identity.explain_identities`` (invalid, ambiguous,
  repeated_name, out_of_sequence, row_cap) or, when no own-period row binds
  the end, why not;
* every trailing-four-quarter (TTM) derived fact ``fa.analytics.analyze``
  returns (review off), with its four constituent quarters, checked for
  (a) four consecutive fiscal quarters, (b) no missing or duplicated quarter,
  (c) a 350-380 day span and (d) at a fiscal Q4, agreement with the filed
  fiscal-year amount of the same line (exact equality or the difference);
* the TTM candidates the analysis withholds (``trailing_window`` rejects the
  window, or the earnings-attribution gate drops it), by line and label.

Violations are findings, not fixes: the TTM window rule (``trailing_window``,
commit 61a0e39) is the current rule.

Usage (from the repository root):

    python scripts/period_inventory.py --today 2026-10-15 --out-dir docs/coverage
    python scripts/period_inventory.py --today 2026-10-15 --tickers AAPL,KR --out-dir /tmp/pi

Outputs: ``PERIOD-TTM-INVENTORY-<today>.json`` (gzip-compressed above 8 MB) and
``PERIOD-TTM-INVENTORY-<today>.md``. Read-only: the corpus session runs with
``default_transaction_read_only = on``; the EDGAR cache is read by path.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import copy
from datetime import date, timedelta
from pathlib import Path
import re
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import coverage_matrix as cm  # noqa: E402

SCHEMA = "fa-period-ttm-inventory-v1"
GENERATED_BY = "scripts/period_inventory.py"
QUARTER_DAYS = (80, 100)
SPAN_DAYS = (350, 380)
_LABEL = re.compile(r"^(?:Q(?P<q>[1-4]) (?P<qy>\d{4})|FY(?P<fy>\d{4}))$")
CODE_PATHS = cm.CODE_PATHS + ("scripts/period_inventory.py",)


# ------------------------------------------------------------ pure checks --

def parse_label(label: str | None) -> tuple[int, int | None] | None:
    match = _LABEL.match(label or "")
    if not match:
        return None
    if match.group("fy"):
        return int(match.group("fy")), None
    return int(match.group("qy")), int(match.group("q"))


def next_quarter(label: str) -> str | None:
    parsed = parse_label(label)
    if not parsed or parsed[1] is None:
        return None
    year, quarter = parsed
    return f"Q{quarter + 1} {year}" if quarter < 4 else f"Q1 {year + 1}"


def _days(start: str | None, end: str | None) -> int | None:
    try:
        return (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
    except (TypeError, ValueError):
        return None


def check_window(quarters: list[dict]) -> dict:
    """Checks (a)-(c) on four constituents, oldest first.

    Each constituent has ``label``, ``start`` and ``end``. Returns every check
    with its result and the measured values, plus ``violations`` (names)."""
    labels = [q.get("label") for q in quarters]
    spans = [_days(q.get("start"), q.get("end")) for q in quarters]
    keys = [(q.get("start"), q.get("end")) for q in quarters]
    consecutive_labels = (len(quarters) == 4 and all(parse_label(label) and parse_label(label)[1]
                                                     for label in labels)
                          and all(next_quarter(a) == b for a, b in zip(labels, labels[1:])))
    contiguous_dates = len(quarters) == 4 and all(
        _days(left.get("end"), right.get("start")) == 2 for left, right in zip(quarters, quarters[1:]))
    complete = (len(quarters) == 4 and len(set(labels)) == 4 and len(set(keys)) == 4
                and all(span is not None and QUARTER_DAYS[0] <= span <= QUARTER_DAYS[1] for span in spans))
    span = _days(quarters[0].get("start"), quarters[-1].get("end")) if quarters else None
    checks = {
        "a_consecutive_fiscal_quarters": {"ok": bool(consecutive_labels and contiguous_dates),
                                          "labels_consecutive": bool(consecutive_labels),
                                          "dates_contiguous": bool(contiguous_dates)},
        "b_complete_no_duplicates": {"ok": bool(complete), "count": len(quarters),
                                     "distinct_labels": len(set(labels)), "quarter_days": spans},
        "c_span_350_380": {"ok": span is not None and SPAN_DAYS[0] <= span <= SPAN_DAYS[1], "days": span},
    }
    return checks


def check_fiscal_year(label: str, ttm_value: float, window: tuple[str, str], annual: dict | None) -> dict:
    """Check (d): at a fiscal Q4, the TTM against the same line's FY cell.

    Reports exact float equality or the difference (TTM minus FY); no
    tolerance is applied. ``applies`` is False away from Q4 or without a FY
    cell."""
    parsed = parse_label(label)
    if not parsed or parsed[1] != 4:
        return {"applies": False, "why": "not_fiscal_q4"}
    if annual is None:
        return {"applies": False, "why": "no_fy_cell"}
    fy_value = float(annual["value"])
    difference = ttm_value - fy_value
    same_window = (annual.get("start"), annual.get("end")) == window
    return {"applies": True, "fy_label": f"FY{parsed[0]}", "fy_value": fy_value,
            "fy_start": annual.get("start"), "fy_end": annual.get("end"),
            "exact_equal": difference == 0.0, "difference": difference,
            "relative_difference": (difference / fy_value) if fy_value else None,
            "same_window": same_window}


def violations_of(checks: dict, fiscal_year: dict, metadata_ok: bool) -> list[str]:
    out = [name for name, result in checks.items() if not result["ok"]]
    if fiscal_year.get("applies") and not fiscal_year["exact_equal"]:
        out.append("d_q4_ttm_differs_from_fy")
    if fiscal_year.get("applies") and not fiscal_year["same_window"]:
        out.append("d_q4_window_differs_from_fy_period")
    if not metadata_ok:
        out.append("e_fact_window_differs_from_constituents")
    return out


def identity_status(kind: str, end: str, explanation: dict, sec_report: dict | None,
                    corpus_filing: dict | None, fact_accessions: set | frozenset) -> dict:
    """A statement period's fiscal-identity status and the exact rule.

    ``proven``: the explanation proves the end (an annual column needs an
    annual identity). Otherwise ``withheld`` with the explain rule (invalid,
    ambiguous, repeated_name, out_of_sequence, row_cap),
    ``quarter_identity_for_annual_period``,
    or, when no own-period row binds the end, one of
    ``no_sec_report_at_end`` (SEC lists no 10-K/10-Q reporting this end),
    ``own_period_filing_not_registered`` (SEC lists it; the corpus `filings`
    table does not hold it), ``own_period_filing_has_no_stored_facts`` (held,
    but no stored fact comes from it) or ``no_fact_at_report_date`` (its
    stored facts do not end on its report date)."""
    entry = explanation.get("ends", {}).get(end)
    if entry is not None and entry["status"] == "proven":
        identity = entry["identity"]
        if kind == "annual" and identity["period_kind"] != "annual":
            return {"status": "withheld", "rule": "quarter_identity_for_annual_period",
                    "accessions": identity["accessions"]}
        name = (f"FY{identity['fiscal_year']}" if kind == "annual"
                else f"Q{identity['fiscal_quarter']} {identity['fiscal_year']}")
        return {"status": "proven", "name": name, "accessions": identity["accessions"]}
    if entry is not None:
        return {"status": "withheld", **{key: value for key, value in entry.items() if key != "status"}}
    if sec_report is None:
        return {"status": "withheld", "rule": "no_own_period_row", "why": "no_sec_report_at_end"}
    if corpus_filing is None:
        return {"status": "withheld", "rule": "no_own_period_row", "why": "own_period_filing_not_registered",
                "accession": sec_report["accession"], "form": sec_report["form"]}
    if sec_report["accession"] not in fact_accessions:
        return {"status": "withheld", "rule": "no_own_period_row",
                "why": "own_period_filing_has_no_stored_facts", "accession": sec_report["accession"]}
    return {"status": "withheld", "rule": "no_own_period_row", "why": "no_fact_at_report_date",
            "accession": sec_report["accession"]}


def label_agrees(label: str, status: dict) -> bool:
    """The statement label is the proven name, or an exact-date label when withheld."""
    if status["status"] == "proven":
        return label == status["name"]
    return parse_label(label) is None


# ------------------------------------------------------------ per company --

def statement_periods(tables: dict) -> list[dict]:
    """Every column across the three statements, by period key, oldest first."""
    periods: dict[str, dict] = {}
    for name in ("income", "balance", "cash_flow"):
        for period in (tables.get(name) or {}).get("periods", []):
            entry = periods.setdefault(period["key"], {
                "key": period["key"], "kind": period["kind"], "end": period["end"],
                "label": period["label"], "statements": [], "starts": {}})
            entry["statements"].append(name)
            if period.get("start"):
                entry["starts"][name] = period["start"]
            if entry["label"] != period["label"]:
                entry.setdefault("other_labels", {})[name] = period["label"]
    return sorted(periods.values(), key=lambda p: (p["kind"] != "quarter", p["end"]))


def evidence_cells(tables: dict) -> dict[str, dict]:
    """F# -> the cell with its statement, line and period label."""
    out = {}
    for name in ("income", "balance", "cash_flow"):
        table = tables.get(name) or {}
        for line in table.get("lines", []):
            for period in table.get("periods", []):
                cell = line["cells"].get(period["key"])
                if cell and cell.get("evidence_id"):
                    out[cell["evidence_id"]] = {"statement": name, "line": line["key"], "cell": cell,
                                                "label": period["label"], "period_key": period["key"]}
    return out


def non_periodic_cells(tables: dict) -> list[dict]:
    """Statement cells whose source filing is not a periodic report
    (``fa.facts.is_periodic_form``): a proxy statement, an 8-K or any other
    form. S4.8 read facts from periodic reports only; since S4.9 an 8-K row
    that restates a period the issuer's periodic reports cover is read too
    (``fa.facts.admitted_restatements``), so only 8-K forms should appear."""
    from fa import facts
    return [{"statement": entry["statement"], "line": entry["line"], "label": entry["label"],
             "form": entry["cell"].get("form"), "accession": entry["cell"].get("accession"),
             "value": entry["cell"].get("value"), "derived": bool(entry["cell"].get("derived"))}
            for entry in evidence_cells(tables).values() if not facts.is_periodic_form(entry["cell"].get("form"))]


def withheld_fourth_quarters(tables: dict) -> list[dict]:
    """Fourth quarters the statement builder withholds because the year was
    restated after its quarters were filed (``fa.facts.restated_after_quarters``),
    with the year's, the original's and the quarters' filings."""
    out = []
    for name in ("income", "balance", "cash_flow"):
        table = tables.get(name) or {}
        labels = {period["key"]: period["label"] for period in table.get("periods", [])}
        for entry in (table.get("flags") or {}).get("withheld_quarters", []):
            annual, original = entry["annual"], entry["original"]
            out.append({"statement": name, "line": entry["line"], "period": entry["period"],
                        "label": labels.get(entry["period"], entry["period"]),
                        "year_value": annual["value"], "year_source": f"{annual['accession']} ({annual['form']}, {annual['filed']})",
                        "original_value": original["value"],
                        "original_source": f"{original['accession']} ({original['form']}, {original['filed']})",
                        "quarter_sources": [f"{q['accession']} ({q['form']}, {q['filed']})" for q in entry["quarters"]]})
    return out


def _restatement_size(item: dict) -> str:
    """|restated year - original| / |original|, bucketed for the summary."""
    ratio = abs(item["year_value"] - item["original_value"]) / max(abs(item["original_value"]), 1.0)
    return ("under 0.1%" if ratio < 0.001 else "0.1% to 1%" if ratio < 0.01
            else "1% to 10%" if ratio < 0.1 else "10% or more")


def _constituents(fact: dict, cells: dict, derived: dict) -> tuple[list[dict], list[str]]:
    """Four quarter cells behind a TTM fact (a sum of four filed cells), or for
    a combination of TTM facts (free cash flow, capital returned) the cells of
    its first TTM input; `notes` records any disagreement between inputs."""
    notes: list[str] = []
    if all(identifier in cells for identifier in fact["inputs"]):
        quarters = []
        for identifier in fact["inputs"]:
            entry = cells[identifier]
            cell = entry["cell"]
            quarters.append({"evidence_id": identifier, "label": entry["label"], "start": cell.get("start"),
                             "end": cell.get("end"), "value": cell.get("value"),
                             "derived": bool(cell.get("derived")), "derived_from": cell.get("derived_from"),
                             "accession": cell.get("accession"), "concept": cell.get("concept")})
        return quarters, notes
    parts = [derived[identifier] for identifier in fact["inputs"] if identifier in derived]
    windows = []
    for part in parts:
        quarters, _ = _constituents(part, cells, derived)
        windows.append(quarters)
    if not windows:
        return [], ["inputs_not_found"]
    first = [(q["label"], q["start"], q["end"]) for q in windows[0]]
    for other, part in zip(windows[1:], parts[1:]):
        if [(q["label"], q["start"], q["end"]) for q in other] != first:
            notes.append(f"input {part['key']} window differs from {parts[0]['key']}")
    return [{"from": parts[0]["key"], **q} for q in windows[0]], notes


def missing_chain_label(quarters: list[str], present: set[str], label: str, count: int = 4) -> dict | None:
    """Why no trailing window ends at `label`: the first of the three prior
    fiscal quarters that is not a column. `before_axis_start` when that
    quarter precedes the axis's oldest named quarter (expected for the
    oldest three), else `chain_broken` (a quarter inside the axis is missing
    or carries an exact-date label)."""
    chain = [label]
    while len(chain) < count:
        parsed = parse_label(chain[-1])
        prior = f"Q{parsed[1] - 1} {parsed[0]}" if parsed[1] > 1 else f"Q4 {parsed[0] - 1}"
        if prior not in present:
            oldest = min((parse_label(q) for q in quarters), default=None)
            why = "before_axis_start" if oldest is None or parse_label(prior) < oldest else "chain_broken"
            return {"label": label, "missing": prior, "why": why}
        chain.append(prior)
    return None


def withheld_reason(candidate, cells: dict, candidates_by_id: dict, grid) -> dict:
    """Why analyze drops a TTM candidate, using the rules ttm_facts applies:
    `trailing_window` rejects the four cells (with the failing checks (a)-(c)
    and units), the window ends before the label's period end, net income
    quarters with incompatible earnings attribution, a fiscal-year window
    whose quarters do not reconcile to the filed year
    (``fiscal_year_ttm_does_not_reconcile``), a later window that includes
    such a year's last quarter (``ttm_includes_unreconciled_fourth_quarter``,
    S4.8), a combination whose input TTM
    facts are withheld or differ in window, or (valid window) a later
    dependency or attribution gate."""
    from fa import analytics, earnings
    if not all(identifier in cells for identifier in candidate.inputs):
        parts = [candidates_by_id.get(identifier) for identifier in candidate.inputs]
        if any(part is None or not part.valid_period for part in parts):
            return {"why": "input_ttm_withheld"}
        return {"why": "input_ttm_windows_differ" if not candidate.valid_period
                else "dropped_by_dependency_or_attribution_gate"}
    entries = [cells[identifier] for identifier in candidate.inputs]
    quarter_cells = [entry["cell"] for entry in entries]
    window = analytics.trailing_window(quarter_cells)
    if window is None:
        quarters = [{"label": entry["label"], "start": entry["cell"].get("start"),
                     "end": entry["cell"].get("end")} for entry in entries]
        failed = [name for name, result in check_window(quarters).items() if not result["ok"]]
        units = sorted({str(cell.get("unit")) for cell in quarter_cells})
        if units != ["USD"]:
            failed.append(f"units:{','.join(units)}")
        if any(earnings.is_earnings(cell) for cell in quarter_cells) and not earnings.compatible_earnings(quarter_cells):
            failed.append("earnings_attribution_incompatible")
        return {"why": "trailing_window_rejected", "failed": failed or ["other_trailing_window_rule"],
                "quarters": quarters}
    if window[1] != grid.period(candidate.period_label)["end"]:
        return {"why": "window_end_differs_from_label_end", "window": list(window)}
    if candidate.line == "net_income" and not earnings.compatible_earnings(quarter_cells):
        return {"why": "earnings_attribution_incompatible"}
    mismatch = analytics.fiscal_year_mismatch(grid, candidate.line, window, candidate.value)
    if mismatch is not None:
        year, annual = mismatch
        fy_value = float(annual["value"])
        return {"why": "fiscal_year_ttm_does_not_reconcile", "fy_label": year, "ttm_value": candidate.value,
                "fy_value": fy_value, "difference": candidate.value - fy_value,
                "same_window": (annual.get("start"), annual.get("end")) == window,
                "quarter_sources": [analytics.source_text(cell) for cell in quarter_cells],
                "fy_source": analytics.source_text(annual), "fy_concept": annual.get("concept"),
                "quarter_concepts": sorted({str(cell.get("concept")) for cell in quarter_cells})}
    quarter = analytics.unreconciled_quarter(grid, candidate.line, [entry["label"] for entry in entries])
    if quarter is not None:
        year = grid.unreconciled_years[(candidate.line, quarter)]
        return {"why": "ttm_includes_unreconciled_fourth_quarter", "quarter": quarter, "fy_label": year["year"],
                "ttm_value": candidate.value, "fy_quarters_value": year["total"],
                "fy_value": float(year["annual"]["value"])}
    return {"why": "dropped_by_dependency_or_attribution_gate"}


def ttm_inventory(tables: dict, analysis_derived: list[dict]) -> tuple[list[dict], list[dict]]:
    from fa import analytics
    cells = evidence_cells(tables)
    derived = {fact["evidence_id"]: fact for fact in analysis_derived}
    facts = []
    for fact in analysis_derived:
        if not fact["key"].endswith("_ttm"):
            continue
        quarters, notes = _constituents(fact, cells, derived)
        checks = check_window(quarters) if quarters else check_window([])
        window = (quarters[0]["start"], quarters[-1]["end"]) if quarters else (None, None)
        annual = None
        parsed = parse_label(fact["period_label"])
        line = fact.get("line")
        if parsed and parsed[1] == 4:
            if line:
                annual_entry = next((entry for entry in cells.values()
                                     if entry["line"] == line and entry["label"] == f"FY{parsed[0]}"), None)
                annual = annual_entry["cell"] if annual_entry else None
            elif fact["key"] in ("free_cash_flow_ttm", "capital_returned_ttm"):
                annual = None
        fiscal_year = check_fiscal_year(fact["period_label"], float(fact["value"]), window, annual)
        if parsed and parsed[1] == 4 and not line:
            fiscal_year = {"applies": False, "why": "combination_of_ttm_facts"}
        metadata_ok = bool(quarters) and (fact.get("start"), fact.get("end")) == window and not notes
        facts.append({
            "evidence_id": fact["evidence_id"], "key": fact["key"], "line": line,
            "label": fact["period_label"], "period_key": fact["period_key"],
            "start": fact.get("start"), "end": fact.get("end"), "value": fact["value"],
            "quarters": quarters, "notes": notes, "checks": checks, "fiscal_year": fiscal_year,
            "violations": violations_of(checks, fiscal_year, metadata_ok)})

    # Candidates the analysis withholds: rebuild the TTM candidates on a fresh
    # grid (ids differ from analyze's; matched by key and label).
    grid = analytics._Grid(copy.deepcopy(tables))
    candidates, _ = analytics.ttm_facts(grid)
    accepted = {(fact["key"], fact["label"]) for fact in facts}
    withheld = []
    for label in grid.quarters:
        missing = missing_chain_label(grid.quarters, set(grid.periods), label)
        if missing is not None:
            withheld.append({"key": "*", "label": label, "why": f"no_trailing_chain:{missing['why']}",
                             "missing": missing["missing"]})
    by_id = {candidate.evidence_id: candidate for candidate in candidates}
    for candidate in candidates:
        if (candidate.key, candidate.period_label) in accepted:
            continue
        withheld.append({"key": candidate.key, "label": candidate.period_label,
                         **withheld_reason(candidate, cells, by_id, grid), "formula": candidate.formula})
    return facts, sorted(withheld, key=lambda w: (w["label"], w["key"]))


def build_company(conn, company: dict, sec_reports: dict, fact_accessions: frozenset) -> dict:
    from fa import fiscal_identity
    cik, ticker = company["cik"], company["ticker"]
    record = {"cik": cik, "ticker": ticker, "name": company["name"], "fiscal_year_end": company["fiscal_year_end"]}
    try:
        recorded, tables, analysis = cm.load_company_analysis(conn, ticker)
    except Exception as error:  # reported per company, never hidden
        record["error"] = f"{type(error).__name__}: {error}"
        record.update(periods=[], ttm=[], ttm_withheld=[], non_periodic_cells=[], withheld_fourth_quarters=[])
        return record
    record["non_periodic_cells"] = non_periodic_cells(tables)
    record["withheld_fourth_quarters"] = withheld_fourth_quarters(tables)
    rows = fiscal_identity.load_identity_rows(conn, cik)
    explanation = fiscal_identity.explain_identities(rows)
    filings = {row["accession"]: row for row in cm.corpus_filings(conn, cik)}
    proven = {end: entry["identity"] for end, entry in explanation["ends"].items() if entry["status"] == "proven"}
    breaks = cm.identity_sequence_breaks(proven)
    periods = []
    for period in statement_periods(tables):
        sec_report = sec_reports.get(period["end"])
        status = identity_status(period["kind"], period["end"], explanation, sec_report,
                                 filings.get(sec_report["accession"]) if sec_report else None, fact_accessions)
        if status["status"] == "proven" and period["end"] in breaks:
            status = {**status, "out_of_sequence": breaks[period["end"]]}
        periods.append({**period, "identity": status, "label_agrees": label_agrees(period["label"], status)})
    ttm, withheld = ttm_inventory(tables, analysis.derived)
    record.update(
        identity_sequence_breaks=breaks,
        identity_rows={"read": explanation["rows_read"], "unbound": explanation["unbound_rows"],
                       "row_cap_exceeded": explanation["row_cap_exceeded"]},
        identity_ends=explanation["ends"],
        periods=periods, ttm=ttm, ttm_withheld=withheld)
    return record


# ---------------------------------------------------------------- summary --

def summarize(companies: list[dict]) -> dict:
    statuses = Counter()
    rules = defaultdict(Counter)
    rule_companies = defaultdict(set)
    label_disagreements = []
    sequence_breaks = []
    checks = Counter()
    violations = defaultdict(list)
    q4 = Counter()
    q4_differences = []
    withheld = Counter()
    unreconciled = []
    later = []
    chain_broken = set()
    ttm_total = 0
    errors = []
    non_periodic = Counter()
    non_periodic_companies = set()
    restated_q4 = Counter()
    restated_q4_lines = Counter()
    restated_q4_companies = Counter()
    for company in companies:
        if company.get("error"):
            errors.append({"ticker": company["ticker"], "error": company["error"]})
        for cell in company.get("non_periodic_cells", []):
            non_periodic[str(cell["form"])] += 1
            non_periodic_companies.add(company["ticker"])
        for item in company.get("withheld_fourth_quarters", []):
            restated_q4[_restatement_size(item)] += 1
            restated_q4_lines[item["line"]] += 1
            restated_q4_companies[company["ticker"]] += 1
        for period in company["periods"]:
            status = period["identity"]
            statuses[(period["kind"], status["status"])] += 1
            if status["status"] == "withheld":
                rule = status["rule"] + (f":{status['why']}" if status.get("why") else "")
                rules[rule][period["kind"]] += 1
                rule_companies[rule].add(company["ticker"])
            if status.get("out_of_sequence"):
                sequence_breaks.append({"ticker": company["ticker"], "period": period["key"],
                                        "label": period["label"], **status["out_of_sequence"]})
            if not period["label_agrees"]:
                label_disagreements.append(f"{company['ticker']} {period['key']} {period['label']}")
        for fact in company["ttm"]:
            ttm_total += 1
            for name, result in fact["checks"].items():
                checks[(name, result["ok"])] += 1
            year = fact["fiscal_year"]
            if year.get("applies"):
                if year["exact_equal"]:
                    q4["exact_equal"] += 1
                else:
                    size = abs(year["difference"])
                    q4["differs_below_1" if size < 1 else "differs_1_or_more"] += 1
                    q4_differences.append(size)
            else:
                q4[f"not_applicable:{year['why']}"] += 1
            for violation in fact["violations"]:
                violations[violation].append(company["ticker"])
        for item in company["ttm_withheld"]:
            withheld[item["why"]] += 1
            if item["why"] == "fiscal_year_ttm_does_not_reconcile":
                unreconciled.append({"ticker": company["ticker"], **item})
            if item["why"] == "ttm_includes_unreconciled_fourth_quarter":
                later.append({"ticker": company["ticker"], **item})
            if item["why"] == "no_trailing_chain:chain_broken":
                chain_broken.add(company["ticker"])
    return {
        "companies": len(companies), "errors": errors,
        "periods": {f"{kind}:{status}": n for (kind, status), n in sorted(statuses.items())},
        "withheld_rules": {rule: {"by_kind": dict(sorted(kinds.items())), "periods": sum(kinds.values()),
                                  "companies": sorted(rule_companies[rule])}
                           for rule, kinds in sorted(rules.items())},
        "label_disagreements": label_disagreements,
        "proven_out_of_sequence": sequence_breaks,
        "ttm_facts": ttm_total,
        "checks": {f"{name}:{'ok' if ok else 'violated'}": n for (name, ok), n in sorted(checks.items())},
        "q4_vs_fy": dict(sorted(q4.items())),
        "q4_largest_abs_difference": max(q4_differences, default=None),
        "violations": {name: {"facts": len(tickers), "companies": dict(sorted(Counter(tickers).items()))}
                       for name, tickers in sorted(violations.items())},
        "ttm_withheld": dict(sorted(withheld.items())),
        "fiscal_year_ttm_unreconciled": unreconciled,
        "later_ttm_with_unreconciled_quarter": later,
        "chain_broken_companies": sorted(chain_broken),
        "non_periodic_cells": {"cells": sum(non_periodic.values()), "by_form": dict(sorted(non_periodic.items())),
                               "companies": sorted(non_periodic_companies)},
        "withheld_fourth_quarters": {"cells": sum(restated_q4.values()), "by_restatement_size": dict(sorted(restated_q4.items())),
                                     "by_line": dict(restated_q4_lines.most_common()),
                                     "companies": dict(sorted(restated_q4_companies.items()))},
    }


# ----------------------------------------------------------------- output --

def _fmt(value: float | None) -> str:
    if value is None:
        return ""
    return f"{value:,.6f}".rstrip("0").rstrip(".") if abs(value) < 1 else f"{value:,.0f}"


def render_markdown(payload: dict, json_name: str) -> str:
    summary, as_of = payload["summary"], payload["as_of"]
    source = payload["source"]
    lines = [
        f"# Period and TTM inventory, {as_of['today']}",
        "",
        f"Generated by `{GENERATED_BY}` (read-only) at source commit `{source['commit']}` ({source['checkout']})"
        + (f" with uncommitted changes in {', '.join(source['dirty_paths'])}" if source["dirty_paths"]
           else ", clean for the code paths it records")
        + f", FA_CORE mode `{payload['fa_core_mode']}`. Per-company detail: [{json_name}]({json_name}). "
          "Status: **verified** as a read-only measurement; violations are findings, not fixes.",
        "",
        f"Corpus cutoff (latest SEC acceptance in `filings`) {as_of['corpus_cutoff_acceptance']}; corpus max "
        f"filed {as_of['corpus_max_filing_date']}; statement look-back measured from "
        f"{as_of['statements_lookback_as_of']} (`corpus_tables`); SEC submissions cache "
        f"{', '.join(f'{d}: {n}' for d, n in as_of['submissions_fetched'].items())}.",
        "",
        "## Answer first",
        "",
    ]
    periods = summary["periods"]
    proven = sum(n for key, n in periods.items() if key.endswith(":proven"))
    total = sum(periods.values())
    violation_facts = sum(1 for c in payload["companies"] for f in c["ttm"] if f["violations"])
    lines += [
        f"- {summary['companies']} companies, {total:,} statement periods: {proven:,} carry a proven fiscal "
        f"name, {total - proven:,} are withheld (exact-date labels), each with its rule below. "
        f"Label/status disagreements: {len(summary['label_disagreements'])}. Proven names out of the "
        f"company's own naming sequence (shown to users as proven): {len(summary['proven_out_of_sequence'])} "
        f"periods in {len({b['ticker'] for b in summary['proven_out_of_sequence']})} companies.",
        f"- {summary['ttm_facts']:,} TTM facts from `analyze`; {violation_facts:,} have at least one "
        "violation (listed below by company and line). Q4 TTM vs filed FY: "
        + ", ".join(f"{key} {n:,}" for key, n in summary["q4_vs_fy"].items()) + ".",
        "- Quarter labels where no TTM window is formed or a candidate is withheld (per label for "
        "`no_trailing_chain`, per line otherwise): "
        + (", ".join(f"{key} {n:,}" for key, n in summary["ttm_withheld"].items()) or "none") + ". "
        "`before_axis_start` is expected for the oldest three axis quarters; `chain_broken` companies: "
        + (", ".join(summary["chain_broken_companies"]) or "none") + ".",
        f"- Statement cells whose source filing is not a periodic report (a proxy statement, an 8-K or another "
        f"form): {summary['non_periodic_cells']['cells']:,} in {len(summary['non_periodic_cells']['companies'])} "
        "companies" + (" (" + ", ".join(f"{form} {n:,}" for form, n in summary["non_periodic_cells"]["by_form"].items())
                       + ")" if summary["non_periodic_cells"]["cells"] else "") + ". Only the issuer's own 8-K "
        "restatements of periods its periodic reports cover are read; a proxy form here would be a defect.",
        f"- Fourth-quarter cells withheld because the year was restated after its quarters were filed: "
        f"{summary['withheld_fourth_quarters']['cells']:,} in {len(summary['withheld_fourth_quarters']['companies'])} "
        "companies" + (" (restatement size: " + ", ".join(
            f"{size} {n:,}" for size, n in summary["withheld_fourth_quarters"]["by_restatement_size"].items()) + ")"
            if summary["withheld_fourth_quarters"]["cells"] else "") + ".",
        "",
        "## Statement periods by identity status",
        "",
        "| Kind:status | Periods |", "|---|---:|",
        *[f"| {key} | {n:,} |" for key, n in periods.items()],
        "",
        "## Withheld fiscal names by rule",
        "",
        "Rules: `invalid` (a bound own-period row fails a form or fiscal-focus check), `ambiguous` (own-period "
        "rows disagree on the name), `repeated_name` (the same name is proven at two different ends; both are "
        "withheld), `out_of_sequence` (the name contradicts the naming sequence a strict majority of the "
        "company's other proven names share, or no majority exists), `row_cap` (identity rows over the cap), "
        "`quarter_identity_for_annual_period` (an annual "
        "column whose end is proven only as a quarter), and `no_own_period_row` with why: "
        "`no_sec_report_at_end` (SEC lists no 10-K/10-Q reporting that end: a comparative-only end), "
        "`own_period_filing_not_registered` (listed at SEC, not in `filings`), "
        "`own_period_filing_has_no_stored_facts`, `no_fact_at_report_date`. Source: "
        "`fa.fiscal_identity.explain_identities` (same scan and decision as `resolve_identities`).",
        "",
        "| Rule | Quarter | Annual | Companies |", "|---|---:|---:|---|",
    ]
    for rule, entry in summary["withheld_rules"].items():
        companies = entry["companies"]
        shown = ", ".join(companies[:40]) + (f", ... (+{len(companies) - 40})" if len(companies) > 40 else "")
        lines.append(f"| `{rule}` | {entry['by_kind'].get('quarter', 0):,} | {entry['by_kind'].get('annual', 0):,} "
                     f"| {len(companies)}: {shown} |")
    if summary["label_disagreements"]:
        lines += ["", "Label/status disagreements: " + "; ".join(summary["label_disagreements"]) + "."]
    lines += ["", "### Proven names out of sequence", "",
              "A proven name whose fiscal-quarter index minus the end date's calendar-quarter index (end moved "
              f"back {cm.SEQUENCE_SHIFT_DAYS} days) differs from the company's most common offset "
              "(`identity_sequence_breaks`). These labels are shown as proven; the filing metadata or a fiscal "
              "calendar change is the cause and needs review.", ""]
    if summary["proven_out_of_sequence"]:
        lines += ["| Company | Period | Label shown | Offset (quarters) | Company offset | Accessions |",
                  "|---|---|---|---:|---:|---|",
                  *[f"| {b['ticker']} | {b['period']} | {b['label']} | {b['offset_quarters']} | "
                    f"{b['company_offset_quarters']} | {', '.join(b['accessions'])} |"
                    for b in summary["proven_out_of_sequence"]]]
    else:
        lines.append("None.")
    lines += ["", "### Withheld names, per company (ambiguous, invalid, repeated, out of sequence, quarter-for-annual)", ""]
    for company in payload["companies"]:
        items = []
        for period in company["periods"]:
            status = period["identity"]
            if status["status"] != "withheld" or status["rule"] == "no_own_period_row":
                continue
            extra = ""
            if status["rule"] == "repeated_name":
                name = status["name"]
                tag = f"FY{name['fiscal_year']}" if name["period_kind"] == "annual" else \
                    f"Q{name['fiscal_quarter']} {name['fiscal_year']}"
                extra = f" ({tag} also at {', '.join(e for e in status['ends'] if e != period['end'])})"
            elif status["rule"] == "out_of_sequence":
                name, implied = status["name"], status.get("sequence_name")
                tag = f"FY{name['fiscal_year']}" if name["period_kind"] == "annual" else \
                    f"Q{name['fiscal_quarter']} {name['fiscal_year']}"
                where = ((f"FY{implied['fiscal_year']}" if name["period_kind"] == "annual"
                          else f"Q{implied['fiscal_quarter']} {implied['fiscal_year']}")
                         if implied else "no majority")
                extra = (f" (filed as {tag}; {status['agreeing_ends']} of {status['proven_ends']} proven "
                         f"names place it at {where})" if implied else
                         f" (filed as {tag}; no majority among {status['proven_ends']} proven names)")
            elif status["rule"] == "invalid":
                extra = " (" + ", ".join(sorted({row["rule"] for row in status["rows"]})) + ")"
            elif status["rule"] == "ambiguous":
                extra = " (" + " vs ".join(f"{c['fiscal_year']}/{c['fiscal_quarter']}" for c in status["candidates"]) + ")"
            items.append(f"{period['key']} {status['rule']}{extra}")
        if items:
            lines.append(f"- **{company['ticker']}**: " + "; ".join(items))
    lines += ["", "## TTM checks", "",
              "Each TTM fact's four constituent quarter cells (for free cash flow and capital returned, the cells "
              "of their first TTM input, with any disagreement between inputs noted). (a) labels are four "
              "consecutive fiscal quarters and the dates are contiguous; (b) four distinct quarters, each 80-100 "
              "days; (c) first start to last end is 350-380 days; (d) at a fiscal Q4, the TTM equals the same "
              "line's filed FY cell exactly, else the difference is reported (no tolerance), and the FY cell "
              "covers the same window; (e) the fact's start/end equal the constituents' window.", "",
              "| Check | Facts |", "|---|---:|",
              *[f"| {key} | {n:,} |" for key, n in summary["checks"].items()],
              "", "| Q4 TTM vs filed FY | Facts |", "|---|---:|",
              *[f"| {key} | {n:,} |" for key, n in summary["q4_vs_fy"].items()],
              f"| largest absolute difference | {_fmt(summary['q4_largest_abs_difference'])} |",
              "", "## Violations by company and line", ""]
    if not summary["violations"]:
        lines.append("None.")
    else:
        lines += ["| Violation | Facts | Companies |", "|---|---:|---:|",
                  *[f"| `{name}` | {entry['facts']:,} | {len(entry['companies'])} |"
                    for name, entry in summary["violations"].items()], ""]
        for company in payload["companies"]:
            by_line: dict[tuple, list[str]] = defaultdict(list)
            for fact in company["ttm"]:
                if not fact["violations"]:
                    continue
                detail = fact["label"]
                if "d_q4_ttm_differs_from_fy" in fact["violations"]:
                    detail += f" (TTM - FY = {_fmt(fact['fiscal_year']['difference'])})"
                by_line[(fact["key"], tuple(fact["violations"]))].append(detail)
            if by_line:
                parts = [f"{key} [{', '.join(v)}]: {', '.join(labels)}" for (key, v), labels in sorted(by_line.items())]
                lines.append(f"- **{company['ticker']}**: " + "; ".join(parts))
    lines += ["", "## Fiscal-year TTM withheld because the quarters do not reconcile", "",
              "`analytics.ttm_facts` withholds a TTM whose window closes at a fiscal year end when the four "
              "quarters do not equal the line's filed FY amount over the same dates exactly; every calculation "
              "built on it is withheld too, and the filed amounts stay.", ""]
    if summary["fiscal_year_ttm_unreconciled"]:
        lines += ["| Company | TTM | Period | Four quarters | Filed FY | TTM - FY | Quarter concepts / FY concept | "
                  "FY source |", "|---|---|---|---:|---:|---:|---|---|",
                  *[f"| {u['ticker']} | {u['key']} | {u['label']} | {_fmt(u['ttm_value'])} | {_fmt(u['fy_value'])} | "
                    f"{_fmt(u['difference'])} | {', '.join(u['quarter_concepts'])} / {u['fy_concept']} | "
                    f"{u['fy_source']} |" for u in summary["fiscal_year_ttm_unreconciled"]]]
    else:
        lines.append("None.")
    lines += ["", "## Fourth quarters withheld because the year was restated after its quarters", "",
              "`facts.derive_q4` withholds a fourth quarter when the year's row was filed after at least one of "
              "its quarters and differs from the amount first filed for the year (the earliest periodic filing). "
              "The column stays, the cell explains why, and every TTM and calculation that needs the quarter is "
              "not formed.", ""]
    listed = [(company["ticker"], item) for company in payload["companies"]
              for item in company.get("withheld_fourth_quarters", [])]
    if listed:
        lines += ["| Company | Line | Period | Year (restated) | Year as first filed | Year source | Original source |",
                  "|---|---|---|---:|---:|---|---|",
                  *[f"| {ticker} | {item['line']} | {item['label']} | {_fmt(item['year_value'])} | "
                    f"{_fmt(item['original_value'])} | {item['year_source']} | {item['original_source']} |"
                    for ticker, item in listed]]
    else:
        lines.append("None.")
    lines += ["", "## TTM windows not formed inside the axis, by company", "",
              "Quarter labels on the analysis axis with no trailing window because a prior quarter inside the "
              "axis is missing or has an exact-date label (`chain_broken`), and withheld candidates:", ""]
    any_listed = False
    for company in payload["companies"]:
        items = [f"{w['label']} (missing {w['missing']})" if w["key"] == "*" else
                 f"{w['key']} {w['label']} ({w['why']}" + (f": {', '.join(w['failed'])}" if w.get("failed") else "") + ")"
                 for w in company["ttm_withheld"] if w["why"] != "no_trailing_chain:before_axis_start"]
        if items:
            any_listed = True
            lines.append(f"- **{company['ticker']}**: " + "; ".join(items))
    if not any_listed:
        lines.append("None.")
    lines += ["", "## Limits", "",
              "- The statements and analysis are the `corpus_tables` loader and `analyze` (review off) on the "
              "local corpus copy; identity rows are `load_identity_rows` without an end bound, as `corpus_tables` "
              "reads them.",
              "- Exact float equality is reported as computed in Python (IEEE doubles); a nonzero difference "
              "below 1 is a summation-order artefact or a sub-unit filing difference, not judged here.",
              "- Withheld TTM candidates are rebuilt with `analytics.ttm_facts` on a fresh grid and matched to "
              "the accepted facts by key and label.",
              ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--today", type=date.fromisoformat, default=date.today())
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--tickers")
    options = parser.parse_args(argv)

    from fa import core_backend
    from scripts import capture_calc_golden as golden

    started = time.perf_counter()
    conn = golden.corpus_connection(None)
    cutoffs = cm.corpus_cutoffs(conn)
    companies = cm.company_rows(conn)
    if options.tickers:
        wanted = {ticker.strip().upper() for ticker in options.tickers.split(",") if ticker.strip()}
        companies = [row for row in companies if row["ticker"] in wanted]
    fact_accessions = cm.periodic_fact_accessions(conn)
    results, fetched = [], Counter()
    for index, company in enumerate(companies, 1):
        submissions, meta = cm.cached_submissions(company["cik"])
        fetched[(meta.get("fetched_at") or "not cached")[:10]] += 1
        reports = cm.periodic_reports(cm.submission_rows(submissions)) if submissions else []
        sec_reports = {}
        for row in sorted(reports, key=lambda r: (r["form"] not in cm.PERIODIC_FORMS, r["filing_date"] or date.min)):
            sec_reports.setdefault(row["report_date"].isoformat(), row)
        record = build_company(conn, company, sec_reports,
                               frozenset(fact_accessions.get(company["cik"], {})))
        results.append(record)
        print(f"[{index}/{len(companies)}] {company['ticker']:<6} periods={len(record['periods'])} "
              f"ttm={len(record['ttm'])} violations={sum(1 for f in record['ttm'] if f['violations'])}", flush=True)
    stamp = options.today.isoformat()
    payload = {
        "schema": SCHEMA, "generated_by": GENERATED_BY,
        "command": f"python scripts/period_inventory.py --today {stamp} --out-dir <dir>"
                   + (f" --tickers {options.tickers}" if options.tickers else ""),
        "source": cm.source_state(CODE_PATHS), "fa_core_mode": core_backend.active_mode(),
        "as_of": {"today": stamp, "corpus_cutoff_acceptance": cutoffs["acceptance"].isoformat(),
                  "corpus_max_filing_date": cutoffs["filing_date"].isoformat(),
                  "corpus_max_fact_filed": cutoffs["fact_filed"].isoformat(),
                  "statements_lookback_as_of": golden.CORPUS_AS_OF.isoformat(),
                  "submissions_fetched": dict(sorted(fetched.items()))},
        "parameters": {"quarter_days": QUARTER_DAYS, "span_days": SPAN_DAYS},
        "summary": summarize(results),
        "companies": results,
    }
    options.out_dir.mkdir(parents=True, exist_ok=True)
    written = cm.write_json(options.out_dir / f"PERIOD-TTM-INVENTORY-{stamp}.json", payload)
    (options.out_dir / f"PERIOD-TTM-INVENTORY-{stamp}.md").write_text(render_markdown(payload, written.name))
    print(f"wrote {written} ({written.stat().st_size:,} bytes) in {time.perf_counter() - started:.1f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())

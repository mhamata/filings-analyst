"""Thesis checks graded on the server, exactly as the terminal grades them.

:func:`grade_check` is a line-for-line port of ``gradeCheck`` in
``web/src/terminal/windows/thesis.ts``. It reads the JSON shape of the
company-metrics response (``CompanyMetricsOut``) that the terminal's NOTE
window reads, compares the server value with the user's threshold, and never
derives a new financial value. One shared fixture
(``tests/fixtures/user_work/thesis-parity.json``) is graded by vitest and by
pytest so the two cannot drift.

The browser's four states map to the server's three verdicts: ``met`` and
``missed`` stay; ``na`` (no source) and ``pend`` (no usable value) are both
``cannot_grade`` with the browser's text as the reason.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

CHECK_METRICS: dict[str, dict[str, str]] = {
    "revenue_yoy": {"label": "Revenue growth, latest quarter vs year-ago", "kind": "metric", "row": "revenue", "field": "yoy", "unit": "%"},
    "eps_yoy": {"label": "Diluted EPS growth, latest quarter vs year-ago", "kind": "metric", "row": "eps", "field": "yoy", "unit": "%"},
    "gross_margin": {"label": "Gross margin, latest quarter", "kind": "metric", "row": "gross_margin", "field": "latest", "unit": "%"},
    "gross_margin_yoy": {"label": "Gross margin change vs year-ago", "kind": "metric", "row": "gross_margin", "field": "yoy", "unit": "pp"},
    "op_margin": {"label": "Operating margin, latest quarter", "kind": "metric", "row": "op_margin", "field": "latest", "unit": "%"},
    "fcf_margin": {"label": "FCF margin, latest quarter", "kind": "metric", "row": "fcf_margin", "field": "latest", "unit": "%"},
    "eps": {"label": "Diluted EPS, latest quarter", "kind": "metric", "row": "eps", "field": "latest", "unit": "$"},
    "eps_vs_consensus": {"label": "EPS vs consensus", "kind": "unavailable", "missing": "consensus estimates (provider access pending, gate G3)"},
    "revenue_vs_consensus": {"label": "Revenue vs consensus", "kind": "unavailable", "missing": "consensus estimates (provider access pending, gate G3)"},
    "guidance_vs_consensus": {"label": "Next-quarter guidance midpoint vs consensus", "kind": "unavailable", "missing": "structured guidance and consensus estimates (no structured guidance source; gate G3)"},
    "call_commentary": {"label": "Management commentary on the call", "kind": "unavailable", "missing": "call transcripts (outside the corpus by decision, DECISIONS §1)"},
}
COMPARATORS = (">=", "<=")
UNIT_NAME = {"%": "ratio (shown as a percent)", "pp": "percentage points", "$": "US dollars"}
VERDICT = {"met": "met", "missed": "missed", "na": "cannot_grade", "pend": "cannot_grade"}


@dataclass(frozen=True)
class Grade:
    state: str  # "met" | "missed" | "na" | "pend", as in the browser
    text: str
    evidence_id: str | None
    period: str | None


def js_to_fixed(value: float, digits: int) -> str:
    """``Number.prototype.toFixed``: the exact binary value, halves away from zero."""
    if abs(value) >= 1e21:
        return repr(value)
    if value == 0:
        value = 0.0  # JavaScript prints -0 as "0.00"
    quantum = Decimal(1).scaleb(-digits)
    return str(Decimal(value).quantize(quantum, rounding=ROUND_HALF_UP))


def _finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def unit_matches(unit_symbol: str, unit: Any) -> bool:
    """Whether the server's declared unit is the one the check's threshold is written in."""
    if not isinstance(unit, str):
        return False
    if unit_symbol == "%":
        return unit == "ratio"
    if unit_symbol == "pp":
        return unit == "pp"
    return unit == "USD" or unit.startswith("USD/")


def _shown(unit_symbol: str, value: float) -> str:
    if unit_symbol == "%":
        return f"{js_to_fixed(value * 100, 2)}%"
    if unit_symbol == "pp":
        return f"{'+' if value > 0 else ''}{js_to_fixed(value, 2)} pp"
    return f"${js_to_fixed(value, 2)}"


def grade_check(check: dict[str, Any], metrics: dict[str, Any] | None) -> Grade:
    """Grade one check ``{id, metric, op, threshold}`` against the issuer's quarterly metric rows."""
    definition = CHECK_METRICS[check["metric"]]
    if definition["kind"] == "unavailable":
        return Grade("na", f"Cannot grade: source not available ({definition['missing']}).", None, None)
    if not metrics:
        return Grade("pend", "Waiting for the filed metrics.", None, None)
    row = next((entry for entry in metrics.get("rows", []) if entry.get("key") == definition["row"]), None)
    if row is None:
        return Grade("pend", "This metric is not in the filed metrics for this company.", None, None)
    latest = row.get("latest") or {}
    start, end = latest.get("period_start"), latest.get("period_end")
    period = f"{start} to {end}" if start and end else end
    point = (row.get("yoy") if definition["field"] == "yoy" else latest) or {}
    value = point.get("value")
    if not _finite_number(value) or not point.get("evidence_id"):
        reason = point.get("reason")
        return Grade("pend", f"Cannot grade yet: {reason if reason is not None else 'the filed value is unavailable'}", None, period)
    unit = point.get("unit")
    # The threshold's unit must be the unit the server declares for this value;
    # a mismatch is refused rather than compared on an assumed scale.
    if not unit_matches(definition["unit"], unit):
        shown_unit = unit if isinstance(unit, str) else "undefined"
        return Grade("pend", f'Cannot grade: the server reports this value in "{shown_unit}", not the '
                     f"{UNIT_NAME[definition['unit']]} this check expects.", None, period)
    value = float(value)
    # Server ratios (0.052) compare with a percent threshold (5.2); pp and $ compare directly.
    comparable = check["threshold"] / 100 if definition["unit"] == "%" else check["threshold"]
    met = value >= comparable if check["op"] == ">=" else value <= comparable
    label = latest.get("period_label")
    text = f"Filed: {_shown(definition['unit'], value)}{f' · {label}' if label else ''}"
    return Grade("met" if met else "missed", text, point["evidence_id"], period)


# ------------------------------------------------------------ server view --

def _citations(metrics: dict[str, Any]) -> dict[str, dict[str, Any]]:
    bundle = metrics.get("bundle") or {}
    return {str(citation.get("n")): citation for citation in bundle.get("citations") or []}


def filing_for(evidence_id: str, metrics: dict[str, Any]) -> dict[str, Any]:
    """The filing behind an evidence id: its own accession and date, or, for a
    derived value without them, the first filed input reached through its formula."""
    citations = _citations(metrics)
    root = citations.get(evidence_id) or {}
    filing, queue, seen = None, [evidence_id], set()
    while queue and filing is None:
        current = queue.pop(0)
        if current in seen:
            continue
        seen.add(current)
        citation = citations.get(current) or {}
        if citation.get("accession") and citation.get("form") not in (None, "", "derived"):
            filing = citation
        queue.extend(str(item) for item in citation.get("inputs") or [])
    filing = filing or {}
    return {"accession": root.get("accession") or filing.get("accession"),
            "form": filing.get("form") or root.get("form"),
            "filed_at": root.get("filed_date") or filing.get("filed_date")}


def check_result(check: dict[str, Any], metrics: dict[str, Any] | None, unavailable_reason: str | None = None) -> dict[str, Any]:
    """One server result: the browser grade plus the value, period and filing it rests on."""
    definition = CHECK_METRICS[check["metric"]]
    grade = grade_check(check, metrics)
    result: dict[str, Any] = {
        "id": check["id"], "metric": check["metric"], "label": definition["label"], "comparator": check["op"],
        "threshold": check["threshold"], "verdict": VERDICT[grade.state], "state": grade.state, "text": grade.text,
        "value": None, "unit": None, "period": grade.period, "period_label": None, "period_end": None,
        "accession": None, "form": None, "filed_at": None, "evidence_id": grade.evidence_id,
        "reason": None if grade.state in ("met", "missed") else grade.text,
    }
    if metrics is None and definition["kind"] == "metric" and unavailable_reason:
        result["reason"] = f"Cannot grade: the filed metrics could not be loaded ({unavailable_reason})"
    if grade.state not in ("met", "missed") or metrics is None:
        return result
    row = next(entry for entry in metrics["rows"] if entry.get("key") == definition["row"])
    point = row["yoy"] if definition["field"] == "yoy" else row["latest"]
    result.update(value=point["value"], unit=point["unit"], period_label=row["latest"].get("period_label"),
                  period_end=row["latest"].get("period_end"), **filing_for(str(grade.evidence_id), metrics))
    return result

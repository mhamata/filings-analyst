"""Calendar financial context retains each fact input and bounded streak coverage."""
from __future__ import annotations

import math
from datetime import date, timedelta
from decimal import Decimal

from pydantic import ValidationError

from api import runtime
from api.calendar_schemas import CalendarDerivation, CalendarFactSource, CalendarMetricEvidence
from api.services import documents
from api.services.calendar_cache import cached_calendar_read
from fa import fiscal_identity
from fa.present.safety import SEC_HOSTS, safe_https_url


def _same_number(actual: float, expected: float, inputs: tuple[float, ...] = ()) -> bool:
    """Allow only floating-point rounding, never a percentage-sized value mismatch."""
    values = (actual, expected, *inputs)
    return (all(math.isfinite(value) for value in values)
            and abs(actual - expected) <= 4 * sum(math.ulp(value) for value in values))


def _period_bounds(source: CalendarFactSource | CalendarDerivation) -> tuple[date, date] | None:
    try:
        start, end = date.fromisoformat(source.period_start), date.fromisoformat(source.period_end)
    except (TypeError, ValueError):
        return None
    return (start, end) if start <= end else None


def _valid_subtraction(node: CalendarDerivation, known: dict[str, CalendarFactSource | CalendarDerivation]) -> bool:
    """A dollar quarter is the uncovered end of one aggregate reporting period."""
    if (len(node.inputs) < 2 or len(set(node.inputs)) != len(node.inputs) or node.unit != "USD"
            or not node.concept or node.formula != " − ".join(node.inputs)):
        return False
    children = [known[identifier] for identifier in node.inputs]
    if any(child.unit != node.unit or child.concept != node.concept or child.value is None for child in children):
        return False
    bounds = [_period_bounds(child) for child in children]
    residual = _period_bounds(node)
    if not residual or any(bound is None for bound in bounds):
        return False
    aggregate_start, aggregate_end = bounds[0]
    expected_start = aggregate_start
    for start, end in bounds[1:]:
        if start != expected_start or end >= aggregate_end:
            return False
        expected_start = end + timedelta(days=1)
    if residual != (expected_start, aggregate_end) or not 80 <= (residual[1] - residual[0]).days <= 110:
        return False
    values = tuple(child.value for child in children)
    expected = float(Decimal(str(values[0])) - sum(Decimal(str(value)) for value in values[1:]))
    return _same_number(node.value, expected, values)


def matches_displayed_metric(evidence: CalendarMetricEvidence, value: float) -> bool:
    """Bind the displayed quarter and units to its actual filed/calculated root."""
    if evidence.metric not in {"revenue", "eps"} or len(evidence.root_inputs) != 1:
        return False
    sources = {source.id: source for source in [*evidence.sources, *evidence.derivations]}
    root = sources.get(evidence.root_inputs[0])
    unit = "USD/shares" if evidence.metric == "eps" else "USD"
    if root is None or root.value is None or root.unit != unit or evidence.unit != unit:
        return False
    bounds = _period_bounds(root)
    if (not bounds or root.period_end != evidence.period_end
            or not 80 <= (bounds[1] - bounds[0]).days <= 110):
        return False
    expected = root.value / 1e9 if evidence.metric == "revenue" else root.value
    return _same_number(value, expected)


def metric_evidence(provenance: dict | None, metric: str) -> CalendarMetricEvidence | None:
    if not provenance or not provenance.get("sources") or len(provenance["sources"]) > 64:
        return None
    sources = []
    for index, source in enumerate(provenance["sources"]):
        url = safe_https_url(source.get("url"), expected_hosts=SEC_HOSTS)
        value = source.get("value")
        expected_unit = "USD/shares" if metric == "eps" else "USD"
        if (not url or not source.get("accession") or not source.get("period_end")
                or source.get("derived") or source.get("unit", expected_unit) != expected_unit
                or isinstance(value, bool) or not isinstance(value, (int, float, Decimal)) or not math.isfinite(float(value))):
            return None
        sources.append(CalendarFactSource(id=source.get("id") or f"filed-{index+1}", concept=source.get("concept"), value=value,
            unit=source.get("unit") or ("USD/shares" if metric == "eps" else "USD"),
            period_start=source.get("period_start") or "", period_end=source["period_end"], filed_date=source.get("filed_date") or "",
            form=source.get("form"), accession=source["accession"], source_url=url))
    raw_derivations = provenance.get("derivations", [])
    if (not isinstance(raw_derivations, list) or len(raw_derivations) > 32
            or any(isinstance(value.get("value"), bool) for value in raw_derivations if isinstance(value, dict))):
        return None
    try:
        derivations = [CalendarDerivation.model_validate(value) for value in raw_derivations]
    except (ValidationError, TypeError):
        return None
    roots = provenance.get("root_inputs", [source.id for source in sources])
    if not roots:
        return None
    known = {source.id: source for source in sources}
    identifiers = [source.id for source in sources] + [value.id for value in derivations]
    if len(set(identifiers)) != len(identifiers):
        return None
    # The graph must close over actual filed leaves before intermediate quarter
    # arithmetic can be shown. Unresolved or cyclic calculations are withheld.
    pending = list(derivations)
    while pending:
        ready = [value for value in pending if value.inputs and set(value.inputs) <= known.keys() and value.id not in known]
        if not ready:
            return None
        if any(not _valid_subtraction(value, known) for value in ready):
            return None
        known.update((value.id, value) for value in ready)
        pending = [value for value in pending if value not in ready]
    if not set(roots) <= known.keys() or len(derivations) > 32 or len(roots) > 32 or len(set(roots)) != len(roots):
        return None
    reachable, remaining = set(), list(roots)
    while remaining:
        identifier = remaining.pop()
        if identifier in reachable:
            continue
        reachable.add(identifier)
        source = known[identifier]
        if isinstance(source, CalendarDerivation):
            remaining.extend(source.inputs)
    if reachable != known.keys():
        return None
    return CalendarMetricEvidence(metric=metric, period=provenance.get("period") or "",
        period_end=provenance.get("period_end") or "", unit=provenance.get("unit") or "",
        formula=provenance.get("formula"), derived=bool(provenance.get("derived")), sources=sources,
        derivations=derivations, root_inputs=roots)


def _usable_window(rows: list[dict], fiscal_identities: dict) -> bool:
    if len(rows) != 5:
        return False
    for row in rows:
        if (not row.get("start_date") or not row.get("end_date") or row.get("unit") != "USD"
                or isinstance(row["val"], bool) or not 80 <= (row["end_date"] - row["start_date"]).days <= 110
                or not math.isfinite(float(row["val"]))):
            return False
    periods = [fiscal_identities.get(str(row["end_date"])) for row in rows]
    if any(period is None for period in periods):
        return False
    serials = [period["fiscal_year"] * 4 + period["fiscal_quarter"] for period in periods]
    return (serials == list(range(serials[0], serials[0]+5))
        and all((right["start_date"] - left["end_date"]).days == 1 for left, right in zip(rows, rows[1:]))
        and 350 <= (rows[-1]["end_date"] - rows[0]["end_date"]).days <= 380
        and abs((rows[-1]["end_date"] - rows[-1]["start_date"]).days - (rows[0]["end_date"] - rows[0]["start_date"]).days) <= 7
        and len({row.get("concept") for row in rows}) == 1
        and all(row.get("concept") for row in rows)
        and float(rows[0]["val"]) > 0)


def growth_streak(rows: list[dict], fiscal_identities: dict | None, anchor: date) -> tuple[int | None, str, list[dict]]:
    """Count only consecutive verified YoY comparisons; a missing predecessor is a lower bound."""
    ordered = sorted(rows, key=lambda row: row["end_date"])[-12:]
    if not fiscal_identities or len(ordered) < 5 or ordered[-1]["end_date"] != anchor:
        return None, "unavailable", []
    count, used = 0, {}
    for index in range(len(ordered)-1, 3, -1):
        window = ordered[index-4:index+1]
        if not _usable_window(window, fiscal_identities):
            return (count, "at_least", list(used.values())) if count else (None, "unavailable", [])
        for row in window:
            used[row["end_date"]] = row
        if float(window[-1]["val"]) <= float(window[0]["val"]):
            return count, "exact", list(used.values())
        count += 1
    return count, "at_least", list(used.values())


@cached_calendar_read(lambda result: result.get("growth_streak") is not None, maxsize=64)
def growth_context(ticker: str, period_end: str) -> dict:
    # Reuse the statement engine and its safe dollar-quarter derivations, not
    # chart labels or provider estimates. These are bounded local reads only.
    from fa import pipeline
    try:
        with documents._connection() as connection:
            company = documents._query(connection, f"select cik from companies where cik={documents._COMPANY_CIK}", (ticker, ticker))
            if not company:
                return {}
            cik = company[0]["cik"]
            identities = fiscal_identity.load_identities(connection, cik)
            rows = pipeline._series(connection, cik, "revenue", 12)
        value, basis, used = growth_streak(rows, identities, date.fromisoformat(period_end))
        comparable = bool(identities and rows and rows[-1]["end_date"] == date.fromisoformat(period_end) and _usable_window(rows[-5:], identities))
        if value is None:
            return {"growth_streak_basis": "unavailable", "growth_streak_note": "Consecutive comparable filed revenue quarters are unavailable."}
        provenance = pipeline._metric_provenance(cik, "growth_streak", used, period_end=date.fromisoformat(period_end),
            fiscal_identities=identities, unit="quarters", formula="Count consecutive quarters where revenue exceeds the same fiscal quarter one year earlier; stop at a nonpositive change or missing comparable source.")
        evidence = metric_evidence(provenance, "growth_streak")
        if evidence is None:
            return {"growth_streak_basis": "unavailable", "growth_streak_note": "The complete source inputs for a revenue growth streak are unavailable."}
        current_evidence = metric_evidence(pipeline._metric_provenance(cik, "revenue", [rows[-1]], fiscal_identities=identities), "revenue")
        yoy_evidence = metric_evidence(pipeline._metric_provenance(cik, "revenue_yoy", [rows[-1], rows[-5]],
            fiscal_identities=identities, unit="ratio", formula="(current-quarter revenue − same-fiscal-quarter prior-year revenue) ÷ prior-year revenue"), "revenue_yoy") if comparable else None
        return {"growth_streak": value, "growth_streak_basis": basis,
            "current_revenue_evidence": current_evidence,
            "current_revenue_b": float(rows[-1]["val"]) / 1e9,
            "revenue_yoy_value": (float(rows[-1]["val"]) / float(rows[-5]["val"]) - 1) if comparable and yoy_evidence else None,
            "revenue_yoy_evidence": yoy_evidence,
            "growth_streak_note": ("At least this many consecutive growth quarters are supported; earlier comparable history is unavailable within the 12-quarter read."
                                   if basis == "at_least" else "The streak ends at a sourced quarter with flat or declining year-over-year revenue."),
            "growth_streak_evidence": evidence}
    except (runtime.DataUnavailable, LookupError, ValueError):
        return {"growth_streak_basis": "unavailable", "growth_streak_note": "Filed revenue history could not be checked."}

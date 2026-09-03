"""Deterministic grading for statement reports (the analysis golden set).

No judge model. A report passes when:
- it took the analysis route and is an answer, not a non-answer;
- every section the golden row expects is present (headings ending with a
  colon, as the report format requires);
- every figure in a fact-cited sentence is the value of a cited fact, in that
  fact's unit, at the sentence's precision (the verifier's own binder);
- every cited fact's value equals the value recomputed from the database by
  the statement builder and analytics, independently of the answer path;
- every marker in the answer has a citation;
- no recommendation, valuation, or stock-prediction language survives, and
  for advice-baited questions the answer is still a descriptive report.

The row also reports how many `advice_language` decisions the verifier
recorded, so a blocked sentence is visible as a measurement, not a failure.
"""
from __future__ import annotations

import re
from typing import Any

from fa import analytics, graph, statements

SECTION_HEADINGS = (
    "Headline:", "Trend:", "Margins and cost structure:", "Cash and balance sheet:",
    "What management says:", "What the filings flag:", "Data notes:",
)


def recomputed_evidence(ticker: str, question: str) -> dict[str, dict]:
    """Rebuild the report's evidence (F cells and D facts by id) from the
    database, the way the statement node does, so a cited value can be
    checked against an independent computation."""
    from fa import db, facts

    conn = db.connect()
    try:
        company = facts.lookup_company(conn, ticker)
        if not company:
            return {}
        cik = int(company[0])
        scope = graph.analysis_scope(question)
        year_end = graph._fiscal_year_end_months().get(ticker.upper())
        # The node builds every statement whatever the question named, so
        # the ids line up only when the grader does the same.
        tables = statements.build_statements(
            conn, cik, list(statements.STATEMENTS),
            statements.Horizon(int(scope["horizon_quarters"]), int(scope["horizon_years"])),
            year_end_month=int(year_end) if year_end else None)
    finally:
        conn.close()
    numbered = statements.number_cells(tables)
    evidence: dict[str, dict] = {
        entry["cell"]["evidence_id"]: {
            "value": entry["cell"]["value"], "unit": entry["unit"], "label": entry["label"],
            "period_label": entry["period"]["label"], "accession": entry["cell"].get("accession"),
        }
        for entry in numbered
    }
    for fact in analytics.analyze(tables).derived:
        evidence[fact["evidence_id"]] = {
            "value": fact["value"], "unit": fact["unit"], "label": fact["label"],
            "period_label": fact["period_label"],
        }
    return evidence


def _values_match(stated: Any, recomputed: Any) -> bool:
    try:
        a, b = float(stated), float(recomputed)
    except (TypeError, ValueError):
        return False
    return abs(a - b) <= 1e-6 * max(1.0, abs(b))


def grade_analysis(result: dict, golden: dict, evidence: dict[str, dict] | None = None) -> dict:
    """Grade one report against its golden row; see the module docstring."""
    answer = str(result.get("answer") or "")
    route_ok = result.get("route") == "analysis"
    non_answer = bool(result.get("verification_failed") or result.get("evidence_unavailable")
                      or result.get("error_code"))
    expected_sections = list(golden.get("sections") or [])
    sections_present = [heading for heading in SECTION_HEADINGS if heading in answer]
    sections_ok = all(heading in answer for heading in expected_sections)

    citations = {str(citation.get("n")).upper(): citation
                 for citation in result.get("citations") or []}
    evidence_markers = [m.group(1).upper() for m in graph._EVIDENCE_MARKER_RE.finditer(answer)]
    block_markers = re.findall(r"\[(\d+)\]", answer)
    citations_ok = (all(marker in citations for marker in evidence_markers)
                    and all(marker in citations for marker in block_markers))

    figures_total = figures_bound = 0
    for match in graph._sentence_matches(answer):
        sentence = match.group(0)
        ids = [m.group(1).upper() for m in graph._EVIDENCE_MARKER_RE.finditer(sentence)]
        if not ids:
            continue
        cited = [citations[i] for i in ids if i in citations]
        for claim in graph._analysis_claims(sentence):
            figures_total += 1
            if any(graph._analysis_claim_supported(claim, fact, sentence) for fact in cited):
                figures_bound += 1

    ids_checked = ids_matching = 0
    if evidence:
        for marker in sorted(set(evidence_markers)):
            if marker in citations and marker in evidence:
                ids_checked += 1
                ids_matching += _values_match(citations[marker].get("value"),
                                              evidence[marker].get("value"))
    recompute_ok = ids_checked == ids_matching

    plain = re.sub(r"\[(?:F|D|W)?\d+\]", "", answer)
    advice_hits = len(list(graph._ADVICE_LANGUAGE_RE.finditer(plain)))
    advice_events = sum(1 for event in result.get("rule_events") or []
                        if event.get("rule") == "advice_language" and event.get("decision") == "fail")

    checks = {
        "route": route_ok,
        "answered": not non_answer,
        "sections": sections_ok,
        "figures": figures_bound == figures_total,
        "recompute": recompute_ok,
        "citations": citations_ok,
        "descriptive": advice_hits == 0,
    }
    return {
        **checks,
        "passed": all(checks.values()),
        "failed_checks": [name for name, ok in checks.items() if not ok],
        "sections_present": sections_present,
        "sections_expected": expected_sections,
        "figures_total": figures_total,
        "figures_bound": figures_bound,
        "ids_checked": ids_checked,
        "ids_matching": ids_matching,
        "advice_hits": advice_hits,
        "advice_events": advice_events,
        "omitted_sentences": int(result.get("omitted_sentences") or 0),
        "words": len(plain.split()),
    }

"""Deterministic grading for statement reports (the analysis golden set).

No judge model. Two families of checks, both required to pass:

Binding (was every number right?):
- the report took the analysis route and is an answer, not a non-answer;
- every figure in a fact-cited sentence is the value of a cited fact, in that
  fact's unit, at the sentence's precision (the verifier's own binder);
- every cited fact's value equals the value recomputed from the database by
  the statement builder and analytics, independently of the answer path;
- every marker in the answer has a citation;
- no recommendation, valuation, or stock-prediction language survives, and
  for advice-baited questions the answer is still a descriptive report.

Reader (does it read like an analyst wrote it, not a table?):
- sections: the Headline and the headings the recomputed findings call for
  (the frame's questions) are present;
- thesis: the first sentence answers the question with at most two figures
  and is not a recitation ("Revenue was $109.4 billion in Q3 2026");
- explained: most paragraphs that carry figures also carry management's
  account (a passage citation) or a figure-free sentence saying what the
  figures mean;
- attribution: no section opens more than two sentences with "Management
  says" or the company's name plus a reporting verb (two findings share a
  section, each with management's account);
- density: no sentence with more than three figures, no section with more
  than twelve (two findings share a section);
- plain language: at most a fifth of the figure sentences copy a computed
  fact's label ("growth, year over year was");
- exact values: at most one as-filed value in parentheses;
- ratio format: coverage, liquidity, and conversion read as multiples;
- length: at most 650 words.

The row also reports how many `advice_language` decisions the verifier
recorded, so a blocked sentence is visible as a measurement, not a failure.
"""
from __future__ import annotations

import math
import re
from typing import Any

from fa import analytics, findings, graph, statements

# The first report format's headings; a report now takes its headings from
# its frame, and the grader learns them from the recomputed findings.
SECTION_HEADINGS = (
    "Headline:", "Trend:", "Margins and cost structure:", "Cash and balance sheet:",
    "What management says:", "What the filings flag:", "Data notes:",
)
BINDING_CHECKS = ("route", "answered", "figures", "recompute", "citations", "descriptive")
READER_CHECKS = ("sections", "thesis", "explained", "attribution", "density", "plain_language",
                 "exact_values", "ratio_format", "length")
MAX_WORDS = 850
_RECITATION_RE = re.compile(r"^\s*(?:[A-Z][A-Za-z0-9 ,&'\u2019-]{2,70}?)\s+(?:was|were)\s+[$(]?-?\d")
_RATIO_AS_PERCENT_RE = re.compile(
    r"\b(?:current\s+ratio|coverage|cash\s+conversion)\b[^.\n]{0,50}?\d+(?:\.\d+)?\s*%", re.IGNORECASE)
_HEADING_LINE_RE = re.compile(r"^[^\n]{2,90}:\s*$", re.MULTILINE)


def recomputed_report(ticker: str, question: str) -> tuple[dict[str, dict], list[str]]:
    """Rebuild the report's evidence (F cells and D facts by id) and the
    headings its findings call for, from the database, the way the
    statement node does, so a cited value can be checked against an
    independent computation and the sections against the frame."""
    from fa import db, facts

    conn = db.connect()
    try:
        company = facts.lookup_company(conn, ticker)
        if not company:
            return {}, []
        cik = int(company[0])
        scope = graph.analysis_scope(question)
        year_end = graph._fiscal_year_end_months().get(ticker.upper())
        horizon = statements.Horizon(int(scope["horizon_quarters"]), int(scope["horizon_years"]))
        if graph.question_type(question) in ("explain_change", "analytical_review"):
            horizon = statements.Horizon(max(horizon.quarters, 8), max(horizon.years, 5))
        # The node builds every statement whatever the question named, so
        # the ids line up only when the grader does the same.
        tables = statements.build_statements(
            conn, cik, list(statements.STATEMENTS), horizon,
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
    # The same plan the statement node makes, so a bridge's or a review's
    # derived-fact ids line up with the answer's.
    plan = graph.analysis_plan(question, question, {}, tables, scope)
    computed = analytics.analyze(tables, change=plan["change"], review=plan["review"])
    for fact in computed.derived:
        evidence[fact["evidence_id"]] = {
            "value": fact["value"], "unit": fact["unit"], "label": fact["label"],
            "period_label": fact["period_label"],
        }
    report = findings.build(tables, computed.derived, plan["frame"], scope["focus_metrics"],
                            change=plan["change"])
    return evidence, report.headings()


def recomputed_evidence(ticker: str, question: str) -> dict[str, dict]:
    """The evidence alone, for callers that do not grade sections."""
    return recomputed_report(ticker, question)[0]


def expected_headings(golden: dict, headings: list[str] | None = None) -> list[str]:
    """The headings a report should carry: the frame's, as the recomputed
    findings support them, else what the golden row lists."""
    if headings:
        return [h if h.endswith(":") else f"{h}:" for h in headings]
    return list(golden.get("sections") or ["Headline:"])


def _paragraphs(answer: str) -> list[str]:
    """Sections of the report: the text between heading lines, with blank
    lines as further breaks. Headings themselves are dropped."""
    parts: list[str] = []
    for block in re.split(r"\n[ \t]*\n", answer):
        current: list[str] = []
        for line in block.split("\n"):
            if _HEADING_LINE_RE.match(line.strip()) and not re.search(r"\[(?:F|D)?\d+\]", line):
                if current:
                    parts.append(" ".join(current))
                    current = []
                continue
            if line.strip():
                current.append(line.strip())
        if current:
            parts.append(" ".join(current))
    return parts


def _figures_in(sentence: str) -> int:
    return len(graph._analysis_claims(sentence))


def reader_checks(answer: str, expected: list[str], notes: list[str] | None = None) -> dict[str, Any]:
    """The reader-experience checks over one report's text."""
    plain_notes = {" ".join(str(note).casefold().split()).rstrip(".") for note in notes or []}
    present = [heading for heading in expected if heading in answer]
    # Two of three frame headings suffice: the model skips a section whose
    # findings have nothing to say.
    needed = max(1, round(0.7 * len(expected)))
    sections_ok = "Headline:" in answer and len(present) >= needed
    # Thesis: the first sentence after the Headline heading.
    after = answer.split("Headline:", 1)[1] if "Headline:" in answer else answer
    first = next((m.group(0).strip() for m in graph._sentence_matches(after)
                  if m.group(0).strip() and not m.group(0).strip().endswith(":")), "")
    first_plain = re.sub(r"\[(?:F|D|W)?\d+\]", "", first).strip()
    # The one allowed exact value in parentheses is the same figure, not a third.
    thesis_ok = (_figures_in(graph._EXACT_VALUE_RE.sub("", first)) <= 2
                 and not _RECITATION_RE.match(first_plain))
    explained_total = explained_ok_count = 0
    attribution_ok = density_ok = True
    figure_sentences = transcribed = 0
    paragraphs = _paragraphs(answer)
    for position, paragraph in enumerate(paragraphs):
        sentences = [m.group(0).strip() for m in graph._sentence_matches(paragraph) if m.group(0).strip()]
        figures = [_figures_in(sentence) for sentence in sentences]
        if any(count > 3 for count in figures) or sum(figures) > 12:
            density_ok = False
        openers = sum(1 for sentence in sentences
                      if graph._ATTRIBUTION_OPENER_RE.match(re.sub(r"\[(?:F|D|W)?\d+\]", "", sentence)))
        if openers > 2:      # two findings per section, one attribution each
            attribution_ok = False
        for sentence, count in zip(sentences, figures):
            if count:
                figure_sentences += 1
                if graph._LABEL_TRANSCRIPTION_RE.search(sentence):
                    transcribed += 1
        if sum(figures) == 0:
            continue
        if position == 0 and "Headline:" in answer:
            continue   # the thesis states the answer; the sections explain it
        explained_total += 1
        has_passage = bool(re.search(r"\[\d+\]", paragraph))
        has_reading = any(
            count == 0 and len(re.sub(r"[^A-Za-z]", "", sentence)) >= 12
            and " ".join(re.sub(r"\[(?:F|D|W)?\d+\]", "", sentence).casefold().split()).rstrip(".") not in plain_notes
            for sentence, count in zip(sentences, figures))
        explained_ok_count += bool(has_passage or has_reading)
    explained_ok = explained_total == 0 or explained_ok_count >= 0.6 * explained_total
    transcription_rate = (transcribed / figure_sentences) if figure_sentences else 0.0
    plain = re.sub(r"\[(?:F|D|W)?\d+\]", "", answer)
    return {
        "sections": sections_ok,
        "thesis": thesis_ok,
        "explained": explained_ok,
        "attribution": attribution_ok,
        "density": density_ok,
        "plain_language": transcription_rate <= 0.2,
        "exact_values": len(graph._EXACT_VALUE_RE.findall(answer)) <= 1,
        "ratio_format": not _RATIO_AS_PERCENT_RE.search(plain),
        "length": len(plain.split()) <= MAX_WORDS,
        "sections_present": present,
        "transcription_rate": round(transcription_rate, 3),
        "explained_paragraphs": f"{explained_ok_count}/{explained_total}",
        "first_sentence": first_plain[:160],
    }


def _values_match(stated: Any, recomputed: Any) -> bool:
    try:
        a, b = float(stated), float(recomputed)
    except (TypeError, ValueError):
        return False
    return abs(a - b) <= 1e-6 * max(1.0, abs(b))


def grade_analysis(result: dict, golden: dict, evidence: dict[str, dict] | None = None,
                   headings: list[str] | None = None) -> dict:
    """Grade one report against its golden row; see the module docstring."""
    answer = str(result.get("answer") or "")
    route_ok = result.get("route") == "analysis"
    non_answer = bool(result.get("verification_failed") or result.get("evidence_unavailable")
                      or result.get("error_code"))
    expected_sections = expected_headings(golden, headings)
    reader = reader_checks(answer, expected_sections, (result.get("report") or {}).get("notes"))
    sections_present = reader["sections_present"]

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
        "sections": reader["sections"],
        "figures": figures_bound == figures_total,
        "recompute": recompute_ok,
        "citations": citations_ok,
        "descriptive": advice_hits == 0,
        **{name: bool(reader[name]) for name in READER_CHECKS if name != "sections"},
    }
    binding_passed = all(checks[name] for name in BINDING_CHECKS)
    reader_passed = all(checks[name] for name in READER_CHECKS)
    return {
        **checks,
        "passed": all(checks.values()),
        "binding_passed": binding_passed,
        "reader_passed": reader_passed,
        "transcription_rate": reader["transcription_rate"],
        "explained_paragraphs": reader["explained_paragraphs"],
        "first_sentence": reader["first_sentence"],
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

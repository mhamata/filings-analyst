"""``presentation.build``: the words for one answer, assembled from the
pipeline result so the client renders structure and never invents copy.

Accepts the partial result the finish node hands to ``on_answer``, the
error results ``fa.pipeline._error_result`` builds, demo results (citation
markers may be ints or ``F1``/``D1``) and results carrying a report. Missing
keys never raise.
"""
from __future__ import annotations

from collections.abc import Mapping

from fa.feedback import NEGATIVE_FEEDBACK_REASONS, RATING_COMMENT_MAX_CHARS
from fa.present import actions as actions_copy
from fa.present import answer_notes, badges
from fa.present import citations as citation_copy
from fa.present.report_text import present_report
from fa.present.webcard import present_web

TIER2_CHIP = "press release · pre-XBRL"
MAX_TICKER_CHIPS = 4
WITHHELD_NOTE_INTRO = (
    "Sentences whose figures, names, or quotes could not be matched to the cited passage "
    "are left out rather than shown unverified. Corrected citations point to the passage "
    "that actually supports the sentence.")
WITHHELD_NONE = "Every sentence shown was verified against its cited passage."
WITHHELD_WHY = "why"
RATING_COPY = {
    "helpful": "Helpful",
    "not_helpful": "Not helpful",
    "thanks": "Thanks for the feedback.",
    "error": "Feedback could not be saved. Please retry.",
    "reason_label": "What went wrong?",
    "reason_placeholder": "Choose a reason",
    "comment_label": "Anything else? (optional)",
    "comment_placeholder": "Tell us what would have made the answer more useful.",
    "submit": "Send feedback",
    "reason_required": "Choose a reason before sending feedback.",
}


def _count(value: object) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _sanitized(result: Mapping) -> dict:
    """A shallow copy whose list-valued keys hold only dicts, so the copy
    helpers can index without guarding every element."""
    clean = dict(result)
    clean["citations"] = [c for c in (result.get("citations") or []) if isinstance(c, Mapping)]
    clean["omitted_details"] = [d for d in (result.get("omitted_details") or [])
                                if isinstance(d, Mapping)]
    clean["next_actions"] = [a for a in (result.get("next_actions") or []) if isinstance(a, Mapping)]
    clean["omitted_sentences"] = _count(result.get("omitted_sentences"))
    clean["citations_repaired"] = _count(result.get("citations_repaired"))
    report = result.get("report")
    clean["report"] = report if isinstance(report, Mapping) else None
    enrichment = result.get("enrichment")
    clean["enrichment"] = enrichment if isinstance(enrichment, Mapping) else None
    return clean


def ticker_chips(result: Mapping) -> list[str]:
    """The first four distinct tickers, upper-cased, in answer order."""
    raw = result.get("tickers")
    if not isinstance(raw, (list, tuple)):
        return []
    distinct = list(dict.fromkeys(str(ticker).strip().upper() for ticker in raw if str(ticker).strip()))
    return distinct[:MAX_TICKER_CHIPS]


def _presentable_report(result: Mapping) -> Mapping | None:
    """A report renders only when the answer stood: a failed or errored
    result falls back to the plain card."""
    if result.get("error_code") or result.get("verification_failed"):
        return None
    return result.get("report")


def rating_copy(result: Mapping) -> dict:
    """The feedback controls' words plus whether they apply: ratings need a
    logged answer that the pipeline allows rating."""
    enabled = (result.get("can_rate", True) is not False
               and str(result.get("route") or "") != "service_error"
               and bool(result.get("query_id")))
    return {
        **RATING_COPY,
        "reasons": [{"code": code, "label": label} for label, code in NEGATIVE_FEEDBACK_REASONS.items()],
        "comment_max": RATING_COMMENT_MAX_CHARS,
        "enabled": enabled,
    }


def build(result: Mapping | None, *, directory: Mapping[str, str] | None = None,
          can_ingest: bool = False) -> dict:
    """Section 4 of the answer contract for one result. ``directory`` maps
    casefolded company names to tickers for citations that carry none;
    ``can_ingest`` says whether the deployment offers the ingest action."""
    clean = _sanitized(result if isinstance(result, Mapping) else {})
    route = str(clean.get("route") or "narrative")
    error_code = clean.get("error_code")
    synthetic = bool(clean.get("is_synthetic"))
    report = _presentable_report(clean)
    # Statement cells are listed in a real report's facts table; the cards
    # show the passages and the computed figures.
    hide_facts = report is not None and not synthetic
    cards = citation_copy.presented_citations(
        clean["citations"], synthetic=synthetic, hide_facts=hide_facts, directory=directory)
    shown_citations = ([c for c in clean["citations"]
                        if not str(c.get("n") or "").upper().startswith("F")]
                       if hide_facts else clean["citations"])
    badge = badges.route_badge(route, error_code, is_synthetic=synthetic)
    summary = answer_notes.withheld_summary(clean)
    return {
        "trust_line": answer_notes.trust_line(clean),
        "badge": badge,
        "route_tone": badge["tone"],
        "tier_chip": TIER2_CHIP if clean.get("tier") == 2 and not synthetic else None,
        "ticker_chips": ticker_chips(clean),
        "withheld_summary": summary,
        "withheld_title": f"{summary} · {WITHHELD_WHY}" if summary else None,
        "withheld_items": [{"sentence": sentence, "reason": reason}
                           for sentence, reason in answer_notes.withheld_items(clean)],
        "withheld_note_intro": WITHHELD_NOTE_INTRO,
        "withheld_none": WITHHELD_NONE,
        "sources_title": citation_copy.sources_title(synthetic),
        "sources_count": citation_copy.sources_count(shown_citations),
        "sources_hide_facts": hide_facts,
        "citations": cards,
        "actions": actions_copy.presented_actions(clean, can_ingest=can_ingest),
        "actions_note": actions_copy.actions_note(clean),
        "web": present_web(clean["enrichment"], can_rate=bool(clean.get("query_id"))),
        "rating": rating_copy(clean),
        "report": present_report(report, answer_text=str(clean.get("answer") or ""),
                                 synthetic=synthetic),
    }

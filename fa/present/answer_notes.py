"""Plain-language copy for the answer card: the trust line, the reasons a
sentence was withheld, and the source meta line. Pure functions, no
Streamlit, so the words the client reads are tested. Moved here from the
retired Streamlit shell's ui/answer_notes.py unchanged; the HTTP API is the
one source of these words."""
from __future__ import annotations

__all__ = [
    "plain_reason", "source_meta", "trust_line", "withheld_items", "withheld_summary",
]

_REASON_COPY = (
    ("is not present with the same subject", "a count could not be matched to the cited passage"),
    ("is not present in its cited filing block", "a figure could not be matched to the cited passage"),
    ("is not in the cited passage", "a name or number does not appear in the cited passage"),
    ("quoted span not found", "a quoted phrase was not found in the passage"),
    ("must include a filing citation", "the sentence carried no citation"),
    ("unknown filing citation", "the sentence cited a passage that was not retrieved"),
    ("attribution is not supported", "a statement was attributed to a person the passage does not quote"),
    ("delivery counts must use", "a count was scaled instead of stated as filed"),
    ("recommendation language", "a recommendation or valuation opinion was removed; the report stays descriptive"),
    ("citation line carried no sentence", "a bare citation line was removed"),
    ("does not match any cited fact", "a figure did not match the fact it cited"),
    ("does not name period", "the sentence did not name the figure's period"),
    ("does not name line item", "the sentence did not name what the figure measures"),
    ("could not be recomputed", "a computed figure could not be rebuilt from its inputs"),
    ("no filing passage was retrieved", "no passage was available to support the sentence"),
)

_ROUTE_COPY = {
    "refusal": "Declined: this would be investment advice",
    "out_of_scope": "Outside the indexed companies",
    "service_error": "The answer service was unavailable",
    "setup_required": "Setup needed before asking",
    "invalid_request": "The question could not be accepted",
    "service_busy": "The service is busy; try again shortly",
    "quota_exceeded": "Question limit reached for this session",
}


def plain_reason(reason: str) -> str:
    """One verifier reason, in words a reader can act on."""
    for needle, copy in _REASON_COPY:
        if needle in reason:
            return copy
    return "the sentence could not be verified against the cited passage"


def withheld_summary(result: dict) -> str | None:
    """Headline for the transparency note, or None when nothing was withheld
    or corrected."""
    omitted = int(result.get("omitted_sentences") or 0)
    repaired = int(result.get("citations_repaired") or 0)
    parts = []
    if omitted:
        parts.append(f"{omitted} sentence{'s' if omitted != 1 else ''} withheld")
    if repaired:
        parts.append(f"{repaired} citation{'s' if repaired != 1 else ''} corrected")
    return " · ".join(parts) if parts else None


def withheld_items(result: dict) -> list[tuple[str, str]]:
    """(sentence prefix, plain reason) for each withheld sentence."""
    items = []
    for detail in result.get("omitted_details") or []:
        sentence = " ".join(str(detail.get("sentence") or "").split())
        if len(sentence) > 140:
            sentence = sentence[:137].rstrip() + "…"
        reasons = detail.get("reasons") or []
        items.append((sentence, plain_reason(str(reasons[0])) if reasons else plain_reason("")))
    return items


def _company_label(result: dict) -> str:
    citations = result.get("citations") or []
    names = []
    for citation in citations:
        name = str(citation.get("company") or "").strip()
        if name and name not in names:
            names.append(name)
    if names:
        return names[0] if len(names) == 1 else f"{names[0]} and {len(names) - 1} more"
    tickers = [str(t).upper() for t in (result.get("tickers") or []) if str(t).strip()]
    return ", ".join(tickers) if tickers else "the filings"


def trust_line(result: dict) -> str:
    """What the reader most needs to know about where an answer came from."""
    route = str(result.get("route") or "narrative")
    if result.get("is_synthetic"):
        return "Demo answer on synthetic data · not company-reported"
    if result.get("evidence_unavailable"):
        return "The indexed filings do not contain the evidence for this"
    if result.get("verification_failed"):
        return "Could not verify an answer against the filing"
    if result.get("outside_corpus_transcript"):
        return "Earnings-call transcripts are not part of the indexed filings"
    if route in _ROUTE_COPY:
        return _ROUTE_COPY[route]
    citations = result.get("citations") or []
    facts = sum(1 for c in citations if str(c.get("n") or "").upper().startswith("F"))
    passages = len(citations) - facts
    company = _company_label(result)
    if route == "analysis":
        report = result.get("report") or {}
        sources = report.get("sources") or []
        cells = len(sources) or sum(
            1 for c in citations if str(c.get("n") or "").upper()[:1] in ("F", "D"))
        filings = len({s.get("accession") for s in sources if s.get("accession")}) or len(
            {c.get("accession") for c in citations if c.get("accession")})
        noun = "filing" if filings == 1 else "filings"
        if (report.get("frame") or {}).get("key") == "extracted_table":
            shown_cells = cells or int(report.get("fact_count") or 0)
            return (f"Read from {report.get('company') or company}'s own filing tables · {shown_cells} cells, "
                    f"every figure checked")
        if (report.get("frame") or {}).get("key") == "peer_comparison":
            shown_cells = cells or int(report.get("fact_count") or 0)
            shown_filings = filings or int(report.get("filing_count") or 0)
            filing_noun = "filing" if shown_filings == 1 else "filings"
            return (f"Side by side: {report.get('company') or company} · {shown_cells} facts from "
                    f"{shown_filings} {filing_noun}, every figure checked")
        if (report.get("frame") or {}).get("key") == "analytical_review":
            named = report.get("company") or company
            return (f"Analytical review of {named}'s filed statements · not an audit · "
                    f"{cells} facts from {filings} {noun} checked")
        return (f"Statement analysis of {company} · {cells} facts from {filings} {noun}, "
                "every figure checked")
    if route == "numeric":
        noun = "fact" if facts == 1 else "facts"
        return f"From {company}'s reported figures · {facts} filing {noun} verified"
    if route == "comparison":
        return f"Compared across filings · {facts or len(citations)} facts verified"
    noun = "passage" if passages == 1 else "passages"
    where = "latest filing" if route == "recent" else "filings"
    if passages:
        return f"From {company}'s {where} · {passages} {noun} verified"
    return f"From {company}'s {where}"


def source_meta(identity: dict) -> str:
    """One quiet line: form · period · section (accession and filed date
    move behind a disclosure)."""
    period = identity.get("period_text")
    if period is None:
        # Older direct callers only supplied the already-recorded end label.
        period = f"period ended {identity['period']}" if identity.get("period") else ""
    parts = [identity.get("form") or "", period]
    if identity.get("section"):
        parts.append(identity["section"])
    return " · ".join(part for part in parts if part)

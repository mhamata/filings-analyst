"""Source-card words: a citation's identity, the compact "same filing" rule,
the fact line, the passage disclosure, the link label and the sources
count. Ported from ui/components.py so the API presents exactly what the
Streamlit source cards show, with the ticker directory injected instead of
read from the Streamlit data layer.
"""
from __future__ import annotations

import re
from datetime import date
from collections.abc import Mapping, Sequence

from fa.present import safety
from fa.present.answer_notes import source_meta

COMPANY_UNAVAILABLE = "Company unavailable"
TICKER_UNAVAILABLE = "Ticker unavailable"
FORM_UNAVAILABLE = "Form unavailable"
NOT_PROVIDED = "Not provided"
EXCERPT_UNAVAILABLE = "Excerpt unavailable."
SYNTHETIC_META = "Illustrative fixture · not SEC-sourced"
SYNTHETIC_NOTE = ("Illustrative fixture only. The excerpt is generated demo content, and "
                  "the SEC browse link does not support the claim.")
SYNTHETIC_LINK_LABEL = "Browse real SEC filings (separate from this demo fixture)"
DEEP_LINK_LABEL = "Open cited passage"
FILING_LINK_LABEL = "Open filing"
PASSAGE_LABEL = "Show the full passage"
DETAILS_LABEL = "Filing details"
SOURCES_TITLE = "Sources"
SOURCES_TITLE_SYNTHETIC = "Illustrative demo fixtures"

# The passage disclosure is worth opening only when the evidence block says
# meaningfully more than the snippet already shows.
_PASSAGE_MARGIN = 20
_FORM_RE = re.compile(r"([^()]+?)(?:\s*\(([^)]+)\))?$")


def _ticker_for(company: str, directory: Mapping[str, str] | None) -> str:
    """Resolve a ticker from a company name through the injected directory
    (``{company name casefolded: ticker}``); any failure means no ticker."""
    if not directory:
        return ""
    try:
        return str(directory.get(company.casefold()) or directory.get(company.lower()) or "")
    except Exception:
        return ""


def _exact_date(value) -> bool:
    if not isinstance(value, str):
        return False
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def _citation_period(citation: Mapping, fallback: str) -> tuple[str, str]:
    """Source dates lead; a fiscal label cannot stand in for an exact end.

    Root and span are two representations of the same source, so disagreement
    stays visible rather than choosing whichever representation looks useful.
    """
    span = citation.get('evidence_span')
    sources = [citation, span] if isinstance(span, Mapping) else [citation]
    span_kind = span.get('kind') if isinstance(span, Mapping) else None
    financial_span = span_kind in ('structured_fact', 'derived_fact')
    financial_root = financial_span or span_kind is None and (
        citation.get('derived') is True or str(citation.get('n') or '').upper().startswith(('F', 'D')))
    groups = []
    for canonical, alias in [(('start_date', 'period_start'), 'start'), (('period_end', 'end_date'), 'end')]:
        values = []
        for source in sources:
            # Filing-text/raw-source start/end are character offsets. Only
            # financial records may use those aliases as reporting dates.
            keys = (*canonical, alias) if (financial_root if source is citation else financial_span) else canonical
            values.extend(source[key] for key in keys if source.get(key) not in (None, ''))
        groups.append(values)
    label = str(citation.get('period_label') or citation.get('period') or citation.get('frame') or '')
    suffix = f' · Fiscal label {label}' if label and not _exact_date(label) else ''
    if any(any(not _exact_date(value) for value in values) or len(set(values)) > 1 for values in groups):
        return 'Unverified', 'Reporting dates unverified: source dates are invalid or conflict' + suffix
    start, end = [values[0] if values else None for values in groups]
    if end is None and _exact_date(fallback):
        end = fallback
    kinds = [source[key] for source in sources for key in ('period_kind', 'period_type') if source.get(key)]
    instant = 'instant' in kinds
    if (start and end and start > end) or instant and (start or any(kind != 'instant' for kind in kinds)):
        return 'Unverified', 'Reporting dates unverified: source dates conflict with the period kind' + suffix
    if start and end:
        period = f'{start} to {end}'
        return period, period + suffix
    if end:
        return end, (f'as of {end}' if instant else f'period ended {end}') + suffix
    if start:
        return start, f'period starts {start}; end date unavailable' + suffix
    if label:
        return label, f'Fiscal label {label}; exact reporting dates unavailable'
    if fallback:
        return fallback, f'Recorded period {fallback}; exact reporting dates unavailable'
    return NOT_PROVIDED, 'Reporting period unavailable'


def citation_identity(citation: Mapping, directory: Mapping[str, str] | None = None) -> dict[str, str]:
    """Normalize rich fact citations and older header-only passage citations."""
    header = str(citation.get("header") or "")
    parts = [part.strip() for part in header.split("|") if part.strip()]
    if parts and parts[0].upper() == "BACKGROUND":
        parts = parts[1:]
    company = str(citation.get("company") or (parts[0] if parts else COMPANY_UNAVAILABLE))
    form_part = str(citation.get("form") or (parts[1] if len(parts) > 1 else FORM_UNAVAILABLE))
    form_match = _FORM_RE.match(form_part)
    form = (form_match.group(1).strip() if form_match else form_part) or FORM_UNAVAILABLE
    parenthetical = form_match.group(2).strip() if form_match and form_match.group(2) else ""
    filed = str(citation.get("filed_date") or citation.get("filing_date") or "")
    period = str(citation.get("period_end") or citation.get("period_label")
                 or citation.get("period") or citation.get("frame") or "")
    if parenthetical.lower().startswith("filed ") and not filed:
        filed = parenthetical[6:].strip()
    elif parenthetical.lower().startswith("period ended ") and not period:
        period = parenthetical[13:].strip()
    period, period_text = _citation_period(citation, period)
    section = str(citation.get("section") or citation.get("section_label")
                  or (" | ".join(parts[2:]) if len(parts) > 2 else ""))
    ticker = str(citation.get("ticker") or "")
    if not ticker and company and company != COMPANY_UNAVAILABLE:
        ticker = _ticker_for(company, directory)
    return {
        "company": company,
        "ticker": ticker or TICKER_UNAVAILABLE,
        "form": form,
        "filed": filed or NOT_PROVIDED,
        "period": period or NOT_PROVIDED,
        "period_text": period_text,
        "section": section,
        "accession": str(citation.get("accession") or ""),
    }


def same_filing_markers(citations: Sequence[Mapping]) -> dict[int, str | None]:
    """Map each citation index to the first marker citing the same filing.

    Readers asked for each filing's identity to be printed once: later
    citations of an already-shown accession render compactly and point back
    to the first card instead of repeating company, dates, and accession."""
    first_marker_by_accession: dict[str, str] = {}
    result: dict[int, str | None] = {}
    for index, citation in enumerate(citations):
        accession = str(citation.get("accession") or "")
        marker = str(citation.get("n") or "?")
        if accession and accession in first_marker_by_accession:
            result[index] = first_marker_by_accession[accession]
        else:
            result[index] = None
            if accession:
                first_marker_by_accession[accession] = marker
    return result


def passage_is_longer(citation: Mapping) -> bool:
    """Whether the full retrieved passage is worth a disclosure under the
    snippet: filing-text evidence that runs well past the teaser."""
    span = citation.get("evidence_span") or {}
    if not isinstance(span, Mapping):
        return False
    text = str(span.get("text") or "").strip()
    if span.get("kind") != "filing_text" or not text:
        return False
    snippet = str(citation.get("snippet") or "").rstrip(".").strip()
    return len(text) > len(snippet) + _PASSAGE_MARGIN


def fact_line(citation: Mapping) -> str | None:
    """One plain sentence above a structured fact's as-filed line."""
    span = citation.get("evidence_span") or {}
    if not isinstance(span, Mapping) or span.get("kind") != "structured_fact":
        return None
    try:
        number = float(citation.get("value"))
    except (TypeError, ValueError):
        return None
    unit = str(citation.get("unit") or "")
    sign = "-" if number < 0 else ""
    magnitude = abs(number)
    if unit == "USD":
        if magnitude >= 1e9:
            shown = f"{sign}${magnitude / 1e9:,.1f} billion"
        elif magnitude >= 1e6:
            shown = f"{sign}${magnitude / 1e6:,.1f} million"
        else:
            shown = f"{sign}${magnitude:,.0f}"
    elif unit == "USD/shares":
        shown = f"{sign}${magnitude:,.2f} per share"
    elif unit == "shares":
        shown = (f"{sign}{magnitude / 1e6:,.1f} million shares"
                 if magnitude >= 1e6 else f"{sign}{magnitude:,.0f} shares")
    else:
        shown = f"{sign}{magnitude:,} {unit}".strip()
    metric = str(citation.get("metric") or "value").replace("_", " ")
    period_end = str(citation.get("period_end") or citation.get("period") or "")
    period = f" for the period ended {period_end}" if period_end else ""
    return f"{metric.capitalize()}{period}: {shown}"


def citation_kind(citation: Mapping) -> str:
    """``passage`` for a filing-text block, ``fact`` for an XBRL or press
    release cell, ``derived`` for a computed figure; the marker decides."""
    marker = str(citation.get("n") or "").upper()
    if marker.startswith("F"):
        return "fact"
    if marker.startswith("D"):
        return "derived"
    span = citation.get("evidence_span") or {}
    kind = span.get("kind") if isinstance(span, Mapping) else None
    if kind == "structured_fact":
        return "fact"
    if kind == "derived_fact":
        return "derived"
    return "passage"


def _is_fact_marker(citation: Mapping) -> bool:
    return str(citation.get("n") or "").upper().startswith("F")


def presented_citations(citations: Sequence[Mapping] | None, *, synthetic: bool = False,
                        hide_facts: bool = False,
                        directory: Mapping[str, str] | None = None) -> list[dict]:
    """The contract's ``presentation.citations``: one card per citation with
    the words the source card shows. ``hide_facts`` drops the F cells that a
    real report already lists in its facts table."""
    cards = [c for c in (citations or []) if isinstance(c, Mapping)]
    if hide_facts:
        cards = [c for c in cards if not _is_fact_marker(c)]
    same_filing = same_filing_markers(cards)
    return [_present_citation(citation, synthetic=synthetic, same_as=same_filing.get(position),
                              directory=directory)
            for position, citation in enumerate(cards)]


def _present_citation(citation: Mapping, *, synthetic: bool, same_as: str | None,
                      directory: Mapping[str, str] | None) -> dict:
    identity = citation_identity(citation, directory)
    marker = str(citation.get("n") or "?")
    url = safety.safe_https_url(citation.get("url"), expected_hosts=safety.SEC_HOSTS)
    is_deep_link = safety.is_https_deep_link(url, expected_hosts=safety.SEC_HOSTS)
    full_heading = f"{identity['company']} ({identity['ticker']}) · {identity['form']}"
    compact = bool(same_as) and not synthetic
    if synthetic:
        heading, meta, details = full_heading, SYNTHETIC_META, None
        link_label = SYNTHETIC_LINK_LABEL if url else None
    elif compact:
        # The filing identity is shared; each value still owns its duration.
        heading = f"Same filing as [{same_as}]"
        meta = " · ".join(part for part in (identity['period_text'],
            f"Section {identity['section']}" if identity["section"] else "") if part)
        details = None
        link_label = (DEEP_LINK_LABEL if is_deep_link else FILING_LINK_LABEL) if url else None
    else:
        heading, meta = full_heading, source_meta(identity)
        extra = []
        if identity["filed"]:
            extra.append(f"Filed {identity['filed']}")
        if identity["accession"]:
            extra.append(f"Accession {identity['accession']}")
        details = " · ".join(extra) if extra else None
        link_label = (DEEP_LINK_LABEL if is_deep_link else FILING_LINK_LABEL) if url else None
    return {
        "n": marker,
        "kind": citation_kind(citation),
        "company": identity["company"],
        "ticker": identity["ticker"],
        "form": identity["form"],
        "filed": identity["filed"],
        "period": identity["period"],
        "section": identity["section"],
        "accession": identity["accession"],
        "heading": heading,
        "same_as": same_as if compact else None,
        "meta": meta,
        "details": details,
        "details_label": DETAILS_LABEL if details else None,
        "fact_line": None if synthetic else fact_line(citation),
        "snippet": str(citation.get("snippet") or EXCERPT_UNAVAILABLE),
        "show_passage": False if synthetic else passage_is_longer(citation),
        "passage_label": PASSAGE_LABEL,
        "url": url,
        "is_deep_link": is_deep_link,
        "link_label": link_label,
        "link_aria": f"{link_label} in a new tab" if link_label else None,
        "synthetic_note": SYNTHETIC_NOTE if synthetic else None,
    }


def sources_count(citations: Sequence[Mapping] | None) -> str | None:
    """Count the evidence shown, without inventing filing identities.

    Calculations and fact cells previously counted as prose passages, and a
    missing accession counted as a separate filing. Neither establishes a
    filed passage, so kinds and known source identities are counted apart.
    """
    cards = [c for c in (citations or []) if isinstance(c, Mapping)]
    if not cards:
        return None
    counts = {kind: 0 for kind in ("passage", "fact", "derived")}
    for card in cards:
        counts[citation_kind(card)] += 1
    parts = [f"{count} {label}{'s' if count != 1 else ''}"
             for kind, label in (("passage", "passage"), ("fact", "fact"),
                                 ("derived", "calculation"))
             if (count := counts[kind])]
    accessions = {str(card.get("accession") or "").strip() for card in cards}
    accessions.discard("")
    if accessions:
        count = len(accessions)
        parts.append(f"{count} known filing{'s' if count != 1 else ''}")
    return " · ".join(parts)


def sources_title(synthetic: bool) -> str:
    return SOURCES_TITLE_SYNTHETIC if synthetic else SOURCES_TITLE

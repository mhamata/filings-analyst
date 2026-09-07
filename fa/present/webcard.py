"""The web-background card as data: labelled, dated bullets with a tier
each, a who-is line, sources, follow-ups and the empty-card notes.

The parsing that the retired Streamlit shell's ui/webcard.py turned straight
into HTML lives here; the API presents these units and the React web card
renders them.
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from urllib.parse import quote_plus

from fa.present import safety

TIER_LABELS = {"official": "Official", "press": "Press", "community": "Community",
               "web": "Web"}
# Most authoritative first: a bullet wears the best tier among its sources.
TIER_ORDER = ("official", "press", "community", "web")

WEB_LABEL = "Background from the web · not from filings"
STREAMING_SUFFIX = " · still searching"
FOLLOWUPS_LABEL = "People also ask"
BEYOND_LABEL = "Beyond the filings"
EMPTY_BUDGET_NOTE = ("Web background is paused for operator-funded answers under the daily "
                     "spend cap. Add your own key to include it.")
EMPTY_NONE_NOTE = "Web background: no credible web sources were found for this answer."
THUMBS = {
    "prompt": "Was this background useful?",
    "thanks": "Thanks for the feedback.",
    "up_help": "This background was useful",
    "down_help": "This background was not useful",
}
WEB_SOURCE_FALLBACK = "Web source"
MAX_FILINGS_FOLLOWUPS = 4
MAX_WEB_FOLLOWUPS = 3

NUMBER_RE = re.compile(r"(\$[\d,]+(?:\.\d+)?[BMK]?|[+\-]?\d+(?:\.\d+)?%)")
_MARKER_RE = re.compile(r"\[W(\d+)\]")
_DATE_RE = re.compile(r"^(?P<date>(?:19|20)\d{2}(?:-\d{2}(?:-\d{2})?)?)\s*[·|:\-]\s*")
_LABEL_RE = re.compile(r"^(?P<label>[^:]{2,60}?):\s+(?P<rest>.+)$", re.S)
_WHO_RE = re.compile(r"^(?:who|what)\s+(?:is|are|was)\b", re.I)
_BULLET_RE = re.compile(r"^(?:[-*•]|\d+[.)])\s+")


def _sources(enrichment: Mapping) -> list[Mapping]:
    sources = enrichment.get("sources") or []
    return [source for source in sources if isinstance(source, Mapping)]


def _tier_by_marker(enrichment: Mapping) -> dict[int, str]:
    tiers: dict[int, str] = {}
    for source in _sources(enrichment):
        try:
            number = int(source.get("n") or 0)
        except (TypeError, ValueError):
            continue
        if number:
            tiers[number] = str(source.get("tier") or "web")
    return tiers


def _unit_tier(unit: str, tier_by_marker: Mapping[int, str]) -> str:
    tiers = [tier_by_marker.get(int(n), "web") for n in _MARKER_RE.findall(unit)]
    known = [tier if tier in TIER_ORDER else "web" for tier in tiers]
    return min(known, key=TIER_ORDER.index) if known else "web"


def parse_units(enrichment: Mapping) -> list[dict]:
    """Every non-blank line of the card text, in order, as
    ``{date, label, body, markers, tier, who}``. ``body`` keeps its ``[Wn]``
    markers so the client can chip them; ``who`` marks a who-is/what-is
    bullet the card lifts above the list."""
    tier_by_marker = _tier_by_marker(enrichment)
    text = str(enrichment.get("text") or "")
    units = []
    for line in text.split("\n"):
        line = line.strip()
        if not line:
            continue
        unit = _BULLET_RE.sub("", line)
        markers = [int(n) for n in _MARKER_RE.findall(unit)]
        tier = _unit_tier(unit, tier_by_marker)
        date = None
        date_match = _DATE_RE.match(unit)
        if date_match:
            date = date_match.group("date")
            unit = unit[date_match.end():]
        label, body = None, unit
        label_match = _LABEL_RE.match(unit)
        if label_match and not _MARKER_RE.search(label_match.group("label")):
            label, body = label_match.group("label"), label_match.group("rest")
        units.append({"date": date, "label": label, "body": body, "markers": markers,
                      "tier": tier, "who": bool(label) and bool(_WHO_RE.match(label))})
    return units


def split_units(enrichment: Mapping) -> tuple[dict | None, list[dict]]:
    """The one lifted who-is line (the first, if any) and the remaining
    units; later who-is bullets stay in the list, as in the shell."""
    who = None
    rest = []
    for unit in parse_units(enrichment):
        if unit["who"] and who is None:
            who = unit
            continue
        rest.append(unit)
    return who, rest


def _public_unit(unit: Mapping) -> dict:
    return {"date": unit["date"], "label": unit["label"], "body": unit["body"],
            "markers": list(unit["markers"]), "tier": unit["tier"]}


def web_units(enrichment: Mapping) -> list[dict]:
    """The bullets as ``{date, label, body, markers, tier}``."""
    _who, rest = split_units(enrichment)
    return [_public_unit(unit) for unit in rest]


def who_is(enrichment: Mapping) -> dict | None:
    """The lifted who-is line as ``{label, body, markers, tier}`` or None."""
    who, _rest = split_units(enrichment)
    return _public_unit(who) if who else None


def legend_tiers(enrichment: Mapping) -> list[str]:
    """The tiers the legend shows: the card's ranked list, else the tiers of
    its sources in alphabetical order."""
    tiers = enrichment.get("tiers")
    if isinstance(tiers, (list, tuple)) and tiers:
        return [str(tier) for tier in tiers]
    return sorted({str(source.get("tier") or "web") for source in _sources(enrichment)})


def web_sources(enrichment: Mapping) -> list[dict]:
    """The source links: ``[W1] reuters.com`` with a safe https URL (any
    host, no credentials) or None when the URL is rejected."""
    presented = []
    for source in _sources(enrichment):
        marker = f'W{source.get("n", "?")}'
        domain = str(source.get("domain") or "")
        presented.append({
            "n": source.get("n"),
            "label": f"[{marker}] {domain or WEB_SOURCE_FALLBACK}",
            "url": safety.safe_https_url(source.get("url")),
            "tier": str(source.get("tier") or "web"),
            "aria": f"Open web source {marker} in a new tab",
            "title": str(source.get("title") or ""),
            "domain": domain,
        })
    return presented


def web_search_url(question: str) -> str:
    return "https://www.google.com/search?q=" + quote_plus(question)


def web_followups(enrichment: Mapping) -> dict:
    """``People also ask``: filings questions the app can answer (at most
    four) and web questions that open a search (at most three), because the
    corpus cannot answer them and a dead-end chip would be worse than a
    link."""
    followups = [f for f in (enrichment.get("followups") or [])
                 if isinstance(f, Mapping) and f.get("text")]
    filings = [str(f["text"]) for f in followups if f.get("kind") == "filings"][:MAX_FILINGS_FOLLOWUPS]
    web = [str(f["text"]) for f in followups if f.get("kind") != "filings"][:MAX_WEB_FOLLOWUPS]
    return {
        "filings": filings,
        "web": [{"text": question, "url": web_search_url(question),
                 "aria": f"Search the web for: {question}"} for question in web],
    }


def empty_note(enrichment: Mapping | None) -> str | None:
    """The note shown instead of a card when the search produced nothing."""
    if not isinstance(enrichment, Mapping) or not enrichment.get("empty"):
        return None
    if enrichment.get("reason") == "operator_budget":
        return EMPTY_BUDGET_NOTE
    return EMPTY_NONE_NOTE


def _no_followups() -> dict:
    return {"filings": [], "web": []}


def present_web(enrichment: Mapping | None, *, can_rate: bool = False) -> dict | None:
    """The contract's ``presentation.web`` block, or None when there is no
    card to show. ``can_rate`` says whether the answer is logged (thumbs
    need a query id); the block clears it while the card is still
    streaming."""
    if not isinstance(enrichment, Mapping):
        return None
    streaming = bool(enrichment.get("streaming"))
    has_text = bool(str(enrichment.get("text") or "").strip())
    if not has_text and not enrichment.get("empty"):
        return None
    block = {
        "label": WEB_LABEL + (STREAMING_SUFFIX if streaming else ""),
        "streaming": streaming,
        "legend_tiers": legend_tiers(enrichment) if has_text else [],
        "tier_labels": dict(TIER_LABELS),
        "who_is": who_is(enrichment) if has_text else None,
        "units": web_units(enrichment) if has_text else [],
        "sources": web_sources(enrichment) if has_text else [],
        # Follow-ups and thumbs wait for the final card.
        "followups": web_followups(enrichment) if has_text and not streaming else _no_followups(),
        "followups_label": FOLLOWUPS_LABEL,
        "beyond_label": BEYOND_LABEL,
        "empty_note": None if has_text else empty_note(enrichment),
        "thumbs": dict(THUMBS),
        "can_rate": bool(can_rate) and has_text and not streaming,
    }
    return block

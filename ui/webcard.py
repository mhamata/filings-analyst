"""HTML for the web-background card: tiered bullets, dates, a who-is line.

Pure functions (no Streamlit) so the rendering can be tested directly."""
from __future__ import annotations

import re
from urllib.parse import quote_plus

from ui import safety

TIER_LABELS = {"official": "Official", "press": "Press", "community": "Community",
               "web": "Web"}
_NUMBER_RE = re.compile(r"(\$[\d,]+(?:\.\d+)?[BMK]?|[+\-]?\d+(?:\.\d+)?%)")
_MARKER_RE = re.compile(r"\[W(\d+)\]")
_DATE_RE = re.compile(r"^(?P<date>(?:19|20)\d{2}(?:-\d{2}(?:-\d{2})?)?)\s*[\u00b7|:\-]\s*")
_LABEL_RE = re.compile(r"^(?P<label>[^:]{2,60}?):\s+(?P<rest>.+)$", re.S)
_WHO_RE = re.compile(r"^(?:who|what)\s+(?:is|are|was)\b", re.I)


def tier_badge(tier: str) -> str:
    label = TIER_LABELS.get(tier, "Web")
    return f'<span class="fa-tier fa-tier-{safety.escape(tier)}">{safety.escape(label)}</span>'


def _inline(text: str, anchor_prefix: str) -> str:
    escaped = safety.escape(text)
    escaped = _NUMBER_RE.sub(r'<span class="num">\1</span>', escaped)
    return _MARKER_RE.sub(
        lambda m: (f'<a class="cref" href="#{anchor_prefix}-w{m.group(1)}" '
                   f'aria-label="Go to web source W{m.group(1)}">[W{m.group(1)}]</a>'),
        escaped)


def _unit_tier(unit: str, tier_by_marker: dict[int, str]) -> str:
    order = ["official", "press", "community", "web"]
    tiers = [tier_by_marker.get(int(n), "web") for n in _MARKER_RE.findall(unit)]
    return min(tiers, key=order.index) if tiers else "web"


def card_body_html(enrichment: dict, anchor_prefix: str) -> str:
    """Bullets as a list with a date, bold label, citation links, and a tier
    badge each; a leading who-is bullet becomes its own line above."""
    tier_by_marker = {int(s.get("n", 0)): str(s.get("tier") or "web")
                      for s in enrichment.get("sources", []) if s.get("n")}
    text = str(enrichment.get("text") or "")
    lines = [line.strip() for line in text.split("\n") if line.strip()]
    who_html = ""
    items: list[str] = []
    for line in lines:
        unit = re.sub(r"^(?:[-*\u2022]|\d+[.)])\s+", "", line)
        tier = _unit_tier(unit, tier_by_marker)
        date_match = _DATE_RE.match(unit)
        date_html = ""
        if date_match:
            date_html = f'<span class="fa-web-date">{safety.escape(date_match.group("date"))}</span> '
            unit = unit[date_match.end():]
        label_match = _LABEL_RE.match(unit)
        if label_match and not _MARKER_RE.search(label_match.group("label")):
            label, rest = label_match.group("label"), label_match.group("rest")
            body = f'<b>{safety.escape(label)}:</b> {_inline(rest, anchor_prefix)}'
            if _WHO_RE.match(label) and not who_html:
                who_html = (f'<div class="fa-web-who">{body} {tier_badge(tier)}</div>')
                continue
        else:
            body = _inline(unit, anchor_prefix)
        items.append(f'<li>{date_html}{body} {tier_badge(tier)}</li>')
    if len(items) == 1 and not who_html:
        return f'<p>{items[0][4:-5]}</p>'
    return who_html + ("<ul>" + "".join(items) + "</ul>" if items else "")


def sources_html(enrichment: dict, anchor_prefix: str) -> str:
    links = []
    for source in enrichment.get("sources", []):
        marker = f'W{source.get("n", "?")}'
        domain = str(source.get("domain") or "")
        link = safety.external_link(
            f'[{marker}] {domain or "Web source"}', source.get("url"),
            expected_hosts={domain} if domain else set(),
            aria_label=f"Open web source {marker} in a new tab")
        links.append(
            f'<span id="{safety.escape(anchor_prefix)}-{safety.escape(marker.lower())}">'
            f'{link} {tier_badge(str(source.get("tier") or "web"))}</span>')
    return " · ".join(links)


def legend_html(enrichment: dict) -> str:
    tiers = enrichment.get("tiers") or sorted(
        {str(s.get("tier") or "web") for s in enrichment.get("sources", [])})
    if not tiers:
        return ""
    return '<span class="fa-web-legend">' + " ".join(tier_badge(t) for t in tiers) + "</span>"


def web_search_url(question: str) -> str:
    return "https://www.google.com/search?q=" + quote_plus(question)

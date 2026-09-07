"""HTML for the web-background card: tiered bullets, dates, a who-is line.

Pure functions (no Streamlit) so the rendering can be tested directly. The
parsing lives in ``fa.present.webcard`` so the HTTP API presents the same
units; this module only turns those units into the Streamlit markup."""
from __future__ import annotations

from fa.present.webcard import (  # noqa: F401
    NUMBER_RE as _NUMBER_RE,
    TIER_LABELS,
    _DATE_RE,
    _LABEL_RE,
    _MARKER_RE,
    _WHO_RE,
    _unit_tier,
    legend_tiers,
    split_units,
    web_search_url,
)
from ui import safety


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


def _unit_html(unit: dict, anchor_prefix: str) -> str:
    if unit["label"] is not None:
        return f'<b>{safety.escape(unit["label"])}:</b> {_inline(unit["body"], anchor_prefix)}'
    return _inline(unit["body"], anchor_prefix)


def card_body_html(enrichment: dict, anchor_prefix: str) -> str:
    """Bullets as a list with a date, bold label, citation links, and a tier
    badge each; a leading who-is bullet becomes its own line above."""
    who, units = split_units(enrichment)
    who_html = (f'<div class="fa-web-who">{_unit_html(who, anchor_prefix)} {tier_badge(who["tier"])}</div>'
                if who else "")
    items: list[str] = []
    for unit in units:
        date_html = (f'<span class="fa-web-date">{safety.escape(unit["date"])}</span> '
                     if unit["date"] else "")
        items.append(f'<li>{date_html}{_unit_html(unit, anchor_prefix)} {tier_badge(unit["tier"])}</li>')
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
    tiers = legend_tiers(enrichment)
    if not tiers:
        return ""
    return '<span class="fa-web-legend">' + " ".join(tier_badge(t) for t in tiers) + "</span>"

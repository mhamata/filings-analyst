"""The words on the report card: titles for the headline table, charts,
facts table, peer table and extracted tables, plus the value and change
formatting the client mirrors. Ported from ui/report.py without the HTML
and Altair specs; every figure shown is one the verifier checked.
"""
from __future__ import annotations

from collections.abc import Mapping
import math


def format_multiple(value: float, suffix: str = 'x') -> str:
    """Six significant digits preserve small, nonzero ratios in prose and exports."""
    if not math.isfinite(value):
        return 'Unavailable'
    number = format(value if value else 0, '.6g')
    return f'{number}{suffix}'

CHART_TITLES = {
    "income": "Income statement",
    "margins": "Margins",
    "balance": "Balance sheet",
    "cash_flow": "Cash flow",
}
# Which charts belong to which requested statement.
CHARTS_FOR_STATEMENT = {
    "income": ("income", "margins"),
    "balance": ("balance",),
    "cash_flow": ("cash_flow",),
}
USD_UNIT_NOTE = " (US$ billions)"
HEADLINE_TITLE = "Headline · {latest} vs {prior}"
HEADLINE_COLUMNS = ("Line", "Change")
FACTS_SUMMARY = "Facts used · {cells} statement cells from {filings} {noun}"
FACTS_COLUMNS = ("Id", "Line", "Period", "Value", "Filing")
FACTS_OPEN_LABEL = "Open"
PEER_TITLE = "Side by side · latest quarter of each company"
PEER_MEASURE_COLUMN = "Measure"
TABLE_TITLE = "Table read from the filing (figures in {scale})"
TABLE_ROW_COLUMN = "Row"
NOTES_LABEL = "Data notes"
NOTES_HEADING = "Data notes:"
DERIVED_TAG = "derived"
DERIVED_YTD_NOTE = " · derived from year-to-date"
DERIVED_Q4_NOTE = " · derived Q4"
MISSING_VALUE = "—"
MAX_TABLES = 3
MAX_TABLE_ROWS = 14


def format_value(value: float | None, unit: str) -> str:
    """A figure the way the report card shows it: scaled money, percents,
    points, per-share amounts, share counts, counts."""
    if value is None:
        return MISSING_VALUE
    try:
        number = float(value)
    except (TypeError, ValueError):
        return MISSING_VALUE
    sign = "-" if number < 0 else ""
    magnitude = abs(number)
    if unit == "USD":
        if magnitude >= 1e9:
            return f"{sign}${magnitude / 1e9:,.1f}B"
        if magnitude >= 1e6:
            return f"{sign}${magnitude / 1e6:,.1f}M"
        return f"{sign}${magnitude:,.0f}"
    if unit == "ratio":
        return f"{number * 100:.1f}%"
    if unit == "pp":
        return f"{number:+.1f} pp"
    if unit == "USD/shares":
        return f"{sign}${magnitude:,.2f}"
    if unit == "shares":
        if magnitude >= 1e9:
            return f"{sign}{magnitude / 1e9:,.2f}B"
        return f"{sign}{magnitude / 1e6:,.1f}M"
    if unit == "periods":
        return f"{int(round(number))}"
    return f"{number:g}"


def change_direction(change: Mapping | None) -> str:
    """``up``, ``down`` or ``flat``; zero counts as up, as on the card."""
    if not change or change.get("value") is None:
        return "flat"
    return "up" if float(change["value"]) >= 0 else "down"


def change_text(change: Mapping | None) -> str:
    """The change cell: an arrow (a financial delta marker) and the size,
    in points for pp changes and in percent otherwise."""
    if not change or change.get("value") is None:
        return MISSING_VALUE
    value = float(change["value"])
    arrow = "▲" if value >= 0 else "▼"
    if change.get("unit") == "pp":
        shown = f"{abs(value):.1f} pp"
    else:
        shown = f"{abs(value) * 100:.1f}%"
    return f"{arrow} {shown}"


def chart_keys(report: Mapping) -> list[str]:
    series = report.get("series") or {}
    statements = report.get("statements") or list(CHARTS_FOR_STATEMENT)
    keys: list[str] = []
    for statement in statements:
        for key in CHARTS_FOR_STATEMENT.get(statement, ()):
            if key in series and key not in keys:
                keys.append(key)
    return keys


def _lines(block: Mapping) -> list[Mapping]:
    return [line for line in (block.get("lines") or []) if isinstance(line, Mapping)]


def chart_unit_note(block: Mapping) -> str:
    """The " (US$ billions)" suffix for a block whose lines are all USD; the
    axis scales those values to billions."""
    units = {line.get("unit") for line in _lines(block)}
    if units == {"ratio"}:
        return ""
    if units <= {"USD"}:
        return USD_UNIT_NOTE
    return ""


def _block_has_values(block: Mapping) -> bool:
    periods = block.get("periods") or []
    return any(value is not None
               for line in _lines(block)
               for _period, value in zip(periods, line.get("values") or []))


def chart_title(key: str, block: Mapping) -> str:
    return f"{CHART_TITLES.get(key, key)}{chart_unit_note(block)}"


def focus_series(report: Mapping, line: str) -> dict:
    """The chart blocks that carry one line, reduced to that line."""
    out: dict = {}
    for key, block in (report.get("series") or {}).items():
        if not isinstance(block, Mapping):
            continue
        lines = [entry for entry in _lines(block) if entry.get("key") == line]
        if lines:
            out[key] = {**block, "lines": lines}
            break
    return out


def chart_titles(report: Mapping) -> dict[str, str]:
    """The charts the card draws, in order, keyed by series key: the one
    line a change question focuses on, none for a compact follow-up, else
    one chart per requested statement section."""
    focus = report.get("focus_chart")
    if focus:
        series = focus_series(report, str(focus))
        keys = list(series)
    elif report.get("compact"):
        return {}
    else:
        series = report.get("series") or {}
        keys = chart_keys(report)
    titles: dict[str, str] = {}
    for key in keys:
        block = series.get(key)
        if not isinstance(block, Mapping) or not _block_has_values(block):
            continue
        titles[key] = chart_title(key, block)
    return titles


def headline_title(report: Mapping) -> str | None:
    """``Headline · Q3 2026 vs Q3 2025`` or None when there are no rows."""
    rows = [row for row in (report.get("headline") or []) if isinstance(row, Mapping)]
    if not rows:
        return None
    latest = rows[0].get("latest") or {}
    latest_label = str(latest.get("period_label") or "Latest")
    prior_label = next((str(row["prior"].get("period_label") or "Prior") for row in rows
                        if isinstance(row.get("prior"), Mapping)), "Prior")
    return HEADLINE_TITLE.format(latest=latest_label, prior=prior_label)


def facts_summary(report: Mapping) -> str | None:
    """``Facts used · 2 statement cells from 2 filings`` or None without
    sources."""
    sources = [row for row in (report.get("sources") or []) if isinstance(row, Mapping)]
    if not sources:
        return None
    filings = len({row.get("accession") for row in sources if row.get("accession")})
    noun = "filing" if filings == 1 else "filings"
    return FACTS_SUMMARY.format(cells=len(sources), filings=filings, noun=noun)


def peer_title() -> str:
    return PEER_TITLE


def table_titles(report: Mapping) -> list[str]:
    """One caption per extracted table shown (at most three)."""
    tables = [table for table in (report.get("tables") or []) if isinstance(table, Mapping)]
    return [TABLE_TITLE.format(scale=table.get("scale")) for table in tables[:MAX_TABLES]]


def notes_label() -> str:
    return NOTES_LABEL


def present_report(report: Mapping | None, *, answer_text: str = "",
                   synthetic: bool = False) -> dict | None:
    """The contract's ``presentation.report``. A title is present exactly
    when its element renders: the peer table replaces extracted tables,
    which replace the headline table; compact follow-ups hide the headline
    table and the charts unless a focus line is set; the facts table lists
    real cells only; the data notes show only when the narrative has no
    ``Data notes:`` heading of its own."""
    if not isinstance(report, Mapping):
        return None
    has_peer = bool(report.get("peer_table"))
    has_tables = bool(report.get("tables"))
    compact = bool(report.get("compact"))
    shows_headline = not has_peer and not has_tables and not compact
    return {
        "headline_title": headline_title(report) if shows_headline else None,
        "facts_summary": None if synthetic else facts_summary(report),
        "peer_title": peer_title() if has_peer and report.get("companies") else None,
        "table_titles": table_titles(report) if has_tables and not has_peer else [],
        "chart_titles": chart_titles(report),
        "notes_label": notes_label(),
        "show_notes": bool(report.get("notes")) and NOTES_HEADING not in str(answer_text or ""),
        "derived_tag": DERIVED_TAG,
        "missing_value": MISSING_VALUE,
    }

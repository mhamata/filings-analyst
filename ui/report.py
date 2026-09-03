"""Report card for statement analysis: the headline table, one chart per
statement section, and the table of facts the report used.

Pure builders (HTML strings and Altair charts) over the ``report`` dict the
pipeline returns, so the words and numbers the reader sees are tested
without Streamlit. Every figure shown here is a fact or derived fact the
verifier already checked; the marker beside it links to its source card.
"""
from __future__ import annotations

import altair as alt
import pandas as pd

from ui import safety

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


def format_value(value: float | None, unit: str) -> str:
    """A figure the way the report card shows it: scaled money, percents,
    points, per-share amounts, share counts, counts."""
    if value is None:
        return "—"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "—"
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


def change_html(change: dict | None) -> str:
    if not change or change.get("value") is None:
        return '<span class="flat">—</span>'
    value = float(change["value"])
    css_class = "up" if value >= 0 else "down"
    arrow = "▲" if value >= 0 else "▼"
    if change.get("unit") == "pp":
        shown = f"{abs(value):.1f} pp"
    else:
        shown = f"{abs(value) * 100:.1f}%"
    return f'<span class="{css_class}">{arrow} {shown}</span>'


def _marker_chip(evidence_id: str | None, anchor_prefix: str) -> str:
    if not evidence_id:
        return ""
    anchor = f"{anchor_prefix}-{str(evidence_id).lower()}"
    return (f'<a class="cref" href="#{safety.escape(anchor)}" '
            f'aria-label="Go to source {safety.escape(str(evidence_id))}">'
            f'[{safety.escape(str(evidence_id))}]</a>')


def headline_table_html(report: dict, anchor_prefix: str = "source") -> str:
    """Latest quarter, the year-ago quarter, and the change, one row per
    headline line; every value carries the marker of the fact it is."""
    rows = report.get("headline") or []
    if not rows:
        return ""
    latest_label = str(rows[0]["latest"].get("period_label") or "Latest")
    prior_label = next((str(row["prior"].get("period_label")) for row in rows
                        if row.get("prior")), "Prior")
    body = []
    for row in rows:
        latest, prior = row.get("latest") or {}, row.get("prior")
        derived = str(latest.get("evidence_id") or "").upper().startswith("D")
        tag = ' <span class="tag">derived</span>' if derived else ""
        body.append(
            "<tr>"
            f'<td class="line">{safety.escape(str(row.get("label")))}{tag}</td>'
            f'<td class="num">{safety.escape(format_value(latest.get("value"), str(latest.get("unit"))))}'
            f' {_marker_chip(latest.get("evidence_id"), anchor_prefix)}</td>'
            f'<td class="num">'
            + (f'{safety.escape(format_value(prior.get("value"), str(prior.get("unit"))))}'
               f' {_marker_chip(prior.get("evidence_id"), anchor_prefix)}' if prior else "—")
            + f'</td><td class="num">{change_html(row.get("change"))}</td></tr>')
    return (
        '<div class="fa-report">'
        f'<div class="fa-report-title">Headline · {safety.escape(latest_label)} vs '
        f'{safety.escape(prior_label)}</div>'
        '<div class="fa-report-scroll"><table class="fa-report-table">'
        f'<thead><tr><th>Line</th><th>{safety.escape(latest_label)}</th>'
        f'<th>{safety.escape(prior_label)}</th><th>Change</th></tr></thead>'
        f'<tbody>{"".join(body)}</tbody></table></div></div>'
    )


def chart_keys(report: dict) -> list[str]:
    series = report.get("series") or {}
    statements = report.get("statements") or list(CHARTS_FOR_STATEMENT)
    keys: list[str] = []
    for statement in statements:
        for key in CHARTS_FOR_STATEMENT.get(statement, ()):
            if key in series and key not in keys:
                keys.append(key)
    return keys


def _chart_frame(block: dict) -> tuple[pd.DataFrame, str, str]:
    """Long-form rows for one chart, values scaled for the axis."""
    rows = []
    units = {line.get("unit") for line in block.get("lines", [])}
    if units == {"ratio"}:
        scale, axis_format, tooltip_format = 1.0, ".0%", ".1%"
    elif units <= {"USD"}:
        scale, axis_format, tooltip_format = 1e-9, "$.0f", ",.1f"
    else:
        scale, axis_format, tooltip_format = 1.0, ",.0f", ",.1f"
    for line in block.get("lines", []):
        for period, value in zip(block.get("periods", []), line.get("values", [])):
            if value is None:
                continue
            rows.append({"period": period, "line": line.get("label"),
                         "value": float(value) * scale})
    return pd.DataFrame(rows, columns=["period", "line", "value"]), axis_format, tooltip_format


def focus_series(report: dict, line: str) -> dict:
    """The chart blocks that carry one line, reduced to that line."""
    out: dict = {}
    for key, block in (report.get("series") or {}).items():
        lines = [entry for entry in block.get("lines", []) if entry.get("key") == line]
        if lines:
            out[key] = {**block, "lines": lines}
            break
    return out


def report_charts(report: dict, palette: dict, only_line: str | None = None) -> list[tuple[str, alt.Chart]]:
    """One multi-series line chart per statement section, in report order;
    with `only_line`, a single chart of that line."""
    charts: list[tuple[str, alt.Chart]] = []
    series = focus_series(report, only_line) if only_line else (report.get("series") or {})
    keys = list(series) if only_line else chart_keys(report)
    for key in keys:
        if key not in series:
            continue
        frame, axis_format, tooltip_format = _chart_frame(series[key])
        if frame.empty:
            continue
        periods = list(series[key].get("periods") or [])
        chart = alt.Chart(frame).mark_line(strokeWidth=2.2, point=alt.OverlayMarkDef(
            size=30, filled=True)).encode(
            x=alt.X("period:N", sort=periods,
                    axis=alt.Axis(labelAngle=0, labelColor=palette["muted"],
                                  labelFontSize=10.5, title=None, domainOpacity=0)),
            y=alt.Y("value:Q", scale=alt.Scale(zero=False),
                    axis=alt.Axis(format=axis_format, labelColor=palette["muted"],
                                  labelFontSize=11, title=None, gridColor=palette["grid"],
                                  domainOpacity=0, tickOpacity=0)),
            color=alt.Color("line:N", legend=alt.Legend(
                orient="bottom", title=None, labelColor=palette["muted"], labelFontSize=11)),
            tooltip=[alt.Tooltip("line:N", title="Line"),
                     alt.Tooltip("period:N", title="Period"),
                     alt.Tooltip("value:Q", title="Value", format=tooltip_format)],
        ).properties(height=200, background="transparent").configure_view(strokeWidth=0)
        unit_note = " (US$ billions)" if axis_format.startswith("$") else ""
        charts.append((f"{CHART_TITLES.get(key, key)}{unit_note}", chart))
    return charts


def sources_table_html(report: dict, anchor_prefix: str = "source") -> str:
    """Every statement cell behind the report, with its filing identity.
    Each row carries the anchor a [F#] chip in the narrative links to."""
    sources = report.get("sources") or []
    if not sources:
        return ""
    filings = len({row.get("accession") for row in sources if row.get("accession")})
    body = []
    for row in sources:
        filing_bits = [bit for bit in (row.get("form"), f"filed {row['filed']}" if row.get("filed") else "")
                       if bit]
        link = safety.external_link("Open", row.get("url"), expected_hosts=safety.SEC_HOSTS,
                                    aria_label=f"Open the filing behind {row.get('evidence_id')} in a new tab")
        derived = ""
        if row.get("derived"):
            derived = (" · derived from year-to-date" if row.get("derived_from") == "year_to_date"
                       else " · derived Q4")
        marker_slug = str(row.get("evidence_id") or "").lower()
        body.append(
            f'<tr id="{safety.escape(anchor_prefix)}-{safety.escape(marker_slug)}">'
            f'<td class="id">{safety.escape(str(row.get("evidence_id")))}</td>'
            f'<td>{safety.escape(str(row.get("label") or ""))}</td>'
            f'<td>{safety.escape(str(row.get("period_label") or row.get("end") or ""))}</td>'
            f'<td class="num">{safety.escape(format_value(row.get("value"), str(row.get("unit"))))}</td>'
            f'<td class="filing">{safety.escape(" · ".join(filing_bits))}{safety.escape(derived)}'
            f'<span class="acc">{safety.escape(str(row.get("accession") or ""))}</span> {link}</td>'
            "</tr>")
    return (
        '<details class="fa-facts">'
        f'<summary>Facts used · {len(sources)} statement cells from {filings} '
        f'filing{"s" if filings != 1 else ""}</summary>'
        '<div class="fa-report-scroll"><table class="fa-report-table fa-facts-table">'
        '<thead><tr><th>Id</th><th>Line</th><th>Period</th><th>Value</th><th>Filing</th></tr></thead>'
        f'<tbody>{"".join(body)}</tbody></table></div></details>'
    )


def notes_html(report: dict) -> str:
    notes = report.get("notes") or []
    if not notes:
        return ""
    items = "".join(f"<li>{safety.escape(str(note))}</li>" for note in notes)
    return f'<div class="fa-report-notes"><span class="k">Data notes</span><ul>{items}</ul></div>'


def peer_table_html(report: dict, anchor_prefix: str = "source") -> str:
    """Measures by company, one column per company, every value carrying its marker."""
    rows = report.get("peer_table") or []
    companies = report.get("companies") or []
    if not rows or not companies:
        return ""
    head = "".join(f"<th>{safety.escape(c.get('ticker') or '')}<br><span class=\"fa-peer-period\">"
                   f"{safety.escape(c.get('latest_label') or '')}</span></th>" for c in companies)
    body = []
    for row in rows:
        by_ticker = {v["ticker"]: v for v in row.get("values", [])}
        cells = []
        for company in companies:
            value = by_ticker.get(company.get("ticker"))
            if value is None:
                cells.append("<td>—</td>")
                continue
            shown = (f"{value['value']:.2f}x" if value.get("display") == "multiple"
                     else format_value(value["value"], str(value.get("unit") or "ratio")))
            cells.append(f"<td>{safety.escape(shown)} {_marker_chip(value.get('evidence_id'), anchor_prefix)}</td>")
        body.append(f"<tr><td class=\"fa-peer-label\">{safety.escape(row.get('label') or row.get('metric'))}</td>"
                    + "".join(cells) + "</tr>")
    title = "Side by side · latest quarter of each company"
    return (f'<div class="fa-report-title">{title}</div><table class="fa-headline fa-peer">'
            f'<thead><tr><th>Measure</th>{head}</tr></thead><tbody>{"".join(body)}</tbody></table>')


def extracted_tables_html(report: dict, anchor_prefix: str = "source") -> str:
    """The filing's own tables as read: columns, rows, verbatim cells."""
    out = []
    for table in (report.get("tables") or [])[:3]:
        columns = table.get("columns") or []
        head = "".join(f"<th>{safety.escape(str(c))}</th>" for c in columns)
        body = "".join(
            f"<tr><td class=\"fa-peer-label\">{safety.escape(str(row.get('label')))}</td>"
            + "".join(f"<td>{safety.escape(str(cell if cell is not None else '—'))}</td>" for cell in (row.get("cells") or []))
            + "</tr>" for row in (table.get("rows") or [])[:14])
        out.append(f'<div class="fa-report-title">Table read from the filing (figures in {safety.escape(str(table.get("scale")))})'
                   f'</div><table class="fa-headline fa-peer"><thead><tr><th>Row</th>{head}</tr></thead><tbody>{body}</tbody></table>')
    return "".join(out)

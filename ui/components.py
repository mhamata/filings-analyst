"""Rendering components for the Filings Analyst UI.

Display-only elements are custom HTML (full styling control); anything
interactive stays a native Streamlit widget so state and reruns behave.
Colors always come from theme.palette() so dark/light stay in sync.
"""
from __future__ import annotations

import math
import re
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st
import streamlit.components.v1 as st_components

from fa.feedback import (
    NEGATIVE_FEEDBACK_REASONS as _NEGATIVE_FEEDBACK_REASONS,
    RATING_COMMENT_MAX_CHARS,
)
from ui import answer_notes, api_key, data, market_data, safety, theme, webcard
from ui import report as report_card

_NUMBER_RE = re.compile(r"(\$[\d,]+(?:\.\d+)?[BMK]?|[+\-]?\d+(?:\.\d+)?%)")
_CREF_RE = re.compile(r"\[(W?\d+|F\d*|D\d+)\]")

def _form_color(form: str) -> str:
    p = theme.palette()
    return {"10-K": p["form_10k"], "10-Q": p["form_10q"], "8-K": p["form_8k"],
            "10-K/A": p["form_10k"], "10-Q/A": p["form_10q"]}.get(form, p["muted"])


def _route_badge(route: str, error_code: str | None = None) -> tuple[str, str]:
    p = theme.palette()
    if error_code == "evidence_unavailable":
        return "EVIDENCE NOT AVAILABLE", p["route_refusal"]
    if error_code == "outside_corpus_transcript":
        return "CALL TRANSCRIPT NOT INCLUDED", p["route_refusal"]
    if error_code == "verification_failed":
        return "VERIFICATION FAILED", p["route_refusal"]
    return {
        "numeric": ("NUMERIC · XBRL FACTS", p["route_numeric"]),
        "narrative": ("NARRATIVE · RETRIEVAL", p["route_narrative"]),
        "comparison": ("COMPARISON · FRAMES", p["route_comparison"]),
        "analysis": ("STATEMENT ANALYSIS", p["route_analysis"]),
        "recent": ("LATEST FILING", p["route_recent"]),
        "refusal": ("DECLINED · NOT ADVICE", p["route_refusal"]),
        "out_of_scope": ("OUT OF SCOPE", p["route_out_of_scope"]),
        "service_error": ("SERVICE UNAVAILABLE", p["route_refusal"]),
        "setup_required": ("SETUP REQUIRED", p["route_refusal"]),
        "invalid_request": ("REQUEST NOT ACCEPTED", p["route_refusal"]),
        "service_busy": ("SERVICE BUSY", p["route_refusal"]),
        "quota_exceeded": ("QUESTION LIMIT REACHED", p["route_refusal"]),
    }.get(route, ("NARRATIVE · RETRIEVAL", p["route_narrative"]))


# ------------------------------------------------------------------ helpers --

def pill(text: str, color: str) -> str:
    return (f'<span class="fa-pill" style="color:{color};border-color:{color}55;'
            f'background:{color}14;">{safety.escape(text)}</span>')


def form_pill(form: str) -> str:
    color = _form_color(form)
    return (f'<span class="fa-form-pill" style="color:{color};border-color:{color}55;'
            f'background:{color}14;">{safety.escape(form)}</span>')


def _delta_html(value: float, suffix: str = "%") -> str:
    css_class = "up" if value >= 0 else "down"
    arrow = "▲" if value >= 0 else "▼"
    return f'<span class="{css_class}">{arrow} {abs(value):.1f}{suffix}</span>'


def _decorate(text: str, anchor_prefix: str = "source",
              available_markers: list[str] | None = None) -> str:
    """Escape, then add number highlighting, citation chips, paragraphs, and
    real list markup for hyphen bullets (used when the user asks for a list)."""
    escaped = safety.escape(text)
    escaped = _NUMBER_RE.sub(r'<span class="num">\1</span>', escaped)

    def citation_link(match: re.Match) -> str:
        marker = match.group(1)
        target_marker = marker
        if marker.upper() == "F" and available_markers:
            target_marker = next(
                (candidate for candidate in available_markers
                 if candidate.upper().startswith("F")), marker)
        anchor = f"{anchor_prefix}-{target_marker.lower()}"
        return (f'<a class="cref" href="#{safety.escape(anchor)}" '
                f'aria-label="Go to source {safety.escape(marker)}">'
                f'[{safety.escape(marker)}]</a>')

    escaped = _CREF_RE.sub(citation_link, escaped)

    pieces: list[str] = []
    bullets: list[str] = []
    paragraph: list[str] = []

    def flush_bullets() -> None:
        if bullets:
            pieces.append("<ul>" + "".join(f"<li>{b}</li>" for b in bullets) + "</ul>")
            bullets.clear()

    def flush_paragraph() -> None:
        if paragraph:
            pieces.append("<p>" + "<br>".join(paragraph) + "</p>")
            paragraph.clear()

    for line in escaped.split("\n"):
        stripped = line.strip()
        if stripped.startswith("- "):
            flush_paragraph()
            bullets.append(stripped[2:].strip())
        elif stripped == "":
            flush_paragraph()  # blank lines inside a bullet run keep the list
        else:
            flush_bullets()
            paragraph.append(stripped)
    flush_paragraph()
    flush_bullets()
    return "".join(pieces)


def _hex_to_rgba(hex_color: str, alpha: float) -> str:
    value = hex_color.lstrip("#")
    r, g, b = (int(value[i:i + 2], 16) for i in (0, 2, 4))
    return f"rgba({r},{g},{b},{alpha})"


def _query_choice(name: str, choices, default: str) -> str:
    """Read one allowlisted URL state value without trusting query text."""
    raw = st.query_params.get(name, default)
    if isinstance(raw, list):
        raw = raw[-1] if raw else default
    return str(raw) if str(raw) in choices else default


def _set_query_choice(name: str, value: str) -> None:
    if st.query_params.get(name) != value:
        st.query_params[name] = value


def _finite_frame(frame: object, x_column: str, y_column: str,
                  *, minimum_rows: int = 2) -> pd.DataFrame | None:
    """Normalize chart data and fail closed before producing a Vega spec."""
    if not isinstance(frame, pd.DataFrame) or frame.empty:
        return None
    if x_column not in frame.columns or y_column not in frame.columns:
        return None
    normalized = frame[[x_column, y_column]].copy()
    normalized[y_column] = pd.to_numeric(normalized[y_column], errors="coerce")
    if len(normalized) < minimum_rows or normalized.isna().any().any():
        return None
    if not normalized[y_column].map(lambda value: math.isfinite(float(value))).all():
        return None
    return normalized


# ------------------------------------------------------------------ sidebar --

def sidebar(selected_ticker: str | None = None) -> None:
    """Brand, theme toggle, key entry, what's-new feed. Selection lives in the
    main symbol search now, the way a terminal does it, and the feed follows
    the active symbol like every other pane."""
    with st.sidebar:
        p = theme.palette()
        brand_mark = (f'<svg width="16" height="16" viewBox="0 0 16 16">'
                      f'<rect x="1" y="8" width="3.2" height="7" rx="1" fill="{p["accent"]}"/>'
                      f'<rect x="6.4" y="4" width="3.2" height="11" rx="1" fill="{p["accent"]}" opacity="0.75"/>'
                      f'<rect x="11.8" y="1" width="3.2" height="14" rx="1" fill="{p["accent"]}" opacity="0.5"/>'
                      f'</svg>')
        st.markdown(
            f'<div class="fa-brand"><div class="mark">{brand_mark}</div>'
            '<div class="word">FILINGS<span>·</span>ANALYST</div></div>'
            '<div class="fa-tagline">Ask SEC filings. Get cited answers.</div>',
            unsafe_allow_html=True)
        st.toggle("Light mode", key="ui_light")

        api_key.sidebar_section()
        st.toggle(
            "Include web background",
            key="web_enrichment",
            value=True,
            help=("On by default: background from the web, displayed separately "
                  "and never treated as filing evidence. Turn off for faster, "
                  "filings-only answers."),
        )
        if st.session_state.get("web_enrichment", True):
            st.radio(
                "Web sources",
                list(data.WEB_SOURCE_CHOICES),
                key="web_tiers_choice",
                help=("Official: regulators, courts, and the company's own site. "
                      "Press: established news, analysis, and reference sites. "
                      "Forums: Reddit, Hacker News, and investor communities, "
                      "shown as opinion and never as a source of figures. Every "
                      "bullet carries a badge for the tier of its source."),
            )

        feed = data.recent_filings(selected_ticker)
        feed_heading = ("Sample filing activity" if feed.is_synthetic
                        else (f"What’s new on EDGAR · {selected_ticker}"
                              if selected_ticker else "What’s new on EDGAR"))
        st.markdown(f'<div class="fa-side-label">{feed_heading}</div>',
                    unsafe_allow_html=True)
        # Indexing latency against the SLA is an operator signal; a reader
        # wants the form, the company, and the date.
        show_telemetry = data.can_ingest()
        feed_rows = "".join(
            f'<div class="fa-feed-item">{form_pill(f["form"])}'
            f'<div><div class="who">{safety.escape(f["ticker"])}</div>'
            f'<div class="what">{safety.escape(f["what"])}</div>'
            + (f'<div class="freshness {safety.escape(f.get("freshness_state") or "unmeasured")}">'
               f'{safety.escape(f.get("freshness") or "Freshness unmeasured")}</div>' if show_telemetry else "")
            + f'</div><div class="when">{safety.escape(f["when"])}</div></div>'
            for f in feed.filings)
        if not feed_rows:
            feed_rows = (f'<div class="fa-side-hint">'
                         f'{safety.escape(feed.message or "No recent filings available.")}</div>')
        st.markdown(feed_rows, unsafe_allow_html=True)

        st.markdown(
            f'<div class="fa-side-foot">Feed source: {safety.escape(feed.source)}. '
            'Answer sources are cited individually. Quotes are delayed and display-only.<br>'
            'Explains filings. <b>Not investment advice.</b></div>',
            unsafe_allow_html=True)


# ------------------------------------------------------------ symbol search --
# Live typeahead: results filter on every keystroke, arrows or mouse pick,
# Enter takes the highlighted row. Streamlit widgets only report text on
# Enter/blur, so the keystroke loop lives in a small custom component; the
# ranking there mirrors ui/search.py, and only the final pick round-trips.

_SYMSEARCH_DIR = Path(__file__).parent / "symsearch_component"
_symsearch = st_components.declare_component("symsearch", path=str(_SYMSEARCH_DIR))


def symbol_search() -> str:
    """Trading-terminal symbol typeahead. Returns the selected ticker."""
    state = st.session_state
    if "company_ticker" not in state:
        requested_ticker = str(st.query_params.get("ticker", "AAPL")).upper()
        try:
            available = set(data.universe())
        except Exception:
            available = set()
        state.company_ticker = requested_ticker if requested_ticker in available else "AAPL"

    data.ensure_symbol_file(_SYMSEARCH_DIR / "tickers.json")
    p = theme.palette()
    picked = _symsearch(
        ingested=sorted(data.ingested_tickers()),
        count=len(data.universe()),
        tokens={
            "raised": p["raised"], "card": p["card"], "border": p["border"],
            "text": p["text"], "muted": p["muted"], "faint": p["faint"],
            "accent": p["accent"], "accent-dim": p["accent_dim"],
            "strong": p["strong"],
        },
        key="symsearch_box", default=None)

    if picked and picked.get("ticker"):
        # The component replays its last pick on every rerun. Apply a pick
        # once, so a programmatic switch ("Switch to NVDA and ask again")
        # is not undone by the stale replay.
        sequence = picked.get("seq")
        if sequence is None or sequence != state.get("_symsearch_applied_seq"):
            candidate = str(picked["ticker"]).upper()
            try:
                valid_candidate = candidate in data.universe()
            except Exception:
                valid_candidate = False
            if valid_candidate:
                state.company_ticker = candidate
            state["_symsearch_applied_seq"] = sequence
    _set_query_choice("ticker", state.company_ticker)
    return state.company_ticker


# -------------------------------------------------------------- page header --

def page_header() -> None:
    p = theme.palette()
    runtime = data.runtime_status()
    color = (p["form_10k"] if runtime.is_synthetic else
             p["accent"] if runtime.live_ready else p["route_refusal"])
    mode_pill = pill(runtime.label, color)
    if runtime.is_synthetic:
        source_copy = ("Synthetic examples demonstrate the workflow; they are not "
                       "company-reported financial results.")
    elif runtime.live_ready:
        source_copy = ("Numbers come from structured XBRL facts; narratives carry "
                       "filing citations.")
    else:
        source_copy = "Live filing facts are currently unavailable; no demo figures are substituted."
    st.markdown(
        f'<div class="fa-page-head"><h1>Filings Analyst</h1>{mode_pill}</div>'
        '<div class="fa-page-sub">Plain-English answers over 10-K, 10-Q, and 8-K filings. '
        f'{safety.escape(source_copy)}</div>'
        f'<div class="fa-runtime-note">{safety.escape(runtime.detail)}</div>',
        unsafe_allow_html=True)


# ------------------------------------------------------------ company strip --

def _price_chart(df, range_key: str, up: bool, previous_close: float | None) -> alt.LayerChart:
    p = theme.palette()
    _period, _interval, axis_fmt, intraday = market_data.RANGES[range_key]
    color = p["up"] if up else p["down"]
    tooltip_fmt = "%b %d, %H:%M" if intraday else "%b %d, %Y"

    low, high = float(df["price"].min()), float(df["price"].max())
    if intraday and previous_close:
        low, high = min(low, previous_close), max(high, previous_close)
    pad = (high - low) * 0.06 or max(high * 0.01, 0.5)

    floor = low - pad
    x = alt.X("ts:T", axis=alt.Axis(format=axis_fmt, labelColor=p["muted"], labelFontSize=12,
                                    grid=False, title=None, domainOpacity=0, tickOpacity=0))
    y = alt.Y("price:Q",
              scale=alt.Scale(domain=[floor, high + pad], zero=False, nice=False),
              axis=alt.Axis(format=",.2f", orient="right", labelColor=p["muted"],
                            labelFontSize=12, title=None, gridColor=p["grid"],
                            domainOpacity=0, tickOpacity=0))
    hover = alt.selection_point(fields=["ts"], nearest=True, on="mouseover",
                                clear="mouseout", empty=False)
    base = alt.Chart(df)

    # mark_area with a clamped domain collapses in the embedded renderer unless
    # y2 is pinned explicitly, so the fill and the line are separate layers.
    area = base.mark_area(
        color=alt.Gradient(
            gradient="linear",
            stops=[alt.GradientStop(color=_hex_to_rgba(color, 0.02), offset=0),
                   alt.GradientStop(color=_hex_to_rgba(color, 0.26), offset=1)],
            x1=1, x2=1, y1=1, y2=0),
    ).encode(x=x, y=y, y2=alt.datum(floor))

    line = base.mark_line(color=color, strokeWidth=2).encode(x=x, y=y)

    hover_point = base.mark_point(size=55, filled=True, color=color).encode(
        x=x, y=y, opacity=alt.condition(hover, alt.value(1), alt.value(0)))

    crosshair = base.mark_rule(color=p["muted"], strokeWidth=1).encode(
        x=x,
        opacity=alt.condition(hover, alt.value(0.5), alt.value(0)),
        tooltip=[alt.Tooltip("ts:T", title="Time", format=tooltip_fmt),
                 alt.Tooltip("price:Q", title="Price", format=",.2f")],
    ).add_params(hover)

    layers = [area, line, hover_point, crosshair]
    if intraday and previous_close:
        baseline = alt.Chart(pd.DataFrame({"price": [previous_close]})).mark_rule(
            strokeDash=[4, 4], color=p["faint"], opacity=0.8).encode(y=y)
        layers.append(baseline)

    return (alt.layer(*layers).properties(height=300, background="transparent")
            .configure_view(strokeWidth=0))


@st.fragment(run_every=60)
def market_overview(ticker: str) -> None:
    """Yahoo-style overview: price hero, range chart, statistics, profile.

    Auto-refreshes every minute; all reads go through short-TTL caches.
    Display-only for the user. Nothing here reaches the answer pipeline.
    """
    p = theme.palette()
    quote = market_data.live_quote(ticker)

    if quote is None:
        if not data.runtime_status().is_synthetic:
            st.caption("Market overview unavailable · no synthetic quote substituted")
            return
        q = market_data.demo_quote(ticker)
        color = p["up"] if q["change_pct"] >= 0 else p["down"]
        st.markdown(
            '<div class="fa-qcap">Market overview · illustrative synthetic quote · not market data</div>'
            f'<div class="fa-qhero"><span class="px">${q["price"]:,.2f}</span>'
            f'<span class="chg" style="color:{color};">{q["change"]:+,.2f} '
            f'({q["change_pct"]:+.2f}%)</span></div>',
            unsafe_allow_html=True)
        return

    details = market_data.stats(ticker) or {}
    rows = details.get("rows", [])
    profile = details.get("profile", {})
    exchange = details.get("exchange") or "Yahoo Finance"
    quote_as_of = details.get("as_of") or "as-of time unavailable"

    color = p["up"] if quote["change_pct"] >= 0 else p["down"]
    after_hours = details.get("after_hours")
    ah_html = ""
    if after_hours:
        ah_html = (f'<span class="ah">After hours ${after_hours["price"]:,.2f} '
                   f'({after_hours["change_pct"]:+.2f}%)</span>')
    st.markdown(
        f'<div class="fa-qcap">Separate market context · {safety.escape(exchange)} · delayed quote · '
        f'as of {safety.escape(quote_as_of)} · not used in filing answers</div>'
        f'<div class="fa-qhero"><span class="px">${quote["price"]:,.2f}</span>'
        f'<span class="chg" style="color:{color};">{quote["change"]:+,.2f} '
        f'({quote["change_pct"]:+.2f}%)</span>{ah_html}</div>',
        unsafe_allow_html=True)

    with st.container(key="seg-range"):
        state = st.session_state
        state.setdefault("range_pick", _query_choice("range", market_data.RANGES, "1D"))
        range_key = st.radio("Range", list(market_data.RANGES), horizontal=True,
                             label_visibility="collapsed", key="range_pick")
        _set_query_choice("range", range_key)
    history = market_data.price_history(ticker, range_key)
    chart_data = _finite_frame(history, "ts", "price")
    if chart_data is not None:
        chart_data["ts"] = pd.to_datetime(chart_data["ts"], errors="coerce")
        if chart_data["ts"].isna().any():
            chart_data = None
    if chart_data is not None:
        if range_key == "1D":
            period_up = quote["change_pct"] >= 0
        else:
            period_up = (float(chart_data["price"].iloc[-1]) >=
                         float(chart_data["price"].iloc[0]))
        st.altair_chart(
            _price_chart(chart_data, range_key, period_up, quote.get("previous_close")),
            width="stretch", theme=None)
    else:
        st.caption("Chart unavailable for this range.")

    if rows:
        cells = "".join(
            f'<div class="fa-stat"><span class="l">{safety.escape(label)}</span>'
            f'<span class="v">{safety.escape(value)}</span></div>' for label, value in rows)
        st.markdown(f'<div class="fa-stats">{cells}</div>', unsafe_allow_html=True)

    if profile.get("summary"):
        with st.expander(f"About {data.company_name(ticker)}"):
            meta_bits = [bit for bit in (
                profile.get("sector"), profile.get("industry"),
                f"{profile['employees']} employees" if profile.get("employees") else None) if bit]
            website = profile.get("website")
            meta = " · ".join(safety.escape(bit) for bit in meta_bits)
            if website:
                website_label = str(website).removeprefix("https://").rstrip("/")
                website_link = safety.external_link(
                    website_label, website, aria_label="Open company website in a new tab")
                meta += f" · {website_link}"
            st.markdown(
                f'<div class="fa-about-meta">{meta}</div>'
                f'<div class="fa-about-text">{safety.escape(profile["summary"])}</div>',
                unsafe_allow_html=True)


def _metric_cards(ov: dict) -> str:
    cards = [
        ("revenue", "Revenue", f"${ov['revenue_b']:,.1f}B",
         _delta_html(ov["revenue_yoy"] * 100)),
        ("net_income", "Net income", f"${ov['net_income_b']:,.1f}B",
         _delta_html(ov["net_income_yoy"] * 100)),
        ("eps", "Diluted EPS", f"${ov['eps']:.2f}",
         _delta_html(ov["eps_yoy"] * 100)),
    ]
    if ov.get("gross_margin") is not None:  # some filers tag no gross profit
        cards.append(("gross_margin", "Gross margin", f"{ov['gross_margin'] * 100:.1f}%",
                      _delta_html(ov["gross_margin_pp"], suffix=" pp")))

    provenance_map = ov.get("metric_provenance") or {}

    def provenance_for(metric_key: str) -> str:
        metric_source = provenance_map.get(metric_key) or {}
        period = metric_source.get("period") or metric_source.get("period_end") or ov.get("period")
        filed = metric_source.get("filed_date") or ov.get("filed_date")
        form = metric_source.get("form")
        source = metric_source.get("source") or ov.get("source")
        concept = metric_source.get("concept")
        accessions = metric_source.get("accessions") or metric_source.get("accession")
        if isinstance(accessions, (list, tuple, set)):
            accessions = ", ".join(str(accession) for accession in accessions if accession)
        bits = [
            str(bit) for bit in (form, period or "Period unavailable",
                                 filed or "Filing date unavailable", source or "Source unavailable")
            if bit
        ]
        if concept:
            bits.append(str(concept))
        if accessions:
            bits.append(f"Accession {accessions}")
        if metric_source.get("derived"):
            bits.append(str(metric_source.get("formula") or "Derived value"))
        source_url = metric_source.get("url") or metric_source.get("filing_url")
        safe_url = safety.safe_https_url(source_url, expected_hosts=safety.SEC_HOSTS)
        rendered_bits = [safety.escape(bit) for bit in bits]
        if safe_url:
            rendered_bits.append(safety.external_link(
                "Open filing", safe_url, expected_hosts=safety.SEC_HOSTS,
                aria_label=f"Open {metric_key.replace('_', ' ')} source filing in a new tab"))
        return '<div class="src">' + " · ".join(rendered_bits) + "</div>"

    cells = "".join(
        f'<div class="fa-card"><div class="k">{safety.escape(label)}</div>'
        f'<div class="v">{value}</div>'
        f'<div class="d">{delta} <span class="lbl">YoY</span></div>'
        f'{provenance_for(metric_key)}</div>'
        for metric_key, label, value, delta in cards)
    return f'<div class="fa-cards">{cells}</div>'


def trend_chart(ticker: str, metric: str) -> tuple[alt.Chart | None, int]:
    """Chart plus the number of quarters actually plotted, for an honest
    caption: a company public for two years shows and says two years."""
    p = theme.palette()
    try:
        rows = data.metric_series(ticker, metric)
    except data.DataUnavailable:
        return None, 0
    df = pd.DataFrame(rows, columns=["quarter", "value"])
    df = _finite_frame(df, "quarter", "value")
    if df is None:
        return None, 0
    is_margin = metric == "gross_margin"
    is_eps = metric == "eps"
    axis_format = ".0%" if is_margin else ("$.2f" if is_eps else "$.0f")
    tooltip_format = ".1%" if is_margin else (",.2f" if is_eps else ",.1f")

    base = alt.Chart(df).encode(
        x=alt.X("quarter:N", sort=None,
                axis=alt.Axis(labelAngle=0, labelColor=p["muted"],
                              labelFontSize=12, title=None, domainOpacity=0)),
        y=alt.Y("value:Q",
                scale=alt.Scale(zero=not (is_margin or is_eps)),
                axis=alt.Axis(format=axis_format, labelColor=p["muted"],
                              labelFontSize=12, title=None,
                              gridColor=p["grid"], domainOpacity=0, tickOpacity=0)),
        tooltip=[alt.Tooltip("quarter:N", title="Quarter"),
                 alt.Tooltip("value:Q", title="Value", format=tooltip_format)],
    )
    # Up to twelve quarters now render; slimmer marks and labels keep the
    # axis readable at that density.
    dense = len(df) > 8
    if is_eps or is_margin:
        chart = base.mark_line(color=p["accent"], strokeWidth=2.5, point=alt.OverlayMarkDef(
            color=p["accent"], size=32 if dense else 46, filled=True))
    else:
        chart = base.mark_bar(color=p["accent"], opacity=0.85,
                              cornerRadiusTopLeft=4, cornerRadiusTopRight=4,
                              size=16 if dense else 26)
    return (chart.properties(height=210, background="transparent")
            .configure_view(strokeWidth=0)
            .configure_axisX(labelFontSize=10.5 if dense else 12), len(df))


def company_strip(ticker: str) -> None:
    p = theme.palette()
    name = data.company_name(ticker)
    cik = data.company_cik(ticker)
    backend_error = None
    try:
        ingested = data.is_ingested(ticker)
    except data.DataUnavailable as error:
        ingested = False
        backend_error = error.user_message

    cik_text = f"CIK {cik:010d}" if cik else "CIK unknown"
    if backend_error:
        status = pill("FILING DATA UNAVAILABLE", p["route_refusal"])
    elif ingested:
        label = "SYNTHETIC EXAMPLE" if data.runtime_status().is_synthetic else "INGESTED"
        status = pill(label, p["form_10k"] if data.runtime_status().is_synthetic else p["accent"])
    else:
        status = pill("NOT INGESTED YET", p["route_out_of_scope"])
    coverage = (data.ingested_coverage(ticker)
                if ingested and not backend_error else None)
    coverage_text = (
        f'<span class="co-meta">{coverage["filings"]} filings · '
        f'{coverage["years"]:g} years of history since '
        f'{coverage["oldest"]:%b %Y}</span>'
        if coverage else "")
    st.markdown(
        f'<div class="fa-co-head"><span class="co-name">{safety.escape(name)}</span>'
        f'{pill(ticker, p["accent"])}{status}'
        f'<span class="co-meta">{cik_text}</span>{coverage_text}</div>',
        unsafe_allow_html=True)

    market_overview(ticker)
    st.markdown("<hr>", unsafe_allow_html=True)

    filing_result = data.filings_for(ticker)

    if ingested:
        try:
            overview = data.overview(ticker)
        except data.DataUnavailable as error:
            st.error(error.user_message)
            _filings_panel(ticker, filing_result)
            return
        st.markdown(_metric_cards(overview), unsafe_allow_html=True)
        st.write("")
        chart_col, filings_col = st.columns([7, 4], gap="medium")
        with chart_col:
            with st.container(key="seg-metric"):
                metric_choices = ["revenue", "net_income", "eps", "gross_margin"]
                st.session_state.setdefault(
                    "metric_pick", _query_choice("metric", metric_choices, "revenue"))
                metric = st.radio(
                    "Metric", metric_choices,
                    format_func=lambda m: {"revenue": "Revenue", "net_income": "Net income",
                                           "eps": "Diluted EPS", "gross_margin": "Gross margin"}[m],
                    horizontal=True, label_visibility="collapsed", key="metric_pick")
                _set_query_choice("metric", metric)
            chart, quarters = trend_chart(ticker, metric)
            if chart is not None:
                st.altair_chart(chart, width="stretch")
                if data.runtime_status().is_synthetic:
                    st.caption(f"{quarters} quarters · synthetic example")
                else:
                    coverage = data.ingested_coverage(ticker)
                    span = (f" · {coverage['years']:g} years of ingested history"
                            if coverage else "")
                    st.caption(f"{quarters} quarters · SEC XBRL facts{span}")
            else:
                st.caption("No tagged facts for this metric yet.")
        with filings_col:
            _filings_panel(ticker, filing_result)
    else:
        info_col, filings_col = st.columns([7, 4], gap="medium")
        with info_col:
            if backend_error:
                panel_title = "Structured filing data unavailable"
                panel_note = backend_error
            else:
                panel_title = "Financials pending ingestion"
                panel_note = (f"{name} is not in the facts store yet. An operator can queue "
                              "its recent filings for parsing, XBRL loading, and indexing.")
            st.markdown(
                f'<div class="fa-panel"><div class="fa-panel-title">'
                f'{safety.escape(panel_title)}</div><div class="note">'
                f'{safety.escape(panel_note)}</div></div>', unsafe_allow_html=True)
            if data.can_ingest():
                with st.container(key="ingestrow"):
                    if st.button(f"Ingest {ticker} now", key=f"ingest_{ticker}"):
                        run_ingestion(ticker)
            elif not backend_error:
                st.caption("Ingestion is operator-only on this deployment.")
        with filings_col:
            _filings_panel(ticker, filing_result)


def run_ingestion(ticker: str) -> None:
    """Ingest one company from the console, narrating progress and outcome."""
    with st.status(f"Ingesting {ticker}", expanded=True) as status:
        status.write("Fetching filings, loading XBRL facts, "
                     "embedding sections. A minute or three.")
        try:
            summary = data.ingest(ticker, api_key=api_key.current_key())
            status.update(label=(
                f"Ingested {summary['filings_ingested']} filings, "
                f"{summary['chunks']} chunks, "
                f"{summary['fact_rows']:,} facts"), state="complete")
        except data.DataUnavailable as error:
            status.update(label=error.user_message, state="error")
        except Exception:
            status.update(label="Ingestion failed. Retry later or contact the operator.",
                          state="error")
        else:
            st.rerun()


def _filings_panel(ticker: str, result: data.FilingsResult) -> None:
    if result.filings:
        rows_list = []
        for filing in result.filings:
            link = safety.external_link(
                "Open filing", filing.get("url"), expected_hosts=safety.SEC_HOSTS,
                aria_label=(f"Open {filing.get('form', 'SEC')} filing in a new tab"))
            rows_list.append(
                f'<div class="fa-filing-row">{form_pill(filing.get("form", "Filing"))}'
                f'<span class="t">{safety.escape(filing.get("title", "SEC filing"))}</span>'
                f'<span class="dt">{safety.escape(filing.get("date", "Date unavailable"))}</span>'
                f'<span class="filing-link">{link}</span></div>')
        rows = "".join(rows_list)
    else:
        rows = f'<div class="note">{safety.escape(result.message or "No filings available.")}</div>'
    st.markdown(
        f'<div class="fa-panel"><div class="fa-panel-title">Recent filings · '
        f'{safety.escape(ticker)} · {safety.escape(result.source)}</div>{rows}</div>',
        unsafe_allow_html=True)


# --------------------------------------------------------------------- chat --

def hero() -> None:
    source_feature = ("<b>Synthetic values</b> clearly labelled"
                      if data.runtime_status().is_synthetic
                      else "<b>Numbers from XBRL</b>, not prose")
    st.markdown(
        '<div class="fa-hero"><h2>Ask the filings<span>.</span></h2>'
        '<p>Plain-English questions over annual reports, quarterly reports, and '
        'earnings releases.</p>'
        '<div class="fa-hero-feats"><span><b>Cited passages</b> you can verify</span>'
        f'<span>·</span><span>{source_feature}</span>'
        '<span>·</span><span><b>Refuses</b> when the evidence is missing</span></div></div>',
        unsafe_allow_html=True)


def suggestion_chips(questions: list[str], columns: int = 2,
                     disabled: bool = False) -> None:
    with st.container(key="chips"):
        cols = st.columns(columns)
        for i, question in enumerate(questions):
            if cols[i % columns].button(
                    question, key=f"chip_btn_{i}", width="stretch", disabled=disabled):
                st.session_state.pending_question = question
                st.rerun()


def web_background_card(enrichment: dict, index: int, query_id: int | None = None,
                        result: dict | None = None) -> None:
    """The web card: tiered bullets, sources with badges, follow-up chips,
    and (for the final card) the usefulness rating. Also used for the
    provisional card rendered while the search is still streaming."""
    web_prefix = f"answer-{index}-web-source"
    streaming = bool(enrichment.get("streaming"))
    label = ("Background from the web · not from filings"
             + (" · still searching" if streaming else ""))
    st.markdown(
        f'<div class="fa-web{" streaming" if streaming else ""}">'
        f'<div class="fa-web-label">{label} {webcard.legend_html(enrichment)}</div>'
        f'<div class="body">{webcard.card_body_html(enrichment, web_prefix)}</div>'
        f'<div class="fa-web-sources">{webcard.sources_html(enrichment, web_prefix)}</div></div>',
        unsafe_allow_html=True)
    if streaming:
        return
    followups = [f for f in (enrichment.get("followups") or []) if f.get("text")]
    if followups:
        web_followups(followups, index)
    if query_id and result is not None:
        web_rating = result.get("web_rating", 0)
        with st.container(key=f"webrate-{index}"):
            up_col, down_col, label_col = st.columns([1, 1, 10])
            if up_col.button("👍", key=f"web_up_{index}",
                             disabled=web_rating == 1,
                             help="This background was useful"):
                if data.rate_background(query_id, 1):
                    result["web_rating"] = 1
                st.rerun()
            if down_col.button("👎", key=f"web_down_{index}",
                               disabled=web_rating == -1,
                               help="This background was not useful"):
                if data.rate_background(query_id, -1):
                    result["web_rating"] = -1
                st.rerun()
            label_col.caption(
                "Thanks for the feedback." if web_rating
                else "Was this background useful?")


def web_followups(followups: list[dict], index: int) -> None:
    """"People also ask" under the web card: filings questions are chips that
    ask the app; web questions open a web search, because the corpus cannot
    answer them and a dead-end chip would be worse than a link."""
    filings = [f["text"] for f in followups if f.get("kind") == "filings"][:4]
    web = [f["text"] for f in followups if f.get("kind") != "filings"][:3]
    st.markdown('<div class="fa-web-followups-label">People also ask</div>',
                unsafe_allow_html=True)
    if filings:
        with st.container(key=f"chips-web-{index}"):
            cols = st.columns(len(filings))
            for i, question in enumerate(filings):
                if cols[i].button(question, key=f"webfu_{index}_{i}", width="stretch"):
                    st.session_state.pending_question = question
                    st.rerun()
    if web:
        links = " · ".join(
            safety.external_link(question, webcard.web_search_url(question),
                                 expected_hosts={"google.com"},
                                 aria_label=f"Search the web for: {question}")
            for question in web)
        st.markdown(f'<div class="fa-web-followups">Beyond the filings: {links}</div>',
                    unsafe_allow_html=True)


def followup_chips(questions: list[str], index: int) -> None:
    """Suggested next questions under the latest answer."""
    with st.container(key=f"chips-fu-{index}"):
        cols = st.columns(len(questions))
        for i, question in enumerate(questions):
            if cols[i].button(question, key=f"fu_{index}_{i}", width="stretch"):
                st.session_state.pending_question = question
                st.rerun()


def user_message(text: str) -> None:
    st.markdown(f'<div class="fa-user-q">{safety.escape(text)}</div>', unsafe_allow_html=True)


def setup_required(message: str, held_question: str | None = None) -> None:
    held = (f'<span class="held">Saved question: “{safety.escape(held_question)}”</span>'
            if held_question else "")
    st.markdown(
        f'<div class="fa-setup"><b>Setup required</b><span>{safety.escape(message)}</span>'
        f'{held}</div>',
        unsafe_allow_html=True)


def held_question_chip(question: str) -> None:
    """Send the question that was typed before setup finished."""
    with st.container(key="held-question"):
        if st.button(f"Ask now: {question}", key="held_question_btn"):
            st.session_state.pending_question = question
            st.session_state.pop("held_question", None)
            st.rerun()


def next_action_row(result: dict, index: int) -> None:
    """One click to recover from a refusal or failure.

    Honest refusals with nowhere to go are where users leave. Each outcome
    carries actions the interface can perform: switch the console to the
    company that was asked about and ask again, retry a failed answer without
    a second quota charge, ask the nearest question the corpus can answer, or
    ingest the missing company when the deployment allows it.
    """
    actions = [action for action in (result.get("next_actions") or [])
               if isinstance(action, dict)]
    if not actions:
        return
    messages = st.session_state.get("messages", [])
    original = ""
    if 0 < index <= len(messages) and messages[index - 1].get("role") == "user":
        original = str(messages[index - 1].get("content") or "")
    with st.container(key=f"actions-{index}"):
        if any(action.get("kind") == "ask_instead" for action in actions) and (
                result.get("verification_failed") or result.get("evidence_unavailable")):
            st.caption("If you meant one of these, click it to ask; or restate the question with the "
                       "line, the period, and the filing you have in mind.")
        for position, action in enumerate(actions[:4]):
            kind = action.get("kind")
            key = f"act_{index}_{position}"
            if kind == "switch_ticker" and action.get("ticker"):
                ticker = str(action["ticker"]).upper()
                if st.button(f"Switch to {ticker} and ask again", key=key):
                    st.session_state.company_ticker = ticker
                    if original:
                        st.session_state.pending_question = original
                        st.session_state.pending_free = True
                    st.rerun()
            elif kind == "retry" and original:
                if st.button("Retry this question", key=key):
                    st.session_state.pending_question = original
                    st.session_state.pending_free = True
                    st.rerun()
            elif kind == "ask_instead" and action.get("question"):
                question = str(action["question"])
                if st.button(question, key=key):
                    st.session_state.pending_question = question
                    st.rerun()
            elif kind == "ingest" and action.get("ticker") and data.can_ingest():
                ticker = str(action["ticker"]).upper()
                if st.button(f"Ingest {ticker} now", key=key):
                    run_ingestion(ticker)
            elif kind == "pending_filing" and action.get("accession"):
                st.caption(
                    f"The newest requested filing ({action['accession']}) is "
                    f"{action.get('status') or 'pending'} in the index and becomes "
                    "answerable when ingestion finishes.")


def chat_footer(ticker: str, web_enrichment: bool) -> None:
    web = "web background on" if web_enrichment else "filings only"
    st.markdown(
        f'<div class="fa-disclaimer"><b>Context: {safety.escape(ticker)}</b> · {safety.escape(web)} · '
        'Explains SEC filings; not investment advice. Verify sources before acting.</div>',
        unsafe_allow_html=True)


def _citation_identity(citation: dict) -> dict[str, str]:
    """Normalize rich fact citations and older header-only passage citations."""
    header = str(citation.get("header") or "")
    parts = [part.strip() for part in header.split("|") if part.strip()]
    if parts and parts[0].upper() == "BACKGROUND":
        parts = parts[1:]
    company = str(citation.get("company") or (parts[0] if parts else "Company unavailable"))
    form_part = str(citation.get("form") or (parts[1] if len(parts) > 1 else "Form unavailable"))
    form_match = re.match(r"([^()]+?)(?:\s*\(([^)]+)\))?$", form_part)
    form = (form_match.group(1).strip() if form_match else form_part) or "Form unavailable"
    parenthetical = form_match.group(2).strip() if form_match and form_match.group(2) else ""
    filed = str(citation.get("filed_date") or citation.get("filing_date") or "")
    period = str(citation.get("period_label") or citation.get("period_end")
                 or citation.get("frame") or "")
    if parenthetical.lower().startswith("filed ") and not filed:
        filed = parenthetical[6:].strip()
    elif parenthetical.lower().startswith("period ended ") and not period:
        period = parenthetical[13:].strip()
    section = str(citation.get("section") or citation.get("section_label")
                  or (" | ".join(parts[2:]) if len(parts) > 2 else ""))
    ticker = str(citation.get("ticker") or "")
    if not ticker and company and company != "Company unavailable":
        try:
            ticker = next(
                (symbol for symbol, metadata in data.directory().items()
                 if str(metadata.get("name", "")).casefold() == company.casefold()), "")
        except Exception:
            ticker = ""
    return {
        "company": company,
        "ticker": ticker or "Ticker unavailable",
        "form": form,
        "filed": filed or "Not provided",
        "period": period or "Not provided",
        "section": section,
        "accession": str(citation.get("accession") or ""),
    }


def _same_filing_markers(citations: list[dict]) -> dict[int, str | None]:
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


def _passage_details(citation: dict) -> str:
    """The exact retrieved passage behind a filing-text citation.

    The snippet is a teaser; the evidence the verifier checked is the whole
    block, which the pipeline already ships in evidence_span. It renders
    collapsed under the snippet and expands in place, so a reader can check
    a claim without opening a 300-page filing.
    """
    span = citation.get("evidence_span") or {}
    text = str(span.get("text") or "").strip()
    if span.get("kind") != "filing_text" or not text:
        return ""
    snippet = str(citation.get("snippet") or "").rstrip(".").strip()
    if len(text) <= len(snippet) + 20:
        return ""
    return (
        '<details class="cite-passage"><summary>Show the full passage</summary>'
        f'<div class="passage">{safety.escape(text)}</div></details>'
    )


def _fact_line(citation: dict) -> str:
    """One plain sentence above a structured fact's as-filed line."""
    span = citation.get("evidence_span") or {}
    if span.get("kind") != "structured_fact":
        return ""
    try:
        number = float(citation.get("value"))
    except (TypeError, ValueError):
        return ""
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
    period = f" for the period ended {safety.escape(period_end)}" if period_end else ""
    return (f'<div class="fact-line">{safety.escape(metric.capitalize())}{period}: '
            f'<b>{safety.escape(shown)}</b></div>')


def _source_card(citation: dict, *, anchor_prefix: str,
                 synthetic: bool = False, same_as: str | None = None) -> str:
    marker = str(citation.get("n") or "?")
    marker_slug = re.sub(r"[^a-z0-9_-]", "", marker.lower()) or "unknown"
    identity = _citation_identity(citation)
    if synthetic:
        details = ['<span>Illustrative fixture · not SEC-sourced</span>']
        more = ""
    elif same_as:
        # Same filing as an earlier card: only what differs, the section.
        details = ([f'<span>Section {safety.escape(identity["section"])}</span>']
                   if identity["section"] else [])
        more = ""
    else:
        details = [f'<span>{safety.escape(answer_notes.source_meta(identity))}</span>']
        extra = []
        if identity["filed"]:
            extra.append(f'Filed {safety.escape(identity["filed"])}')
        if identity["accession"]:
            extra.append(f'Accession {safety.escape(identity["accession"])}')
        # A compact card ("same filing as [1]") never repeats the identity.
        more = (f'<details class="cite-more"><summary>Filing details</summary>'
                f'<div class="cite-more-body">{" · ".join(extra)}</div></details>'
                if extra else "")

    if synthetic:
        link_label = "Browse real SEC filings (separate from this demo fixture)"
    else:
        link_label = ("Open cited passage" if safety.is_https_deep_link(
            citation.get("url"), expected_hosts=safety.SEC_HOSTS) else "Open filing")
    link = safety.external_link(
        link_label, citation.get("url"), expected_hosts=safety.SEC_HOSTS,
        aria_label=f"{link_label} in a new tab")
    synthetic_note = (
        '<div class="synthetic-note">Illustrative fixture only. The excerpt is generated demo '
        'content, and the SEC browse link does not support the claim.</div>'
        if synthetic else ""
    )
    if same_as and not synthetic:
        heading = f"Same filing as [{safety.escape(same_as)}]"
        compact_class = " compact"
    else:
        heading = (f'{safety.escape(identity["company"])} '
                   f'({safety.escape(identity["ticker"])}) · '
                   f'{safety.escape(identity["form"])}')
        compact_class = ""
    return (
        f'<article class="fa-cite{compact_class}" id="{safety.escape(anchor_prefix)}-{marker_slug}" '
        f'aria-labelledby="{safety.escape(anchor_prefix)}-{marker_slug}-title">'
        f'<div class="n" aria-hidden="true">[{safety.escape(marker)}]</div><div class="cite-main">'
        f'<div class="hd" id="{safety.escape(anchor_prefix)}-{marker_slug}-title">'
        f'{heading}</div>'
        f'<div class="cite-meta">{"".join(details)}</div>{synthetic_note}'
        f'{"" if synthetic else _fact_line(citation)}'
        f'<div class="sn">“{safety.escape(citation.get("snippet") or "Excerpt unavailable.")}”</div>'
        f'{"" if synthetic else _passage_details(citation)}'
        f'<div class="cite-link">{link}{more}</div></div></article>'
    )


def analyst_report(report: dict, head_html: str, body_html: str, *, color: str,
                   anchor_prefix: str) -> None:
    """The statement-analysis layout inside the assistant message: trust
    line, headline table, one small chart per statement section, then the
    narrative. The console's company strip is never rendered here."""
    p = theme.palette()
    # A follow-up in the same conversation already showed this company's
    # headline table and charts; it gets the narrative and its sources.
    compact = bool(report.get("compact"))
    table = (report_card.peer_table_html(report, anchor_prefix) if report.get("peer_table")
             else report_card.extracted_tables_html(report, anchor_prefix) if report.get("tables")
             else "" if compact else report_card.headline_table_html(report, anchor_prefix))
    st.markdown(
        f'<div class="fa-answer fa-report-head" style="border-left-color:{color}">{head_html}{table}</div>',
        unsafe_allow_html=True)
    focus = report.get("focus_chart")
    charts = (report_card.report_charts(report, p, only_line=focus) if focus
              else [] if compact else report_card.report_charts(report, p))
    if charts:
        columns = st.columns(min(2, len(charts)), gap="medium")
        for position, (title, chart) in enumerate(charts):
            with columns[position % len(columns)]:
                st.caption(title)
                st.altair_chart(chart, width="stretch")
    # The data notes are part of the narrative when the model wrote its
    # Data notes section; otherwise they are listed under the report.
    notes = report_card.notes_html(report) if "Data notes:" not in body_html else ""
    st.markdown(
        f'<div class="fa-answer fa-report-body" style="border-left-color:{color}">{body_html}'
        f'{notes}</div>', unsafe_allow_html=True)


def answer_card(result: dict, index: int) -> None:
    p = theme.palette()
    citations = result.get("citations") or []
    citation_markers = [str(citation.get("n") or "") for citation in citations]
    source_prefix = f"answer-{index}-source"
    label, color = _route_badge(
        result.get("route", "narrative"), result.get("error_code")
    )
    if result.get("is_synthetic"):
        label = {
            "numeric": "NUMERIC DEMO · SYNTHETIC",
            "narrative": "NARRATIVE DEMO · SYNTHETIC",
            "comparison": "COMPARISON DEMO · SYNTHETIC",
            "recent": "LATEST-FILING DEMO · SYNTHETIC",
        }.get(result.get("route"), label)
    # The reader's first question is "where did this come from?" - answer it
    # in words, not in route jargon or a latency counter.
    trust = answer_notes.trust_line(result)
    chips = ""
    raw_tickers = result.get("tickers")
    if isinstance(raw_tickers, (list, tuple)):
        tickers = list(dict.fromkeys(
            str(ticker).strip().upper() for ticker in raw_tickers
            if str(ticker).strip()
        ))
        chips = "".join(f'<span class="fa-chip">{safety.escape(ticker)}</span>' for ticker in tickers[:4])
    if result.get("tier") == 2 and not result.get("is_synthetic"):
        chips += '<span class="fa-chip subtle">press release · pre-XBRL</span>'
    head = (f'<div class="head"><span class="fa-trust"><span class="tick" style="color:{color}">●</span>'
            f'{safety.escape(trust)}</span>{chips}</div>')
    body = f'<div class="body">{_decorate(str(result.get("answer") or ""), source_prefix, citation_markers)}</div>'
    report = (result.get("report") if not result.get("error_code")
              and not result.get("verification_failed") else None)
    if report:
        analyst_report(report, head, body, color=color, anchor_prefix=source_prefix)
    else:
        st.markdown(f'<div class="fa-answer" style="border-left-color:{color}">{head}{body}</div>',
                    unsafe_allow_html=True)
    summary = answer_notes.withheld_summary(result)
    if summary:
        items = "".join(
            f'<li>“{safety.escape(sentence)}” <span class="why">— {safety.escape(reason)}</span></li>'
            for sentence, reason in answer_notes.withheld_items(result))
        body = (f"<ul>{items}</ul>" if items else
                "<p>Every sentence shown was verified against its cited passage.</p>")
        st.markdown(
            f'<details class="fa-withheld"><summary>{safety.escape(summary)} · why</summary>'
            f'<div class="fa-withheld-body"><p>Sentences whose figures, names, or quotes could not '
            f'be matched to the cited passage are left out rather than shown unverified. Corrected '
            f'citations point to the passage that actually supports the sentence.</p>{body}</div></details>',
            unsafe_allow_html=True)
    next_action_row(result, index)

    enrichment = result.get("enrichment")
    if enrichment and enrichment.get("text"):
        web_background_card(enrichment, index, query_id=result.get("query_id"),
                            result=result)
    elif enrichment and enrichment.get("empty"):
        if enrichment.get("reason") == "operator_budget":
            note = ("Web background is paused for operator-funded answers "
                    "under the daily spend cap. Add your own key to include it.")
        else:
            note = ("Web background: no credible web sources were found for "
                    "this answer.")
        st.markdown(f'<div class="fa-web-empty">{safety.escape(note)}</div>',
                    unsafe_allow_html=True)

    if report and not result.get("is_synthetic"):
        # Statement cells are listed in the facts table below; the cards
        # show the passages and the computed figures.
        citations = [c for c in citations if not str(c.get("n") or "").upper().startswith("F")]
    if citations:
        source_label = "Illustrative demo fixtures" if result.get("is_synthetic") else "Sources"
        same_filing = _same_filing_markers(citations)
        distinct_filings = sum(1 for value in same_filing.values() if value is None)
        passages = len(citations)
        count_label = (f"{passages} passage{'s' if passages != 1 else ''} from "
                       f"{distinct_filings} filing{'s' if distinct_filings != 1 else ''}")
        # Collapsed by default: the answer is what the reader came for, and the
        # sources are one click away. A native <details> keeps the citation
        # chips working, because browsers open the element that contains the
        # target of a fragment link (Chromium 97+, Firefox 119+, Safari 17+).
        st.markdown(
            f'<details class="fa-sources" role="region" aria-label="{safety.escape(source_label)}">'
            f'<summary class="fa-sources-title">{safety.escape(source_label)} · {count_label}'
            f'<span class="fa-sources-hint">show</span></summary>'
            + "".join(_source_card(
                citation, anchor_prefix=source_prefix,
                synthetic=bool(result.get("is_synthetic")),
                same_as=same_filing.get(position)) for position, citation in enumerate(citations))
            + "</details>",
            unsafe_allow_html=True)
    if report and not result.get("is_synthetic"):
        facts_table = report_card.sources_table_html(report, source_prefix)
        if facts_table:
            st.markdown(facts_table, unsafe_allow_html=True)

    if (result.get("can_rate", True) is False
            or result.get("route") == "service_error"
            or not result.get("query_id")):
        return
    rating = result.get("rating", 0)
    with st.container(key=f"rate-{index}"):
        up_col, down_col, _pad = st.columns([1, 1, 10])
        if up_col.button("Helpful", key=f"up_{index}", disabled=rating == 1):
            if data.rate(result["query_id"], 1):
                result["rating"] = 1
                result.pop("rating_error", None)
            else:
                result["rating_error"] = "Feedback could not be saved. Please retry."
            st.rerun()
        if down_col.button("Not helpful", key=f"down_{index}", disabled=rating == -1):
            result["show_negative_feedback"] = True
            st.rerun()

        if result.get("rating_error"):
            st.caption(result["rating_error"])

        if result.get("show_negative_feedback") and rating != -1:
            with st.form(key=f"negative_feedback_{index}"):
                reason_label = st.selectbox(
                    "What went wrong?",
                    list(_NEGATIVE_FEEDBACK_REASONS),
                    index=None,
                    placeholder="Choose a reason",
                )
                comment = st.text_area(
                    "Anything else? (optional)",
                    max_chars=RATING_COMMENT_MAX_CHARS,
                    placeholder="Tell us what would have made the answer more useful.",
                )
                submitted = st.form_submit_button("Send feedback")
            if submitted:
                if reason_label is None:
                    st.warning("Choose a reason before sending feedback.")
                elif data.rate(
                    result["query_id"],
                    -1,
                    reason=_NEGATIVE_FEEDBACK_REASONS[reason_label],
                    comment=comment,
                ):
                    result["rating"] = -1
                    result["show_negative_feedback"] = False
                    result.pop("rating_error", None)
                    st.rerun()
                else:
                    st.error("Feedback could not be saved. Please retry.")

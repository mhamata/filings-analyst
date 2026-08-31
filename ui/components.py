"""Rendering components for the Filings Analyst UI.

Display-only elements are custom HTML (full styling control); anything
interactive stays a native Streamlit widget so state and reruns behave.
Colors always come from theme.palette() so dark/light stay in sync.
"""
from __future__ import annotations

import html
import re
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st
import streamlit.components.v1 as st_components

from ui import api_key, data, market_data, theme

_NUMBER_RE = re.compile(r"(\$[\d,]+(?:\.\d+)?[BMK]?|[+\-]?\d+(?:\.\d+)?%)")
_CREF_RE = re.compile(r"\[(W?\d+|F\d*)\]")


def _form_color(form: str) -> str:
    p = theme.palette()
    return {"10-K": p["form_10k"], "10-Q": p["form_10q"], "8-K": p["form_8k"],
            "10-K/A": p["form_10k"], "10-Q/A": p["form_10q"]}.get(form, p["muted"])


def _route_badge(route: str) -> tuple[str, str]:
    p = theme.palette()
    return {
        "numeric": ("NUMERIC · XBRL FACTS", p["route_numeric"]),
        "narrative": ("NARRATIVE · RETRIEVAL", p["route_narrative"]),
        "comparison": ("COMPARISON · FRAMES", p["route_comparison"]),
        "recent": ("LATEST FILING", p["route_recent"]),
        "refusal": ("DECLINED · NOT ADVICE", p["route_refusal"]),
        "out_of_scope": ("OUT OF SCOPE", p["route_out_of_scope"]),
        "service_error": ("SERVICE UNAVAILABLE", p["route_refusal"]),
    }.get(route, ("NARRATIVE · RETRIEVAL", p["route_narrative"]))


# ------------------------------------------------------------------ helpers --

def pill(text: str, color: str) -> str:
    return (f'<span class="fa-pill" style="color:{color};border-color:{color}55;'
            f'background:{color}14;">{text}</span>')


def form_pill(form: str) -> str:
    color = _form_color(form)
    return (f'<span class="fa-form-pill" style="color:{color};border-color:{color}55;'
            f'background:{color}14;">{form}</span>')


def _delta_html(value: float, suffix: str = "%") -> str:
    css_class = "up" if value >= 0 else "down"
    arrow = "▲" if value >= 0 else "▼"
    return f'<span class="{css_class}">{arrow} {abs(value):.1f}{suffix}</span>'


def _decorate(text: str) -> str:
    """Escape, then add number highlighting, citation chips, paragraphs, and
    real list markup for hyphen bullets (used when the user asks for a list)."""
    escaped = html.escape(text)
    escaped = _NUMBER_RE.sub(r'<span class="num">\1</span>', escaped)
    escaped = _CREF_RE.sub(r'<span class="cref">[\1]</span>', escaped)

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


# ------------------------------------------------------------------ sidebar --

def sidebar() -> None:
    """Brand, theme toggle, key entry, what's-new feed. Selection lives in the
    main symbol search now, the way a terminal does it."""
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
            value=False,
            help=("Optional context from approved web domains. It is displayed separately "
                  "and never treated as filing evidence."),
        )

        feed = data.recent_filings()
        feed_heading = "Sample filing activity" if feed.is_synthetic else "What’s new on EDGAR"
        st.markdown(f'<div class="fa-side-label">{feed_heading}</div>',
                    unsafe_allow_html=True)
        feed_rows = "".join(
            f'<div class="fa-feed-item">{form_pill(f["form"])}'
            f'<div><div class="who">{f["ticker"]}</div>'
            f'<div class="what">{f["what"]}</div></div>'
            f'<div class="when">{f["when"]}</div></div>'
            for f in feed.filings)
        if not feed_rows:
            feed_rows = (f'<div class="fa-side-hint">'
                         f'{html.escape(feed.message or "No recent filings available.")}</div>')
        st.markdown(feed_rows, unsafe_allow_html=True)

        st.markdown(
            f'<div class="fa-side-foot">Feed source: {html.escape(feed.source)}. '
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
    state.setdefault("company_ticker", "AAPL")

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
        state.company_ticker = picked["ticker"]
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
        f'{html.escape(source_copy)}</div>'
        f'<div class="fa-runtime-note">{html.escape(runtime.detail)}</div>',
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
    x = alt.X("ts:T", axis=alt.Axis(format=axis_fmt, labelColor=p["muted"], labelFontSize=10,
                                    grid=False, title=None, domainOpacity=0, tickOpacity=0))
    y = alt.Y("price:Q",
              scale=alt.Scale(domain=[floor, high + pad], zero=False, nice=False),
              axis=alt.Axis(format=",.2f", orient="right", labelColor=p["muted"],
                            labelFontSize=10, title=None, gridColor=p["grid"],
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
            '<div class="fa-qcap">Market overview · synthetic demo quote · market data offline</div>'
            f'<div class="fa-qhero"><span class="px">${q["price"]:,.2f}</span>'
            f'<span class="chg" style="color:{color};">{q["change"]:+,.2f} '
            f'({q["change_pct"]:+.2f}%)</span></div>',
            unsafe_allow_html=True)
        return

    details = market_data.stats(ticker) or {}
    rows = details.get("rows", [])
    profile = details.get("profile", {})
    exchange = details.get("exchange") or "Yahoo Finance"

    color = p["up"] if quote["change_pct"] >= 0 else p["down"]
    after_hours = details.get("after_hours")
    ah_html = ""
    if after_hours:
        ah_html = (f'<span class="ah">After hours ${after_hours["price"]:,.2f} '
                   f'({after_hours["change_pct"]:+.2f}%)</span>')
    st.markdown(
        f'<div class="fa-qcap">Market overview · {exchange} · delayed quotes, display only</div>'
        f'<div class="fa-qhero"><span class="px">${quote["price"]:,.2f}</span>'
        f'<span class="chg" style="color:{color};">{quote["change"]:+,.2f} '
        f'({quote["change_pct"]:+.2f}%)</span>{ah_html}</div>',
        unsafe_allow_html=True)

    with st.container(key="seg-range"):
        range_key = st.radio("Range", list(market_data.RANGES), horizontal=True,
                             label_visibility="collapsed", key="range_pick")
    history = market_data.price_history(ticker, range_key)
    if history is not None:
        if range_key == "1D":
            period_up = quote["change_pct"] >= 0
        else:
            period_up = float(history["price"].iloc[-1]) >= float(history["price"].iloc[0])
        st.altair_chart(
            _price_chart(history, range_key, period_up, quote.get("previous_close")),
            width="stretch", theme=None)
    else:
        st.caption("Chart unavailable for this range.")

    if rows:
        cells = "".join(
            f'<div class="fa-stat"><span class="l">{label}</span>'
            f'<span class="v">{value}</span></div>' for label, value in rows)
        st.markdown(f'<div class="fa-stats">{cells}</div>', unsafe_allow_html=True)

    if profile.get("summary"):
        with st.expander(f"About {data.company_name(ticker)}"):
            meta_bits = [bit for bit in (
                profile.get("sector"), profile.get("industry"),
                f"{profile['employees']} employees" if profile.get("employees") else None) if bit]
            website = profile.get("website")
            meta = " · ".join(meta_bits)
            if website:
                meta += f' · <a href="{website}" target="_blank">{website.replace("https://", "").rstrip("/")}</a>'
            st.markdown(
                f'<div class="fa-about-meta">{meta}</div>'
                f'<div class="fa-about-text">{html.escape(profile["summary"])}</div>',
                unsafe_allow_html=True)


def _metric_cards(ov: dict) -> str:
    cards = [
        ("Revenue", f"${ov['revenue_b']:,.1f}B", _delta_html(ov["revenue_yoy"] * 100)),
        ("Net income", f"${ov['net_income_b']:,.1f}B", _delta_html(ov["net_income_yoy"] * 100)),
        ("Diluted EPS", f"${ov['eps']:.2f}", _delta_html(ov["eps_yoy"] * 100)),
    ]
    if ov.get("gross_margin") is not None:  # some filers tag no gross profit
        cards.append(("Gross margin", f"{ov['gross_margin'] * 100:.1f}%",
                      _delta_html(ov["gross_margin_pp"], suffix=" pp")))
    period = html.escape(str(ov.get("period") or "Period unavailable"))
    filed = html.escape(str(ov.get("filed_date") or "filing date unavailable"))
    source = html.escape(str(ov.get("source") or "source unavailable"))
    provenance = f'<div class="src">{period} · {filed} · {source}</div>'
    cells = "".join(
        f'<div class="fa-card"><div class="k">{label}</div><div class="v">{value}</div>'
        f'<div class="d">{delta} <span class="lbl">YoY</span></div>{provenance}</div>'
        for label, value, delta in cards)
    return f'<div class="fa-cards">{cells}</div>'


def trend_chart(ticker: str, metric: str) -> alt.Chart | None:
    p = theme.palette()
    try:
        rows = data.metric_series(ticker, metric)
    except data.DataUnavailable:
        return None
    if len(rows) < 2:
        return None
    df = pd.DataFrame(rows, columns=["quarter", "value"])
    is_margin = metric == "gross_margin"
    is_eps = metric == "eps"
    axis_format = ".0%" if is_margin else ("$.2f" if is_eps else "$.0f")
    tooltip_format = ".1%" if is_margin else (",.2f" if is_eps else ",.1f")

    base = alt.Chart(df).encode(
        x=alt.X("quarter:N", sort=None,
                axis=alt.Axis(labelAngle=0, labelColor=p["muted"],
                              labelFontSize=10, title=None, domainOpacity=0)),
        y=alt.Y("value:Q",
                scale=alt.Scale(zero=not (is_margin or is_eps)),
                axis=alt.Axis(format=axis_format, labelColor=p["muted"],
                              labelFontSize=10, title=None,
                              gridColor=p["grid"], domainOpacity=0, tickOpacity=0)),
        tooltip=[alt.Tooltip("quarter:N", title="Quarter"),
                 alt.Tooltip("value:Q", title="Value", format=tooltip_format)],
    )
    if is_eps or is_margin:
        chart = base.mark_line(color=p["accent"], strokeWidth=2.5, point=alt.OverlayMarkDef(
            color=p["accent"], size=46, filled=True))
    else:
        chart = base.mark_bar(color=p["accent"], opacity=0.85,
                              cornerRadiusTopLeft=4, cornerRadiusTopRight=4, size=26)
    return (chart.properties(height=210, background="transparent")
            .configure_view(strokeWidth=0))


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
    st.markdown(
        f'<div class="fa-co-head"><span class="co-name">{html.escape(name)}</span>'
        f'{pill(ticker, p["accent"])}{status}'
        f'<span class="co-meta">{cik_text}</span></div>',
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
                metric = st.radio(
                    "Metric", ["revenue", "net_income", "eps", "gross_margin"],
                    format_func=lambda m: {"revenue": "Revenue", "net_income": "Net income",
                                           "eps": "Diluted EPS", "gross_margin": "Gross margin"}[m],
                    horizontal=True, label_visibility="collapsed")
            chart = trend_chart(ticker, metric)
            if chart is not None:
                st.altair_chart(chart, width="stretch")
                source = "synthetic example" if data.runtime_status().is_synthetic else "SEC XBRL facts"
                st.caption(f"Eight quarters · {source}")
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
                f'{html.escape(panel_title)}</div><div class="note">'
                f'{html.escape(panel_note)}</div></div>', unsafe_allow_html=True)
            if data.can_ingest():
                with st.container(key="ingestrow"):
                    if st.button(f"Ingest {ticker} now", key=f"ingest_{ticker}"):
                        with st.status(f"Ingesting {ticker}", expanded=True) as status:
                            status.write("Fetching filings, loading XBRL facts, "
                                         "embedding sections. A minute or three.")
                            try:
                                summary = data.ingest(ticker,
                                                      api_key=api_key.current_key())
                                status.update(label=(
                                    f"Ingested {summary['filings_ingested']} filings, "
                                    f"{summary['chunks']} chunks, "
                                    f"{summary['fact_rows']:,} facts"), state="complete")
                            except data.DataUnavailable as error:
                                status.update(label=error.user_message,
                                              state="error")
                            except Exception:
                                status.update(label="Ingestion failed. Retry later or contact the operator.",
                                              state="error")
                            else:
                                st.rerun()
            elif not backend_error:
                st.caption("Ingestion is operator-only on this deployment.")
        with filings_col:
            _filings_panel(ticker, filing_result)


def _filings_panel(ticker: str, result: data.FilingsResult) -> None:
    if result.filings:
        rows = "".join(
            f'<div class="fa-filing-row">{form_pill(f["form"])}'
            f'<span class="t">{html.escape(f["title"])}</span>'
            f'<span class="dt">{f["date"]}</span>'
            f'<a href="{f["url"]}" target="_blank">↗</a></div>'
            for f in result.filings)
    else:
        rows = f'<div class="note">{html.escape(result.message or "No filings available.")}</div>'
    st.markdown(
        f'<div class="fa-panel"><div class="fa-panel-title">Recent filings · {ticker} '
        f'· {html.escape(result.source)}</div>{rows}</div>', unsafe_allow_html=True)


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


def followup_chips(questions: list[str], index: int) -> None:
    """Suggested next questions under the latest answer."""
    with st.container(key=f"chips-fu-{index}"):
        cols = st.columns(len(questions))
        for i, question in enumerate(questions):
            if cols[i].button(question, key=f"fu_{index}_{i}", width="stretch"):
                st.session_state.pending_question = question
                st.rerun()


def user_message(text: str) -> None:
    st.markdown(f'<div class="fa-user-q">{html.escape(text)}</div>', unsafe_allow_html=True)


def setup_required(message: str) -> None:
    st.markdown(
        f'<div class="fa-setup"><b>Setup required</b><span>{html.escape(message)}</span></div>',
        unsafe_allow_html=True)


def chat_footer(ticker: str, web_enrichment: bool) -> None:
    web = "web background on" if web_enrichment else "filings only"
    st.markdown(
        f'<div class="fa-disclaimer"><b>Context: {html.escape(ticker)}</b> · {web} · '
        'Explains SEC filings; not investment advice. Verify sources before acting.</div>',
        unsafe_allow_html=True)


def answer_card(result: dict, index: int) -> None:
    p = theme.palette()
    label, color = _route_badge(result.get("route", "narrative"))
    badges = pill(label, color)
    if result.get("tier") == 2:
        tier_label = ("CONCEPT DEMO · SYNTHETIC" if result.get("is_synthetic")
                      else "FROM PRESS RELEASE · PRE-XBRL")
        badges += " " + pill(tier_label, p["route_recent"])
    latency = result.get("latency_ms")
    meta = f'<span class="meta">{latency / 1000:.1f}s</span>' if latency else ""
    st.markdown(
        f'<div class="fa-answer"><div class="head">{badges}{meta}</div>'
        f'<div class="body">{_decorate(result["answer"])}</div></div>',
        unsafe_allow_html=True)

    enrichment = result.get("enrichment")
    if enrichment and enrichment.get("text"):
        source_links = " · ".join(
            f'<a href="{s["url"]}" target="_blank">[W{s["n"]}] {html.escape(s["domain"])}</a>'
            for s in enrichment.get("sources", []))
        st.markdown(
            f'<div class="fa-web"><div class="fa-web-label">Background from the '
            f'web · not from filings</div>'
            f'<div class="body">{_decorate(enrichment["text"])}</div>'
            f'<div class="fa-web-sources">{source_links}</div></div>',
            unsafe_allow_html=True)

    citations = result.get("citations") or []
    if citations:
        link_label = ("Browse company filings on SEC.gov ↗" if result.get("is_synthetic")
                      else "Open filing on SEC.gov ↗")
        with st.expander(f"Sources ({len(citations)})"):
            rows = "".join(
                f'<div class="fa-cite"><span class="n">[{c["n"]}]</span>'
                f'<div><div class="hd">{html.escape(c["header"])}</div>'
                f'<div class="sn">“{html.escape(c["snippet"])}”</div>'
                f'<a href="{c["url"]}" target="_blank">{link_label}</a></div></div>'
                for c in citations)
            st.markdown(rows, unsafe_allow_html=True)

    if result.get("can_rate", True) is False or result.get("route") == "service_error":
        return
    rating = result.get("rating", 0)
    with st.container(key=f"rate-{index}"):
        up_col, down_col, _pad = st.columns([1, 1, 10])
        if up_col.button("Helpful", key=f"up_{index}", disabled=rating == 1):
            result["rating"] = 1
            data.rate(result.get("query_id"), 1)
            st.rerun()
        if down_col.button("Not helpful", key=f"down_{index}", disabled=rating == -1):
            result["rating"] = -1
            data.rate(result.get("query_id"), -1)
            st.rerun()

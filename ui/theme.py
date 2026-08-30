"""Visual theme for the Filings Analyst UI.

Two palettes (dark terminal / light paper) share one structural stylesheet:
every color is a CSS variable emitted per-mode by inject(). Charts read the
same tokens through palette(), so the whole page flips as one system.
"""
from __future__ import annotations

import streamlit as st

PALETTES: dict[str, dict[str, str]] = {
    "dark": {
        "page_bg": ("radial-gradient(1100px 420px at 18% -10%, rgba(45,212,191,0.07), transparent 60%),"
                    "radial-gradient(900px 420px at 95% -10%, rgba(96,165,250,0.06), transparent 55%),"
                    "#0A0F1C"),
        "bg": "#0A0F1C",
        "side_bg": "#0B1120",
        "raised": "#121A2B",
        "input_bg": "#121A2B",
        "card": "rgba(255,255,255,0.032)",
        "panel_soft": "rgba(255,255,255,0.015)",
        "border": "rgba(255,255,255,0.09)",
        "border_soft": "rgba(255,255,255,0.06)",
        "hover": "rgba(255,255,255,0.03)",
        "text": "#E6EDF7",
        "strong": "#FFFFFF",
        "muted": "#8A97AD",
        "faint": "#5B6880",
        "accent": "#2DD4BF",
        "accent_dim": "rgba(45,212,191,0.14)",
        "chip_bg": "rgba(45,212,191,0.06)",
        "chip_bg_hover": "rgba(45,212,191,0.16)",
        "chip_border": "rgba(45,212,191,0.35)",
        "user_bg": "rgba(96,165,250,0.07)",
        "user_border": "rgba(96,165,250,0.18)",
        "up": "#34D399",
        "down": "#F87171",
        "shadow": "none",
        "grid": "rgba(255,255,255,0.06)",
        "form_10k": "#F59E0B", "form_10q": "#60A5FA", "form_8k": "#34D399",
        "route_numeric": "#2DD4BF", "route_narrative": "#A78BFA",
        "route_comparison": "#67E8F9", "route_recent": "#F59E0B",
        "route_refusal": "#F87171", "route_out_of_scope": "#94A3B8",
    },
    "light": {
        "page_bg": ("radial-gradient(1100px 420px at 18% -10%, rgba(13,148,136,0.07), transparent 60%),"
                    "radial-gradient(900px 420px at 95% -10%, rgba(37,99,235,0.05), transparent 55%),"
                    "#F5F7FB"),
        "bg": "#F5F7FB",
        "side_bg": "#FBFCFE",
        "raised": "#FFFFFF",
        "input_bg": "#FFFFFF",
        "card": "#FFFFFF",
        "panel_soft": "rgba(15,26,43,0.02)",
        "border": "rgba(15,26,43,0.12)",
        "border_soft": "rgba(15,26,43,0.07)",
        "hover": "rgba(15,26,43,0.04)",
        "text": "#10203A",
        "strong": "#0B1526",
        "muted": "#51617A",
        "faint": "#7C8AA0",
        "accent": "#0D9488",
        "accent_dim": "rgba(13,148,136,0.12)",
        "chip_bg": "rgba(13,148,136,0.06)",
        "chip_bg_hover": "rgba(13,148,136,0.14)",
        "chip_border": "rgba(13,148,136,0.45)",
        "user_bg": "rgba(37,99,235,0.06)",
        "user_border": "rgba(37,99,235,0.20)",
        "up": "#059669",
        "down": "#DC2626",
        "shadow": "0 1px 2px rgba(15,26,43,0.06)",
        "grid": "rgba(15,26,43,0.08)",
        "form_10k": "#B45309", "form_10q": "#1D4ED8", "form_8k": "#047857",
        "route_numeric": "#0D9488", "route_narrative": "#7C3AED",
        "route_comparison": "#0369A1", "route_recent": "#B45309",
        "route_refusal": "#DC2626", "route_out_of_scope": "#64748B",
    },
}


def mode() -> str:
    return "light" if st.session_state.get("ui_light") else "dark"


def palette() -> dict[str, str]:
    return PALETTES[mode()]


_STRUCTURE = """
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=JetBrains+Mono:wght@400;500;600&display=swap');

:root {
  --fa-mono: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, monospace;
  --fa-sans: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
}

html, body, [data-testid="stAppViewContainer"] { font-family: var(--fa-sans); }
html, body { background: var(--fa-bg); }
.stApp { background: var(--fa-bg); }
[data-testid="stAppViewContainer"] { background: var(--fa-page-bg); }
[data-testid="stHeader"] { background: transparent; }
[data-testid="stToolbar"] { visibility: hidden; }

.stApp, .stApp p, .stApp li, .stApp label, .stApp summary { color: var(--fa-text); }
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p { color: var(--fa-faint) !important; }

.block-container { max-width: 1120px; padding-top: 1.4rem; padding-bottom: 6.5rem; }

/* ---------- native widget chrome (both modes, via tokens) ---------- */
.stSelectbox div:has(> input[role="combobox"]) {
  background: var(--fa-input-bg) !important; border: 1px solid var(--fa-border) !important;
}
.stSelectbox input[role="combobox"] { color: var(--fa-text) !important; }
.stSelectbox svg { fill: var(--fa-muted) !important; color: var(--fa-muted) !important; }
div[role="listbox"] { background: var(--fa-input-bg) !important; border: 1px solid var(--fa-border); }
div[role="listbox"] [role="option"] { color: var(--fa-text) !important; background: transparent; }
div[role="listbox"] [role="option"][data-focused],
div[role="listbox"] [role="option"][aria-selected="true"] { background: var(--fa-hover) !important; }

[data-testid="stChatInput"] {
  border-radius: 14px; border: 1px solid var(--fa-border); background: var(--fa-input-bg);
}
[data-testid="stChatInput"] > div { background: transparent !important; }
[data-testid="stChatInput"] textarea {
  color: var(--fa-text) !important; caret-color: var(--fa-accent); background: transparent !important;
}
[data-testid="stChatInput"] textarea::placeholder { color: var(--fa-faint) !important; }
[data-testid="stBottomBlockContainer"] { max-width: 1120px; background: transparent; }
[data-testid="stBottom"] { background: var(--fa-bg); }
[data-testid="stBottom"] > div { background: transparent !important; }

[data-testid="stTextInput"] > div {
  background: var(--fa-input-bg) !important; border-color: var(--fa-border) !important;
}
[data-testid="stTextInput"] input {
  color: var(--fa-text) !important; background: transparent !important;
  caret-color: var(--fa-accent);
}
[data-testid="stTextInput"] input::placeholder { color: var(--fa-faint) !important; }

[data-testid="stExpander"] {
  border: 1px solid var(--fa-border); border-radius: 12px; background: var(--fa-panel-soft);
}
[data-testid="stExpander"] summary { font-size: 0.78rem; color: var(--fa-muted); }
[data-testid="stExpander"] details { background: transparent; }

hr { border-color: var(--fa-border-soft); margin: 1.1rem 0; }

/* ---------- sidebar ---------- */
[data-testid="stSidebar"] {
  background: var(--fa-side-bg); border-right: 1px solid var(--fa-border-soft);
}
[data-testid="stSidebar"] .block-container { padding-top: 1.2rem; }
.fa-brand { display: flex; align-items: center; gap: 10px; margin-bottom: 2px; }
.fa-brand .mark {
  width: 34px; height: 34px; border-radius: 9px; display: grid; place-items: center;
  background: linear-gradient(135deg, rgba(45,212,191,0.22), rgba(96,165,250,0.16));
  border: 1px solid var(--fa-chip-border); font-size: 17px;
}
.fa-brand .word { font-weight: 800; letter-spacing: 0.14em; font-size: 0.86rem; color: var(--fa-strong); }
.fa-brand .word span { color: var(--fa-accent); }
.fa-tagline { color: var(--fa-faint); font-size: 0.72rem; margin: 4px 0 10px 44px; letter-spacing: 0.02em; }

.st-key-ui_light label p { font-size: 0.76rem; color: var(--fa-muted); }

.fa-side-label {
  color: var(--fa-faint); font-size: 0.68rem; font-weight: 700; letter-spacing: 0.16em;
  text-transform: uppercase; margin: 16px 0 8px 0;
}
.fa-side-hint { color: var(--fa-faint); font-size: 0.68rem; margin: 4px 0 0 2px; }
.fa-feed-item {
  display: flex; align-items: center; gap: 8px; padding: 7px 8px; border-radius: 9px;
  border: 1px solid transparent; margin-bottom: 2px;
}
.fa-feed-item:hover { background: var(--fa-hover); border-color: var(--fa-border); }
.fa-feed-item .when { margin-left: auto; color: var(--fa-faint); font-size: 0.7rem; font-family: var(--fa-mono); }
.fa-feed-item .who { font-size: 0.8rem; font-weight: 600; color: var(--fa-text); }
.fa-feed-item .what { color: var(--fa-muted); font-size: 0.73rem; }

.fa-side-foot { color: var(--fa-faint); font-size: 0.7rem; line-height: 1.55; margin-top: 18px;
  padding-top: 14px; border-top: 1px solid var(--fa-border-soft); }
.fa-side-foot a { color: var(--fa-muted); text-decoration: none; }

/* ---------- badges & pills ---------- */
.fa-pill {
  display: inline-flex; align-items: center; gap: 6px; padding: 3px 10px; border-radius: 999px;
  font-size: 0.68rem; font-weight: 700; letter-spacing: 0.08em; text-transform: uppercase;
  border: 1px solid; font-family: var(--fa-mono);
}
.fa-form-pill {
  display: inline-block; padding: 2px 7px; border-radius: 6px; font-size: 0.66rem;
  font-weight: 700; letter-spacing: 0.06em; font-family: var(--fa-mono); border: 1px solid;
}

/* ---------- page header ---------- */
.fa-page-head { display: flex; align-items: baseline; gap: 12px; margin-bottom: 2px; }
.fa-page-head h1 { font-size: 1.5rem; font-weight: 800; margin: 0; letter-spacing: -0.01em; color: var(--fa-strong); }
.fa-page-sub { color: var(--fa-muted); font-size: 0.84rem; margin-bottom: 18px; }

/* ---------- symbol search (terminal-style) ---------- */
.st-key-symsearch { margin-bottom: 6px; }
.st-key-symsearch [data-testid="stTextInput"] > div {
  background: var(--fa-raised) !important; border: 1px solid var(--fa-border) !important;
  border-radius: 12px;
}
.st-key-symsearch [data-testid="stTextInput"] input {
  font-family: var(--fa-mono); font-size: 0.92rem; letter-spacing: 0.02em;
  padding: 10px 14px;
}
.st-key-symsearch [data-testid="stTextInput"] > div:focus-within {
  border-color: var(--fa-accent) !important;
  box-shadow: 0 0 0 3px var(--fa-accent-dim);
}
.st-key-symsearch [data-testid="stFormSubmitButton"] button {
  border-radius: 12px; border: 1px solid var(--fa-chip-border);
  background: var(--fa-chip-bg); color: var(--fa-accent);
  font-family: var(--fa-mono); font-weight: 600; height: 100%; min-height: 44px;
}
.st-key-symsearch [data-testid="stFormSubmitButton"] button:hover {
  background: var(--fa-chip-bg-hover); border-color: var(--fa-accent);
}
.st-key-symresults {
  background: var(--fa-card); border: 1px solid var(--fa-border);
  border-radius: 12px; padding: 8px; margin: -2px 0 10px 0;
  box-shadow: var(--fa-shadow);
}
.st-key-symresults [data-testid="stButton"] button {
  width: 100%; justify-content: flex-start; text-align: left;
  font-family: var(--fa-mono); font-size: 0.84rem; white-space: pre;
  background: transparent; border: 1px solid transparent; border-radius: 8px;
  color: var(--fa-text); padding: 7px 10px;
}
.st-key-symresults [data-testid="stButton"] button:hover {
  border-color: var(--fa-accent); background: var(--fa-accent-dim);
  color: var(--fa-strong);
}
.st-key-symresults [data-testid="stButton"] button > div {
  display: flex; justify-content: flex-start; width: 100%;
}
.st-key-symresults [data-testid="stButton"] button p {
  font-family: var(--fa-mono); text-align: left; white-space: pre; width: 100%;
}
.st-key-symresults [data-testid="stElementContainer"] { margin-bottom: 2px; }

/* ---------- company strip ---------- */
.fa-co-head { display: flex; align-items: center; gap: 12px; margin: 4px 0 12px 0; flex-wrap: wrap; }
.fa-co-head .co-name { font-size: 1.12rem; font-weight: 700; color: var(--fa-strong); }
.fa-co-head .co-meta { color: var(--fa-faint); font-size: 0.74rem; font-family: var(--fa-mono); }

.fa-price { text-align: right; padding: 2px 4px 0 0; }
.fa-price .ps { color: var(--fa-faint); font-size: 0.62rem; font-weight: 700; letter-spacing: 0.1em;
  text-transform: uppercase; }
.fa-price .pv { font-family: var(--fa-mono); font-size: 1.18rem; font-weight: 600; color: var(--fa-strong); }
.fa-price .pd { font-size: 0.74rem; font-family: var(--fa-mono); font-weight: 600; margin-left: 6px; }
.fa-price svg { display: block; margin: 3px 0 0 auto; }

.fa-cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px; }
.fa-card {
  background: var(--fa-card); border: 1px solid var(--fa-border); border-radius: 14px;
  padding: 13px 15px 11px 15px; box-shadow: var(--fa-shadow);
}
.fa-card .k { color: var(--fa-muted); font-size: 0.67rem; font-weight: 700; letter-spacing: 0.12em;
  text-transform: uppercase; margin-bottom: 6px; }
.fa-card .v { font-family: var(--fa-mono); font-size: 1.32rem; font-weight: 600; line-height: 1.1;
  color: var(--fa-strong); }
.fa-card .d { font-size: 0.72rem; font-weight: 600; margin-top: 5px; font-family: var(--fa-mono); }
.fa-card .d .lbl { color: var(--fa-faint); font-weight: 500; }
.up { color: var(--fa-up); } .down { color: var(--fa-down); }

.fa-panel {
  background: var(--fa-card); border: 1px solid var(--fa-border); border-radius: 14px;
  padding: 14px 16px; box-shadow: var(--fa-shadow);
}
.fa-panel .fa-panel-title { color: var(--fa-muted); font-size: 0.67rem; font-weight: 700;
  letter-spacing: 0.12em; text-transform: uppercase; margin-bottom: 10px; }
.fa-panel .note { color: var(--fa-muted); font-size: 0.8rem; line-height: 1.6; }
.fa-filing-row { display: flex; align-items: center; gap: 9px; padding: 6px 0;
  border-bottom: 1px dashed var(--fa-border-soft); }
.fa-filing-row:last-child { border-bottom: none; }
.fa-filing-row .t { font-size: 0.78rem; white-space: nowrap; overflow: hidden;
  text-overflow: ellipsis; }
.fa-filing-row .dt { margin-left: auto; color: var(--fa-faint); font-size: 0.7rem;
  font-family: var(--fa-mono); white-space: nowrap; }
.fa-filing-row a { color: var(--fa-muted); text-decoration: none; font-size: 0.72rem; }
.fa-filing-row a:hover { color: var(--fa-accent); }

/* ---------- hero ---------- */
.fa-hero { text-align: center; padding: 34px 0 6px 0; }
.fa-hero h2 { font-size: 1.7rem; font-weight: 800; margin: 0 0 6px 0; letter-spacing: -0.01em;
  color: var(--fa-strong); }
.fa-hero h2 span { color: var(--fa-accent); }
.fa-hero p { color: var(--fa-muted); font-size: 0.9rem; margin: 0 0 6px 0; }
.fa-hero-feats { display: flex; justify-content: center; gap: 18px; margin: 12px 0 10px 0;
  color: var(--fa-faint); font-size: 0.76rem; flex-wrap: wrap; }
.fa-hero-feats b { color: var(--fa-muted); font-weight: 600; }

/* ---------- suggestion chips ---------- */
.st-key-chips [data-testid="stButton"] button {
  border-radius: 999px; border: 1px solid var(--fa-chip-border);
  background: var(--fa-chip-bg); color: var(--fa-text);
  font-size: 0.8rem; font-weight: 500; padding: 6px 14px; width: 100%;
  transition: all 0.12s ease;
}
[class*="st-key-chips"] [data-testid="stButton"] button:hover {
  background: var(--fa-chip-bg-hover); border-color: var(--fa-accent); color: var(--fa-strong);
}

/* thumbs + utility buttons: quiet ghosts */
[class*="st-key-rate-"] [data-testid="stButton"] button,
.st-key-keyrow [data-testid="stButton"] button,
.st-key-ingestrow [data-testid="stButton"] button,
.st-key-newchat [data-testid="stButton"] button {
  background: transparent; border: 1px solid var(--fa-border); color: var(--fa-muted);
  border-radius: 9px; padding: 2px 10px; font-size: 0.78rem;
}
[class*="st-key-rate-"] [data-testid="stButton"] button:hover,
.st-key-keyrow [data-testid="stButton"] button:hover,
.st-key-newchat [data-testid="stButton"] button:hover {
  border-color: var(--fa-accent); color: var(--fa-accent);
}
[class*="st-key-rate-"] [data-testid="stButton"] button:disabled {
  color: var(--fa-accent); border-color: var(--fa-chip-border); opacity: 1;
}
[class*="st-key-rate-"] [data-testid="stHorizontalBlock"] {
  flex-direction: row; flex-wrap: nowrap; gap: 8px;
}
[class*="st-key-rate-"] [data-testid="stColumn"] { width: auto; flex: 0 0 auto; min-width: 0; }

/* ---------- chat ---------- */
[data-testid="stChatMessage"] { background: transparent; padding: 4px 0; }
.fa-answer {
  background: var(--fa-card); border: 1px solid var(--fa-border); border-radius: 14px;
  padding: 14px 16px; box-shadow: var(--fa-shadow);
}
.fa-answer .head { display: flex; align-items: center; gap: 8px; margin-bottom: 10px; flex-wrap: wrap; }
.fa-answer .meta { margin-left: auto; color: var(--fa-faint); font-size: 0.7rem; font-family: var(--fa-mono); }
.fa-answer .body { font-size: 0.92rem; line-height: 1.65; }
.fa-answer .body p { margin: 0 0 10px 0; }
.fa-answer .body p:last-child { margin-bottom: 0; }
.fa-answer .body ul { margin: 4px 0 10px 0; padding-left: 20px; }
.fa-answer .body li { margin: 4px 0; }
.fa-answer .body ul:last-child { margin-bottom: 0; }
[class*="st-key-chips-fu-"] [data-testid="stButton"] button { font-size: 0.74rem; padding: 4px 10px; }
.fa-answer .num { font-family: var(--fa-mono); font-weight: 600; color: var(--fa-strong); }
.cref {
  font-family: var(--fa-mono); font-size: 0.72rem; color: var(--fa-accent);
  background: var(--fa-accent-dim); border-radius: 5px; padding: 0px 4px; margin: 0 1px;
}
.fa-user-q {
  background: var(--fa-user-bg); border: 1px solid var(--fa-user-border);
  border-radius: 14px; padding: 10px 14px; font-size: 0.92rem;
}

/* web background: visually separate from the grounded answer */
.fa-web {
  border: 1px dashed var(--fa-border); border-left: 3px solid var(--fa-accent);
  border-radius: 0 12px 12px 0; background: var(--fa-panel-soft);
  padding: 11px 14px; margin-top: 10px;
}
.fa-web .fa-web-label {
  font-family: var(--fa-mono); font-size: 0.64rem; font-weight: 700;
  letter-spacing: 0.1em; text-transform: uppercase; color: var(--fa-muted);
  margin-bottom: 6px;
}
.fa-web .body { font-size: 0.86rem; line-height: 1.6; color: var(--fa-text); }
.fa-web-sources { margin-top: 8px; font-family: var(--fa-mono); font-size: 0.7rem; }
.fa-web-sources a { color: var(--fa-muted); text-decoration: none; margin-right: 4px; }
.fa-web-sources a:hover { color: var(--fa-accent); }

/* citations */
.fa-cite { display: flex; gap: 10px; padding: 9px 2px; border-bottom: 1px dashed var(--fa-border-soft); }
.fa-cite:last-child { border-bottom: none; }
.fa-cite .n { font-family: var(--fa-mono); color: var(--fa-accent); font-size: 0.78rem; font-weight: 600; }
.fa-cite .hd { font-size: 0.78rem; font-weight: 600; }
.fa-cite .sn { color: var(--fa-muted); font-size: 0.76rem; line-height: 1.5; margin-top: 2px; }
.fa-cite a { color: var(--fa-faint); font-size: 0.72rem; text-decoration: none; }
.fa-cite a:hover { color: var(--fa-accent); }

.fa-disclaimer { text-align: center; color: var(--fa-faint); font-size: 0.7rem; margin-top: 8px; }

/* radio as segmented control (any container keyed seg-*) */
[class*="st-key-seg-"] [role="radiogroup"] { gap: 4px; }
[class*="st-key-seg-"] label {
  border: 1px solid var(--fa-border); border-radius: 999px; padding: 2px 12px;
  background: transparent; font-size: 0.76rem;
}
[class*="st-key-seg-"] label:has(input:checked) {
  border-color: var(--fa-chip-border); background: var(--fa-accent-dim);
}
[class*="st-key-seg-"] [data-testid="stMarkdownContainer"] p { font-size: 0.76rem; }
[class*="st-key-seg-"] [data-testid="stRadioOption"] > div > div > div:first-child { display: none; }

/* ---------- market overview ---------- */
.fa-qhero { display: flex; align-items: baseline; gap: 12px; flex-wrap: wrap; margin: 2px 0 2px 0; }
.fa-qhero .px { font-family: var(--fa-mono); font-size: 1.9rem; font-weight: 700;
  color: var(--fa-strong); line-height: 1; }
.fa-qhero .chg { font-family: var(--fa-mono); font-size: 0.95rem; font-weight: 600; }
.fa-qhero .ah { color: var(--fa-muted); font-size: 0.8rem; font-family: var(--fa-mono); }
.fa-qcap { color: var(--fa-faint); font-size: 0.68rem; letter-spacing: 0.06em;
  text-transform: uppercase; margin-bottom: 8px; }
.fa-stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(215px, 1fr));
  gap: 0 28px; margin-top: 4px; }
.fa-stat { display: flex; justify-content: space-between; gap: 10px; padding: 7px 2px;
  border-bottom: 1px dashed var(--fa-border-soft); font-size: 0.78rem; }
.fa-stat .l { color: var(--fa-muted); }
.fa-stat .v { font-family: var(--fa-mono); font-weight: 600; color: var(--fa-strong);
  white-space: nowrap; }
.fa-about-meta { color: var(--fa-muted); font-size: 0.78rem; margin-bottom: 8px; }
.fa-about-meta a { color: var(--fa-accent); text-decoration: none; }
.fa-about-text { font-size: 0.84rem; line-height: 1.65; }
"""


def inject() -> None:
    p = palette()
    tokens = "".join(f"--fa-{key.replace('_', '-')}: {value};" for key, value in p.items())
    st.markdown(f"<style>:root {{ {tokens} }}{_STRUCTURE}</style>", unsafe_allow_html=True)

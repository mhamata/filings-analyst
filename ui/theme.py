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
        "muted": "#A7B3C7",
        "faint": "#9AA8BE",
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
        "route_analysis": "#F0ABFC",
        "route_refusal": "#F87171", "route_out_of_scope": "#94A3B8",
        # Added for the React workspace: withheld notes, highlighted spans, the changes route
        "amber": "#F59E0B", "amber_dim": "rgba(245,158,11,0.14)", "mark": "rgba(45,212,191,0.22)", "route_changes": "#60A5FA",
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
        "faint": "#5F6F87",
        "accent": "#087C72",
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
        "route_analysis": "#A21CAF",
        "route_refusal": "#DC2626", "route_out_of_scope": "#64748B",
        "amber": "#B45309", "amber_dim": "rgba(180,83,9,0.12)", "mark": "rgba(13,148,136,0.18)", "route_changes": "#1D4ED8",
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
[data-testid="stExpandSidebarButton"] {
  visibility: visible !important; min-width: 44px !important; min-height: 44px !important;
  border-radius: 10px !important; background: var(--fa-raised) !important;
  border: 1px solid var(--fa-border) !important; box-shadow: var(--fa-shadow);
}
[data-testid="stExpandSidebarButton"] span { color: var(--fa-muted) !important; }
[data-testid="stExpandSidebarButton"]:hover { background: var(--fa-hover) !important; }
[data-testid="stSidebarCollapseButton"] button {
  min-width: 44px !important; min-height: 44px !important; border-radius: 10px !important;
  background: var(--fa-raised) !important; border: 1px solid var(--fa-border) !important;
  box-shadow: var(--fa-shadow);
}

.stApp, .stApp p, .stApp li, .stApp label, .stApp summary { color: var(--fa-text); }
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p { color: var(--fa-faint) !important; }

a { color: var(--fa-accent); text-underline-offset: 0.18em; }
a:visited { color: var(--fa-route-narrative); }
a:focus-visible, button:focus-visible, input:focus-visible, textarea:focus-visible,
summary:focus-visible, label:has(input:focus-visible) {
  outline: 3px solid var(--fa-accent); outline-offset: 3px;
}
button, [role="button"], [role="radio"] { min-height: 44px; }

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
[data-testid="stBottom"] { background: var(--fa-bg); bottom: 1.8rem; }
[data-testid="stBottom"] > div { background: transparent !important; }

[data-testid="stTextInput"] > div {
  background: var(--fa-input-bg) !important; border-color: var(--fa-border) !important;
}
[data-testid="stTextInput"] input {
  color: var(--fa-text) !important; background: transparent !important;
  caret-color: var(--fa-accent);
}
[data-testid="stTextInput"] input[type="password"] { color-scheme: light; }
[data-testid="stTextInput"] input:-webkit-autofill,
[data-testid="stTextInput"] input:-webkit-autofill:hover,
[data-testid="stTextInput"] input:-webkit-autofill:focus {
  -webkit-text-fill-color: var(--fa-text); box-shadow: 0 0 0 1000px var(--fa-input-bg) inset;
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
.fa-tagline { color: var(--fa-faint); font-size: 0.75rem; margin: 4px 0 10px 44px; letter-spacing: 0.02em; }

.st-key-ui_light label p { font-size: 0.76rem; color: var(--fa-muted); }

.fa-side-label {
  color: var(--fa-faint); font-size: 0.75rem; font-weight: 700; letter-spacing: 0.16em;
  text-transform: uppercase; margin: 16px 0 8px 0;
}
.fa-side-hint { color: var(--fa-faint); font-size: 0.75rem; margin: 4px 0 0 2px; }
.fa-feed-item {
  display: flex; align-items: center; gap: 8px; padding: 7px 8px; border-radius: 9px;
  border: 1px solid transparent; margin-bottom: 2px;
}
.fa-feed-item:hover { background: var(--fa-hover); border-color: var(--fa-border); }
.fa-feed-item .when { margin-left: auto; color: var(--fa-faint); font-size: 0.75rem; font-family: var(--fa-mono); }
.fa-feed-item .who { font-size: 0.8rem; font-weight: 600; color: var(--fa-text); }
.fa-feed-item .what { color: var(--fa-muted); font-size: 0.75rem; }
.fa-feed-item .freshness { color: var(--fa-faint); font-size: 0.75rem; line-height: 1.35; }
.fa-feed-item .freshness.within_target { color: var(--fa-up); }
.fa-feed-item .freshness.breached { color: var(--fa-route-refusal); }

.fa-side-foot { color: var(--fa-faint); font-size: 0.7rem; line-height: 1.55; margin-top: 18px;
  padding-top: 14px; border-top: 1px solid var(--fa-border-soft); font-size: 0.75rem; }
.fa-side-foot a { color: var(--fa-muted); text-decoration: none; }

/* ---------- badges & pills ---------- */
.fa-pill {
  display: inline-flex; align-items: center; gap: 6px; padding: 3px 10px; border-radius: 999px;
  font-size: 0.75rem; font-weight: 700; letter-spacing: 0.08em; text-transform: uppercase;
  border: 1px solid; font-family: var(--fa-mono);
}
.fa-form-pill {
  display: inline-block; padding: 2px 7px; border-radius: 6px; font-size: 0.75rem;
  font-weight: 700; letter-spacing: 0.06em; font-family: var(--fa-mono); border: 1px solid;
}

/* ---------- page header ---------- */
.fa-page-head { display: flex; align-items: baseline; gap: 12px; margin-bottom: 2px; }
.fa-page-head h1 { font-size: 1.5rem; font-weight: 800; margin: 0; letter-spacing: -0.01em; color: var(--fa-strong); }
.fa-page-sub { color: var(--fa-muted); font-size: 0.84rem; margin-bottom: 18px; }
.fa-runtime-note { color: var(--fa-muted); font-size: 0.76rem; margin: -12px 0 16px; }

/* ---------- symbol search ----------
   The typeahead is a custom component (ui/symsearch_component/index.html)
   that styles itself from tokens passed in components.symbol_search(); the
   old form/results CSS that lived here moved into that file. */

/* ---------- company strip ---------- */
.fa-co-head { display: flex; align-items: center; gap: 12px; margin: 4px 0 12px 0; flex-wrap: wrap; }
.fa-co-head .co-name { font-size: 1.12rem; font-weight: 700; color: var(--fa-strong); }
.fa-co-head .co-meta { color: var(--fa-faint); font-size: 0.75rem; font-family: var(--fa-mono); }

.fa-price { text-align: right; padding: 2px 4px 0 0; }
.fa-price .ps { color: var(--fa-faint); font-size: 0.75rem; font-weight: 700; letter-spacing: 0.1em;
  text-transform: uppercase; }
.fa-price .pv { font-family: var(--fa-mono); font-size: 1.18rem; font-weight: 600; color: var(--fa-strong); }
.fa-price .pd { font-size: 0.75rem; font-family: var(--fa-mono); font-weight: 600; margin-left: 6px; }
.fa-price svg { display: block; margin: 3px 0 0 auto; }

.fa-cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px; }
.fa-card {
  background: var(--fa-card); border: 1px solid var(--fa-border); border-radius: 14px;
  padding: 13px 15px 11px 15px; box-shadow: var(--fa-shadow);
}
.fa-card .k { color: var(--fa-muted); font-size: 0.75rem; font-weight: 700; letter-spacing: 0.12em;
  text-transform: uppercase; margin-bottom: 6px; }
.fa-card .v { font-family: var(--fa-mono); font-size: 1.32rem; font-weight: 600; line-height: 1.1;
  color: var(--fa-strong); }
.fa-card .d { font-size: 0.75rem; font-weight: 600; margin-top: 5px; font-family: var(--fa-mono); }
.fa-card .d .lbl { color: var(--fa-faint); font-weight: 500; }
.fa-card .src { color: var(--fa-muted); font-size: 0.75rem; line-height: 1.35;
  margin-top: 8px; border-top: 1px dashed var(--fa-border-soft); padding-top: 6px; }
.fa-card .src a { min-height: 44px; display: inline-flex; align-items: center; }
.up { color: var(--fa-up); } .down { color: var(--fa-down); }

.fa-panel {
  background: var(--fa-card); border: 1px solid var(--fa-border); border-radius: 14px;
  padding: 14px 16px; box-shadow: var(--fa-shadow);
}
.fa-panel .fa-panel-title { color: var(--fa-muted); font-size: 0.75rem; font-weight: 700;
  letter-spacing: 0.12em; text-transform: uppercase; margin-bottom: 10px; }
.fa-panel .note { color: var(--fa-muted); font-size: 0.8rem; line-height: 1.6; }
.fa-filing-row { display: flex; align-items: center; gap: 9px; padding: 6px 0;
  border-bottom: 1px dashed var(--fa-border-soft); }
.fa-filing-row:last-child { border-bottom: none; }
.fa-filing-row .t { font-size: 0.78rem; white-space: nowrap; overflow: hidden;
  text-overflow: ellipsis; }
.fa-filing-row .dt { margin-left: auto; color: var(--fa-faint); font-size: 0.75rem;
  font-family: var(--fa-mono); white-space: nowrap; }
.fa-filing-row a { color: var(--fa-muted); font-size: 0.75rem; min-height: 44px;
  display: inline-flex; align-items: center; }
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
  min-height: 44px; transition: background-color 0.12s ease, border-color 0.12s ease,
  color 0.12s ease;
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
  border-radius: 9px; padding: 2px 10px; font-size: 0.78rem; min-height: 44px;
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
  border-left: 3px solid var(--fa-accent); padding: 14px 18px 16px; box-shadow: var(--fa-shadow);
}
.fa-answer .head { display: flex; align-items: center; gap: 8px; margin-bottom: 10px; flex-wrap: wrap; }
.fa-trust { display: inline-flex; align-items: center; gap: 7px; color: var(--fa-muted);
  font-size: 0.8rem; font-weight: 500; }
.fa-trust .tick { font-size: 0.6rem; }
.fa-chip { display: inline-block; font-family: var(--fa-mono); font-size: 0.72rem; font-weight: 600;
  padding: 1px 8px; border-radius: 999px; border: 1px solid var(--fa-border); color: var(--fa-muted); }
.fa-chip.subtle { text-transform: none; font-family: var(--fa-sans); font-weight: 500; }
.fa-answer .meta { margin-left: auto; color: var(--fa-faint); font-size: 0.75rem; font-family: var(--fa-mono); }
.fa-answer .body { font-size: 1rem; line-height: 1.7; }
.fa-withheld { margin: 8px 0 2px; }
.fa-withheld summary { cursor: pointer; color: var(--fa-route-recent); font-size: 0.78rem;
  min-height: 44px; display: inline-flex; align-items: center; }
.fa-withheld-body { font-size: 0.8rem; color: var(--fa-muted); line-height: 1.55;
  border-left: 2px solid var(--fa-border); padding: 4px 12px; margin: 2px 0 6px; }
.fa-withheld-body ul { margin: 6px 0 0; padding-left: 16px; }
.fa-withheld-body li { margin: 4px 0; }
.fa-withheld-body .why { color: var(--fa-text); }
.cite-more { display: inline-block; margin-left: 12px; }
.cite-more summary { cursor: pointer; color: var(--fa-faint); font-size: 0.75rem;
  min-height: 44px; display: inline-flex; align-items: center; }
.cite-more-body { font-family: var(--fa-mono); font-size: 0.72rem; color: var(--fa-muted); }
[class*="st-key-chips-fu-"] [data-testid="stHorizontalBlock"] { flex-wrap: wrap; gap: 8px; }
[class*="st-key-chips-fu-"] [data-testid="stColumn"] { width: auto; flex: 0 1 auto; min-width: 0; }
[data-testid="stExpander"] summary { font-size: 0.82rem; }
.fa-answer .body p { margin: 0 0 10px 0; }
.fa-answer .body p:last-child { margin-bottom: 0; }
.fa-answer .body ul { margin: 4px 0 10px 0; padding-left: 20px; }
.fa-answer .body li { margin: 4px 0; }
.fa-answer .body ul:last-child { margin-bottom: 0; }
[class*="st-key-chips-fu-"] [data-testid="stButton"] button { font-size: 0.75rem; padding: 4px 10px; }
.fa-answer .num { font-family: var(--fa-mono); font-weight: 600; color: var(--fa-strong); }
.cref {
  display: inline-flex; align-items: center; justify-content: center;
  font-family: var(--fa-mono); font-size: 0.75rem; line-height: 1.4; color: var(--fa-accent);
  background: var(--fa-accent-dim); border-radius: 5px; padding: 1px 5px; margin: 0 1px;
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
  font-family: var(--fa-mono); font-size: 0.75rem; font-weight: 700;
  letter-spacing: 0.1em; text-transform: uppercase; color: var(--fa-muted);
  margin-bottom: 6px;
}
.fa-web .body { font-size: 0.86rem; line-height: 1.6; color: var(--fa-text); }
.fa-web-sources { margin-top: 8px; font-family: var(--fa-mono); font-size: 0.75rem; }
.fa-web-sources a { color: var(--fa-muted); margin-right: 4px; min-height: 44px;
  display: inline-flex; align-items: center; }
.fa-web-sources a:hover { color: var(--fa-accent); }
.fa-web.streaming { border-left-style: dashed; }
.fa-web .body ul { margin: 0; padding-left: 1.1rem; }
.fa-web .body li { margin: 0 0 6px; }
.fa-web-date { font-family: var(--fa-mono); font-size: 0.72rem; color: var(--fa-muted);
  margin-right: 4px; }
.fa-web-who { font-size: 0.86rem; line-height: 1.55; padding: 6px 10px; margin: 0 0 8px;
  border-radius: 8px; background: var(--fa-raised); border: 1px solid var(--fa-border-soft); }
.fa-tier { display: inline-block; font-family: var(--fa-mono); font-size: 0.62rem;
  font-weight: 700; letter-spacing: 0.06em; text-transform: uppercase; padding: 1px 6px;
  border-radius: 999px; border: 1px solid; vertical-align: middle; margin-left: 4px; }
.fa-tier-official { color: #0d9488; border-color: #0d948866; background: #0d948814; }
.fa-tier-press { color: #2563eb; border-color: #2563eb66; background: #2563eb14; }
.fa-tier-community { color: #d97706; border-color: #d9770666; background: #d9770614; }
.fa-tier-web { color: var(--fa-muted); border-color: var(--fa-border); background: transparent; }
.fa-web-legend { margin-left: 8px; letter-spacing: 0; text-transform: none; }
.fa-web-followups-label { color: var(--fa-muted); font-size: 0.74rem; font-weight: 700;
  letter-spacing: 0.08em; text-transform: uppercase; margin: 10px 0 4px; }
.fa-web-followups { font-size: 0.82rem; color: var(--fa-muted); margin: 4px 0 2px; }
.fa-web-followups a { color: var(--fa-text); }
[class*="st-key-chips-web"] [data-testid="stButton"] button {
  border-radius: 999px; border: 1px solid var(--fa-chip-border);
  background: var(--fa-chip-bg); color: var(--fa-text); font-size: 0.82rem; }
[class*="st-key-chips-web"] [data-testid="stButton"] button:hover {
  background: var(--fa-chip-bg-hover); }

/* statement analysis report card */
.fa-answer.fa-report-head { margin-bottom: 8px; }
.fa-answer.fa-report-body { margin-top: 4px; }
.fa-report-title { color: var(--fa-muted); font-size: 0.78rem; font-weight: 700;
  letter-spacing: 0.08em; text-transform: uppercase; margin: 6px 0 6px; }
.fa-report-scroll { overflow-x: auto; }
.fa-report-table { width: 100%; border-collapse: collapse; font-size: 0.86rem; }
.fa-report-table th { text-align: left; color: var(--fa-muted); font-size: 0.72rem; font-weight: 700;
  letter-spacing: 0.08em; text-transform: uppercase; padding: 6px 8px;
  border-bottom: 1px solid var(--fa-border); white-space: nowrap; }
.fa-report-table td { padding: 7px 8px; border-bottom: 1px dashed var(--fa-border-soft);
  vertical-align: top; }
.fa-report-table tr:last-child td { border-bottom: none; }
.fa-report-table td.num, .fa-report-table th:not(:first-child) { text-align: right;
  font-family: var(--fa-mono); white-space: nowrap; }
.fa-report-table td.num { color: var(--fa-strong); font-weight: 600; }
.fa-report-table td.line { color: var(--fa-text); }
.fa-report-table .tag { color: var(--fa-faint); font-size: 0.68rem; font-family: var(--fa-mono);
  border: 1px solid var(--fa-border); border-radius: 6px; padding: 0 5px; margin-left: 6px; }
.fa-report-table .cref { font-size: 0.72rem; font-weight: 500; }
.fa-report-table .flat { color: var(--fa-faint); }
.fa-facts { margin: 8px 0 2px; }
.fa-facts summary { cursor: pointer; color: var(--fa-muted); font-size: 0.78rem; font-weight: 700;
  letter-spacing: 0.08em; text-transform: uppercase; min-height: 44px; display: inline-flex;
  align-items: center; }
.fa-facts summary:hover { color: var(--fa-accent); }
.fa-facts-table { font-size: 0.78rem; }
.fa-facts-table td.id { font-family: var(--fa-mono); color: var(--fa-accent); }
.fa-facts-table td.filing { color: var(--fa-muted); }
.fa-facts-table td.filing .acc { font-family: var(--fa-mono); font-size: 0.72rem; margin-left: 6px; }
.fa-facts-table td.filing a { color: var(--fa-accent); margin-left: 6px; min-height: 44px;
  display: inline-flex; align-items: center; }
.fa-report-notes { margin-top: 8px; color: var(--fa-muted); font-size: 0.8rem; }
.fa-report-notes .k { font-weight: 700; letter-spacing: 0.08em; text-transform: uppercase;
  font-size: 0.72rem; }
.fa-report-notes ul { margin: 4px 0 0; padding-left: 18px; }

/* citations */
.fa-peer-period { font-weight: 500; color: var(--fa-muted); font-size: 0.72rem; }
.fa-peer .fa-peer-label { color: var(--fa-muted); }
.fa-sources { margin-top: 10px; }
.fa-sources-title { color: var(--fa-muted); font-size: 0.78rem; font-weight: 700;
  letter-spacing: 0.08em; text-transform: uppercase; margin: 12px 0 2px; }
details.fa-sources > summary { cursor: pointer; list-style: none; display: flex; align-items: center;
  gap: 10px; padding: 6px 0; }
details.fa-sources > summary::-webkit-details-marker { display: none; }
details.fa-sources > summary::before { content: "▸"; font-size: 0.7rem; color: var(--fa-faint);
  transition: transform 120ms ease; }
details.fa-sources[open] > summary::before { transform: rotate(90deg); }
details.fa-sources > summary:hover { color: var(--fa-accent); }
.fa-sources-hint { margin-left: auto; font-size: 0.7rem; font-weight: 500; letter-spacing: 0.04em;
  text-transform: none; color: var(--fa-faint); }
details.fa-sources[open] .fa-sources-hint { display: none; }
.fa-cite { display: flex; gap: 10px; padding: 12px 2px; scroll-margin-top: 16px;
  border-bottom: 1px dashed var(--fa-border-soft); }
.fa-cite:last-child { border-bottom: none; }
.fa-cite .n { font-family: var(--fa-mono); color: var(--fa-accent); font-size: 0.78rem; font-weight: 600; }
.fa-cite .cite-main { min-width: 0; }
.fa-cite .hd { font-size: 0.82rem; font-weight: 600; }
.fa-cite.compact { padding: 6px 2px 10px; }
.fa-cite.compact .hd { color: var(--fa-muted); font-weight: 500; font-size: 0.76rem; }
.fa-web-empty { color: var(--fa-muted); font-size: 0.78rem; margin: 6px 0 2px; }
.fa-omitted { color: var(--fa-route-recent); font-size: 0.76rem; line-height: 1.5; margin: 6px 0 2px; }
.fa-cite .cite-meta { display: flex; flex-wrap: wrap; gap: 4px 14px; color: var(--fa-muted);
  font-family: var(--fa-mono); font-size: 0.75rem; margin-top: 3px; }
.fa-cite .sn { color: var(--fa-muted); font-size: 0.76rem; line-height: 1.5; margin-top: 2px; }
.fa-cite .fact-line { font-size: 0.82rem; color: var(--fa-text); margin-top: 4px; }
.fa-cite .fact-line b { color: var(--fa-strong); font-family: var(--fa-mono); }
.fa-cite details.cite-passage { margin-top: 4px; }
.fa-cite details.cite-passage summary { cursor: pointer; color: var(--fa-muted); font-size: 0.75rem;
  min-height: 44px; display: inline-flex; align-items: center; }
.fa-cite details.cite-passage summary:hover { color: var(--fa-accent); }
.fa-cite details.cite-passage .passage { white-space: pre-wrap; font-size: 0.8rem; line-height: 1.55;
  color: var(--fa-text); border-left: 2px solid var(--fa-border); padding: 6px 10px; margin: 4px 0 6px; }
.fa-cite .synthetic-note { color: var(--fa-route-recent); font-size: 0.76rem;
  line-height: 1.5; margin-top: 6px; }
.fa-cite .cite-link a { color: var(--fa-muted); font-size: 0.75rem; min-height: 44px;
  display: inline-flex; align-items: center; }
.fa-cite a:hover { color: var(--fa-accent); }

.fa-setup { display: flex; gap: 10px; align-items: center; border: 1px solid var(--fa-chip-border);
  background: var(--fa-accent-dim); border-radius: 10px; padding: 9px 12px; margin: 8px 0;
  color: var(--fa-text); font-size: 0.8rem; }
.fa-setup b { color: var(--fa-accent); white-space: nowrap; }
.fa-setup .held { color: var(--fa-muted); font-size: 0.76rem; margin-left: auto; }
.fa-disclaimer { position: fixed; z-index: 999; bottom: 0; left: 50%; transform: translateX(-50%);
  width: min(1080px, calc(100vw - 2rem)); text-align: center; color: var(--fa-muted);
  background: var(--fa-bg); font-size: 0.75rem; line-height: 1.4;
  padding: 5px 10px calc(6px + env(safe-area-inset-bottom));
  border-top: 1px solid var(--fa-border-soft); }
.fa-disclaimer b { color: var(--fa-text); }

/* radio as segmented control (any container keyed seg-*) */
[class*="st-key-seg-"] [role="radiogroup"] { gap: 4px; }
[class*="st-key-seg-"] label {
  border: 1px solid var(--fa-border); border-radius: 999px; padding: 2px 12px;
  background: transparent; font-size: 0.76rem; min-height: 44px; display: inline-flex;
  align-items: center;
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
.fa-qcap { color: var(--fa-faint); font-size: 0.75rem; letter-spacing: 0.06em;
  text-transform: uppercase; margin-bottom: 8px; }
.fa-stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(215px, 1fr));
  gap: 0 28px; margin-top: 4px; }
.fa-stat { display: flex; justify-content: space-between; gap: 10px; padding: 7px 2px;
  border-bottom: 1px dashed var(--fa-border-soft); font-size: 0.78rem; }
.fa-stat .l { color: var(--fa-muted); }
.fa-stat .v { font-family: var(--fa-mono); font-weight: 600; color: var(--fa-strong);
  white-space: nowrap; }
.fa-about-meta { color: var(--fa-muted); font-size: 0.78rem; margin-bottom: 8px; }
.fa-about-meta a { color: var(--fa-accent); min-height: 44px; display: inline-flex;
  align-items: center; }
.fa-about-text { font-size: 0.84rem; line-height: 1.65; }

@media (max-width: 640px) {
  [data-testid="stHeader"]:has([data-testid="stExpandSidebarButton"]) {
    width: 100%; height: 60px; pointer-events: none;
    background: var(--fa-bg); border-bottom: 1px solid var(--fa-border-soft);
  }
  [data-testid="stExpandSidebarButton"] {
    pointer-events: auto; transform: translateX(-10px);
  }
  [data-testid="stAppViewContainer"]:has(
    [data-testid="stSidebar"][aria-expanded="false"]
  ) section.stMain {
    top: 60px; height: calc(100% - 60px);
  }
  [data-testid="stSidebar"][aria-expanded="true"] {
    overflow: visible; overscroll-behavior: contain;
    box-shadow: 12px 0 32px rgba(2, 6, 15, 0.34);
  }
  [data-testid="stSidebar"][aria-expanded="true"]::after {
    content: ""; position: fixed; inset: 0 0 0 300px; z-index: 2;
    background: rgba(2, 6, 15, 0.42); backdrop-filter: blur(2px); pointer-events: auto;
  }
  .block-container { padding-bottom: calc(9rem + env(safe-area-inset-bottom));
    padding-left: max(1rem, env(safe-area-inset-left));
    padding-right: max(1rem, env(safe-area-inset-right)); }
  .fa-disclaimer { width: 100vw; font-size: 0.75rem;
    padding-left: max(8px, env(safe-area-inset-left));
    padding-right: max(8px, env(safe-area-inset-right)); }
  .fa-setup { align-items: flex-start; flex-direction: column; gap: 3px; }
  .fa-filing-row { align-items: flex-start; flex-wrap: wrap; }
  .fa-filing-row .dt { margin-left: 0; }
  .fa-filing-row .filing-link { width: 100%; }
  .fa-feed-item { align-items: flex-start; }
}

@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after { scroll-behavior: auto !important; transition-duration: 0.01ms !important;
    animation-duration: 0.01ms !important; animation-iteration-count: 1 !important; }
}
"""


def inject() -> None:
    p = palette()
    tokens = "".join(f"--fa-{key.replace('_', '-')}: {value};" for key, value in p.items())
    st.markdown(f"<style>:root {{ {tokens} }}{_STRUCTURE}</style>", unsafe_allow_html=True)

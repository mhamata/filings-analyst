"""The two colour palettes, one source for every front end.

``scripts/export_theme.py`` turns them into the CSS custom properties the
React workspace reads; the retired Streamlit shell read them in Python.
"""
from __future__ import annotations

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

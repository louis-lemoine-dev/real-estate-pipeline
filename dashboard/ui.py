"""The look shared by every page: white panels, cards, pills and the sidebar footer.

Streamlit's theme (.streamlit/config.toml) has no setting for the background of a
card or a panel, and the approved design (Claude Design canvas "Toulon Market
Dashboard") puts every card and panel in white on the cream page. So one small
stylesheet is injected once per run by app.py. It only targets Streamlit's
stable hooks: the class a keyed container gets (`key="panel-…"` gives
`.st-key-panel-…`) and the metric card's `data-testid`. Everything else here
builds small HTML pieces as plain strings, so they are tested without an app.
"""

from __future__ import annotations

from datetime import date
from html import escape
from urllib.parse import quote

import pandas as pd
import streamlit as st
from theme import BORDER, MUTED, TEXT

WHITE = "#FFFFFF"
BEIGE = "#F3EEE6"
GRID = "#F0EAE0"  # the faint gridlines and tracks of the design
SHADOW = "0 1px 3px rgba(80,60,40,.05)"

# Charts as in the design: faint gridlines, small muted labels, no axis line or
# ticks, on white (Streamlit would otherwise paint the page colour behind them).
AXIS_STYLE = {
    "gridColor": GRID,
    "labelColor": MUTED,
    "labelFontSize": 12,
    "domain": False,
    "ticks": False,
}

# Containers get these key prefixes: `st.container(key=f"{PANEL}types")`.
PANEL = "panel-"
NOTE = "note-"

GLOBAL_CSS = f"""
<style>
[class*="st-key-{PANEL}"], [data-testid="stMetric"] {{
  background: {WHITE};
  border: 1px solid {BORDER};
  border-radius: 14px;
  box-shadow: {SHADOW};
}}
[class*="st-key-{PANEL}"], [class*="st-key-{NOTE}"] {{
  padding: 22px 24px;
}}
[class*="st-key-{NOTE}"] {{
  background: {BEIGE};
  border: 1px solid {BORDER};
  border-radius: 14px;
}}
.tm-card {{
  background: {WHITE};
  border: 1px solid {BORDER};
  border-radius: 14px;
  box-shadow: {SHADOW};
  padding: 18px 20px;
  display: flex;
  flex-direction: column;
  gap: 4px;
  height: 100%;
  box-sizing: border-box;
}}
.tm-lbl, .tm-sub, .tm-muted {{ font-size: 13px; color: {MUTED}; }}
.tm-val {{ font-size: 30px; font-weight: 600; letter-spacing: -.01em; color: {TEXT}; }}
.tm-gap {{
  display: inline-block;
  padding: 4px 10px;
  border-radius: 999px;
  background: {BEIGE};
  font-size: 14px;
  font-weight: 600;
  color: {TEXT};
  white-space: nowrap;
}}
.tm-gap.tm-muted-gap {{ color: {MUTED}; font-weight: 500; }}
/* Page menu, as in the design: dark text; the current page on a white pill. */
[data-testid="stSidebarNav"] [data-testid="stSidebarNavLink"] {{
  border-radius: 10px;
}}
[data-testid="stSidebarNav"] [data-testid="stSidebarNavLink"] * {{
  color: {TEXT};
}}
[data-testid="stSidebarNav"] [data-testid="stSidebarNavLink"][aria-current="page"] {{
  background: {WHITE};
  box-shadow: 0 1px 3px rgba(80,60,40,.12);
}}
[data-testid="stSidebarNav"] [data-testid="stSidebarNavLink"][aria-current="page"] span {{
  font-weight: 600;
}}
.tm-footer {{ font-size: 12px; line-height: 1.6; color: {MUTED}; }}
</style>
"""


# The design's own menu icons (24 x 24, 1.8 stroke), copied from the canvas sidebar.
# Streamlit's menu only takes Material icons, so these are painted over its icon spot.
NAV_ICONS = {
    "Sold prices": '<path d="M3 20h18"/><path d="M5 16l4-5 4 3 6-7"/>',
    "Asking prices": '<path d="M3 12V4h8l10 10-8 8L3 12z"/><circle cx="7.5" cy="8.5" r="1.5"/>',
    "Asking versus sold": '<path d="M7 4v16M17 4v16"/><path d="M3 8l4-4 4 4M13 16l4 4 4-4"/>',
    "Check a price": (
        '<rect x="5" y="3" width="14" height="18" rx="2"/>'
        '<path d="M8 7h8M8 12h2M14 12h2M8 16h2M14 16h2"/>'
    ),
    "Opportunities": '<circle cx="11" cy="11" r="6"/><path d="M20 20l-4.5-4.5"/>',
}


def icon_data_uri(shapes: str) -> str:
    """A stroke icon as an SVG data URI, black on transparent (used as a mask)."""
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        'stroke="black" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
        f"{shapes}</svg>"
    )
    return "data:image/svg+xml," + quote(svg)


def nav_icon_css(page_titles: list[str]) -> str:
    """One rule per menu item, in menu order: hide Streamlit's glyph and paint the
    design's icon in its place, in the text colour."""
    rules = [
        f"""[data-testid="stSidebarNavItems"] > :nth-child({position})
  [data-testid="stIconMaterial"] {{
  font-size: 0 !important;
  display: inline-block;
  width: 18px;
  height: 18px;
  background-color: {TEXT};
  -webkit-mask: url("{icon_data_uri(NAV_ICONS[title])}") center / contain no-repeat;
  mask: url("{icon_data_uri(NAV_ICONS[title])}") center / contain no-repeat;
}}"""
        for position, title in enumerate(page_titles, start=1)
    ]
    return "<style>\n" + "\n".join(rules) + "\n</style>"


def inject_global_css(page_titles: list[str]) -> None:
    """Add the shared stylesheet and the menu icons for the pages, in menu order
    (st.html with only a <style> takes no space)."""
    st.html(GLOBAL_CSS + nav_icon_css(page_titles))


def html(markup: str) -> None:
    """Show a piece of HTML built by the helpers below."""
    st.markdown(markup, unsafe_allow_html=True)


def card_html(label: str, value: str, sub: str = "", color: str | None = None) -> str:
    """A key-figure card: small muted label, big value (optionally coloured), muted sub-line."""
    style = f' style="color:{color}"' if color else ""
    sub_line = f'<div class="tm-sub">{escape(sub)}</div>' if sub else ""
    return (
        f'<div class="tm-card"><div class="tm-lbl">{escape(label)}</div>'
        f'<div class="tm-val"{style}>{escape(value)}</div>{sub_line}</div>'
    )


def gap_pill_html(text: str, muted: bool = False) -> str:
    """The grey pill that holds a gap ("+15.2 %"); muted when there is no gap to show."""
    extra = " tm-muted-gap" if muted else ""
    return f'<span class="tm-gap{extra}">{escape(text)}</span>'


def _short(value: date) -> str:
    return f"{value.day} {value:%b %Y}"


def sidebar_footer_html(latest_sale: date, listings_as_of: pd.Timestamp | None) -> str:
    """Where the data comes from, as at the bottom of the design's sidebar."""
    listings = (
        "Listings: ParuVendu, none recorded yet."
        if listings_as_of is None
        else f"Listings: ParuVendu, as of {_short(listings_as_of)}."
    )
    return (
        f'<div class="tm-footer">Sold prices: DVF, resales only, data up to '
        f"{_short(latest_sale)}.<br>{listings}</div>"
    )

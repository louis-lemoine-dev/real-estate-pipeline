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

import pandas as pd
import streamlit as st
from theme import BORDER, MUTED, TEXT

WHITE = "#FFFFFF"
BEIGE = "#F3EEE6"
GRID = "#F0EAE0"  # the faint gridlines and tracks of the design
SHADOW = "0 1px 3px rgba(80,60,40,.05)"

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
.tm-footer {{ font-size: 12px; line-height: 1.6; color: {MUTED}; }}
</style>
"""


def inject_global_css() -> None:
    """Add the shared stylesheet to the page (st.html with only a <style> takes no space)."""
    st.html(GLOBAL_CSS)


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

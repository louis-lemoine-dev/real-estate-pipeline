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
from formatting import short_date
from i18n import t
from theme import BORDER, MUTED, NAVY, TEXT

WHITE = "#FFFFFF"
BEIGE = "#F3EEE6"
GRID = "#F0EAE0"  # the faint gridlines and tracks of the design
SHADOW = "0 1px 3px rgba(80,60,40,.05)"
AMBER_BORDER = "#E9D49A"  # the banner's border in the design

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
# A panel holding a form (white fields, as in the design): key f"{PANEL}{FORM}property".
FORM = "form-"
# A segmented control drawn as the design's pill switch: key f"{PILL}mode".
PILL = "pill-"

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
  gap: 12px;
}}
/* A panel's title starts at the panel's padding, as designed. */
[class*="st-key-{PANEL}"] [data-testid="stHeading"] h3,
[class*="st-key-{NOTE}"] [data-testid="stHeading"] h3 {{
  padding: 0 !important;
}}
/* Prose in a beige note panel: 14px, as designed. */
[class*="st-key-{NOTE}"] [data-testid="stMarkdownContainer"] p {{
  font-size: 14px;
  line-height: 1.6;
}}
/* A list in a note panel ("Why this range"): 14px, 6px apart, as designed. */
[class*="st-key-{NOTE}"] [data-testid="stMarkdownContainer"] li {{
  font-size: 14px;
  line-height: 1.55;
  margin-bottom: 6px;
}}
/* Warning banner as in the design: thin amber border, 14px text. */
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentWarning"]) {{
  border: 1px solid {AMBER_BORDER};
  border-radius: 12px;
  padding: 13px 16px;
}}
[data-testid="stAlertContentWarning"] [data-testid="stMarkdownContainer"],
[data-testid="stAlertContentWarning"] [data-testid="stMarkdownContainer"] * {{
  font-size: 14px;
  line-height: 1.5;
}}
[class*="st-key-{NOTE}"] {{
  background: {BEIGE};
  border: 1px solid {BORDER};
  border-radius: 14px;
}}
/* Page layout from the design: content starts 34px from the top, 40px side
   margins and 22px between sections (app.py runs every page inside the container
   keyed "page"). At most 1,360px wide: the canvas says 1,140px, widened (agreed with
   Louis, 3 Dec 2026) so the charts use more of a wide screen. */
[data-testid="stMainBlockContainer"] {{
  padding: 34px 40px 48px !important;
  max-width: 1360px !important;
  margin-left: 0 !important;
  box-sizing: border-box;
}}
/* Streamlit gives every markdown block a -16px bottom margin to cancel the space
   under its last paragraph. HTML blocks have no paragraph, so they were pulled 16px
   into the next element (cards touching the panel below). Cancel both instead. */
[data-testid="stMarkdownContainer"] {{
  margin-bottom: 0 !important;
}}
[data-testid="stMarkdownContainer"] > :last-child {{
  margin-bottom: 0;
}}
.st-key-page {{
  gap: 22px;
}}
[data-testid="stHeading"] h1 {{
  padding: 0 !important;
  font-size: 32px;
  letter-spacing: -.02em;
}}
.tm-subtitle {{
  margin-top: -16px;  /* 6px under the title, as designed, instead of the 22px gap */
  font-size: 15px;
  color: {MUTED};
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
/* Small amber tag (low sample), as in the design. */
.tm-chip {{
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 3px 10px;
  border-radius: 999px;
  background: #FFF4D6;
  color: #3D2E00;
  border: 1px solid {AMBER_BORDER};
  font-size: 12px;
  font-weight: 500;
  white-space: nowrap;
}}
/* Plain table, as in the design: muted small headers, faint row lines. */
/* The sales table scrolls inside a fixed height, so its panel ends where the trend
   chart's panel ends, however many years or quarters there are. */
.tm-table-scroll {{ max-height: 282px; overflow-y: auto; }}
.tm-table-scroll thead th {{ position: sticky; top: 0; background: {WHITE} !important; }}
.tm-table {{ width: 100%; border-collapse: collapse; font-size: 14px; }}
/* Streamlit's markdown draws a box around every cell: keep only the row lines. */
[data-testid="stMarkdownContainer"] .tm-table th,
[data-testid="stMarkdownContainer"] .tm-table td {{
  border: none;
  background: transparent;
}}
[data-testid="stMarkdownContainer"] .tm-table th {{
  text-align: left;
  font-size: 13px;
  font-weight: 600;
  color: {MUTED};
  padding: 0 8px 8px;
  border-bottom: 1px solid {BORDER};
}}
[data-testid="stMarkdownContainer"] .tm-table td {{
  padding: 9px 8px;
  border-bottom: 1px solid {GRID};
}}
[data-testid="stMarkdownContainer"] .tm-table .tm-num {{ text-align: right; }}
/* The listings table (Opportunities): the design's roomier cells and 12px headers, and a
   taller scroll area (about 15 rows) so a long list keeps the page short. */
.tm-table-tall {{ max-height: 700px; }}
.st-key-{PANEL}listings {{ padding: 10px 14px 8px; gap: 4px; }}
.st-key-{PANEL}how, .st-key-{PANEL}later {{ gap: 6px; }}
[data-testid="stMarkdownContainer"] .tm-table-roomy th {{ font-size: 12px; padding: 10px 12px; }}
[data-testid="stMarkdownContainer"] .tm-table-roomy td {{ padding: 13px 12px; }}
[data-testid="stMarkdownContainer"] .tm-table-roomy a {{ color: {NAVY}; }}
/* Key-figure cards in a row all take the height of the tallest, as designed. */
[data-testid="stHorizontalBlock"]:has(.tm-card) {{ align-items: stretch; }}
[data-testid="stColumn"]:has(.tm-card) [data-testid="stVerticalBlock"],
[data-testid="stElementContainer"]:has(.tm-card),
[data-testid="stElementContainer"]:has(.tm-card) [data-testid="stMarkdown"],
[data-testid="stElementContainer"]:has(.tm-card) [data-testid="stMarkdown"] > div,
[data-testid="stElementContainer"]:has(.tm-card) [data-testid="stMarkdownContainer"] {{
  height: 100%;
}}
/* Sidebar: 14px controls, and the data sources pinned to the bottom, as designed. */
[data-testid="stSidebar"] [data-baseweb="select"] * {{ font-size: 14px; }}
[data-testid="stSidebar"] {{ min-width: 330px !important; max-width: 330px !important; }}
/* Equal 20px margins left and right of the filters in every browser. Streamlit
   reserves the scrollbar's room with scrollbar-gutter, which Safari ignores: with
   classic scrollbars, Safari put the bar on the right only and shifted the filters
   left. Fixed padding, and a hidden bar (it still scrolls), keep them centred. */
[data-testid="stSidebarContent"] {{
  display: flex;
  flex-direction: column;
  box-sizing: border-box;
  padding-left: 20px !important;
  padding-right: 20px !important;
  scrollbar-gutter: auto !important;
  scrollbar-width: none;
}}
[data-testid="stSidebarContent"]::-webkit-scrollbar {{ display: none; }}
[data-testid="stSidebarUserContent"] {{ flex: 1; display: flex; flex-direction: column; }}
[data-testid="stSidebarUserContent"] > div {{ flex: 1; display: flex; flex-direction: column; }}
[data-testid="stSidebarUserContent"] > div > [data-testid="stVerticalBlock"] {{ flex: 1; }}
[data-testid="stSidebarUserContent"] [data-testid="stElementContainer"]:has(.tm-footer) {{
  margin-top: auto;
}}
.tm-footer {{ font-size: 12px; line-height: 1.6; color: {MUTED}; }}
/* Pill switch, as in the design ("Check a price"): a beige track, the chosen option in
   navy. Streamlit draws a segmented control as a group of radio buttons. */
[class*="st-key-{PILL}"] [role="radiogroup"] {{
  display: inline-flex;
  width: auto;
  gap: 2px;
  padding: 3px;
  background: {BEIGE};
  border-radius: 999px;
}}
[class*="st-key-{PILL}"] [role="radio"] {{
  border: 0 !important;
  border-radius: 999px !important;
  background: transparent !important;
  box-shadow: none !important;
  color: {TEXT} !important;
  padding: 8px 18px;
  min-height: 40px;
}}
[class*="st-key-{PILL}"] [role="radio"][aria-checked="true"] {{
  background: {NAVY} !important;
  color: {WHITE} !important;
}}
[class*="st-key-{PILL}"] [role="radio"] p {{
  color: inherit;
  font-size: 14px;
  font-weight: 500;
}}
/* The smaller switch in a panel header ("Total price / Per m²"). */
[class*="st-key-{PILL}"][class*="-small"] [role="radio"] {{ padding: 6px 14px; min-height: 34px; }}
[class*="st-key-{PILL}"][class*="-small"] [role="radio"] p {{ font-size: 13px; }}
/* It sits at the top right of its panel, as designed: the switch is only as wide as
   its options, so an automatic left margin pushes it to the right edge of its column. */
[class*="st-key-{PILL}"][class*="-small"] {{ margin-left: auto; }}
/* Form fields, as in the design: white, a thin warm border, 10px corners, 14px text, and
   no step buttons on the number boxes. */
[class*="st-key-{PANEL}{FORM}"] [data-testid="stSelectbox"] [role="group"],
[class*="st-key-{PANEL}{FORM}"] [data-testid="stNumberInputContainer"] {{
  background: {WHITE} !important;
  border: 1px solid {BORDER} !important;
  border-radius: 10px !important;
}}
[class*="st-key-{PANEL}{FORM}"] [data-testid="stNumberInputContainer"] [data-baseweb="input"],
[class*="st-key-{PANEL}{FORM}"] [data-testid="stNumberInputContainer"] input {{
  background: {WHITE} !important;
  border: 0 !important;
}}
[class*="st-key-{PANEL}{FORM}"] [data-testid="stSelectbox"] [role="group"] *,
[class*="st-key-{PANEL}{FORM}"] input {{ font-size: 14px; }}
[class*="st-key-{PANEL}{FORM}"] [data-testid="stWidgetLabel"] p {{
  font-size: 13px;
  font-weight: 500;
}}
[class*="st-key-{PANEL}{FORM}"] [data-testid="stNumberInputStepDown"],
[class*="st-key-{PANEL}{FORM}"] [data-testid="stNumberInputStepUp"],
[data-testid="stSidebar"] [data-testid="stNumberInputStepDown"],
[data-testid="stSidebar"] [data-testid="stNumberInputStepUp"] {{ display: none; }}
</style>
"""


# The design's own menu icons (24 x 24, 1.8 stroke), copied from the canvas sidebar.
# Streamlit's menu only takes Material icons, so these are painted over its icon spot.
# Keyed by the page's file, not its title, because the title changes with the language.
NAV_ICONS = {
    "app_pages/sold_prices.py": '<path d="M3 20h18"/><path d="M5 16l4-5 4 3 6-7"/>',
    "app_pages/asking_prices.py": (
        '<path d="M3 12V4h8l10 10-8 8L3 12z"/><circle cx="7.5" cy="8.5" r="1.5"/>'
    ),
    "app_pages/asking_vs_sold.py": (
        '<path d="M7 4v16M17 4v16"/><path d="M3 8l4-4 4 4M13 16l4 4 4-4"/>'
    ),
    "app_pages/check_price.py": (
        '<rect x="5" y="3" width="14" height="18" rx="2"/>'
        '<path d="M8 7h8M8 12h2M14 12h2M8 16h2M14 16h2"/>'
    ),
    "app_pages/opportunities.py": '<circle cx="11" cy="11" r="6"/><path d="M20 20l-4.5-4.5"/>',
}


def icon_data_uri(shapes: str) -> str:
    """A stroke icon as an SVG data URI, black on transparent (used as a mask)."""
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        'stroke="black" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
        f"{shapes}</svg>"
    )
    return "data:image/svg+xml," + quote(svg)


def nav_icon_css(page_files: list[str]) -> str:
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
  -webkit-mask: url("{icon_data_uri(NAV_ICONS[page_file])}") center / contain no-repeat;
  mask: url("{icon_data_uri(NAV_ICONS[page_file])}") center / contain no-repeat;
}}"""
        for position, page_file in enumerate(page_files, start=1)
    ]
    return "<style>\n" + "\n".join(rules) + "\n</style>"


# --- Language dropdown -------------------------------------------------------------
# A compact dropdown at the right end of the logo row: the flag and the code ("FR")
# when closed, the flag and each language's own name in the open list.
# The flags are drawn, not emoji: Windows shows flag emoji as two letters ("FR").
# A flag stands for a country, not a language, so a name or code always goes with it.
FLAGS = {
    "fr": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 3 2">'
        '<path fill="#ED2939" d="M0 0h3v2H0z"/><path fill="#fff" d="M0 0h2v2H0z"/>'
        '<path fill="#002395" d="M0 0h1v2H0z"/></svg>'
    ),
    # The Union Jack, cut to the same 3:2 box as the other flags.
    "en": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 60 30" '
        'preserveAspectRatio="xMidYMid slice">'
        '<clipPath id="s"><path d="M0 0v30h60V0z"/></clipPath>'
        '<clipPath id="t"><path d="M30 15h30v15zv15h-30zh-30v-15zv-15h30z"/></clipPath>'
        '<g clip-path="url(#s)"><path d="M0 0v30h60V0z" fill="#012169"/>'
        '<path d="M0 0l60 30m0-30L0 30" stroke="#fff" stroke-width="6"/>'
        '<path d="M0 0l60 30m0-30L0 30" clip-path="url(#t)" stroke="#C8102E" '
        'stroke-width="4"/>'
        '<path d="M30 0v30M0 15h60" stroke="#fff" stroke-width="10"/>'
        '<path d="M30 0v30M0 15h60" stroke="#C8102E" stroke-width="6"/></g></svg>'
    ),
}
# The container of the dropdown (app.py), and the dropdown's hidden label: Streamlit
# names its open list after the label, which is how the list's flags find it.
LANGUAGE_PICKER = "language-picker"
LANGUAGE_PICKER_LABEL = "Language / Langue"


def flag_data_uri(code: str) -> str:
    return "data:image/svg+xml," + quote(FLAGS[code])


_FLAG_BOX = """  content: "";
  width: 20px;
  height: 14px;
  border-radius: 2px;
  box-shadow: 0 0 0 1px rgba(31,27,22,.15);
  pointer-events: none;"""


def language_picker_css(languages: tuple[str, ...], current: str) -> str:
    """Put the dropdown in the logo row, show the current flag and code over its box,
    and a flag before each language in the open list (in list order, as the menu
    icons). The box keeps the language's name as its real text, for screen readers."""
    picker = f".st-key-{LANGUAGE_PICKER}"
    listbox = f'[role="listbox"][aria-label="{LANGUAGE_PICKER_LABEL}"]'
    options = "\n".join(
        f"""{listbox} [role="option"][data-key="{position}"] > div::before {{
  background: url("{flag_data_uri(code)}") center / cover;
}}"""
        for position, code in enumerate(languages)
    )
    return f"""<style>
[data-testid="stSidebarContent"] {{ position: relative; }}
{picker} {{
  position: absolute !important;
  top: 14px;  /* centred on the logo (14px down, 32px high) */
  right: 48px;
  width: 84px !important;
  z-index: 3;
}}
{picker} [role="group"] {{ position: relative; min-height: 32px; height: 32px; }}
{picker} input[role="combobox"] {{
  color: transparent !important;
  caret-color: transparent;
  cursor: pointer;
}}
{picker} [role="group"]::before {{
{_FLAG_BOX}
  position: absolute;
  left: 10px;
  top: 9px;
  background: url("{flag_data_uri(current)}") center / cover;
}}
{picker} [role="group"]::after {{
  content: "{current.upper()}";
  position: absolute;
  left: 36px;
  top: 6px;
  font-size: 14px;
  font-weight: 600;
  color: {TEXT};
  pointer-events: none;
}}
[data-testid="stSelectboxVirtualDropdown"]:has({listbox}) {{ min-width: 150px; }}
{listbox} [role="option"] > div {{ display: flex; align-items: center; gap: 10px; }}
{listbox} [role="option"] > div::before {{
{_FLAG_BOX}
  flex: none;
}}
{options}
</style>"""


def inject_global_css(page_files: list[str], languages: tuple[str, ...], current: str) -> None:
    """Add the shared stylesheet, the menu icons for the pages (in menu order) and the
    language dropdown's look (st.html with only a <style> takes no space)."""
    st.html(GLOBAL_CSS + nav_icon_css(page_files) + language_picker_css(languages, current))


# The container every page runs in (see app.py); its key gives the 22px gaps.
PAGE = "page"


def html(markup: str) -> None:
    """Show a piece of HTML built by the helpers below. Markdown, not st.html: st.html
    cleans out SVG drawings (dot rows, range bars, legend symbols)."""
    st.markdown(markup, unsafe_allow_html=True)


def page_header(title: str, subtitle: str) -> None:
    """The page title with its subtitle just under it, as in the design."""
    st.title(title, anchor=False)
    html(f'<div class="tm-subtitle">{escape(subtitle)}</div>')


def card_html(
    label: str, value: str, sub: str = "", color: str | None = None, small: bool = False
) -> str:
    """A key-figure card: small muted label, big value (optionally coloured, or smaller
    for a long value such as a range), muted sub-line."""
    styles = ([f"color:{color}"] if color else []) + (
        ["font-size:24px", "padding-top:6px"] if small else []
    )
    style = f' style="{";".join(styles)}"' if styles else ""
    sub_line = f'<div class="tm-sub">{escape(sub)}</div>' if sub else ""
    return (
        f'<div class="tm-card"><div class="tm-lbl">{escape(label)}</div>'
        f'<div class="tm-val"{style}>{escape(value)}</div>{sub_line}</div>'
    )


def gap_pill_html(text: str, muted: bool = False) -> str:
    """The grey pill that holds a gap ("+15.2 %"); muted when there is no gap to show."""
    extra = " tm-muted-gap" if muted else ""
    return f'<span class="tm-gap{extra}">{escape(text)}</span>'


def sidebar_footer_html(latest_sale: date, listings_as_of: pd.Timestamp | None) -> str:
    """Where the data comes from, as at the bottom of the design's sidebar."""
    listings = (
        t("frame.footer.no_listings")
        if listings_as_of is None
        else t("frame.footer.listings", date=short_date(listings_as_of))
    )
    sold = t("frame.footer.sold", date=short_date(latest_sale))
    return f'<div class="tm-footer">{escape(sold)}<br>{escape(listings)}</div>'

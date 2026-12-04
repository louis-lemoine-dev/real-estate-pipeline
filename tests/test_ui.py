"""Tests for dashboard/ui.py: the shared look (white panels, cards, pills, footer)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import i18n
import pandas as pd
import ui
from theme import NAVY

LOGO = Path(__file__).resolve().parent.parent / "dashboard" / "static" / "logo.svg"


def test_the_stylesheet_whitens_keyed_panels_and_metric_cards():
    css = ui.GLOBAL_CSS
    panel_rule = css[css.index('[class*="st-key-panel-"], [data-testid="stMetric"] {') :]
    assert "background: #FFFFFF" in panel_rule.split("}")[0]
    note_rule = css[css.index('\n[class*="st-key-note-"] {') :]
    assert f"background: {ui.BEIGE}" in note_rule.split("}")[0]
    assert css.strip().startswith("<style>") and css.strip().endswith("</style>")


def test_the_current_page_in_the_menu_sits_on_white():
    css = ui.GLOBAL_CSS
    selector = '[data-testid="stSidebarNavLink"][aria-current="page"] {'
    rule = css[css.index(selector) :]
    assert "background: #FFFFFF" in rule.split("}")[0]


def test_each_menu_item_gets_the_design_icon_of_its_page_in_menu_order():
    asking, sold = "app_pages/asking_prices.py", "app_pages/sold_prices.py"
    css = ui.nav_icon_css([asking, sold])
    first, second = css.split(":nth-child(")[1:]
    assert first.startswith("1)") and ui.icon_data_uri(ui.NAV_ICONS[asking]) in first
    assert second.startswith("2)") and ui.icon_data_uri(ui.NAV_ICONS[sold]) in second
    assert "font-size: 0 !important" in first  # Streamlit's own glyph is hidden


def test_there_is_a_design_icon_for_every_page_keyed_by_its_file():
    # By file, not title: the titles change with the language.
    assert list(ui.NAV_ICONS) == [
        "app_pages/sold_prices.py",
        "app_pages/asking_prices.py",
        "app_pages/asking_vs_sold.py",
        "app_pages/check_price.py",
        "app_pages/opportunities.py",
    ]


def test_every_language_has_a_flag_and_its_own_name():
    # Adding a language to the dropdown means one flag here and one name in i18n.
    assert set(ui.FLAGS) == set(i18n.LANGUAGES) == set(i18n.LANGUAGE_NAMES)
    assert i18n.LANGUAGE_NAMES == {"fr": "Français", "en": "English"}  # never translated
    for code in i18n.LANGUAGES:
        uri = ui.flag_data_uri(code)
        assert uri.startswith("data:image/svg+xml,%3Csvg") and '"' not in uri


def _rule(css: str, selector: str) -> str:
    return css[css.index(selector + " {") :].split("}")[0]


def test_the_closed_dropdown_shows_the_current_flag_and_code():
    picker = f".st-key-{ui.LANGUAGE_PICKER}"
    for current, other in (("fr", "en"), ("en", "fr")):
        css = ui.language_picker_css(i18n.LANGUAGES, current)
        flag = _rule(css, f'{picker} [role="group"]::before')
        assert ui.flag_data_uri(current) in flag and ui.flag_data_uri(other) not in flag
        assert f'content: "{current.upper()}";' in _rule(css, f'{picker} [role="group"]::after')
    # The name stays the box's real text (for screen readers), only painted transparent.
    assert "\n  color: transparent !important;" in _rule(css, f'{picker} input[role="combobox"]')
    assert "position: absolute" in _rule(css, picker)  # lifted into the logo row


def test_the_open_list_shows_each_flag_in_list_order():
    css = ui.language_picker_css(("en", "fr"), "fr")
    listbox = f'[role="listbox"][aria-label="{ui.LANGUAGE_PICKER_LABEL}"]'
    first = _rule(css, f'{listbox} [role="option"][data-key="0"] > div::before')
    second = _rule(css, f'{listbox} [role="option"][data-key="1"] > div::before')
    assert ui.flag_data_uri("en") in first and ui.flag_data_uri("fr") in second


def test_icon_data_uri_is_an_encoded_stroke_svg():
    uri = ui.icon_data_uri('<path d="M3 20h18"/>')
    assert uri.startswith("data:image/svg+xml,%3Csvg")
    assert '"' not in uri and " " not in uri  # safe inside url("…")


def test_card_has_label_value_and_sub_line():
    card = ui.card_html("Sold median per\u00a0m²", "2,692 €", "2,582 sales · 2025", color=NAVY)
    assert card == (
        '<div class="tm-card"><div class="tm-lbl">Sold median per\u00a0m²</div>'
        f'<div class="tm-val" style="color:{NAVY}">2,692 €</div>'
        '<div class="tm-sub">2,582 sales · 2025</div></div>'
    )


def test_card_without_colour_or_sub_line_and_text_is_escaped():
    card = ui.card_html("A < B", "—")
    assert 'style="' not in card
    assert "tm-sub" not in card
    assert "A &lt; B" in card


def test_a_small_card_value_is_24px_for_a_long_range():
    card = ui.card_html("Typical range (25th–75th pct)", "2,123 – 3,415 €", small=True)
    assert '<div class="tm-val" style="font-size:24px;padding-top:6px">' in card
    assert "font-size:24px" not in ui.card_html("Sales", "2,582")


def test_gap_pill_is_muted_only_when_asked():
    assert ui.gap_pill_html("+15.2 %") == '<span class="tm-gap">+15.2 %</span>'
    assert ui.gap_pill_html("No data", muted=True) == (
        '<span class="tm-gap tm-muted-gap">No data</span>'
    )


def test_footer_names_both_sources_and_their_dates():
    as_of = pd.Timestamp("2026-11-20 21:59", tz="UTC")
    assert isinstance(as_of, pd.Timestamp)
    footer = ui.sidebar_footer_html(date(2025, 12, 31), as_of)
    assert "Sold prices: DVF, resales only, data up to 31 Dec 2025." in footer
    assert "Listings: ParuVendu, as of 20 Nov 2026." in footer
    assert "none recorded yet" in ui.sidebar_footer_html(date(2025, 12, 31), None)


def test_logo_names_the_app():
    svg = LOGO.read_text()
    assert "Toulon Market" in svg
    assert NAVY in svg  # the house icon

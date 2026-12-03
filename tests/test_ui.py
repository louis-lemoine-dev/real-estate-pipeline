"""Tests for dashboard/ui.py: the shared look (white panels, cards, pills, footer)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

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


def test_card_has_label_value_and_sub_line():
    card = ui.card_html("Sold median per m²", "2,692 €", "2,582 sales · 2025", color=NAVY)
    assert card == (
        '<div class="tm-card"><div class="tm-lbl">Sold median per m²</div>'
        f'<div class="tm-val" style="color:{NAVY}">2,692 €</div>'
        '<div class="tm-sub">2,582 sales · 2025</div></div>'
    )


def test_card_without_colour_or_sub_line_and_text_is_escaped():
    card = ui.card_html("A < B", "—")
    assert 'style="' not in card
    assert "tm-sub" not in card
    assert "A &lt; B" in card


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

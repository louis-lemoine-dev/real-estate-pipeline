"""Tests for the dashboard frame (task 4.2.4).

The app must start, offer its five pages, show how fresh the data is, and stay
usable with a plain message when the database cannot be reached. No test touches
a real database: DATABASE_URL is removed, or points at a closed local port.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any, cast

import data_access
import i18n
import pandas as pd
import pytest
import streamlit as st
from sqlalchemy.engine import Engine
from streamlit.testing.v1 import AppTest
from streamlit.testing.v1.element_tree import Html
from ui import LANGUAGE_PICKER_LABEL, sidebar_footer_html

from real_estate_pipeline.analysis.listings import ListingStats
from real_estate_pipeline.analysis.market import ComparableStats

APP = str(Path(__file__).resolve().parent.parent / "dashboard" / "app.py")


def _html(node: Any) -> list[str]:
    """The HTML pieces under a part of the app: st.html blocks, then markdown blocks
    (ui.html writes through markdown, which keeps SVG drawings)."""
    blocks = [item.value for item in node.get("html") if isinstance(item, Html)]
    return blocks + [item.value for item in node.markdown]


TIMEOUT_SECONDS = 30
# A local port nothing listens on: connecting fails at once, as with a paused project.
UNREACHABLE_URL = "postgresql+psycopg://nobody:nothing@127.0.0.1:9/none"

# Every page is built and opens in its own test file (test_sold_prices_page.py,
# test_asking_prices_page.py, test_asking_vs_sold_page.py, test_check_price_page.py,
# test_opportunities_page.py).


def _timestamp(text: str) -> pd.Timestamp:
    # pandas' type hints allow NaT ("not a time") here; these are real times.
    value = pd.Timestamp(text, tz="UTC")
    assert isinstance(value, pd.Timestamp)
    return value


AS_OF = _timestamp("2026-11-20 21:59")

STATUS = data_access.DataStatus(
    latest_sale=date(2025, 12, 31),
    live_listings=143,
    listings_as_of=AS_OF,
)


@pytest.fixture(autouse=True)
def no_database(monkeypatch: pytest.MonkeyPatch):
    # data_access imports common.db, which has already loaded .env, so removing the
    # variable here really leaves the app without a database.
    monkeypatch.delenv("DATABASE_URL", raising=False)
    st.cache_resource.clear()
    st.cache_data.clear()
    yield
    st.cache_resource.clear()
    st.cache_data.clear()


def run_app() -> AppTest:
    return AppTest.from_file(APP, default_timeout=TIMEOUT_SECONDS).run()


# --- The data status -------------------------------------------------------------


def test_read_status_takes_each_figure_from_the_analysis_functions(
    monkeypatch: pytest.MonkeyPatch,
):
    # Distinct values for every field, so taking the wrong one is caught
    # (unmatched differs from live_total, and the date is not the real one).
    stats = ListingStats(by_segment=pd.DataFrame(), live_total=150, unmatched=7, as_of=AS_OF)
    monkeypatch.setattr(data_access, "latest_sale_date", lambda engine: date(2026, 6, 30))
    monkeypatch.setattr(data_access, "listing_stats", lambda engine: stats)
    engine = cast(Engine, None)  # never used: both functions are replaced above
    assert data_access.read_status(engine) == data_access.DataStatus(
        latest_sale=date(2026, 6, 30), live_listings=150, listings_as_of=AS_OF
    )


# --- Loading the status when the database is missing or down ----------------------


def test_load_status_without_database_url_returns_none():
    assert data_access.load_status() is None


def test_load_status_with_unreachable_database_returns_none(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("DATABASE_URL", UNREACHABLE_URL)
    assert data_access.load_status() is None


def test_load_status_returns_what_the_database_gives(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("DATABASE_URL", UNREACHABLE_URL)  # an engine is built, never used
    monkeypatch.setattr(data_access, "read_status", lambda engine: STATUS)
    assert data_access.load_status() == STATUS


# --- The app itself ----------------------------------------------------------------


def test_app_starts_on_sold_prices_and_warns_without_database():
    # Page 1 needs the database, so without one it says so in the main area and
    # stops before its title; the sidebar carries the same message.
    app = run_app()
    assert not app.exception
    assert [warning.value for warning in app.main.warning] == [data_access.unreachable_message()]
    assert not app.title
    assert [warning.value for warning in app.sidebar.warning] == [data_access.unreachable_message()]


def test_app_warns_when_the_database_is_unreachable(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("DATABASE_URL", UNREACHABLE_URL)
    app = run_app()
    assert not app.exception
    assert [warning.value for warning in app.sidebar.warning] == [data_access.unreachable_message()]


def _fake_check_price_readers(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace the three readers of Check a price, so the page runs to the end."""
    monkeypatch.setenv("DATABASE_URL", UNREACHABLE_URL)
    monkeypatch.setattr(data_access, "read_status", lambda engine: STATUS)
    sold = ComparableStats(
        "83137",
        "apartment",
        date(2025, 1, 1),
        date(2025, 12, 31),
        40,
        2500.0,
        2000.0,
        3000.0,
        False,
    )
    monkeypatch.setattr(data_access, "latest_sale", lambda: date(2025, 12, 31))
    monkeypatch.setattr(data_access, "sold_comparables", lambda *args: sold)
    monkeypatch.setattr(
        data_access,
        "asking_stats",
        lambda *args: ListingStats(
            by_segment=pd.DataFrame(), live_total=0, unmatched=0, as_of=None
        ),
    )


def test_app_shows_the_data_sources_when_the_database_answers(monkeypatch: pytest.MonkeyPatch):
    # A page whose readers answer runs to the end, and the footer comes after it,
    # at the foot of the sidebar. Check a price, with its three readers replaced.
    _fake_check_price_readers(monkeypatch)
    app = run_app()
    app.switch_page("app_pages/check_price.py").run()
    assert not app.exception
    assert not app.sidebar.warning
    # Present in the sidebar; its place at the foot comes from the stylesheet (margin-top).
    assert sidebar_footer_html(STATUS.latest_sale, AS_OF) in _html(app.sidebar)


# --- The language dropdown (task 4.2.9a) --------------------------------------------


def test_app_starts_in_english_without_address_or_browser_language():
    # The test runner sends no browser language, so nothing chooses French.
    app = run_app()
    assert not app.exception
    picker = app.selectbox(key="language")
    assert picker.value == "en" and picker.options == ["Français", "English"]
    assert picker.label == LANGUAGE_PICKER_LABEL  # the open list's flags find it by it
    assert app.query_params["lang"] == "en"


def test_lang_in_the_address_opens_the_app_in_french():
    app = AppTest.from_file(APP, default_timeout=TIMEOUT_SECONDS)
    app.query_params["lang"] = "fr"
    app.run()
    assert not app.exception
    assert app.selectbox(key="language").value == "fr"
    assert [warning.value for warning in app.sidebar.warning] == [
        "La base de données est inaccessible pour le moment. Si le projet Supabase est en "
        "pause, réactivez-le dans le tableau de bord Supabase, puis rechargez cette page."
    ]


def test_the_dropdown_changes_the_language_and_the_address_follows():
    app = run_app()
    app.selectbox(key="language").set_value("fr").run()
    assert not app.exception
    assert app.query_params["lang"] == "fr"
    assert app.sidebar.warning[0].value.startswith("La base de données")
    app.selectbox(key="language").set_value("en").run()
    assert app.query_params["lang"] == "en"
    assert app.sidebar.warning[0].value.startswith("The database")


def test_the_language_is_chosen_once_per_visit_then_the_dropdown_rules():
    # The address and the browser only pick the first language of a visit; on later
    # runs the dropdown's own value wins, and the address is set back to match it.
    app = AppTest.from_file(APP, default_timeout=TIMEOUT_SECONDS)
    app.query_params["lang"] = "fr"
    app.run()
    app.query_params["lang"] = "en"
    app.run()
    assert not app.exception
    assert app.selectbox(key="language").value == "fr"
    assert app.query_params["lang"] == "fr"
    assert app.sidebar.warning[0].value.startswith("La base de données")


def test_footer_in_french():
    with i18n.use("fr"):
        footer = sidebar_footer_html(STATUS.latest_sale, AS_OF)
        empty = sidebar_footer_html(STATUS.latest_sale, None)
    assert "Prix de vente : DVF, reventes uniquement, données jusqu&#x27;au 31 déc. 2025." in footer
    assert "Annonces : ParuVendu, au 20 nov. 2026." in footer
    assert "aucune enregistrée pour l&#x27;instant" in empty


def test_a_page_not_yet_translated_shows_in_english_with_a_note_in_french(
    monkeypatch: pytest.MonkeyPatch,
):
    # Until 4.2.9c, Check a price is English only: in French it runs wholly in English
    # (no half-translated mix), the menu and the footer stay French, and a note says so.
    _fake_check_price_readers(monkeypatch)
    app = AppTest.from_file(APP, default_timeout=TIMEOUT_SECONDS)
    app.query_params["lang"] = "fr"
    app.run()
    with i18n.use("fr"):  # the runner words page 1's French choices in the test's thread
        app.switch_page("app_pages/check_price.py").run()
    assert not app.exception
    assert app.title[0].value == "Check a price"
    assert app.selectbox(key="check_segment").options == ["Apartment", "House"]
    assert [caption.value for caption in app.sidebar.caption] == [
        "Cette page n'est pas encore traduite : elle s'affiche en anglais."
    ]
    assert any("données jusqu&#x27;au 31 déc. 2025" in block for block in _html(app.sidebar))


def test_no_note_on_a_translated_page_or_in_english(monkeypatch: pytest.MonkeyPatch):
    notes = set(i18n.TEXTS["frame.not_translated"])  # the note in either language
    _fake_check_price_readers(monkeypatch)
    app = run_app()
    app.switch_page("app_pages/check_price.py").run()
    assert not notes & {caption.value for caption in app.sidebar.caption}
    french = AppTest.from_file(APP, default_timeout=TIMEOUT_SECONDS)
    french.query_params["lang"] = "fr"
    french.run()  # page 1, translated; it stops early here (no database), but runs in French
    assert not notes & {caption.value for caption in french.sidebar.caption}

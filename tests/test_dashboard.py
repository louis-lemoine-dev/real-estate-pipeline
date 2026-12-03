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
import pandas as pd
import pytest
import streamlit as st
from sqlalchemy.engine import Engine
from streamlit.testing.v1 import AppTest
from streamlit.testing.v1.element_tree import Html
from ui import sidebar_footer_html

from real_estate_pipeline.analysis.listings import ListingStats

APP = str(Path(__file__).resolve().parent.parent / "dashboard" / "app.py")


def _html(node: Any) -> list[str]:
    """The HTML pieces under a part of the app: st.html blocks, then markdown blocks
    (ui.html writes through markdown, which keeps SVG drawings)."""
    blocks = [item.value for item in node.get("html") if isinstance(item, Html)]
    return blocks + [item.value for item in node.markdown]


TIMEOUT_SECONDS = 30
# A local port nothing listens on: connecting fails at once, as with a paused project.
UNREACHABLE_URL = "postgresql+psycopg://nobody:nothing@127.0.0.1:9/none"

# The placeholder pages. Page 1 (sold prices) is built and has its own tests in
# test_sold_prices_page.py.
VIEWS = [
    ("app_pages/check_price.py", "Check a price"),
    ("app_pages/opportunities.py", "Opportunities"),
]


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
    assert [warning.value for warning in app.main.warning] == [
        data_access.DATABASE_UNREACHABLE_MESSAGE
    ]
    assert not app.title
    assert [warning.value for warning in app.sidebar.warning] == [
        data_access.DATABASE_UNREACHABLE_MESSAGE
    ]


def test_app_warns_when_the_database_is_unreachable(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("DATABASE_URL", UNREACHABLE_URL)
    app = run_app()
    assert not app.exception
    assert [warning.value for warning in app.sidebar.warning] == [
        data_access.DATABASE_UNREACHABLE_MESSAGE
    ]


def test_app_shows_the_data_sources_when_the_database_answers(monkeypatch: pytest.MonkeyPatch):
    # A placeholder page: it reads nothing, so it runs to the end and the footer
    # comes after it, at the foot of the sidebar.
    monkeypatch.setenv("DATABASE_URL", UNREACHABLE_URL)
    monkeypatch.setattr(data_access, "read_status", lambda engine: STATUS)
    app = run_app()
    app.switch_page("app_pages/check_price.py").run()
    assert not app.exception
    assert not app.sidebar.warning
    assert _html(app.sidebar)[-1] == sidebar_footer_html(STATUS.latest_sale, AS_OF)


@pytest.mark.parametrize(("view", "title"), VIEWS)
def test_each_page_opens(view: str, title: str):
    app = run_app()
    app.switch_page(view).run()
    assert not app.exception
    assert app.title[0].value == title

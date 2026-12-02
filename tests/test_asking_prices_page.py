"""Tests for page 2, asking prices (task 4.2.5b).

The helpers (dashboard/asking_view.py) are tested as plain functions. The page is
run with Streamlit's headless tester, with the data readers replaced by fakes
built through the real analysis functions, so no test touches a database.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import asking_view as view
import data_access
import pandas as pd
import pytest
import streamlit as st
from sqlalchemy.exc import OperationalError
from streamlit.testing.v1 import AppTest
from theme import TERRACOTTA

from real_estate_pipeline.analysis.listings import (
    ListingStats,
    match_listings,
    summarize_listing_months,
    summarize_listings,
)

APP = str(Path(__file__).resolve().parent.parent / "dashboard" / "app.py")
PAGE = "app_pages/asking_prices.py"
UNREACHABLE_URL = "postgresql+psycopg://nobody:nothing@127.0.0.1:9/none"
TOULON = "83137"
LE_REVEST = "83103"


def _timestamp(text: str, tz: str | None = "UTC") -> pd.Timestamp:
    # pandas' type hints allow NaT ("not a time") here; these are real times.
    value = pd.Timestamp(text, tz=tz)
    assert isinstance(value, pd.Timestamp)
    return value


AS_OF = _timestamp("2026-11-20 21:59")


def _listings(*rows: dict) -> pd.DataFrame:
    """Stored-listing rows with neutral defaults: a 50 m2 Toulon apartment seen on 20 Nov."""
    defaults = {
        "property_type": "Appartement",
        "location": "Toulon (83)",
        "surface_m2": Decimal("50"),
        "price": 150000,
        "rooms": 3,
        "dpe": "C",
        "first_seen_at": pd.Timestamp("2026-11-20 21:57", tz="UTC"),
        "last_seen_at": AS_OF,
    }
    return pd.DataFrame([{"id": f"L{i}", **defaults, **row} for i, row in enumerate(rows, start=1)])


def _no_events() -> pd.DataFrame:
    return pd.DataFrame({"listing_id": [], "delta_eur": [], "detected_at": [], "old_price": []})


def _stats(
    listings: pd.DataFrame,
    events: pd.DataFrame | None = None,
    unmatched: int = 0,
    filtered_out: int = 0,
) -> ListingStats:
    events = _no_events() if events is None else events
    table = summarize_listings(match_listings(listings), events)
    return ListingStats(
        by_segment=table,
        live_total=len(listings) + unmatched + filtered_out,
        unmatched=unmatched,
        as_of=AS_OF,
        filtered_out=filtered_out,
    )


# 40 Toulon apartments (one without a surface) and one Le Revest house.
SAMPLE = _listings(
    *[{"price": 100000 + 1000 * i} for i in range(39)],
    {"surface_m2": None},
    {
        "property_type": "Maison",
        "location": "Le Revest-les-Eaux (83)",
        "price": 480000,
        "surface_m2": Decimal("100"),
    },
)


# --- helpers ---


def test_room_labels_run_from_t1_to_t5_plus():
    assert view.ROOM_LABELS == {1: "T1", 2: "T2", 3: "T3", 4: "T4", 5: "T5+"}
    assert view.DPE_OPTIONS == ["A", "B", "C", "D", "E", "F", "G"]


def test_segment_figures_read_the_row_of_the_commune_and_type():
    figures = view.segment_figures(_stats(SAMPLE), TOULON, "apartment")

    assert figures is not None
    assert (figures.live_count, figures.with_surface_count) == (40, 39)
    assert figures.median == 2380.0  # 119,000 / 50
    assert (figures.q25, figures.q75) == (2190.0, 2570.0)
    assert figures.low_sample is False


def test_segment_figures_is_none_without_a_listing():
    assert view.segment_figures(_stats(SAMPLE), TOULON, "house") is None
    assert view.segment_figures(_stats(SAMPLE.iloc[0:0]), TOULON, "apartment") is None


def test_segment_figures_of_a_group_with_no_surface_have_no_median():
    figures = view.segment_figures(_stats(_listings({"surface_m2": None})), TOULON, "apartment")

    assert figures is not None
    assert (figures.median, figures.q25, figures.q75) == (None, None, None)
    assert figures.low_sample is True


def test_filter_summary():
    assert view.filter_summary((), ()) is None
    assert view.filter_summary((5, 2), ()) == "Rooms T2, T5+"
    assert view.filter_summary((), ("D", "C")) == "DPE C, D"
    assert view.filter_summary((3,), ("C",)) == "Rooms T3 · DPE C"


def test_not_counted_lines_name_each_kind_of_left_out_listing():
    stats = _stats(SAMPLE, unmatched=3, filtered_out=5)
    shown = [view.segment_figures(stats, TOULON, "apartment")]

    lines = view.not_counted_lines(stats, [card for card in shown if card])

    assert lines[0].startswith("3 live listings of other types")
    assert lines[1].startswith("1 listing shown above has no surface")
    assert lines[2].startswith("5 listings left out by the rooms or DPE filters")
    assert lines[3].startswith("Listings marked gone")


def test_not_counted_lines_skip_what_is_zero():
    stats = _stats(_listings({}))
    figures = view.segment_figures(stats, TOULON, "apartment")
    assert figures is not None

    assert view.not_counted_lines(stats, [figures]) == [
        "Listings marked gone (not seen in two runs): left out, never shown as sold."
    ]


def test_price_drop_text_with_and_without_drops():
    listings = _listings({}, {}, {})
    none = view.segment_figures(_stats(listings), TOULON, "apartment")
    events = pd.DataFrame({"listing_id": ["L1", "L1", "L2"], "delta_eur": [-5000, -2000, -1000]})
    some = view.segment_figures(_stats(listings, events), TOULON, "apartment")
    assert none is not None and some is not None

    assert view.price_drop_text([none]).startswith("No price drop recorded yet")
    assert view.price_drop_text([some]) == "2 listings have lowered their price (3 drops in all)."


def _history(listings: pd.DataFrame) -> pd.DataFrame:
    return summarize_listing_months(listings, _no_events())


def test_has_median():
    assert view.has_median(_history(SAMPLE))
    assert not view.has_median(_history(_listings({"surface_m2": None})))
    assert not view.has_median(_history(SAMPLE.iloc[0:0]))


def test_listings_word_is_singular_for_one():
    assert view.listings_word(1) == "1 listing"
    assert view.listings_word(0) == "0 listings"
    assert view.listings_word(3, "live") == "3 live listings"
    assert view.listings_word(1, "live") == "1 live listing"


def test_price_drop_text_for_a_single_drop():
    listings = _listings({})
    events = pd.DataFrame({"listing_id": ["L1"], "delta_eur": [-5000]})
    figures = view.segment_figures(_stats(listings, events), TOULON, "apartment")
    assert figures is not None

    assert view.price_drop_text([figures]) == "1 listing has lowered its price (1 drop in all)."


def test_month_label():
    assert view.month_label(_timestamp("2026-11-01", tz=None)) == "Nov 2026"


def test_range_chart_is_a_terracotta_bar_with_a_square_at_the_median():
    figures = view.segment_figures(_stats(SAMPLE), TOULON, "apartment")
    assert figures is not None

    bar, median = view.range_chart(figures).to_dict()["layer"]

    assert bar["mark"]["type"] == "bar" and bar["mark"]["color"] == TERRACOTTA
    assert (bar["encoding"]["x"]["field"], bar["encoding"]["x2"]["field"]) == ("q25", "q75")
    assert median["mark"]["type"] == "square" and median["mark"]["color"] == TERRACOTTA
    assert median["encoding"]["x"]["field"] == "median"


def test_month_charts_are_terracotta_and_low_sample_months_are_hollow_squares():
    history = _history(SAMPLE.iloc[:5])  # 5 apartments: a low-sample month

    count = view.listings_count_chart(history).to_dict()
    layers = view.median_month_chart(history).to_dict()["layer"]

    assert count["mark"]["type"] == "bar" and count["mark"]["color"] == TERRACOTTA
    assert count["encoding"]["y"]["field"] == "listing_count"
    assert [layer["mark"]["type"] for layer in layers] == [
        "area",
        "rule",
        "line",
        "square",
        "point",
    ]
    assert all(layer["mark"]["color"] == TERRACOTTA for layer in layers)
    hollow = layers[4]
    assert hollow["mark"]["filled"] is False and hollow["mark"]["shape"] == "square"
    assert hollow["transform"] == [{"filter": "datum.low_sample"}]
    assert layers[3]["transform"] == [{"filter": "!datum.low_sample"}]


# --- The page ----------------------------------------------------------------------


@pytest.fixture
def fake_data(monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, list[Any]]]:
    """Replace every reader the page uses; record the arguments each one gets."""
    calls: dict[str, list[Any]] = {"stats": [], "history": []}
    st.cache_resource.clear()
    st.cache_data.clear()
    monkeypatch.setenv("DATABASE_URL", UNREACHABLE_URL)  # an engine is built, never used
    monkeypatch.setattr(
        data_access,
        "read_status",
        lambda engine: data_access.DataStatus(date(2025, 12, 31), 143, AS_OF),
    )

    def stats(rooms: tuple[int, ...], dpe: tuple[str, ...]) -> ListingStats:
        calls["stats"].append((rooms, dpe))
        return _stats(SAMPLE, unmatched=3, filtered_out=2 if rooms or dpe else 0)

    def history(
        commune: str, segment: str, rooms: tuple[int, ...], dpe: tuple[str, ...]
    ) -> pd.DataFrame:
        calls["history"].append((commune, segment, rooms, dpe))
        matched = match_listings(SAMPLE)
        chosen = matched.loc[(matched["commune_code"] == commune) & (matched["segment"] == segment)]
        return summarize_listing_months(chosen, _no_events())

    monkeypatch.setattr(data_access, "asking_stats", stats)
    monkeypatch.setattr(data_access, "asking_history", history)
    yield calls
    st.cache_resource.clear()
    st.cache_data.clear()


def run_page() -> AppTest:
    app = AppTest.from_file(APP, default_timeout=30).run()
    app.switch_page(PAGE).run()
    return app


def _markdown(app: AppTest) -> list[str]:
    return [item.value for item in app.main.markdown]


def _captions(app: AppTest) -> list[str]:
    return [item.value for item in app.main.caption]


def test_page_opens_on_toulon_with_the_banner_and_the_apartment_card(fake_data):
    app = run_page()

    assert not app.exception
    assert app.title[0].value == "Asking prices · Toulon"
    assert any("as of 20 Nov 2026" in caption for caption in _captions(app))
    assert any("drop out of view without being sold" in w.value for w in app.main.warning)
    assert any("2,380 €" in text and TERRACOTTA in text for text in _markdown(app))
    assert "No live houses listed in Toulon yet." in _captions(app)
    assert any("Collecting since Nov 2026" in caption for caption in _captions(app))
    assert fake_data["stats"] == [((), ())]
    assert fake_data["history"] == [(TOULON, "apartment", (), ())]


def test_the_area_filter_is_shown_but_disabled(fake_data):
    app = run_page()

    area = app.selectbox(key="asking_area")
    assert area.disabled
    assert area.value == "Not available yet"


def test_the_filters_reach_the_readers(fake_data):
    app = run_page()
    app.selectbox(key="asking_commune").set_value(LE_REVEST)
    app.button_group(key="asking_segment").set_value("house")
    app.button_group(key="asking_rooms").set_value([5, 3])
    app.button_group(key="asking_dpe").set_value(["D", "C"])
    app.run()

    assert not app.exception
    assert app.title[0].value == "Asking prices · Le Revest-les-Eaux"
    assert fake_data["stats"][-1] == ((3, 5), ("C", "D"))
    assert fake_data["history"][-1] == (LE_REVEST, "house", (3, 5), ("C", "D"))
    assert any("Filtered: Rooms T3, T5+ · DPE C, D." in caption for caption in _captions(app))
    assert any("2 listings left out by the rooms or DPE filters" in text for text in _markdown(app))


def test_low_sample_badge_on_a_thin_group(fake_data):
    app = run_page()
    app.selectbox(key="asking_commune").set_value(LE_REVEST)
    app.run()

    badges = [text for text in _markdown(app) if "Low sample" in text]
    assert badges and "Low sample (1 listing)" in badges[0]
    assert "No live apartments listed in Le Revest-les-Eaux yet." in _captions(app)


def test_no_low_sample_badge_on_toulon_apartments(fake_data):
    app = run_page()

    assert not [text for text in _markdown(app) if "Low sample" in text]


def test_price_drops_and_what_is_not_counted_are_shown(fake_data):
    app = run_page()

    texts = _markdown(app)
    assert any(text.startswith("No price drop recorded yet") for text in texts)
    assert any("3 live listings of other types" in text for text in texts)


def test_a_commune_without_listings_says_so_everywhere(fake_data):
    app = run_page()
    app.selectbox(key="asking_commune").set_value("83034")  # Carqueiranne
    app.run()

    assert not app.exception
    captions = _captions(app)
    assert "No live apartments listed in Carqueiranne yet." in captions
    assert "No live houses listed in Carqueiranne yet." in captions
    assert any("No listing seen yet for this commune and type." in c for c in captions)


def test_page_says_so_and_stops_when_the_database_is_down(fake_data, monkeypatch):
    def failing(*args: Any) -> ListingStats:
        raise OperationalError("SELECT 1", None, Exception("connection refused"))

    monkeypatch.setattr(data_access, "asking_stats", failing)

    app = run_page()

    assert not app.exception
    assert data_access.DATABASE_UNREACHABLE_MESSAGE in [w.value for w in app.main.warning]
    assert not app.title  # nothing below the failed read is drawn


# --- The two readers pass every filter through to the analysis functions ---


def test_the_readers_pass_the_filters_to_the_analysis_functions(monkeypatch: pytest.MonkeyPatch):
    """Every page test replaces the readers, so this checks the readers themselves."""
    calls: list[Any] = []
    st.cache_data.clear()
    monkeypatch.setattr(data_access, "shared_engine", lambda: "engine")

    def fake_stats(engine: Any, **kwargs: Any) -> ListingStats:
        calls.append(("stats", engine, kwargs))
        return _stats(SAMPLE)

    def fake_history(engine: Any, commune: str, segment: str, **kwargs: Any) -> pd.DataFrame:
        calls.append(("history", engine, commune, segment, kwargs))
        return _history(SAMPLE)

    monkeypatch.setattr(data_access, "listing_stats", fake_stats)
    monkeypatch.setattr(data_access, "listing_history", fake_history)

    data_access.asking_stats((3, 5), ("C",))
    data_access.asking_history(LE_REVEST, "house", (2,), ("A", "B"))
    st.cache_data.clear()

    assert calls == [
        ("stats", "engine", {"rooms": (3, 5), "dpe": ("C",)}),
        ("history", "engine", LE_REVEST, "house", {"rooms": (2,), "dpe": ("A", "B")}),
    ]

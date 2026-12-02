"""Tests for page 3, asking versus sold (task 4.2.5c).

The helpers (dashboard/compare_view.py) are tested as plain functions. The page
is run with Streamlit's headless tester, with the data readers replaced by fakes
built through the real analysis functions, so no test touches a database.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import compare_view as view
import data_access
import pandas as pd
import pytest
import streamlit as st
from sqlalchemy.exc import OperationalError
from streamlit.testing.v1 import AppTest
from theme import BORDER, NAVY, TERRACOTTA

from real_estate_pipeline.analysis.comparison import (
    AskingVsSold,
    asking_vs_sold,
    monthly_asking_vs_sold,
)
from real_estate_pipeline.analysis.listings import (
    ListingStats,
    match_listings,
    summarize_listing_months,
    summarize_listings,
)
from real_estate_pipeline.analysis.market import (
    ComparableStats,
    _sales_frame,
    median_price_per_m2_by_period,
    summarize_comparables,
)

APP = str(Path(__file__).resolve().parent.parent / "dashboard" / "app.py")
PAGE = "app_pages/asking_vs_sold.py"
UNREACHABLE_URL = "postgresql+psycopg://nobody:nothing@127.0.0.1:9/none"
TOULON = "83137"
LE_REVEST = "83103"
CARQUEIRANNE = "83034"
LATEST = date(2025, 12, 31)


def _timestamp(text: str, tz: str | None = "UTC") -> pd.Timestamp:
    # pandas' type hints allow NaT ("not a time") here; these are real times.
    value = pd.Timestamp(text, tz=tz)
    assert isinstance(value, pd.Timestamp)
    return value


AS_OF = _timestamp("2026-11-20 21:59")


def _sales(*pairs: tuple[date, float]) -> pd.DataFrame:
    rows = [
        {"id_mutation": i, "date": d, "price": ppm2 * 100.0, "surface_bati": 100.0}
        for i, (d, ppm2) in enumerate(pairs, start=1)
    ]
    return _sales_frame(rows)


def _sold(commune: str, segment: str, months: int, count: int, ppm2: float) -> ComparableStats:
    start = (
        date(2025, 1, 1) if months == 12 else date(2024, 1, 1) if months == 24 else date(2025, 7, 1)
    )
    sales = _sales(*[(date(2025, 9, 1), ppm2)] * count)
    return summarize_comparables(sales, commune, segment, start, LATEST)


def _listings(*rows: dict) -> pd.DataFrame:
    defaults = {
        "property_type": "Appartement",
        "location": "Toulon (83)",
        "surface_m2": Decimal("50"),
        "price": 150000,  # 3,000 per m2
        "first_seen_at": _timestamp("2026-11-20 21:57"),
        "last_seen_at": AS_OF,
    }
    return pd.DataFrame([{"id": f"L{i}", **defaults, **row} for i, row in enumerate(rows, start=1)])


def _no_events() -> pd.DataFrame:
    return pd.DataFrame({"listing_id": [], "delta_eur": [], "detected_at": [], "old_price": []})


# 35 Toulon apartments at 3,000/m2, and one Le Revest house at 4,800/m2.
SAMPLE = _listings(
    *[{} for _ in range(35)],
    {
        "property_type": "Maison",
        "location": "Le Revest-les-Eaux (83)",
        "price": 480000,
        "surface_m2": Decimal("100"),
    },
)


def _asking(listings: pd.DataFrame = SAMPLE) -> ListingStats:
    table = summarize_listings(match_listings(listings), _no_events())
    return ListingStats(by_segment=table, live_total=len(listings), unmatched=0, as_of=AS_OF)


def _pair(
    sold_count: int = 40, listings: pd.DataFrame = SAMPLE, segment="apartment", commune=TOULON
) -> AskingVsSold:
    return asking_vs_sold(_sold(commune, segment, 12, sold_count, 2500.0), _asking(listings))


# --- helpers ---


def test_gap_and_months_labels():
    assert view.gap_label(_pair()) == "+20.0 %"
    assert view.gap_label(_pair(commune=CARQUEIRANNE)) == "—"
    assert view.months_label(11) == "11 months"
    assert view.months_label(1) == "1 month"
    assert view.months_label(None) == "—"


def test_low_sample_text_names_both_counts():
    assert view.low_sample_text(_pair(sold_count=27)) == "Low sample (27 sales, 35 listings)"
    revest = _pair(sold_count=1, segment="house", commune=LE_REVEST)
    assert view.low_sample_text(revest) == "Low sample (1 sale, 1 listing)"


def test_type_table_has_one_row_per_type_with_a_note_for_each_case():
    no_surface = _listings({"surface_m2": None})
    pairs = [
        _pair(),  # both sides, enough of each
        _pair(sold_count=10),  # low sample
        _pair(commune=CARQUEIRANNE),  # no listing
        _pair(sold_count=0),  # no sale in the window
        _pair(listings=no_surface),  # listings with no surface
    ]

    table = view.type_table(pairs)

    assert list(table.columns) == [
        "Type",
        "Sold €/m²",
        "Asking €/m²",
        "Asking above sold",
        "Sales",
        "Listings",
        "Note",
    ]
    first = table.iloc[0]
    assert (first["Sold €/m²"], first["Asking €/m²"], first["Asking above sold"]) == (
        "2,500 €",
        "3,000 €",
        "+20.0 %",
    )
    assert table["Note"].tolist() == [
        "",
        "Low sample",
        "No asking prices yet",
        "No sale in the window",
        "No surface on the listings",
    ]


def test_dot_frame_leaves_out_missing_medians():
    frame = view.dot_frame([_pair(), _pair(commune=CARQUEIRANNE, segment="house")])

    assert list(zip(frame["type"], frame["side"], frame["median"], strict=True)) == [
        ("Apartment", "Sold", 2500.0),
        ("Apartment", "Asking", 3000.0),
        ("House", "Sold", 2500.0),
    ]


def test_dot_chart_draws_sold_as_navy_circles_and_asking_as_terracotta_squares():
    link, sold, asking = view.dot_chart([_pair()]).to_dict()["layer"]

    assert link["mark"]["color"] == BORDER
    assert (sold["mark"]["type"], sold["mark"]["color"]) == ("circle", NAVY)
    assert sold["transform"] == [{"filter": "datum.side == 'Sold'"}]
    assert (asking["mark"]["type"], asking["mark"]["color"]) == ("square", TERRACOTTA)
    assert asking["transform"] == [{"filter": "datum.side == 'Asking'"}]


def _sold_months(*pairs: tuple[date, float]) -> pd.DataFrame:
    return median_price_per_m2_by_period(_sales(*pairs), "month")


def _asking_months(listings: pd.DataFrame = SAMPLE.iloc[:35]) -> pd.DataFrame:
    return summarize_listing_months(listings, _no_events())


def test_window_months_cut_the_trend_to_the_window():
    trend = _sold_months((date(2024, 12, 5), 2000.0), (date(2025, 1, 5), 2500.0))

    cut = view.window_months(trend, date(2025, 1, 1))

    assert [m.strftime("%Y-%m") for m in cut["period_start"]] == ["2025-01"]


def _months() -> pd.DataFrame:
    """Sold in Oct and Dec 2025 (Nov empty), asking in Feb 2026."""
    sold = _sold_months((date(2025, 10, 5), 2500.0), (date(2025, 12, 5), 2600.0))
    asking = _asking_months(
        _listings(
            {"first_seen_at": _timestamp("2026-02-10"), "last_seen_at": _timestamp("2026-02-11")}
        )
    )
    return monthly_asking_vs_sold(sold, asking)


def test_empty_months_are_the_months_with_neither_side_with_their_end():
    empty = view.empty_months(_months())

    assert [m.strftime("%Y-%m") for m in empty["month_start"]] == ["2025-11", "2026-01"]
    assert [m.strftime("%Y-%m-%d") for m in empty["month_end"]] == ["2025-12-01", "2026-02-01"]


def test_has_any_month_and_months_with_both():
    months = _months()

    assert view.has_any_month(months)
    assert view.months_with_both(months) == 0
    assert not view.has_any_month(months.iloc[0:0])
    both = monthly_asking_vs_sold(_sold_months((date(2026, 11, 5), 2500.0)), _asking_months())
    assert view.months_with_both(both) == 1


def test_monthly_chart_layers_and_colours():
    shaded, sold_line, sold_points, asking_points = view.monthly_chart(_months()).to_dict()["layer"]

    assert (shaded["mark"]["type"], shaded["mark"]["color"]) == ("rect", BORDER)
    assert shaded["encoding"]["x2"]["field"] == "month_end"
    assert (sold_line["mark"]["type"], sold_line["mark"]["color"]) == ("line", NAVY)
    assert (sold_points["mark"]["type"], sold_points["mark"]["color"]) == ("circle", NAVY)
    assert (asking_points["mark"]["type"], asking_points["mark"]["color"]) == ("square", TERRACOTTA)


def test_the_margin_panel_never_calls_the_gap_a_margin_it_can_take():
    text = " ".join(view.NOT_A_MARGIN)
    assert "cannot be matched" in text
    assert "December 2025" in text and "November 2026" in text


# --- The page ----------------------------------------------------------------------


@pytest.fixture
def fake_data(monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, list[Any]]]:
    """Replace every reader the page uses; record the arguments each one gets."""
    calls: dict[str, list[Any]] = {"comparables": [], "trend": [], "stats": [], "history": []}
    st.cache_resource.clear()
    st.cache_data.clear()
    monkeypatch.setenv("DATABASE_URL", UNREACHABLE_URL)  # an engine is built, never used
    monkeypatch.setattr(
        data_access, "read_status", lambda engine: data_access.DataStatus(LATEST, 36, AS_OF)
    )
    monkeypatch.setattr(data_access, "latest_sale", lambda: LATEST)

    def comparables(commune: str, segment: str, months: int, as_of: date) -> ComparableStats:
        calls["comparables"].append((commune, segment, months, as_of))
        count = 12 if commune == LE_REVEST else 2582
        return _sold(commune, segment, months, count, 2500.0)

    def trend(commune: str, segment: str, period: str, start: int, end: int) -> pd.DataFrame:
        calls["trend"].append((commune, segment, period, start, end))
        return _sold_months((date(2024, 12, 5), 2400.0), (date(2025, 11, 5), 2500.0))

    def stats(rooms: tuple[int, ...], dpe: tuple[str, ...]) -> ListingStats:
        calls["stats"].append((rooms, dpe))
        return _asking()

    def history(
        commune: str, segment: str, rooms: tuple[int, ...], dpe: tuple[str, ...]
    ) -> pd.DataFrame:
        calls["history"].append((commune, segment, rooms, dpe))
        matched = match_listings(SAMPLE)
        chosen = matched.loc[(matched["commune_code"] == commune) & (matched["segment"] == segment)]
        return summarize_listing_months(chosen, _no_events())

    monkeypatch.setattr(data_access, "sold_comparables", comparables)
    monkeypatch.setattr(data_access, "sold_trend", trend)
    monkeypatch.setattr(data_access, "asking_stats", stats)
    monkeypatch.setattr(data_access, "asking_history", history)
    yield calls
    st.cache_resource.clear()
    st.cache_data.clear()


def run_page() -> AppTest:
    app = AppTest.from_file(APP, default_timeout=30).run()
    app.switch_page(PAGE).run()
    return app


def _metrics(app: AppTest) -> dict[str, str]:
    return {metric.label: metric.value for metric in app.metric}


def _captions(app: AppTest) -> list[str]:
    return [item.value for item in app.main.caption]


def _badges(app: AppTest) -> list[str]:
    return [item.value for item in app.main.markdown if "Low sample" in item.value]


def test_page_opens_on_toulon_apartments_with_the_four_cards(fake_data):
    app = run_page()

    assert not app.exception
    assert app.title[0].value == "Asking versus sold · Toulon apartments"
    assert _metrics(app) == {
        "Asking above sold": "+20.0 %",
        "Median asking price": "3,000 €",
        "Median sold price": "2,500 €",
        "Time between the data sets": "11 months",
    }
    assert any("drop out of view without being sold" in w.value for w in app.main.warning)
    assert any("1 Jan 2025 to 31 Dec 2025" in c for c in _captions(app))
    assert not _badges(app)
    assert any("No month has both figures yet" in c for c in _captions(app))
    assert any("sold data ends on 31 Dec 2025" in c for c in _captions(app))
    assert any("cannot be matched" in m.value for m in app.main.markdown)


def test_both_types_are_read_and_the_readers_get_the_filters(fake_data):
    app = run_page()
    app.selectbox(key="cmp_commune").set_value(LE_REVEST)
    app.button_group(key="cmp_segment").set_value("house")
    app.button_group(key="cmp_window").set_value(24)
    app.run()

    assert not app.exception
    assert app.title[0].value == "Asking versus sold · Le Revest-les-Eaux houses"
    assert fake_data["comparables"][-2:] == [
        (LE_REVEST, "apartment", 24, LATEST),
        (LE_REVEST, "house", 24, LATEST),
    ]
    assert fake_data["trend"][-1] == (LE_REVEST, "house", "month", 2024, 2025)
    assert fake_data["history"][-1] == (LE_REVEST, "house", (), ())
    assert fake_data["stats"][-1] == ((), ())


def test_a_thin_side_shows_the_low_sample_badge(fake_data):
    app = run_page()
    app.selectbox(key="cmp_commune").set_value(LE_REVEST)
    app.button_group(key="cmp_segment").set_value("house")
    app.run()

    assert _badges(app) and "Low sample (12 sales, 1 listing)" in _badges(app)[0]
    assert _metrics(app)["Asking above sold"] == "+92.0 %"  # 4,800 against 2,500


def test_a_commune_without_listings_shows_no_gap(fake_data):
    app = run_page()
    app.selectbox(key="cmp_commune").set_value(CARQUEIRANNE)
    app.run()

    assert not app.exception
    assert _metrics(app)["Asking above sold"] == "—"
    assert _metrics(app)["Median asking price"] == "—"
    assert _metrics(app)["Time between the data sets"] == "—"
    assert "No asking prices for Carqueiranne apartments yet, so there is no gap to show." in (
        _captions(app)
    )
    assert not _badges(app)


def test_page_says_so_and_stops_when_the_database_is_down(fake_data, monkeypatch):
    def failing(*args: Any) -> ListingStats:
        raise OperationalError("SELECT 1", None, Exception("connection refused"))

    monkeypatch.setattr(data_access, "asking_stats", failing)

    app = run_page()

    assert not app.exception
    assert data_access.DATABASE_UNREACHABLE_MESSAGE in [w.value for w in app.main.warning]
    assert not app.title

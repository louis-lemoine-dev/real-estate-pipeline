"""Tests for page 1, sold prices (task 4.2.5a).

The helpers (dashboard/sold_view.py) are tested as plain functions. The page is
run with Streamlit's headless tester, with the data readers replaced by fakes
built through the real analysis functions, so no test touches a database.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import data_access
import pandas as pd
import pytest
import sold_view as view
import streamlit as st
from sqlalchemy.exc import OperationalError
from streamlit.testing.v1 import AppTest
from theme import GREY_BAR, NAVY

from real_estate_pipeline.analysis.market import (
    COMPARISON_COLUMNS,
    ComparableStats,
    _sales_frame,
    median_price_per_m2_by_period,
)

APP = str(Path(__file__).resolve().parent.parent / "dashboard" / "app.py")
UNREACHABLE_URL = "postgresql+psycopg://nobody:nothing@127.0.0.1:9/none"
TOULON = "83137"
HYERES = "83069"
SAINT_MANDRIER = "83153"
LATEST = date(2025, 12, 31)


def _trend(*sales: tuple[date, float], period: str = "year") -> pd.DataFrame:
    """A trend built by the real functions, from (date, price per m2) pairs on 100 m2."""
    rows = [
        {"id_mutation": i, "date": d, "price": ppm2 * 100.0, "surface_bati": 100.0}
        for i, (d, ppm2) in enumerate(sales, start=1)
    ]
    return median_price_per_m2_by_period(_sales_frame(rows), period)


def _timestamp(text: str) -> pd.Timestamp:
    # pandas' type hints allow NaT ("not a time") here; these are real times.
    value = pd.Timestamp(text)
    assert isinstance(value, pd.Timestamp)
    return value


def _stats(count: int, median: float | None = 2692.0) -> ComparableStats:
    return ComparableStats(
        commune_code=TOULON,
        segment="apartment",
        window_start=date(2025, 1, 1),
        window_end=LATEST,
        sale_count=count,
        median_price_per_m2=median if count else None,
        q25_price_per_m2=2123.0 if count else None,
        q75_price_per_m2=3415.0 if count else None,
        low_sample=count < 30,
    )


def _comparison(**medians: tuple[float | None, int]) -> pd.DataFrame:
    """compare_communes-shaped frame: commune code -> (median, sale count)."""
    rows = [
        {
            "commune_code": code,
            "segment": "apartment",
            "window_start": date(2025, 1, 1),
            "window_end": LATEST,
            "sale_count": count,
            "median_price_per_m2": median,
            "q25_price_per_m2": median,
            "q75_price_per_m2": median,
            "low_sample": count < 30,
        }
        for code, (median, count) in medians.items()
    ]
    frame = pd.DataFrame(rows, columns=COMPARISON_COLUMNS)
    frame["median_price_per_m2"] = frame["median_price_per_m2"].astype("float64")
    return frame


# --- Helpers (sold_view) ---------------------------------------------------------


def test_commune_options_put_toulon_first_then_the_others_by_name():
    options = view.commune_options()
    assert len(options) == 12
    assert options[0] == TOULON
    names = [view.COMMUNE_NAMES[code] for code in options[1:]]
    assert names == sorted(names)


def test_euros_formats_with_a_thousands_separator_and_no_decimals():
    assert view.euros(2691.6084) == "2,692 €"
    assert view.euros(None) == "—"
    assert view.euros(float("nan")) == "—"


def test_euro_range_uses_one_euro_sign_so_it_fits_in_a_card():
    assert view.euro_range(2123.2778, 3414.6046) == "2,123 – 3,415 €"
    assert view.euro_range(None, 3414.6) == "—"
    assert view.euro_range(2123.3, float("nan")) == "—"


def test_key_figures_end_on_the_last_chosen_year_unless_the_data_ends_earlier():
    assert view.key_figures_end(2023, LATEST) == date(2023, 12, 31)
    assert view.key_figures_end(2025, LATEST) == LATEST
    assert view.key_figures_end(2025, date(2025, 6, 30)) == date(2025, 6, 30)


def test_year_change_on_the_previous_year_and_since_the_first():
    yearly = _trend(
        (date(2014, 5, 1), 2000.0), (date(2024, 5, 1), 2500.0), (date(2025, 5, 1), 3000.0)
    )

    change = view.year_change(yearly)

    assert change is not None
    assert (change.first_year, change.last_year) == (2014, 2025)
    assert change.on_previous == pytest.approx(20.0)  # 2,500 -> 3,000
    assert change.since_first == pytest.approx(50.0)  # 2,000 -> 3,000


def test_year_change_is_none_when_the_previous_year_has_no_sale():
    yearly = _trend((date(2023, 5, 1), 2000.0), (date(2025, 5, 1), 3000.0))  # 2024 is a gap

    change = view.year_change(yearly)

    assert change is not None
    assert change.on_previous is None
    assert change.since_first == pytest.approx(50.0)


def test_year_change_needs_two_years():
    assert view.year_change(_trend((date(2025, 5, 1), 3000.0))) is None


def test_percent_shows_the_sign_and_one_decimal():
    assert view.percent(3.18) == "+3.2 %"
    assert view.percent(-0.04) == "-0.0 %"
    assert view.percent(None) == "—"


def test_period_label_for_years_and_quarters():
    assert view.period_label(_timestamp("2025-01-01"), "year") == "2025"
    assert view.period_label(_timestamp("2025-04-01"), "quarter") == "Q2 2025"


def test_trend_table_is_newest_first_and_names_low_samples():
    table = view.trend_table(_trend((date(2024, 5, 1), 2000.0), (date(2025, 5, 1), 3000.0)), "year")

    assert table["Period"].tolist() == ["2025", "2024"]
    assert table["Median €/m²"].tolist() == [3000.0, 2000.0]
    assert table["Note"].tolist() == ["Low sample", "Low sample"]


def test_line_runs_restart_after_a_period_without_sales():
    trend = _trend((date(2020, 5, 1), 1.0), (date(2021, 5, 1), 2.0), (date(2023, 5, 1), 3.0))

    shown = view.with_line_runs(trend)

    assert shown["period_start"].dt.year.tolist() == [2020, 2021, 2023]  # 2022 has no median
    runs = shown["run"].tolist()
    assert runs[0] == runs[1] != runs[2]


def test_trend_chart_draws_band_line_and_both_kinds_of_points_in_navy():
    spec = view.trend_chart(_trend((date(2025, 5, 1), 3000.0)), "year").to_dict()

    layers = spec["layer"]
    assert [layer["mark"]["type"] for layer in layers] == ["area", "line", "circle", "point"]
    assert all(layer["mark"]["color"] == NAVY for layer in layers)
    assert layers[3]["mark"]["filled"] is False  # low-sample points are hollow
    assert layers[2]["transform"] == [{"filter": "!datum.low_sample"}]
    assert layers[3]["transform"] == [{"filter": "datum.low_sample"}]


def test_comparison_chart_colours_the_selected_commune_and_outlines_low_samples():
    comparison = _comparison(**{TOULON: (2692.0, 2582), HYERES: (3500.0, 12)})

    spec = view.comparison_chart(comparison, TOULON).to_dict()

    filled, outlined, _labels = spec["layer"]
    colour = filled["encoding"]["color"]
    assert colour["condition"]["value"] == NAVY
    assert colour["value"] == GREY_BAR
    assert outlined["mark"]["fillOpacity"] == 0
    assert outlined["transform"] == [{"filter": "datum.low_sample"}]


def test_communes_without_sales_are_named_and_left_out_of_the_bars():
    comparison = _comparison(**{TOULON: (2692.0, 2582), HYERES: (None, 0)})

    assert view.communes_without_sales(comparison) == ["Hyères"]
    assert view.comparison_frame(comparison)["commune"].tolist() == ["Toulon"]


# --- The page ----------------------------------------------------------------------


@pytest.fixture
def fake_data(monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, list[Any]]]:
    """Replace every reader the page uses; record the arguments each one gets."""
    calls: dict[str, list[Any]] = {"trend": [], "comparables": [], "comparison": []}
    st.cache_resource.clear()
    st.cache_data.clear()
    monkeypatch.setenv("DATABASE_URL", UNREACHABLE_URL)  # an engine is built, never used
    monkeypatch.setattr(
        data_access,
        "read_status",
        lambda engine: data_access.DataStatus(LATEST, 143, None),
    )
    monkeypatch.setattr(data_access, "latest_sale", lambda: LATEST)

    def trend(commune: str, segment: str, period: str, start: int, end: int) -> pd.DataFrame:
        calls["trend"].append((commune, segment, period, start, end))
        return _trend((date(2024, 5, 1), 2609.0), (date(2025, 5, 1), 2692.0), period=period)

    def comparables(commune: str, segment: str, months: int, as_of: date) -> ComparableStats:
        calls["comparables"].append((commune, segment, months, as_of))
        return _stats(27 if commune == SAINT_MANDRIER else 2582)

    def comparison(segment: str, months: int, as_of: date) -> pd.DataFrame:
        calls["comparison"].append((segment, months, as_of))
        return _comparison(**{TOULON: (2692.0, 2582), SAINT_MANDRIER: (5600.0, 27)})

    monkeypatch.setattr(data_access, "sold_trend", trend)
    monkeypatch.setattr(data_access, "sold_comparables", comparables)
    monkeypatch.setattr(data_access, "commune_comparison", comparison)
    yield calls
    st.cache_resource.clear()
    st.cache_data.clear()


def run_page() -> AppTest:
    return AppTest.from_file(APP, default_timeout=30).run()


def _metrics(app: AppTest) -> dict[str, str]:
    return {metric.label: metric.value for metric in app.metric}


def _low_sample_badges(app: AppTest) -> list[str]:
    return [item.value for item in app.markdown if "Low sample" in item.value]


def test_page_opens_on_toulon_apartments_with_the_key_figures(fake_data):
    app = run_page()

    assert not app.exception
    assert app.title[0].value == "Sold prices · Toulon apartments"
    assert _metrics(app) == {
        "Median price per m²": "2,692 €",
        "Typical range (25th–75th pct)": "2,123 – 3,415 €",
        "Sales behind these figures": "2,582",
        "Change vs 2024": "+3.2 %",
    }
    assert not _low_sample_badges(app)
    assert fake_data["comparables"] == [(TOULON, "apartment", 12, LATEST)]
    assert fake_data["comparison"] == [("apartment", 12, LATEST)]


def test_the_filters_reach_the_readers(fake_data):
    app = run_page()
    app.selectbox(key="sold_commune").set_value(SAINT_MANDRIER)
    app.button_group(key="sold_segment").set_value("house")
    app.button_group(key="sold_window").set_value(24)
    app.select_slider(key="sold_years").set_value((2018, 2023))
    app.run()

    assert not app.exception
    assert app.title[0].value == "Sold prices · Saint-Mandrier-sur-Mer houses"
    assert fake_data["comparables"][-1] == (SAINT_MANDRIER, "house", 24, date(2023, 12, 31))
    assert fake_data["trend"][-1] == (SAINT_MANDRIER, "house", "year", 2018, 2023)
    assert fake_data["comparison"][-1] == ("house", 24, date(2023, 12, 31))


def test_quarterly_trend_also_reads_the_yearly_trend_for_the_change_card(fake_data):
    app = run_page()
    app.button_group(key="sold_period").set_value("quarter")
    app.run()

    assert not app.exception
    periods = [call[2] for call in fake_data["trend"][-2:]]
    assert periods == ["quarter", "year"]
    assert "Change vs 2024" in _metrics(app)


def test_low_sample_badge_appears_under_thirty_sales(fake_data):
    app = run_page()
    app.selectbox(key="sold_commune").set_value(SAINT_MANDRIER)
    app.run()

    assert _low_sample_badges(app) and "27 sales" in _low_sample_badges(app)[0]


def test_page_says_so_and_stops_when_the_database_is_down(fake_data, monkeypatch):
    def failing(*args: Any) -> ComparableStats:
        raise OperationalError("SELECT 1", None, Exception("connection refused"))

    monkeypatch.setattr(data_access, "sold_comparables", failing)

    app = run_page()

    assert not app.exception
    assert data_access.DATABASE_UNREACHABLE_MESSAGE in [w.value for w in app.warning]
    assert not app.metric  # nothing below the failed read is drawn

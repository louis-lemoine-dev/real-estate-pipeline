"""Tests for page 1, sold prices (task 4.2.5a).

The helpers (dashboard/sold_view.py) are tested as plain functions. The page is
run with Streamlit's headless tester, with the data readers replaced by fakes
built through the real analysis functions, so no test touches a database.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import data_access
import formatting as fmt
import i18n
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
    assert fmt.euros(2691.6084) == "2,692 €"
    assert fmt.euros(None) == "—"
    assert fmt.euros(float("nan")) == "—"


def test_euro_range_uses_one_euro_sign_so_it_fits_in_a_card():
    assert fmt.euro_range(2123.2778, 3414.6046) == "2,123 – 3,415 €"
    assert fmt.euro_range(None, 3414.6) == "—"
    assert fmt.euro_range(2123.3, float("nan")) == "—"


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
    assert fmt.percent(3.18) == "+3.2 %"
    assert fmt.percent(-0.04) == "-0.0 %"
    assert fmt.percent(None) == "—"


def test_period_label_for_years_and_quarters():
    assert view.period_label(_timestamp("2025-01-01"), "year") == "2025"
    assert view.period_label(_timestamp("2025-04-01"), "quarter") == "Q2 2025"


def test_sales_table_is_newest_first_with_a_low_sample_tag():
    html = view.sales_table_html(
        _trend((date(2024, 5, 1), 2000.0), (date(2025, 5, 1), 3000.0)), "year"
    )

    assert html.index("<td>2025") < html.index("<td>2024")
    assert '<td class="tm-num">3,000</td>' in html and '<td class="tm-num">2,000</td>' in html
    assert html.count('<span class="tm-chip">Low sample</span>') == 2  # one sale each
    assert '<th scope="col">Year</th>' in html
    assert "tm-table-scroll" in html  # scrolls, so its panel matches the chart's


def test_quarterly_sales_table_scrolls():
    html = view.sales_table_html(_trend((date(2025, 5, 1), 3000.0), period="quarter"), "quarter")
    assert '<th scope="col">Quarter</th>' in html and "tm-table-scroll" in html


def test_card_sub_lines():
    assert fmt.window_dates(date(2025, 1, 1), LATEST) == "1 Jan – 31 Dec 2025"
    assert fmt.window_dates(date(2024, 7, 1), date(2025, 6, 30)) == "1 Jul 2024 – 30 Jun 2025"
    assert view.sample_sub(2582, False) == "Above the 30-sale threshold"
    assert view.sample_sub(27, True) == "Below the 30-sale threshold: low sample"
    assert view.sample_sub(0, True) == "No sale in this window"


def test_change_sub_names_both_medians_and_the_change_since_the_first_year():
    yearly = _trend(
        (date(2014, 5, 1), 2151.0), (date(2024, 5, 1), 2609.0), (date(2025, 5, 1), 2692.0)
    )
    change = view.year_change(yearly)
    assert change is not None
    assert view.change_sub(change) == "2,609 → 2,692 € · +25.2 % since 2014"


def test_line_runs_restart_after_a_period_without_sales():
    trend = _trend((date(2020, 5, 1), 1.0), (date(2021, 5, 1), 2.0), (date(2023, 5, 1), 3.0))

    shown = view.with_line_runs(trend)

    assert shown["period_start"].dt.year.tolist() == [2020, 2021, 2023]  # 2022 has no median
    runs = shown["run"].tolist()
    assert runs[0] == runs[1] != runs[2]


def test_trend_chart_draws_band_line_points_and_end_labels_on_white():
    spec = view.trend_chart(
        _trend((date(2024, 5, 1), 2900.0), (date(2025, 5, 1), 3000.0)), "year"
    ).to_dict()

    band, line, solid, hollow, q75, q25, median = spec["layer"]
    assert [layer["mark"]["type"] for layer in (band, line, solid, hollow)] == [
        "area",
        "line",
        "point",
        "point",
    ]
    assert band["mark"]["opacity"] == 0.10 and band["mark"]["color"] == NAVY
    assert solid["mark"]["filled"] is True and hollow["mark"]["filled"] is False
    assert solid["transform"] == [{"filter": "!datum.low_sample"}]
    assert hollow["transform"] == [{"filter": "datum.low_sample"}]
    assert [layer["encoding"]["text"]["field"] for layer in (q75, q25, median)] == [
        "q75_price_per_m2",
        "q25_price_per_m2",
        "median_price_per_m2",
    ]
    assert median["mark"]["color"] == NAVY and median["mark"]["fontWeight"] == 600
    assert spec["config"]["background"] == "#FFFFFF"  # never beige inside a white panel
    axis = band["encoding"]["x"]["axis"]
    assert axis["values"] == ["2024-01-01T00:00:00", "2025-01-01T00:00:00"]
    assert "'%y'" in axis["labelExpr"]  # middle years short: "15", "16"…


def test_trend_legend_says_when_there_is_no_low_sample():
    trend = _trend(*[(date(2025, 5, 1), 3000.0)] * 31)
    assert "Low sample (hollow): none for Toulon" in view.trend_legend_html(trend, "Toulon", "year")
    thin = _trend((date(2025, 5, 1), 3000.0))
    assert "Low sample (hollow): 1 year" in view.trend_legend_html(thin, "Toulon", "year")
    two = _trend((date(2024, 5, 1), 3000.0), (date(2025, 5, 1), 3000.0), period="quarter")
    assert "2 quarters" in view.trend_legend_html(two, "Toulon", "quarter")


def test_communes_are_sorted_with_the_selected_in_navy_and_low_samples_tagged():
    comparison = _comparison(
        **{TOULON: (2692.0, 2582), HYERES: (3500.0, 12), SAINT_MANDRIER: (5000.0, 300)}
    )

    html = view.communes_html(comparison, TOULON)

    assert html.index("Saint-Mandrier") < html.index("Hyères") < html.index("Toulon")
    assert "width:100.0%;background:" + GREY_BAR in html  # the highest bar is full width
    assert f"width:53.8%;background:{NAVY}" in html  # Toulon, 2,692 / 5,000
    assert f'font-weight:600;color:{NAVY}">Toulon</span>' in html
    assert f'font-weight:600;color:{NAVY}">2,692 €</span>' in html
    assert "border:2px dashed" in html and ">Low sample</span>" in html  # Hyères, 12 sales
    assert "3,500 €</span>" not in html  # the tag replaces the value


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


CARD = re.compile(
    r'<div class="tm-lbl">(.*?)</div><div class="tm-val"(?: style="[^"]*")?>(.*?)</div>'
    r'(?:<div class="tm-sub">(.*?)</div>)?'
)


def _cards(app: AppTest) -> dict[str, tuple[str, str | None]]:
    """Label -> (value, sub-line) of each key-figure card."""
    cards = {}
    for item in app.main.markdown:
        match = CARD.search(item.value)
        if match:
            label, value, sub = match.groups()
            cards[label] = (value, sub)
    return cards


def _low_sample_badges(app: AppTest) -> list[str]:
    return [item.value for item in app.markdown if re.search(r"Low sample \(\d", item.value)]


def test_page_opens_on_toulon_apartments_with_the_key_figures(fake_data):
    app = run_page()

    assert not app.exception
    assert app.title[0].value == "Sold prices · Toulon apartments"
    assert _cards(app) == {
        "Median price per\u00a0m²": ("2,692 €", "1 Jan – 31 Dec 2025"),
        "Typical range (25th–75th pct)": ("2,123 – 3,415 €", "Half of the sales fall here"),
        "Sales behind these figures": ("2,582", "Above the 30-sale threshold"),
        "Change vs 2024": ("+3.2 %", "2,609 → 2,692 €"),
    }
    assert not _low_sample_badges(app)
    assert fake_data["comparables"] == [(TOULON, "apartment", 12, LATEST)]
    assert fake_data["comparison"] == [("apartment", 12, LATEST)]


def test_the_filters_reach_the_readers(fake_data):
    app = run_page()
    app.selectbox(key="sold_commune").set_value(SAINT_MANDRIER)
    app.selectbox(key="sold_segment").set_value("house")
    app.selectbox(key="sold_window").set_value(24)
    app.selectbox(key="sold_from").set_value(2018)
    app.run()
    app.selectbox(key="sold_to").set_value(2023)
    app.run()

    assert not app.exception
    assert app.title[0].value == "Sold prices · Saint-Mandrier-sur-Mer houses"
    assert fake_data["comparables"][-1] == (SAINT_MANDRIER, "house", 24, date(2023, 12, 31))
    assert fake_data["trend"][-1] == (SAINT_MANDRIER, "house", "year", 2018, 2023)
    assert fake_data["comparison"][-1] == ("house", 24, date(2023, 12, 31))


def test_quarterly_trend_also_reads_the_yearly_trend_for_the_change_card(fake_data):
    app = run_page()
    app.selectbox(key="sold_period").set_value("quarter")
    app.run()

    assert not app.exception
    periods = [call[2] for call in fake_data["trend"][-2:]]
    assert periods == ["quarter", "year"]
    assert "Change vs 2024" in _cards(app)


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
    assert data_access.unreachable_message() in [w.value for w in app.warning]
    assert not _cards(app)  # nothing below the failed read is drawn


# --- In French (task 4.2.9a) ---------------------------------------------------------

NNBSP = " "
NBSP = " "
# Words that would give away an untranslated English text on the French page.
ENGLISH_GIVEAWAYS = re.compile(
    r"\b(Sold|Median|Sales|sales|Typical|Change|Low sample|threshold|apartments|houses|"
    r"quarter|Quarter|Year|commune in navy|No sale)\b"
)


def run_page_in(language: str) -> AppTest:
    app = AppTest.from_file(APP, default_timeout=30)
    app.query_params["lang"] = language
    return app.run()


def _page_texts(app: AppTest) -> list[str]:
    """Everything the main area shows as text: titles, headings, markdown, captions."""
    return (
        [item.value for item in app.main.title]
        + [item.value for item in app.main.subheader]
        + [item.value for item in app.main.markdown]
    )


def test_page_in_french_translates_title_cards_and_numbers(fake_data):
    app = run_page_in("fr")

    assert not app.exception
    assert app.title[0].value == "Prix de vente · appartements à Toulon"
    assert _cards(app) == {
        "Prix médian au\u00a0m²": (f"2{NNBSP}692{NBSP}€", "1er janv. – 31 déc. 2025"),
        "Fourchette courante (25e–75e)": (
            f"2{NNBSP}123 – 3{NNBSP}415{NBSP}€",
            "La moitié des ventes s&#x27;y trouve",
        ),
        "Ventes derrière ces chiffres": (f"2{NNBSP}582", "Au-dessus du seuil de 30 ventes"),
        "Évolution vs 2024": (f"+3,2{NBSP}%", f"2{NNBSP}609 → 2{NNBSP}692{NBSP}€"),
    }
    texts = _page_texts(app)
    assert "Prix médian au\u00a0m², par année" in texts
    assert "Ventes par année" in texts
    leftovers = [text for text in texts if ENGLISH_GIVEAWAYS.search(text)]
    assert leftovers == []


def test_sidebar_labels_and_choices_in_french(fake_data):
    app = run_page_in("fr")

    assert app.selectbox(key="sold_segment").label == "Type de bien"
    assert app.selectbox(key="sold_segment").options == ["Appartement", "Maison"]
    assert app.selectbox(key="sold_period").options == ["Année", "Trimestre"]
    assert app.selectbox(key="sold_window").options[0] == "Les 12 derniers mois de la période"
    # The stored values stay codes, so the readers get the same arguments in French.
    # The test runner words the choices in the test's own thread, so the test speaks
    # French too while it picks one (in the app, only the page's thread does that).
    with i18n.use("fr"):
        app.selectbox(key="sold_segment").set_value("house").run()
    assert app.title[0].value == "Prix de vente · maisons à Toulon"
    assert fake_data["comparables"][-1] == (TOULON, "house", 12, LATEST)


def test_low_sample_and_quarters_in_french(fake_data):
    app = run_page_in("fr")
    with i18n.use("fr"):
        app.selectbox(key="sold_commune").set_value(SAINT_MANDRIER)
        app.selectbox(key="sold_period").set_value("quarter").run()

    assert not app.exception
    assert app.title[0].value == "Prix de vente · appartements à Saint-Mandrier-sur-Mer"
    badges = [item.value for item in app.markdown if "Échantillon faible (27 ventes)" in item.value]
    assert badges
    texts = _page_texts(app)
    assert "Prix médian au\u00a0m², par trimestre" in texts
    assert any("T2 2025" in text for text in texts)  # quarters are "T", not "Q"


def test_trend_chart_in_french_carries_the_french_chart_locale(fake_data):
    with i18n.use("fr"):
        spec = view.trend_chart(_trend((date(2024, 5, 1), 2900.0)), "year").to_dict()
    assert spec["config"]["locale"]["number"]["decimal"] == ","
    tooltip_titles = [tip["title"] for tip in spec["layer"][2]["encoding"]["tooltip"]]
    assert tooltip_titles == [
        "Période",
        "Médiane\u00a0€/m²",
        "25e centile",
        "75e centile",
        "Ventes",
        "Note",
    ]


def test_page_says_so_in_french_when_the_database_is_down(fake_data, monkeypatch):
    def failing(*args: Any) -> ComparableStats:
        raise OperationalError("SELECT 1", None, Exception("connection refused"))

    monkeypatch.setattr(data_access, "sold_comparables", failing)
    app = run_page_in("fr")
    assert not app.exception
    assert app.main.warning[0].value.startswith("La base de données est inaccessible")


def test_commune_value_column_grows_for_a_longer_french_tag():
    # 120px holds "Low sample"; "Échantillon faible" is longer, so the column may grow
    # rather than push the warning icon out of the tag.
    html = view.communes_html(_comparison(**{TOULON: (2692.0, 2582)}), TOULON)
    assert "grid-template-columns:200px minmax(0,1fr) minmax(120px,max-content)" in html

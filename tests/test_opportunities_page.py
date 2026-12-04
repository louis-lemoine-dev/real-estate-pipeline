"""Tests for page 5, opportunities (task 4.2.8).

The helpers (dashboard/opportunities_view.py) are tested as plain functions; the
page is run with Streamlit's headless tester, with the data readers replaced by
fakes built through the real `live_listing_frame`, so no test touches a database.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import date, datetime
from pathlib import Path
from typing import Any

import data_access
import i18n
import opportunities_view as view
import pandas as pd
import pytest
import streamlit as st
from sqlalchemy.exc import OperationalError
from streamlit.testing.v1 import AppTest
from streamlit.testing.v1.element_tree import Html
from theme import NAVY, TERRACOTTA

from real_estate_pipeline.analysis.market import ComparableStats
from real_estate_pipeline.analysis.opportunities import live_listing_frame, rank_listings

APP = str(Path(__file__).resolve().parent.parent / "dashboard" / "app.py")
PAGE = "app_pages/opportunities.py"
UNREACHABLE_URL = "postgresql+psycopg://nobody:nothing@127.0.0.1:9/none"
TOULON = "83137"
LE_REVEST = "83103"
LATEST = date(2025, 12, 31)


def _timestamp(text: str) -> pd.Timestamp:
    # pandas' type hints allow NaT ("not a time") here; these are real times.
    value = pd.Timestamp(text, tz="UTC")
    assert isinstance(value, pd.Timestamp)
    return value


def _sold(commune=TOULON, segment="apartment", median: float | None = 2500.0, count=2582):
    return ComparableStats(
        commune_code=commune,
        segment=segment,
        window_start=date(2025, 1, 1),
        window_end=LATEST,
        sale_count=count,
        median_price_per_m2=median,
        q25_price_per_m2=None if median is None else median * 0.8,
        q75_price_per_m2=None if median is None else median * 1.2,
        low_sample=count < 30,
    )


def _live(*rows: dict, drops: dict[str, int] | None = None) -> pd.DataFrame:
    defaults = {
        "property_type": "Appartement",
        "location": "Toulon (83)",
        "rooms": 3,
        "surface_m2": 50.0,
        "price": 125_000,
        "first_seen_at": datetime(2026, 11, 20, 21, 57),
        "last_seen_at": datetime(2026, 11, 20, 21, 59),
        "delisted_at": None,
    }
    stored = pd.DataFrame(
        [
            {"id": f"L{i}", "url": f"https://www.paruvendu.fr/a/L{i}", **defaults, **row}
            for i, row in enumerate(rows, start=1)
        ]
    )
    events = pd.DataFrame(
        {
            "listing_id": [k for k, n in (drops or {}).items() for _ in range(n)],
            "delta_eur": [-1000 for n in (drops or {}).values() for _ in range(n)],
        }
    )
    return live_listing_frame(stored, events)


# Toulon: four apartments (one without a surface), one house; Le Revest: one house.
SAMPLE = _live(
    {"price": 100_000},  # L1 2,000 per m2, -20 %
    {"price": 150_000, "surface_m2": 47.5, "rooms": None},  # L2 3,158 per m2
    {"price": 125_000, "first_seen_at": datetime(2026, 11, 21, 8, 0)},  # L3 2,500, newest
    {"surface_m2": None},  # L4 no surface
    {"property_type": "Villa", "price": 400_000, "surface_m2": 100.0},  # L5 house
    {
        "property_type": "Maison",
        "location": "Le Revest-les-Eaux (83)",
        "price": 480_000,
        "surface_m2": 100.0,
    },  # L6
    drops={"L1": 2},
)


def _ranked(**kwargs: Any):
    return rank_listings(SAMPLE, _sold(), **kwargs)


# --- helpers ---


def test_commune_options_list_communes_with_listings_toulon_first():
    assert view.commune_options(SAMPLE) == [TOULON, LE_REVEST]
    only_revest = SAMPLE.loc[SAMPLE["commune_code"] == LE_REVEST]
    assert view.commune_options(only_revest) == [LE_REVEST]
    assert view.commune_options(SAMPLE.iloc[0:0]) == [TOULON]


@pytest.mark.parametrize(
    ("low", "high", "text"),
    [
        (25, 90, "25–90\u00a0m²"),
        (25, None, "from 25\u00a0m²"),
        (None, 90, "up to 90\u00a0m²"),
        (None, None, None),
        (25.5, 90, "25.5–90\u00a0m²"),
    ],
)
def test_range_text(low, high, text):
    assert view.range_text(low, high) == text


def test_small_texts():
    assert view.listing_label("Appartement", TOULON) == "Apartment, Toulon"
    assert view.listing_label("Villa", TOULON) == "Villa, Toulon"
    assert view.listing_label("Maison", LE_REVEST) == "House, Le Revest-les-Eaux"
    assert view.surface_text(48.0) == "48\u00a0m²"
    assert view.surface_text(47.5) == "47.5\u00a0m²"
    assert [view.drops_text(n) for n in (0, 1, 3)] == ["none", "1 drop", "3 drops"]


def test_first_seen_is_written_in_paris_time_with_the_year_only_when_needed():
    late = _timestamp("2026-11-20 23:30")  # already 21 Nov in Paris
    assert view.first_seen_text(late, 2026) == "21 Nov"
    assert view.first_seen_text(_timestamp("2025-12-02 10:00"), 2026) == "2 Dec 2025"


def test_summary_line():
    html = view.summary_html(_ranked(), None)

    assert "<b>3</b> Toulon apartments with a surface" in html
    assert "1 without a surface is not ranked" in html
    assert "outside" not in html
    assert (
        f'sold median <b style="color:{NAVY}">2,500 €/m²</b>, Toulon apartments, 2025 '
        "(2,582 sales)" in html
    )
    assert "tm-chip" not in html


def test_summary_line_with_a_range_a_thin_sold_side_and_no_median():
    ranged = view.summary_html(
        rank_listings(SAMPLE, _sold(count=12), surface_min=48), "from 48\u00a0m²"
    )
    assert "<b>2</b> Toulon apartments with a surface, from 48\u00a0m²" in ranged
    assert "1 outside from 48\u00a0m²" in ranged
    assert "(12 sales)" in ranged and "tm-chip" in ranged
    none = view.summary_html(rank_listings(SAMPLE, _sold(median=None, count=0)), None)
    assert (
        "No sold median for Toulon apartments in 2025, so listings are ordered by price "
        "per\u00a0m²." in none
    )


def test_table_rows():
    html = view.table_html(_ranked())
    rows = re.findall(r"<tr><td.*?</tr>", html)

    assert len(rows) == 3
    first = rows[0]  # L1, -20 %
    assert (
        '<a href="https://www.paruvendu.fr/a/L1" target="_blank" rel="noopener noreferrer">'
        "Apartment, Toulon</a>" in first
    )
    assert ">50\u00a0m²<" in first and ">3<" in first and ">100,000 €<" in first
    assert f'color:{TERRACOTTA};font-weight:600">2,000<' in first
    assert '<span class="tm-gap">-20.0 %</span>' in first
    assert ">2 drops<" in first and ">20 Nov<" in first
    assert ">—<" in rows[2] and ">47.5\u00a0m²<" in rows[2]  # L2, no room count
    assert html.count("<th scope") == 9


def test_table_without_a_sold_median_shows_no_gap():
    html = view.table_html(rank_listings(SAMPLE, _sold(median=None, count=0)))

    assert "tm-gap" not in html and '<span class="tm-muted">—</span>' in html


def test_footer_and_empty_texts():
    assert view.footer_text(_ranked()) == (
        "Showing 3 of 3 · each listing links to its ParuVendu page"
    )
    no_live = rank_listings(SAMPLE, _sold(commune=LE_REVEST))
    assert view.empty_text(no_live, None) == "No live apartments listed in Le Revest-les-Eaux yet."
    out = rank_listings(SAMPLE, _sold(), surface_min=200)
    assert (
        view.empty_text(out, "from 200\u00a0m²")
        == "No Toulon apartments with a surface from 200\u00a0m²."
    )
    only_without = rank_listings(_live({"surface_m2": None}), _sold())
    assert view.empty_text(only_without, None) == (
        "No Toulon apartments with a surface, so none can be ranked."
    )


def test_how_text_names_the_window_and_the_size_caveat():
    text = view.how_text(_ranked())

    assert "over 2025" in text and "no red or green" in text
    assert "a size range narrows the listings, not the median" in text


# --- the page ---


def _html(node: Any) -> list[str]:
    blocks = [item.value for item in node.get("html") if isinstance(item, Html)]
    return blocks + [item.value for item in node.markdown]


def _texts(app: AppTest) -> str:
    return "\n".join(_html(app.main))


def _row_ids(app: AppTest) -> list[str]:
    return re.findall(r'href="https://www.paruvendu.fr/a/(L\d+)"', _texts(app))


@pytest.fixture
def fake_data(monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, list[Any]]]:
    """Replace every reader the page uses; record the arguments each one gets."""
    calls: dict[str, list[Any]] = {"comparables": [], "listings": []}
    st.cache_resource.clear()
    st.cache_data.clear()
    monkeypatch.setenv("DATABASE_URL", UNREACHABLE_URL)  # an engine is built, never used
    monkeypatch.setattr(
        data_access,
        "read_status",
        lambda engine: data_access.DataStatus(LATEST, 6, _timestamp("2026-11-20")),
    )
    monkeypatch.setattr(data_access, "latest_sale", lambda: LATEST)

    def comparables(commune: str, segment: str, months: int, as_of: date) -> ComparableStats:
        calls["comparables"].append((commune, segment, months, as_of))
        return _sold(commune, segment, count=12 if commune == LE_REVEST else 2582)

    def listings() -> pd.DataFrame:
        calls["listings"].append(())
        return SAMPLE

    monkeypatch.setattr(data_access, "sold_comparables", comparables)
    monkeypatch.setattr(data_access, "live_listings", listings)
    yield calls
    st.cache_resource.clear()
    st.cache_data.clear()


def run_page() -> AppTest:
    app = AppTest.from_file(APP, default_timeout=30).run()
    app.switch_page(PAGE).run()
    return app


def test_page_opens_on_toulon_apartments_furthest_below_first(fake_data):
    app = run_page()

    assert not app.exception
    assert app.title[0].value == "Opportunities"
    assert view.subtitle() in _texts(app)
    assert [w.value for w in app.main.warning] == [view.banner()]
    assert _row_ids(app) == ["L1", "L3", "L2"]
    assert view.summary_html(_ranked(), None) in _texts(app)
    assert view.footer_text(_ranked()) in _texts(app)
    assert view.how_text(_ranked()) in _texts(app) and view.later_text() in _texts(app)
    assert app.selectbox(key="opp_commune").options == ["Toulon", "Le Revest-les-Eaux"]
    assert app.number_input(key="opp_min").value is None
    assert app.number_input(key="opp_max").value is None
    assert fake_data["comparables"][-1] == (TOULON, "apartment", 12, LATEST)


def test_each_order_reaches_the_table(fake_data):
    app = run_page()
    app.selectbox(key="opp_order").set_value("newest").run()
    assert _row_ids(app) == ["L3", "L1", "L2"]
    app.selectbox(key="opp_order").set_value("price_per_m2").run()
    assert _row_ids(app) == ["L1", "L3", "L2"]


def test_type_commune_and_size_filters_reach_the_result(fake_data):
    app = run_page()
    app.number_input(key="opp_min").set_value(48).run()
    assert _row_ids(app) == ["L1", "L3"]
    assert "1 outside from 48\u00a0m²" in _texts(app)

    app.number_input(key="opp_min").set_value(None)
    app.selectbox(key="opp_segment").set_value("house")
    app.selectbox(key="opp_commune").set_value(LE_REVEST)
    app.run()
    assert not app.exception
    assert _row_ids(app) == ["L6"]
    assert fake_data["comparables"][-1] == (LE_REVEST, "house", 12, LATEST)
    assert "(12 sales)" in _texts(app) and "tm-chip" in _texts(app)


def test_a_minimum_above_the_maximum_says_so_and_shows_no_rows(fake_data):
    app = run_page()
    app.number_input(key="opp_min").set_value(90)
    app.number_input(key="opp_max").set_value(25)
    app.run()

    assert not app.exception
    assert app.info and "is above" in app.info[0].value
    assert not _row_ids(app)


def test_no_live_listing_of_the_type_says_so(fake_data):
    app = run_page()
    app.selectbox(key="opp_commune").set_value(LE_REVEST).run()

    assert "No live apartments listed in Le Revest-les-Eaux yet." in _texts(app)
    assert not _row_ids(app)


def test_page_says_so_and_stops_when_the_database_is_down(fake_data, monkeypatch):
    def failing() -> pd.DataFrame:
        raise OperationalError("SELECT 1", None, Exception("connection refused"))

    monkeypatch.setattr(data_access, "live_listings", failing)

    app = run_page()

    assert not app.exception
    assert data_access.unreachable_message() in [w.value for w in app.main.warning]
    assert not app.title


def test_an_equal_minimum_and_maximum_is_allowed(fake_data):
    app = run_page()
    app.number_input(key="opp_min").set_value(50)
    app.number_input(key="opp_max").set_value(50)
    app.run()

    assert not app.info
    assert _row_ids(app) == ["L1", "L3"]  # the two 50 m² apartments


def test_the_listings_reader_returns_what_the_analysis_function_gives(monkeypatch):
    # Every page test replaces the reader, so this calls the reader itself.
    st.cache_resource.clear()
    st.cache_data.clear()
    monkeypatch.setenv("DATABASE_URL", UNREACHABLE_URL)  # an engine is built, never used
    monkeypatch.setattr(data_access, "load_live_listings", lambda engine: SAMPLE)

    assert data_access.live_listings().equals(SAMPLE)
    st.cache_data.clear()


# --- In French (task 4.2.9c) ---------------------------------------------------------

NNBSP = "\u202f"  # narrow no-break space: French thousands separator
NBSP = "\u00a0"
ENGLISH_GIVEAWAYS = re.compile(
    r"\b(listings?|Listing|sales?|[Mm]edian|Showing|Price|Rooms|First seen|none|drops?|"
    r"Later|How the order|apartments|houses|Compared|Apartment|House|ranked)\b"
)


def run_page_in_french() -> AppTest:
    app = AppTest.from_file(APP, default_timeout=30)
    app.query_params["lang"] = "fr"
    app.run()
    with i18n.use("fr"):  # the runner words the choices in the test's thread
        app.switch_page(PAGE).run()
    return app


def _visible_text(app: AppTest) -> str:
    """What a visitor reads in the main area: tags stripped, stylesheets left out."""
    blocks = [item.value for item in app.main.title] + [w.value for w in app.main.warning]
    blocks += [b for b in _html(app.main) if not b.lstrip().startswith("<style")]
    return re.sub(r"<[^>]+>", " ", " ".join(blocks))


def test_page_in_french(fake_data):
    app = run_page_in_french()

    assert not app.exception
    assert app.title[0].value == "Opportunités"
    assert app.main.warning[0].value.startswith(
        "**«\u00a0En ligne\u00a0» ne veut pas dire «\u00a0encore à vendre\u00a0».**"
    )
    texts = _texts(app)
    assert "<b>3</b> appartements à Toulon avec surface" in texts
    assert "1 sans surface, hors classement" in texts
    assert (
        f'Comparé à : médiane des ventes <b style="color:{NAVY}">2{NNBSP}500{NBSP}€/m²</b>, '
        f"appartements à Toulon, 2025 (2{NNBSP}582 ventes)" in texts
    )
    assert "3 sur 3 affichées · chaque annonce renvoie à sa page ParuVendu" in texts
    assert "Comment fonctionne le classement" in texts and "Plus tard" in texts
    assert "Un score IA par annonce" in texts
    assert _row_ids(app) == ["L1", "L3", "L2"]  # the same order in either language
    assert ENGLISH_GIVEAWAYS.findall(_visible_text(app)) == []


def test_sidebar_labels_and_orders_in_french(fake_data):
    app = run_page_in_french()

    assert app.selectbox(key="opp_segment").label == "Type de bien"
    assert app.number_input(key="opp_min").label == "Surface de (m²)"
    assert app.number_input(key="opp_max").label == "à (m²)"
    order = app.selectbox(key="opp_order")
    assert order.label == "Trier par"
    assert order.options == [
        "Le plus sous la médiane des ventes",
        f"Prix au{NBSP}m², croissant",
        "Plus récentes d'abord",
    ]
    with i18n.use("fr"):
        app.selectbox(key="opp_order").set_value("newest").run()
    assert _row_ids(app) == ["L3", "L1", "L2"]


def test_a_reversed_size_range_says_so_in_french(fake_data):
    app = run_page_in_french()
    with i18n.use("fr"):
        app.number_input(key="opp_min").set_value(90)
        app.number_input(key="opp_max").set_value(25)
        app.run()

    assert [info.value for info in app.main.info] == [
        f"«{NBSP}Surface de{NBSP}» (90{NBSP}m²) dépasse «{NBSP}à{NBSP}» (25{NBSP}m²) : aucune "
        "annonce ne peut correspondre. Modifiez l'une des deux valeurs."
    ]


def test_table_in_french():
    with i18n.use("fr"):
        html = view.table_html(_ranked())
    rows = re.findall(r"<tr><td.*?</tr>", html)
    first = rows[0]
    assert ">Appartement, Toulon</a>" in first  # ParuVendu's own label, kept in French
    assert f">50{NBSP}m²<" in first and f">100{NNBSP}000{NBSP}€<" in first
    assert f'font-weight:600">2{NNBSP}000<' in first
    assert f'<span class="tm-gap">-20,0{NBSP}%</span>' in first
    assert ">2 baisses<" in first and ">20 nov.<" in first
    assert f">47,5{NBSP}m²<" in rows[2]
    headers = re.findall(r'<th scope="col"[^>]*>(.*?)</th>', html)
    assert headers == [
        "#",
        "Annonce",
        "Surface",
        "Pièces",
        "Prix",
        "€/m²",
        "Écart à la médiane",
        "Baisses de prix",
        "Première vue",
    ]


def test_small_texts_in_french():
    with i18n.use("fr"):
        assert [view.drops_text(n) for n in (0, 1, 3)] == ["aucune", "1 baisse", "3 baisses"]
        assert view.first_seen_text(_timestamp("2026-11-20 23:30"), 2026) == "21 nov."
        assert view.first_seen_text(_timestamp("2026-12-01 10:00"), 2026) == "1er déc."
        assert view.first_seen_text(_timestamp("2025-12-02 10:00"), 2026) == "2 déc. 2025"
        assert view.range_text(25, None) == f"à partir de 25{NBSP}m²"
        assert view.range_text(None, 90) == f"jusqu'à 90{NBSP}m²"
        no_live = rank_listings(SAMPLE, _sold(commune=LE_REVEST))
        assert view.empty_text(no_live, None) == (
            "Pas encore d'annonce en ligne pour les appartements au Revest-les-Eaux."
        )
        out = rank_listings(SAMPLE, _sold(), surface_min=200)
        assert view.empty_text(out, view.range_text(200, None)) == (
            f"Pas d'annonce avec surface à partir de 200{NBSP}m² pour les appartements à Toulon."
        )
        assert "sur 2025" in view.how_text(_ranked())
        assert "ni rouge ni vert" in view.how_text(_ranked())

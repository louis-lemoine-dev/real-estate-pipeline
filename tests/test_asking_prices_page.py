"""Tests for page 2, asking prices (task 4.2.5b).

The helpers (dashboard/asking_view.py) are tested as plain functions. The page is
run with Streamlit's headless tester, with the data readers replaced by fakes
built through the real analysis functions, so no test touches a database.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import asking_view as view
import data_access
import i18n
import pandas as pd
import pytest
import streamlit as st
from sqlalchemy.exc import OperationalError
from streamlit.testing.v1 import AppTest
from streamlit.testing.v1.element_tree import Html
from theme import AMBER, TERRACOTTA

from real_estate_pipeline.analysis.listings import (
    ListingStats,
    match_listings,
    summarize_listing_months,
    summarize_listings,
)

APP = str(Path(__file__).resolve().parent.parent / "dashboard" / "app.py")


def _html(node: Any) -> list[str]:
    """The HTML pieces under a part of the app: st.html blocks, then markdown blocks
    (ui.html writes through markdown, which keeps SVG drawings)."""
    blocks = [item.value for item in node.get("html") if isinstance(item, Html)]
    return blocks + [item.value for item in node.markdown]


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
    assert view.live_listings_word(3) == "3 live listings"
    assert view.live_listings_word(1) == "1 live listing"


def test_price_drop_text_for_a_single_drop():
    listings = _listings({})
    events = pd.DataFrame({"listing_id": ["L1"], "delta_eur": [-5000]})
    figures = view.segment_figures(_stats(listings, events), TOULON, "apartment")
    assert figures is not None

    assert view.price_drop_text([figures]) == "1 listing has lowered its price (1 drop in all)."


def test_month_label():
    assert view.month_label(_timestamp("2026-11-01", tz=None)) == "Nov 2026"


def _figures(**changes: Any) -> view.SegmentFigures:
    base = view.SegmentFigures(
        live_count=109,
        with_surface_count=102,
        median=3102.0,
        q25=2581.0,
        q75=3933.0,
        low_sample=False,
        listings_with_price_drop=0,
        price_drop_events=0,
    )
    return replace(base, **changes)


def test_card_scale_runs_from_the_thousand_below_to_the_thousand_above():
    houses = _figures(median=4195.0, q25=3136.0, q75=4560.0)
    scale = view.card_scale([_figures(), houses])
    assert scale == view.CardScale(2000.0, 5000.0)
    assert view.card_scale([_figures(median=None)]) is None


def test_card_scale_of_a_single_price_still_has_a_width():
    one = _figures(median=3000.0, q25=3000.0, q75=3000.0)
    assert view.card_scale([one]) == view.CardScale(3000.0, 4000.0)


def test_range_bar_tints_only_the_middle_half_and_writes_its_ends():
    svg = view.range_svg(_figures(), view.CardScale(2000.0, 5000.0), "apartments")

    # Grey track across the whole width, as in the design.
    assert '<line x1="10" x2="310" y1="18" y2="18" stroke="#F0EAE0"' in svg
    # Pale terracotta pill from 2,581 (x 68.1) to 3,933 (x 203.3).
    assert f'<rect x="68.1" y="9" width="135.2" height="18" rx="9" fill="{TERRACOTTA}" ' in svg
    assert 'fill-opacity="0.18"' in svg
    # Solid square at the median, 3,102 (x 120.2).
    assert f'<rect x="113.2" y="11" width="14" height="14" rx="2" fill="{TERRACOTTA}"/>' in svg
    assert '<text x="68.1" y="43" text-anchor="middle">2,581</text>' in svg
    assert '<text x="203.3" y="43" text-anchor="middle">3,933</text>' in svg


def test_range_bar_of_one_listing_is_a_round_pill_with_its_labels_apart():
    one = _figures(median=3000.0, q25=3000.0, q75=3000.0)
    svg = view.range_svg(one, view.CardScale(2000.0, 5000.0), "houses")

    assert 'width="18.0" height="18" rx="9"' in svg
    assert 'text-anchor="end">3,000</text>' in svg and 'text-anchor="start">3,000</text>' in svg


def test_sample_stat_is_ok_or_low_in_amber():
    assert view.sample_stat(_figures()) == ("OK", "sample size", None)
    low = _figures(with_surface_count=1, low_sample=True)
    assert view.sample_stat(low) == ("Low", "sample size, 1 listing", AMBER)


def test_type_card_has_the_design_parts():
    card = view.type_card_html(_figures(), "apartments", "Toulon", view.CardScale(2000, 5000))

    assert ">Apartments</div>" in card and ">109 live</span>" in card
    assert f"color:{TERRACOTTA};" in card and ">3,102 €</span>" in card
    assert ">median per\u00a0m²</span>" in card
    assert "<svg" in card
    assert "border-top:1px solid #F0EAE0" in card
    for value, label in (
        ("102", "with a surface"),
        ("0", "with a price drop"),
        ("OK", "sample size"),
    ):
        assert f"<span>{value}</span></b>" in card and f">{label}</span>" in card


def test_type_card_without_listings_or_without_a_surface():
    empty = view.type_card_html(None, "houses", "Toulon", None)
    assert "No live houses listed in Toulon yet." in empty and ">0 live</span>" in empty
    no_surface = view.type_card_html(_figures(median=None), "houses", "Toulon", None)
    assert "<svg" not in no_surface and "no price per\u00a0m²" in no_surface


def test_month_charts_are_terracotta_and_low_sample_months_are_hollow_squares():
    history = _history(SAMPLE.iloc[:5])  # 5 apartments: a low-sample month

    count = view.listings_count_chart(history).to_dict()
    median = view.median_month_chart(history).to_dict()

    line, dots, label = count["layer"]
    assert (line["mark"]["type"], dots["mark"]["type"]) == ("line", "circle")
    assert line["mark"]["color"] == dots["mark"]["color"] == TERRACOTTA
    assert line["encoding"]["y"]["field"] == "listing_count"
    assert label["mark"]["type"] == "text" and label["encoding"]["text"]["field"] == "listing_count"
    band, mline, solid, hollow, mlabel = median["layer"]
    assert [layer["mark"]["type"] for layer in median["layer"]] == [
        "bar",
        "line",
        "square",
        "point",
        "text",
    ]
    assert band["encoding"]["y"]["field"] == "q25_price_per_m2"
    assert band["encoding"]["y2"]["field"] == "q75_price_per_m2"
    assert band["mark"]["opacity"] == 0.18  # the same pale pill as on the cards
    assert hollow["mark"]["filled"] is False and hollow["mark"]["shape"] == "square"
    assert hollow["transform"] == [{"filter": "datum.low_sample"}]
    assert solid["transform"] == [{"filter": "!datum.low_sample"}]
    assert mlabel["mark"]["color"] == TERRACOTTA
    # Only the latest month carries its value.
    assert mlabel["transform"][-1] == {"filter": "datum.rank == 1"}
    for chart in (count, median):
        assert chart["config"]["background"] == "#FFFFFF"


def test_month_axis_shows_month_and_year_of_the_months_with_data():
    history = _history(SAMPLE.iloc[:5])  # one month: Nov 2026

    x = view.listings_count_chart(history).to_dict()["layer"][0]["encoding"]["x"]

    assert x["axis"]["format"] == "%b %Y"
    assert x["axis"]["tickCount"] == "month"
    assert "scale" not in x  # no fixed range: the axis follows the data


def test_collecting_badge_and_chart_header():
    history = _history(SAMPLE.iloc[:5])
    assert view.collecting_badge(history) == "Collecting since Nov 2026"
    assert view.collecting_badge(history.iloc[0:0]) is None
    header = view.chart_header_html("Live listings, month by month", "Collecting since Nov 2026")
    assert ">Live listings, month by month</div>" in header
    assert "border-radius:999px" in header and ">Collecting since Nov 2026</span>" in header
    assert "<span" not in view.chart_header_html("Title", None)


def test_month_captions():
    history = _history(SAMPLE.iloc[:5])
    assert view.count_caption(history, "apartments", "Toulon") == (
        "One point so far: 5 live apartments in Toulon. The line grows as the scraper runs "
        "over the coming months."
    )
    caption = view.median_caption(history, "apartments")
    assert caption.startswith("Apartments. Shows whether asking prices rise or fall")
    assert caption.endswith("Hollow squares: fewer than 30 listings with a surface.")
    full = view.median_caption(_history(SAMPLE.iloc[:35]), "apartments")
    assert "Hollow" not in full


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
    """Markdown and HTML blocks of the main area."""
    return [item.value for item in app.main.markdown] + _html(app.main)


def _captions(app: AppTest) -> list[str]:
    return [item.value for item in app.main.caption]


def test_page_opens_on_toulon_with_the_banner_and_the_apartment_card(fake_data):
    app = run_page()

    assert not app.exception
    assert app.title[0].value == "Asking prices · Toulon"
    assert any("as of 20 Nov 2026" in caption for caption in _captions(app))
    assert any("drop out of view without being sold" in w.value for w in app.main.warning)
    assert any("2,380 €" in text and TERRACOTTA in text for text in _markdown(app))
    assert any("No live houses listed in Toulon yet." in text for text in _markdown(app))
    assert any(">Collecting since Nov 2026</span>" in text for text in _markdown(app))
    assert any("One point so far:" in text for text in _markdown(app))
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


def test_a_thin_group_says_low_sample_in_its_card(fake_data):
    app = run_page()
    app.selectbox(key="asking_commune").set_value(LE_REVEST)
    app.run()

    texts = _markdown(app)
    assert any(f'color:{AMBER}">Low</span>' in t and "sample size, 1 listing" in t for t in texts)
    assert any("No live apartments listed in Le Revest-les-Eaux yet." in t for t in texts)


def test_toulon_apartments_have_an_ok_sample(fake_data):
    app = run_page()

    assert not any(">Low</span>" in text for text in _markdown(app))
    assert any("<span>OK</span>" in text for text in _markdown(app))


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
    texts = " ".join(_markdown(app))
    assert "No live apartments listed in Carqueiranne yet." in texts
    assert "No live houses listed in Carqueiranne yet." in texts
    assert "No listing seen yet for this commune and type." in texts


def test_page_says_so_and_stops_when_the_database_is_down(fake_data, monkeypatch):
    def failing(*args: Any) -> ListingStats:
        raise OperationalError("SELECT 1", None, Exception("connection refused"))

    monkeypatch.setattr(data_access, "asking_stats", failing)

    app = run_page()

    assert not app.exception
    assert data_access.unreachable_message() in [w.value for w in app.main.warning]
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


# --- In French (task 4.2.9b) ---------------------------------------------------------

NNBSP = "\u202f"  # narrow no-break space: French thousands separator
NBSP = "\u00a0"
# Words that would give away an untranslated English text on the French page.
ENGLISH_GIVEAWAYS = re.compile(
    r"\b(listings?|Listings?|live|Live|[Aa]sking|[Mm]edian|sample size|Collecting|"
    r"apartments|houses|Rooms|Filtered|drops?|Price|counted|surface,|month|One point)\b"
)


def run_page_in_french() -> AppTest:
    app = AppTest.from_file(APP, default_timeout=30)
    app.query_params["lang"] = "fr"
    app.run()
    # The test runner words the choices in the test's own thread, so the test speaks
    # French while it opens the page and picks (in the app, the page's thread does).
    with i18n.use("fr"):
        app.switch_page(PAGE).run()
    return app


def _visible_text(app: AppTest) -> str:
    """What a visitor reads in the main area: tags stripped, stylesheets left out."""
    blocks = [item.value for item in app.main.title] + [i.value for i in app.main.subheader]
    blocks += [item.value for item in app.main.caption] + [w.value for w in app.main.warning]
    blocks += [text for text in _markdown(app) if not text.lstrip().startswith("<style")]
    return re.sub(r"<[^>]+>", " ", " ".join(blocks))


def test_page_in_french_translates_title_cards_and_captions(fake_data):
    app = run_page_in_french()

    assert not app.exception
    assert app.title[0].value == "Prix affichés · Toulon"
    caption = _captions(app)[0]
    assert "annonces en ligne, au 20 nov. 2026. Des prix affichés, pas des prix" in caption
    assert any("disparaître de la vue sans avoir été vendue" in w.value for w in app.main.warning)
    texts = _markdown(app)
    assert any(f"2{NNBSP}380{NBSP}€" in text and TERRACOTTA in text for text in texts)
    assert any(">médiane au\u00a0m²</span>" in text for text in texts)
    assert any(">40 en ligne</span>" in text for text in texts)
    assert any("Pas encore d&#x27;annonce en ligne pour les maisons à Toulon." in t for t in texts)
    assert any(">Collecte depuis nov. 2026</span>" in text for text in texts)
    assert any(
        "Un seul point pour l'instant : 40 appartements en ligne à Toulon." in t for t in texts
    )
    assert any("<span>Correct</span>" in text for text in texts)
    assert any(text.startswith("Aucune baisse de prix enregistrée") for text in texts)
    assert any("3 annonces en ligne d'autres types" in text for text in texts)
    subheaders = [item.value for item in app.main.subheader]
    assert subheaders == ["Baisses de prix", "Ce qui n'est pas compté"]
    assert ENGLISH_GIVEAWAYS.findall(_visible_text(app)) == []


def test_sidebar_labels_and_choices_in_french(fake_data):
    app = run_page_in_french()

    assert app.selectbox(key="asking_commune").label == "Commune"
    assert app.button_group(key="asking_segment").label == "Type de bien (graphiques mensuels)"
    assert app.button_group(key="asking_rooms").label == "Pièces"
    assert app.button_group(key="asking_rooms").proto.help.startswith(
        "Aucune sélection : toutes les annonces. Les annonces sans nombre de pièces"
    )
    assert app.button_group(key="asking_dpe").label == "Classe énergie (DPE)"
    area = app.selectbox(key="asking_area")
    assert (area.label, area.value) == ("Quartier de Toulon", "Pas encore disponible")


def test_filters_low_sample_and_left_out_listings_in_french(fake_data):
    app = run_page_in_french()
    with i18n.use("fr"):
        app.selectbox(key="asking_commune").set_value(LE_REVEST)
        app.button_group(key="asking_rooms").set_value([5, 3])
        app.button_group(key="asking_dpe").set_value(["D", "C"])
        app.run()

    assert not app.exception
    assert app.title[0].value == "Prix affichés · Le Revest-les-Eaux"
    # The stored values stay codes, so the readers get the same arguments in French.
    assert fake_data["stats"][-1] == ((3, 5), ("C", "D"))
    assert any("Filtres : Pièces T3, T5+ · DPE C, D." in c for c in _captions(app))
    texts = _markdown(app)
    assert any("Filtres pièces ou DPE : 2 annonces hors sélection" in text for text in texts)
    assert any(
        f'color:{AMBER}">Faible</span>' in text and "échantillon, 1 annonce" in text
        for text in texts
    )
    assert any(
        "Pas encore d&#x27;annonce en ligne pour les appartements au Revest-les-Eaux." in t
        for t in texts
    )


def test_french_grammar_of_the_page_2_sentences():
    stats = _stats(SAMPLE, unmatched=1, filtered_out=5)
    shown = [card for card in [view.segment_figures(stats, TOULON, "apartment")] if card]
    listings = _listings({}, {}, {})
    events = pd.DataFrame({"listing_id": ["L1", "L1", "L2"], "delta_eur": [-5000, -2000, -1000]})
    some = view.segment_figures(_stats(listings, events), TOULON, "apartment")
    one = view.segment_figures(
        _stats(_listings({}), pd.DataFrame({"listing_id": ["L1"], "delta_eur": [-5000]})),
        TOULON,
        "apartment",
    )
    assert some is not None and one is not None
    with i18n.use("fr"):
        assert view.live_listings_word(1) == "1 annonce en ligne"
        assert view.live_listings_word(3) == "3 annonces en ligne"
        assert view.listings_word(0) == "0 annonce"  # French: singular for 0
        assert view.not_counted_lines(stats, shown) == [
            "1 annonce en ligne d'autres types (immeubles, parkings) ou hors des douze "
            "communes : dans le décompte, sans prix.",
            "1 annonce ci-dessus sans surface, donc sans prix au\u00a0m².",
            "Filtres pièces ou DPE : 5 annonces hors sélection (autre valeur, ou non renseignée).",
            "Annonces marquées comme disparues (absentes de deux passages) : écartées, "
            "jamais présentées comme vendues.",
        ]
        assert (
            view.price_drop_text([some]) == "2 annonces ont baissé leur prix (3 baisses au total)."
        )
        assert view.price_drop_text([one]) == "1 annonce a baissé son prix (1 baisse au total)."
        assert view.filter_summary((3,), ("C",)) == "Pièces T3 · DPE C"
    # One listing that dropped twice: the drops are counted, not the listings.
    twice = view.segment_figures(
        _stats(
            _listings({}),
            pd.DataFrame({"listing_id": ["L1", "L1"], "delta_eur": [-5000, -1000]}),
        ),
        TOULON,
        "apartment",
    )
    assert twice is not None
    with i18n.use("fr"):
        assert view.price_drop_text([twice]) == "1 annonce a baissé son prix (2 baisses au total)."
        assert view.listings_word(1234) == f"1{NNBSP}234 annonces"
    assert view.price_drop_text([twice]) == "1 listing has lowered its price (2 drops in all)."
    assert view.listings_word(1234) == "1,234 listings"
    # And in English, the verb follows the number too.
    assert view.live_listings_word(1) == "1 live listing"
    assert view.price_drop_text([one]) == "1 listing has lowered its price (1 drop in all)."


def test_month_captions_and_badge_in_french():
    one_month = _history(SAMPLE.loc[SAMPLE["location"] == "Toulon (83)"])
    two_months = pd.concat(
        [one_month, one_month.assign(month_start=pd.Timestamp("2026-12-01"))], ignore_index=True
    )
    with i18n.use("fr"):
        assert view.collecting_badge(one_month) == "Collecte depuis nov. 2026"
        assert view.count_caption(two_months, "appartements", "Le Pradet") == (
            "40 appartements en ligne au Pradet en déc. 2026. Une annonce compte dans chaque "
            "mois où elle a été vue."
        )
        assert view.median_caption(one_month, "appartements").startswith(
            "Appartements. Montre si les prix affichés montent ou baissent"
        )


def test_month_charts_in_french_carry_the_french_chart_locale():
    history = _history(SAMPLE)
    with i18n.use("fr"):
        median = view.median_month_chart(history).to_dict()
        count = view.listings_count_chart(history).to_dict()
    for spec in (median, count):
        assert spec["config"]["locale"]["number"]["thousands"] == NNBSP
    median_tips = [tip["title"] for tip in median["layer"][0]["encoding"]["tooltip"]]
    assert median_tips == [
        "Mois",
        "Médiane\u00a0€/m²",
        "25e centile",
        "75e centile",
        "Annonces avec surface",
        "Note",
    ]
    count_tips = [tip["title"] for tip in count["layer"][1]["encoding"]["tooltip"]]
    assert count_tips == ["Mois", "Annonces vues", "Avec surface"]


def test_range_bar_in_french_writes_french_numbers():
    figures = view.segment_figures(_stats(SAMPLE), TOULON, "apartment")
    assert figures is not None
    scale = view.card_scale([figures])
    assert scale is not None
    with i18n.use("fr"):
        svg = view.range_svg(figures, scale, "appartements")
    assert (
        f"Fourchette courante des prix affichés pour les appartements : de 2{NNBSP}190 à "
        f"2{NNBSP}570 euros le mètre carré, médiane 2{NNBSP}380" in svg
    )
    assert f">2{NNBSP}190</text>" in svg

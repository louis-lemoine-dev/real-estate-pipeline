"""Tests for page 4, check a price (task 4.2.7).

The helpers (dashboard/check_view.py) are tested as plain functions on the
figures of the approved design's example: Toulon apartments, 62 m² at 175,000 €,
against sold quartiles 2,123 / 2,692 / 3,415 € per m² (2,582 sales) and asking
quartiles 2,581 / 3,102 / 3,933 (102 listings). The page is run with
Streamlit's headless tester, with the data readers replaced by fakes, so no test
touches a database.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import check_view as view
import data_access
import i18n
import pandas as pd
import pytest
import streamlit as st
from sqlalchemy.exc import OperationalError
from streamlit.testing.v1 import AppTest
from streamlit.testing.v1.element_tree import Html
from theme import NAVY, TERRACOTTA

from real_estate_pipeline.analysis.listings import ListingStats
from real_estate_pipeline.analysis.market import ComparableStats
from real_estate_pipeline.analysis.price_check import Band, PriceCheck, check_price

APP = str(Path(__file__).resolve().parent.parent / "dashboard" / "app.py")
PAGE = "app_pages/check_price.py"
UNREACHABLE_URL = "postgresql+psycopg://nobody:nothing@127.0.0.1:9/none"
TOULON = "83137"
LE_REVEST = "83103"
CARQUEIRANNE = "83034"
SAINT_MANDRIER = "83153"
LATEST = date(2025, 12, 31)


def _timestamp(text: str) -> pd.Timestamp:
    # pandas' type hints allow NaT ("not a time") here; this is a real time.
    value = pd.Timestamp(text, tz="UTC")
    assert isinstance(value, pd.Timestamp)
    return value


AS_OF = _timestamp("2026-11-20 21:59")


def _sold(
    commune=TOULON,
    segment="apartment",
    count=2582,
    q=(2123.2778, 2691.6084, 3414.6046),
    start=date(2025, 1, 1),
) -> ComparableStats:
    q25, median, q75 = q if count else (None, None, None)
    return ComparableStats(
        commune_code=commune,
        segment=segment,
        window_start=start,
        window_end=LATEST,
        sale_count=count,
        median_price_per_m2=median,
        q25_price_per_m2=q25,
        q75_price_per_m2=q75,
        low_sample=count < 30,
    )


def _asking(*rows: dict) -> ListingStats:
    """Listing statistics with the given rows (default: Toulon apartments of the design)."""
    defaults = {
        "commune_code": TOULON,
        "segment": "apartment",
        "live_count": 109,
        "with_surface_count": 102,
        "median_price_per_m2": 3102.0308,
        "q25_price_per_m2": 2581.2654,
        "q75_price_per_m2": 3933.23125,
        "low_sample": False,
        "listings_with_price_drop": 0,
        "price_drop_events": 0,
    }
    table = pd.DataFrame([{**defaults, **row} for row in (rows or ({},))])
    return ListingStats(by_segment=table, live_total=143, unmatched=3, as_of=AS_OF)


def _check(
    sold: ComparableStats | None = None,
    asking: ListingStats | None = None,
    surface: float = 62,
    price: float = 175_000,
) -> PriceCheck:
    return check_price(sold or _sold(), asking or _asking(), surface, price)


# --- rounding and small texts ---


@pytest.mark.parametrize(
    ("value", "rounded"),
    [
        (166_904.0, 167_000),
        (131_626.0, 132_000),
        (211_705.0, 212_000),
        (1_499.0, 1_000),
        (1_500.0, 2_000),
        (499.0, 0),
    ],
)
def test_totals_round_to_the_nearest_thousand_halves_up(value, rounded):
    assert view.thousand(value) == rounded


def test_total_range_and_typical_total_for_a_surface():
    band = _check().sold

    assert view.total_range(band, 62) == "132,000 – 212,000 €"
    assert view.typical_total(band, 62) == 167_000
    empty = Band(None, None, None, 0, True)
    assert view.total_range(empty, 62) == "—"
    assert view.typical_total(empty, 62) is None


@pytest.mark.parametrize(
    ("gap", "text"),
    [
        (8_096.0, "About 8,000 € above"),
        (-3_200.0, "About 3,000 € below"),
        (499.0, "About the typical sale"),
        (-499.0, "About the typical sale"),
        (500.0, "About 1,000 € above"),
        (None, "No typical sale to compare with"),
    ],
)
def test_gap_in_euros(gap, text):
    assert view.gap_euros_text(gap) == text


# --- the cards ---


def test_buying_cards_of_the_design_example():
    cards = view.buy_cards(_check())

    assert [(c.label, c.value, c.sub, c.color) for c in cards] == [
        ("Advertised at", "175,000 €", "2,823 € per\u00a0m²", None),
        ("The market prices it at", "132,000 – 212,000 €", "Typical sale ≈ 167,000 €", NAVY),
        ("Advertised vs typical sale", "+4.9 %", "About 8,000 € above", None),
    ]
    assert [c.small for c in cards] == [False, True, False]  # the range is drawn smaller


def test_selling_cards_of_the_design_example():
    cards = view.sell_cards(_check())

    assert [(c.label, c.value, c.sub, c.color) for c in cards] == [
        (
            "You can expect roughly",
            "132,000 – 212,000 €",
            "Middle half of 2025 sales, for 62\u00a0m²",
            NAVY,
        ),
        ("Most likely around", "167,000 €", "The typical sale, 2,692 € per\u00a0m²", None),
        ("Your hoped-for price", "175,000 €", "+4.9 % above typical · inside the range", None),
    ]
    assert [c.small for c in cards] == [True, False, False]


def test_cards_without_any_sale():
    check = _check(sold=_sold(count=0))

    buy = view.buy_cards(check)
    assert (buy[1].value, buy[1].sub) == ("—", "No sale in this window")
    assert (buy[2].value, buy[2].sub) == ("—", "No typical sale to compare with")
    sell = view.sell_cards(check)
    assert (sell[0].value, sell[0].sub) == ("—", "No sale in this window")
    assert (sell[1].value, sell[1].sub) == ("—", "No typical sale")
    assert sell[2].sub == "No sale to compare with"


@pytest.mark.parametrize(
    ("price", "sub"),
    [
        (100_000, "-40.1 % below typical · below the range"),  # 1,613 per m²
        (167_000, "about the typical sale · inside the range"),  # +0.06 %
        (250_000, "+49.8 % above typical · above the range"),
    ],
)
def test_the_hoped_for_price_sub_line(price, sub):
    assert view.hoped_sub(_check(price=price)) == sub


def test_low_sample_text_names_the_thin_side_and_both_counts():
    assert view.low_sample_text(_check()) is None
    thin_sold = _check(sold=_sold(count=27))
    assert view.low_sample_text(thin_sold) == "Low sample (27 sales, 102 listings)"
    one_listing = _check(
        asking=_asking({"with_surface_count": 1, "live_count": 1, "low_sample": True})
    )
    assert view.low_sample_text(one_listing) == "Low sample (2,582 sales, 1 listing)"
    no_listing = _check(sold=_sold(commune=CARQUEIRANNE, count=27))
    assert view.low_sample_text(no_listing) == "Low sample (27 sales)"
    assert view.low_sample_text(_check(sold=_sold(commune=CARQUEIRANNE))) is None
    # No sale at all is not a thin sample: there is no figure to warn about.
    assert view.low_sample_text(_check(sold=_sold(count=0))) is None


# --- the bars ---


def test_bar_values_in_each_unit():
    band = _check().sold
    assert band.q25 is not None and band.median is not None and band.q75 is not None

    assert view.bar_values(band, "m2", 62) == (band.q25, band.median, band.q75)
    totals = view.bar_values(band, "total", 62)
    assert totals == pytest.approx((band.q25 * 62, band.median * 62, band.q75 * 62))
    assert view.bar_values(Band(None, None, None, 0, True), "total", 62) is None


def test_the_shared_scale_holds_every_value_with_round_ends():
    values = [131_636.2, 166_879.7, 211_705.1, 160_038.5, 192_325.9, 243_860.4, 175_000.0]
    scale = view.bar_scale(values)

    assert scale.low < min(values) and scale.high > max(values)
    assert scale.low % 10_000 == 0 and scale.high % 10_000 == 0
    assert (
        view.BarScale(100.0, 300.0).x(100.0) == 10 and view.BarScale(100.0, 300.0).x(300.0) == 610
    )


def test_the_scale_takes_in_a_price_far_outside_both_ranges():
    scale = view.bar_scale([2000.0, 2500.0, 3000.0, 9000.0])

    assert scale.low <= 2000 and scale.high > 9000


def test_a_single_value_still_gives_a_scale():
    scale = view.bar_scale([3000.0, 3000.0])

    assert scale.low < 3000 < scale.high


def test_value_labels():
    assert view.value_label(166_904.0, "total") == "167,000"
    assert view.value_label(2123.2778, "m2") == "2,123"


def test_a_bar_draws_the_band_the_median_and_the_price():
    scale = view.BarScale(100_000.0, 260_000.0)
    svg = view.bar_svg(
        (132_000.0, 167_000.0, 212_000.0), 175_000.0, scale, NAVY, "dot", "Sold prices", "total"
    )

    assert f'fill="{NAVY}"' in svg and "<circle" in svg
    assert re.findall(r">([\d,]+)</text>", svg) == ["132,000", "167,000", "212,000"]
    line = f'x1="{scale.x(175_000.0):.1f}" x2="{scale.x(175_000.0):.1f}"'
    assert line in svg
    assert (
        f'x="{scale.x(132_000.0):.1f}" y="16" width="{scale.x(212_000.0) - scale.x(132_000.0):.1f}"'
        in svg
    )
    assert 'aria-label="Sold prices"' in svg


def test_an_asking_bar_uses_a_square():
    svg = view.bar_svg(
        (2581.0, 3102.0, 3933.0),
        2823.0,
        view.BarScale(2000.0, 4500.0),
        TERRACOTTA,
        "square",
        "Asking",
        "m2",
    )

    assert "<circle" not in svg and f'fill="{TERRACOTTA}"' in svg
    assert re.findall(r">([\d,]+)</text>", svg) == ["2,581", "3,102", "3,933"]


def test_a_very_narrow_band_writes_the_median_only():
    svg = view.bar_svg(
        (298_000.0, 298_000.0, 298_000.0),
        175_000.0,
        view.BarScale(150_000.0, 350_000.0),
        TERRACOTTA,
        "square",
        "x",
        "total",
    )

    assert re.findall(r">([\d,]+)</text>", svg) == ["298,000"]
    assert 'width="20.0"' in svg  # never narrower than its own height


def test_labels_close_to_the_median_are_pushed_outwards():
    labels = view._labels(100.0, 130.0, 400.0, (1.0, 2.0, 3.0))

    assert [anchor for _, _, anchor in labels] == ["end", "middle", "middle"]
    labels = view._labels(100.0, 370.0, 400.0, (1.0, 2.0, 3.0))
    assert [anchor for _, _, anchor in labels] == ["middle", "middle", "start"]


def test_where_panel_when_buying_in_totals():
    html = view.where_panel_html(_check(), "total", "buy", AS_OF)

    assert "Sold, 2025" in html and "2,582 sales, for 62\u00a0m²" in html
    assert "Asking, Nov 2026" in html and "102 listings, for 62\u00a0m²" in html
    assert "This price" in html and "Low sample" not in html
    assert "this price of 175,000 is inside the range" in html


def test_where_panel_per_m2_drops_the_surface_and_shows_per_m2_figures():
    html = view.where_panel_html(_check(), "m2", "buy", AS_OF)

    assert "2,582 sales<" in html and "for 62\u00a0m²" not in html
    assert ">2,123</text>" in html and ">3,102</text>" in html


def test_where_panel_when_selling_names_the_competition():
    html = view.where_panel_html(_check(), "total", "sell", AS_OF)

    assert "Your competition" in html and "Asking, Nov" not in html
    assert "Your price" in html and "your price of 175,000" in html


def test_where_panel_without_listings_or_sales():
    no_listing = view.where_panel_html(
        _check(sold=_sold(commune=CARQUEIRANNE)), "total", "buy", AS_OF
    )
    assert "No listings for Carqueiranne apartments yet." in no_listing
    assert no_listing.count('<svg viewBox="0 0 620') == 1  # the sold bar only
    no_sale = view.where_panel_html(_check(sold=_sold(count=0)), "total", "buy", AS_OF)
    assert "No sale of Toulon apartments in this window." in no_sale


def test_where_panel_tags_a_thin_side():
    html = view.where_panel_html(_check(sold=_sold(count=27)), "total", "buy", AS_OF)

    assert html.count("tm-chip") == 1
    assert html.index("tm-chip") < html.index("Asking")  # on the sold row


# --- the beige panels ---


def test_anchor_text_of_the_design_example():
    assert view.anchor_text(_check()) == (
        "Recent sales of Toulon apartments put a 62\u00a0m² flat at **132,000 – 212,000 €**, "
        "typically **167,000 €**. This one is advertised about 8,000 € (4.9 %) above the "
        "typical sale, and 9 % below what similar listings ask today. This is a range from "
        "data, not advice: floor, condition, view and exact location are not in the data."
    )


def test_anchor_text_variants():
    house = view.anchor_text(
        _check(sold=_sold(commune=CARQUEIRANNE, segment="house"), price=100_000)
    )
    assert "62\u00a0m² house" in house and "below the typical sale." in house
    assert "listings" not in house  # no listing for Carqueiranne houses
    same = view.anchor_text(_check(price=167_000, asking=_asking({"median_price_per_m2": 2694.0})))
    assert "advertised at about the typical sale, and in line with what similar" in same
    none = view.anchor_text(_check(sold=_sold(count=0)))
    assert none.startswith("There is no sale of Toulon apartments in 2025 to compare with.")
    assert none.endswith("are not in the data.")


def test_why_lines_of_the_design_example():
    assert view.why_lines(_check()) == [
        "2,582 Toulon apartments were resold in 2025 (new-build left out).",
        "Half of them sold between 2,123 and 3,415 € per\u00a0m². For 62\u00a0m², that is about "
        "132,000 to 212,000 €.",
        "The typical sale was 2,692 € per\u00a0m², about 167,000 € for 62\u00a0m².",
        "Today, 102 similar listings ask 2,581 to 3,933 € per\u00a0m² (160,000 to 244,000 €): "
        "they are your competition.",
        "Not in the data: floor, condition, view and exact location within Toulon. A property "
        "can sit outside the range for good reasons.",
    ]


def test_why_lines_without_sales_or_listings():
    lines = view.why_lines(_check(sold=_sold(commune=CARQUEIRANNE, count=0)))

    assert lines == [
        "No Carqueiranne apartments were resold in 2025, so there is no range.",
        "No live listing of Carqueiranne apartments today, so no competition to show.",
        "Not in the data: floor, condition, view and exact location within Carqueiranne. A "
        "property can sit outside the range for good reasons.",
    ]


def test_why_lines_for_a_single_sale():
    lines = view.why_lines(_check(sold=_sold(count=1, q=(3000.0, 3000.0, 3000.0))))

    assert lines[0] == "1 Toulon apartment was resold in 2025 (new-build left out)."


# --- the page ---


def _html(node: Any) -> list[str]:
    blocks = [item.value for item in node.get("html") if isinstance(item, Html)]
    return blocks + [item.value for item in node.markdown]


CARD = re.compile(
    r'<div class="tm-lbl">(.*?)</div><div class="tm-val"(?: style="color:(#\w+)[^"]*")?>(.*?)'
    r'</div>(?:<div class="tm-sub">(.*?)</div>)?'
)


def _cards(app: AppTest) -> dict[str, tuple[str, str | None, str | None]]:
    cards = {}
    for value in _html(app.main):
        match = CARD.search(value)
        if match:
            label, color, value, sub = match.groups()
            cards[label] = (value, color, sub)
    return cards


def _texts(app: AppTest) -> str:
    return "\n".join(_html(app.main))


@pytest.fixture
def fake_data(monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, list[Any]]]:
    """Replace every reader the page uses; record the arguments each one gets."""
    calls: dict[str, list[Any]] = {"comparables": [], "stats": []}
    st.cache_resource.clear()
    st.cache_data.clear()
    monkeypatch.setenv("DATABASE_URL", UNREACHABLE_URL)  # an engine is built, never used
    monkeypatch.setattr(
        data_access, "read_status", lambda engine: data_access.DataStatus(LATEST, 143, AS_OF)
    )
    monkeypatch.setattr(data_access, "latest_sale", lambda: LATEST)

    def comparables(commune: str, segment: str, months: int, as_of: date) -> ComparableStats:
        calls["comparables"].append((commune, segment, months, as_of))
        return _sold(commune, segment, count=27 if commune == SAINT_MANDRIER else 2582)

    def stats(rooms: tuple[int, ...], dpe: tuple[str, ...]) -> ListingStats:
        calls["stats"].append((rooms, dpe))
        return _asking()

    monkeypatch.setattr(data_access, "sold_comparables", comparables)
    monkeypatch.setattr(data_access, "asking_stats", stats)
    yield calls
    st.cache_resource.clear()
    st.cache_data.clear()


def run_page() -> AppTest:
    app = AppTest.from_file(APP, default_timeout=30).run()
    app.switch_page(PAGE).run()
    return app


def test_page_opens_on_the_design_example_when_buying(fake_data):
    app = run_page()

    assert not app.exception
    assert app.title[0].value == "Check a price"
    assert view.subtitle() in _texts(app)
    assert view.sidebar_note() in "\n".join(_html(app.sidebar))
    assert app.number_input(key="check_price").label == "Advertised price (€)"
    assert _cards(app) == {
        "Advertised at": ("175,000 €", None, "2,823 € per\u00a0m²"),
        "The market prices it at": ("132,000 – 212,000 €", NAVY, "Typical sale ≈ 167,000 €"),
        "Advertised vs typical sale": ("+4.9 %", None, "About 8,000 € above"),
    }
    assert "Where this price sits" in [s.value for s in app.subheader]
    assert "Asking, Nov 2026" in _texts(app)
    assert view.anchor_text(_check()) in [m.value for m in app.markdown]
    assert [w.value for w in app.main.warning] == [view.banner()]
    assert not [m for m in app.markdown if m.value.startswith("Low sample (")]
    # The last calls are this page's (run_page first opens the default page, sold prices).
    assert fake_data["comparables"][-1] == (TOULON, "apartment", 12, LATEST)
    assert fake_data["stats"][-1] == ((), ())


def test_selling_mode_keeps_the_figures_and_changes_the_texts(fake_data):
    app = run_page()
    app.segmented_control(key="pill-mode").set_value("sell").run()

    assert not app.exception
    assert app.number_input(key="check_price").label == "Price you hope for (€)"
    assert app.number_input(key="check_price").value == 175_000
    assert set(_cards(app)) == {
        "You can expect roughly",
        "Most likely around",
        "Your hoped-for price",
    }
    assert "Where your price sits" in [s.value for s in app.subheader]
    assert "Your competition" in _texts(app)
    # Totals only, as designed: the bars carry the surface and the total figures.
    assert "2,582 sales, for 62\u00a0m²" in _texts(app) and ">132,000</text>" in _texts(app)
    assert not app.get("button_group") or all(
        b.key != "pill-unit-small" for b in app.get("button_group")
    )  # selling shows totals only, as designed
    why = "\n".join(f"- {line}" for line in view.why_lines(_check()))
    assert why in [m.value for m in app.markdown]


def test_the_per_m2_switch_redraws_the_bars(fake_data):
    app = run_page()
    app.segmented_control(key="pill-unit-small").set_value("m2").run()

    texts = _texts(app)
    assert ">2,123</text>" in texts and ">3,933</text>" in texts
    assert "for 62\u00a0m²" not in texts.split("Where this price sits")[-1]


def test_typed_figures_and_filters_reach_the_result(fake_data):
    app = run_page()
    app.selectbox(key="check_commune").set_value(CARQUEIRANNE)
    app.selectbox(key="check_segment").set_value("house")
    app.number_input(key="check_surface").set_value(80)
    app.number_input(key="check_price").set_value(200_000)
    app.run()

    assert not app.exception
    assert fake_data["comparables"][-1] == (CARQUEIRANNE, "house", 12, LATEST)
    assert _cards(app)["Advertised at"] == ("200,000 €", None, "2,500 € per\u00a0m²")
    assert "No listings for Carqueiranne houses yet." in _texts(app)


def test_low_sample_badge_and_tag(fake_data):
    app = run_page()
    app.selectbox(key="check_commune").set_value(SAINT_MANDRIER)
    app.run()

    badges = [m.value for m in app.markdown if "Low sample (27 sales" in m.value]
    assert badges
    assert "tm-chip" in _texts(app)


def test_page_says_so_and_stops_when_the_database_is_down(fake_data, monkeypatch):
    def failing(*args: Any) -> ComparableStats:
        raise OperationalError("SELECT 1", None, Exception("connection refused"))

    monkeypatch.setattr(data_access, "sold_comparables", failing)

    app = run_page()

    assert not app.exception
    assert data_access.unreachable_message() in [w.value for w in app.main.warning]
    assert not _cards(app)


# --- In French (task 4.2.9c) ---------------------------------------------------------

NNBSP = "\u202f"  # narrow no-break space: French thousands separator
NBSP = "\u00a0"
ENGLISH_GIVEAWAYS = re.compile(
    r"\b(sales?|listings?|[Pp]rices?|typical|range|Advertised|[Mm]arket|Sold|Asking|"
    r"competition|flat|above|below|data|Shaded|Dot|Read with care|Where|Your|This)\b"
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
    blocks = [item.value for item in app.main.title] + [i.value for i in app.main.subheader]
    blocks += [w.value for w in app.main.warning] + [i.value for i in app.main.markdown]
    blocks += [b for b in _html(app.main) if not b.lstrip().startswith("<style")]
    return re.sub(r"<[^>]+>", " ", " ".join(blocks))


def test_page_in_french_when_buying(fake_data):
    app = run_page_in_french()

    assert not app.exception
    assert app.title[0].value == "Évaluer un prix"
    assert "Saisissez les chiffres de n'importe quel bien" in "\n".join(_html(app.sidebar))
    assert app.number_input(key="check_price").label == "Prix affiché (€)"
    assert app.number_input(key="check_surface").label == "Surface (m²)"
    assert _cards(app) == {
        "Affiché à": (f"175{NNBSP}000{NBSP}€", None, f"2{NNBSP}823{NBSP}€ le{NBSP}m²"),
        "Le marché l&#x27;estime à": (
            f"132{NNBSP}000 – 212{NNBSP}000{NBSP}€",
            NAVY,
            f"Vente typique ≈ 167{NNBSP}000{NBSP}€",
        ),
        "Affiché vs vente typique": (
            f"+4,9{NBSP}%",
            None,
            f"Environ 8{NNBSP}000{NBSP}€ au-dessus",
        ),
    }
    assert "Où se situe ce prix" in [s.value for s in app.subheader]
    texts = _texts(app)
    assert "Affiché, nov. 2026" in texts and "Vendu, 2025" in texts
    assert f"2{NNBSP}582 ventes, pour 62{NBSP}m²" in texts
    assert "En grisé : moitié centrale (25e–75e)" in texts
    assert (
        f'aria-label="Prix de vente : fourchette courante de 132{NNBSP}000 à 212{NNBSP}000 '
        f"euros, médiane 167{NNBSP}000 ; ce prix de 175{NNBSP}000 est dans la fourchette" in texts
    )
    assert "Une fourchette tirée des données pour appuyer votre offre" in texts
    assert app.main.warning[0].value.startswith("**À lire avec prudence.**")
    assert ENGLISH_GIVEAWAYS.findall(_visible_text(app)) == []


def test_page_in_french_when_selling(fake_data):
    app = run_page_in_french()
    with i18n.use("fr"):
        app.segmented_control(key="pill-mode").set_value("sell").run()

    assert not app.exception
    assert app.number_input(key="check_price").label == "Prix espéré (€)"
    cards = _cards(app)
    assert set(cards) == {
        "Vous pouvez espérer environ",
        "Le plus probable : environ",
        "Votre prix espéré",
    }
    assert (
        cards["Vous pouvez espérer environ"][2]
        == f"Moitié centrale des ventes de 2025, pour 62{NBSP}m²"
    )
    assert (
        cards["Votre prix espéré"][2]
        == f"+4,9{NBSP}% au-dessus de la vente typique · dans la fourchette"
    )
    assert "Où se situe votre prix" in [s.value for s in app.subheader]
    assert "Votre concurrence" in _texts(app)
    assert ENGLISH_GIVEAWAYS.findall(_visible_text(app)) == []


def test_mode_and_unit_choices_in_french(fake_data):
    app = run_page_in_french()

    assert app.segmented_control(key="pill-mode").options == ["J'achète", "Je vends"]
    assert app.segmented_control(key="pill-unit-small").options == [
        "Prix total",
        f"Au{NBSP}m²",
    ]


def test_low_sample_badge_in_french(fake_data):
    app = run_page_in_french()
    with i18n.use("fr"):
        app.selectbox(key="check_commune").set_value(SAINT_MANDRIER).run()

    badges = [m for m in app.markdown if "Échantillon faible (27 ventes" in m.value]
    assert len(badges) == 1
    assert badges[0].proto.help.startswith(
        "Moins de 30 ventes ou de 30 annonces avec surface d'un côté : les chiffres sont"
    )
    assert ">Échantillon faible</span>" in _texts(app)


def test_anchor_text_in_french():
    with i18n.use("fr"):
        text = view.anchor_text(_check())
        house = view.anchor_text(
            _check(sold=_sold(commune=CARQUEIRANNE, segment="house"), price=100_000)
        )
        none = view.anchor_text(_check(sold=_sold(count=0)))
    assert text == (
        f"Les ventes récentes d'appartements à Toulon situent un appartement de 62{NBSP}m² à "
        f"**132{NNBSP}000 – 212{NNBSP}000{NBSP}€**, typiquement **167{NNBSP}000{NBSP}€**. "
        f"Ce bien est affiché environ 8{NNBSP}000{NBSP}€ (4,9{NBSP}%) au-dessus de la vente "
        f"typique, et 9{NBSP}% sous ce que demandent aujourd'hui les annonces similaires. "
        "C'est une fourchette tirée des données, pas un conseil : l'étage, l'état, la vue et "
        "l'emplacement exact ne figurent pas dans les données."
    )
    assert f"de maisons à Carqueiranne situent une maison de 62{NBSP}m²" in house
    assert "sous la vente typique." in house
    assert none.startswith("Il n'y a aucune vente d'appartements à Toulon en 2025 à comparer.")


def test_why_lines_in_french():
    with i18n.use("fr"):
        lines = view.why_lines(_check())
        empty = view.why_lines(_check(sold=_sold(commune=CARQUEIRANNE, count=0)))
        single = view.why_lines(
            _check(
                sold=_sold(count=1, q=(3000.0, 3000.0, 3000.0)),
                asking=_asking({"with_surface_count": 1}),
            )
        )
    assert lines == [
        f"2{NNBSP}582 reventes d'appartements à Toulon en 2025 (neuf exclu).",
        f"La moitié des ventes se situe entre 2{NNBSP}123 et 3{NNBSP}415{NBSP}€ le{NBSP}m². "
        f"Pour 62{NBSP}m², cela fait environ 132{NNBSP}000 à 212{NNBSP}000{NBSP}€.",
        f"La vente typique était à 2{NNBSP}692{NBSP}€ le{NBSP}m², soit environ "
        f"167{NNBSP}000{NBSP}€ pour 62{NBSP}m².",
        f"Aujourd'hui, 102 annonces similaires demandent de 2{NNBSP}581 à 3{NNBSP}933{NBSP}€ "
        f"le{NBSP}m² (160{NNBSP}000 à 244{NNBSP}000{NBSP}€) : c'est votre concurrence.",
        "Absents des données : l'étage, l'état, la vue et l'emplacement exact à Toulon. Un "
        "bien peut sortir de la fourchette pour de bonnes raisons.",
    ]
    assert empty[:2] == [
        "Aucune revente d'appartements à Carqueiranne en 2025, donc pas de fourchette.",
        "Aucune annonce en ligne d'appartements à Carqueiranne aujourd'hui, donc pas de "
        "concurrence à montrer.",
    ]
    assert single[0] == "1 revente d'appartements à Toulon en 2025 (neuf exclu)."
    assert single[3].startswith("Aujourd'hui, 1 annonce similaire demande de ")


def test_one_similar_listing_reads_in_the_singular_in_english():
    lines = view.why_lines(_check(asking=_asking({"with_surface_count": 1})))
    assert lines[3].startswith("Today, 1 similar listing asks ")
    assert lines[3].endswith("it is your competition.")

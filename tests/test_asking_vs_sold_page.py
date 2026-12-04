"""Tests for page 3, asking versus sold (task 4.2.5c).

The helpers (dashboard/compare_view.py) are tested as plain functions. The page
is run with Streamlit's headless tester, with the data readers replaced by fakes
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

import compare_view as view
import data_access
import i18n
import pandas as pd
import pytest
import streamlit as st
from sqlalchemy.exc import OperationalError
from streamlit.testing.v1 import AppTest
from streamlit.testing.v1.element_tree import Html
from theme import GREY_BAR, NAVY, TERRACOTTA
from ui import BEIGE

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


def _html(node: Any) -> list[str]:
    """The HTML pieces under a part of the app: st.html blocks, then markdown blocks
    (ui.html writes through markdown, which keeps SVG drawings)."""
    blocks = [item.value for item in node.get("html") if isinstance(item, Html)]
    return blocks + [item.value for item in node.markdown]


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
    assert view.months_label(11) == "≈ 11 months"
    assert view.months_label(1) == "≈ 1 month"
    assert view.months_label(None) == "—"


def test_low_sample_text_names_both_counts():
    assert view.low_sample_text(_pair(sold_count=27)) == "Low sample (27 sales, 35 listings)"
    revest = _pair(sold_count=1, segment="house", commune=LE_REVEST)
    assert view.low_sample_text(revest) == "Low sample (1 sale, 1 listing)"


@pytest.mark.parametrize(
    ("start", "end", "text"),
    [
        (date(2025, 1, 1), LATEST, "2025"),
        (date(2024, 1, 1), LATEST, "2024 – 2025"),
        (date(2025, 7, 1), LATEST, "Jul – Dec 2025"),
        (date(2024, 7, 1), date(2025, 6, 30), "Jul 2024 – Jun 2025"),
    ],
)
def test_window_period(start: date, end: date, text: str):
    assert view.window_period(start, end) == text


def test_window_label_names_the_years_of_the_window():
    assert view.window_label(12, LATEST) == "Last 12 months (2025)"
    assert view.window_label(24, LATEST) == "Last 24 months (2024 – 2025)"
    assert view.window_label(6, LATEST) == "Last 6 months (Jul – Dec 2025)"


def test_card_sub_lines():
    pair = _pair(sold_count=2582)
    assert view.sold_sub(pair, date(2025, 1, 1), LATEST) == "2,582 sales · 2025"
    assert view.asking_sub(pair, AS_OF) == "35 listings · 20 Nov 2026"
    assert view.asking_sub(_pair(commune=CARQUEIRANNE), AS_OF) == "No listings yet"
    assert view.asking_sub(pair, None) == "No listings yet"


def test_counts_text_flags_a_thin_side_only_when_there_is_a_gap():
    assert view.counts_text(_pair()) == "40 sales · 35 listings"
    assert view.counts_text(_pair(sold_count=10)) == "10 sales · 35 listings · low sample"
    assert view.counts_text(_pair(commune=CARQUEIRANNE)) == "40 sales · no listings"


def _with(**changes: Any) -> AskingVsSold:
    return replace(_pair(), **changes)


def test_shared_scale_is_the_smallest_round_axis_that_holds_every_median():
    # The real Toulon figures: the lowest median (2,692) is not round, so it must be rounded
    # down to the step for the axis to start on a round number.
    pairs = [
        _with(sold_median=2692.0, asking_median=3102.0),
        _with(sold_median=4359.0, asking_median=4195.0),
    ]
    scale = view.shared_scale(pairs)
    assert scale is not None
    assert scale.ticks == [2500.0, 3000.0, 3500.0, 4000.0, 4500.0]


def test_shared_scale_keeps_a_median_off_the_right_edge():
    scale = view.shared_scale([_with(sold_median=2500.0, asking_median=3000.0)])
    assert scale is not None
    assert scale.ticks[0] <= 2500.0 and scale.ticks[-1] > 3000.0


def test_shared_scale_without_any_median():
    empty = _with(sold_median=None, asking_median=None)
    assert view.shared_scale([empty]) is None


def test_scale_positions_run_from_the_left_margin_to_the_right_margin():
    scale = view.Scale(2000.0, 4000.0)
    assert scale.x(2000.0) == 30.0
    assert scale.x(4000.0) == 590.0
    assert scale.x(3000.0) == 310.0


def test_dot_svg_draws_sold_as_a_navy_circle_and_asking_as_a_terracotta_square():
    scale = view.Scale(2000.0, 4000.0)
    svg = view.dot_svg(_with(sold_median=2500.0, asking_median=3500.0), scale, "Toulon flats")

    assert f'<circle cx="170.0" cy="30" r="8" fill="{NAVY}"/>' in svg
    assert f'<rect x="442.5" y="22.5" width="15" height="15" rx="2" fill="{TERRACOTTA}"/>' in svg
    assert f'<line x1="170.0" x2="450.0" y1="30" y2="30" stroke="{GREY_BAR}"' in svg
    assert f'fill="{NAVY}">2,500</text>' in svg and f'fill="{TERRACOTTA}">3,500</text>' in svg
    assert 'aria-label="Toulon flats: sold median 2,500, asking median 3,500 euros' in svg


def test_dot_svg_leaves_out_a_missing_side_and_the_link():
    scale = view.Scale(2000.0, 4000.0)
    svg = view.dot_svg(_with(asking_median=None), scale, "Toulon flats")

    assert "<circle" in svg
    assert "<rect" not in svg
    assert "stroke-linecap" not in svg  # no link line
    assert "no asking median" in svg


def test_close_markers_get_their_labels_pushed_apart():
    scale = view.Scale(2000.0, 4000.0)
    svg = view.dot_svg(_with(sold_median=3000.0, asking_median=3050.0), scale, "x")
    assert 'text-anchor="end" fill="' + NAVY in svg
    assert 'text-anchor="start" fill="' + TERRACOTTA in svg


def test_type_panel_has_a_row_per_type_with_a_gap_pill_or_no_data():
    house = _pair(commune=CARQUEIRANNE, segment="house")  # no listing
    panel = view.type_panel_html([_pair(), house], "Toulon")

    assert "Median price per\u00a0m², sold and asking" in panel
    assert "Sold (DVF)" in panel and "Asking (listings)" in panel
    assert '<div style="font-weight:600">Apartment</div>' in panel
    assert '<span class="tm-gap">+20.0 %</span>' in panel
    assert '<span class="tm-gap tm-muted-gap">No data</span>' in panel
    assert panel.count("<svg viewBox") == 3  # the axis and two rows


def test_type_panel_without_any_median_says_so():
    empty = _with(sold_median=None, asking_median=None, gap_pct=None)
    assert "No sold or asking median for Toulon yet." in view.type_panel_html([empty], "Toulon")


def test_the_note_never_calls_the_gap_a_margin_it_can_take():
    text = view.note_text(LATEST, AS_OF)
    assert "**not a negotiation margin**" in text
    assert "sold data ends on 31 Dec 2025, the listings are from 20 Nov 2026" in text
    assert "(sold data ends" not in view.note_text(LATEST, None)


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


def test_delay_zone_is_the_empty_stretch_after_the_last_sold_month():
    start, end = view.delay_zone(_months()) or (None, None)
    assert (f"{start:%Y-%m}", f"{end:%Y-%m}") == ("2026-01", "2026-02")
    assert view.delay_text(_timestamp("2026-01-01", tz=None)) == "No sold data yet for 2026"
    assert view.delay_text(_timestamp("2026-03-01", tz=None)) == "No sold data yet from Mar 2026"


def test_no_delay_zone_when_asking_follows_the_sold_months_at_once():
    both = monthly_asking_vs_sold(_sold_months((date(2026, 11, 5), 2500.0)), _asking_months())
    assert view.delay_zone(both) is None


def test_month_ticks_are_januaries_julies_and_the_last_month():
    months = monthly_asking_vs_sold(
        _sold_months((date(2025, 1, 5), 2500.0)),
        _asking_months(
            _listings(
                {
                    "first_seen_at": _timestamp("2026-11-10"),
                    "last_seen_at": _timestamp("2026-11-11"),
                }
            )
        ),
    )
    ticks = view.month_ticks(months)
    assert [f"{t:%Y-%m}" for t in ticks] == ["2025-01", "2025-07", "2026-01", "2026-07", "2026-11"]


def test_month_ticks_skip_a_last_month_too_close_to_a_label():
    months = monthly_asking_vs_sold(
        _sold_months((date(2025, 1, 5), 2500.0), (date(2025, 8, 5), 2500.0)),
        _asking_months().iloc[0:0],
    )
    assert [f"{t:%Y-%m}" for t in view.month_ticks(months)] == ["2025-01", "2025-07"]


def test_monthly_caption():
    assert view.monthly_caption(_months()).endswith(
        "None does yet: the first should come when DVF covers February 2026."
    )
    both = monthly_asking_vs_sold(_sold_months((date(2026, 11, 5), 2500.0)), _asking_months())
    assert view.monthly_caption(both).endswith("1 month does so far.")


def test_monthly_chart_layers_and_colours():
    layers = view.monthly_chart(_months()).to_dict()["layer"]
    shaded, title, detail, sold_line, sold_points, asking_points, labels = layers

    assert (shaded["mark"]["type"], shaded["mark"]["color"]) == ("rect", BEIGE)
    assert shaded["encoding"]["x2"]["field"] == "end"
    assert title["encoding"]["text"] == {"value": "No sold data yet for 2026"}
    assert detail["encoding"]["text"] == {
        "value": "DVF is published with a delay of several months"
    }
    assert (sold_line["mark"]["type"], sold_line["mark"]["color"]) == ("line", NAVY)
    assert (sold_points["mark"]["shape"], sold_points["mark"]["color"]) == ("circle", NAVY)
    assert (asking_points["mark"]["type"], asking_points["mark"]["color"]) == ("square", TERRACOTTA)
    assert (labels["mark"]["type"], labels["mark"]["color"]) == ("text", TERRACOTTA)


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


CARD = re.compile(
    r'<div class="tm-lbl">(.*?)</div><div class="tm-val"(?: style="color:(#\w+)")?>(.*?)</div>'
    r'(?:<div class="tm-sub">(.*?)</div>)?'
)


def _cards(app: AppTest) -> dict[str, tuple[str, str | None, str | None]]:
    """Label -> (value, colour, sub-line) for each key-figure card."""
    cards = {}
    for value in _html(app.main):
        match = CARD.search(value)
        if match:
            label, color, value, sub = match.groups()
            cards[label] = (value, color, sub)
    return cards


def _texts(app: AppTest) -> str:
    """Everything written in the main area: HTML blocks and markdown."""
    blocks = _html(app.main)
    return " ".join(blocks + [item.value for item in app.main.markdown])


def _captions(app: AppTest) -> list[str]:
    return [item.value for item in app.main.caption]


def _badges(app: AppTest) -> list[str]:
    # st.badge reaches the tester as markdown; the capital L sets it apart from the
    # "low sample" in the per-type rows.
    return [item.value for item in app.main.markdown if "Low sample (" in item.value]


def test_page_opens_on_toulon_apartments_with_the_four_cards(fake_data):
    app = run_page()

    assert not app.exception
    assert app.title[0].value == "Asking versus sold · Toulon"
    assert _cards(app) == {
        "Asking above sold": ("+20.0 %", None, "Toulon apartments"),
        "Sold median per\u00a0m²": ("2,500 €", NAVY, "2,582 sales · 2025"),
        "Asking median per\u00a0m²": ("3,000 €", TERRACOTTA, "35 listings · 20 Nov 2026"),
        "Time between the two": ("≈ 11 months", None, "Sold data ends Dec 2025"),
    }
    assert [w.value for w in app.main.warning] == [
        f"**{view.banner_title()}** {view.banner_text()}"
    ]
    assert "Typical asking price next to the typical sold price" in _texts(app)
    assert not _badges(app)
    texts = _texts(app)
    assert "Median price per\u00a0m², sold and asking" in texts
    assert '<span class="tm-gap">+20.0 %</span>' in texts
    assert "None does yet: the first should come when DVF covers November 2026." in texts
    assert "**not a negotiation margin**" in texts
    assert "sold data ends on 31 Dec 2025" in texts


def test_both_types_are_read_and_the_readers_get_the_filters(fake_data):
    app = run_page()
    app.selectbox(key="cmp_commune").set_value(LE_REVEST)
    app.selectbox(key="cmp_segment").set_value("house")
    app.selectbox(key="cmp_window").set_value(24)
    app.run()

    assert not app.exception
    assert app.title[0].value == "Asking versus sold · Le Revest-les-Eaux"
    assert _cards(app)["Asking above sold"][2] == "Le Revest-les-Eaux houses"
    assert _cards(app)["Sold median per\u00a0m²"][2] == "12 sales · 2024 – 2025"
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
    app.selectbox(key="cmp_segment").set_value("house")
    app.run()

    assert len(_badges(app)) == 1 and "Low sample (12 sales, 1 listing)" in _badges(app)[0]
    assert _cards(app)["Asking above sold"][0] == "+92.0 %"  # 4,800 against 2,500


def test_a_commune_without_listings_shows_no_gap(fake_data):
    app = run_page()
    app.selectbox(key="cmp_commune").set_value(CARQUEIRANNE)
    app.run()

    assert not app.exception
    assert _cards(app)["Asking above sold"][0] == "—"
    assert _cards(app)["Asking median per\u00a0m²"][:3:2] == ("—", "No listings yet")
    assert _cards(app)["Time between the two"][0] == "—"
    assert '<span class="tm-gap tm-muted-gap">No data</span>' in _texts(app)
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
    assert data_access.unreachable_message() in [w.value for w in app.main.warning]
    assert not app.title


# --- In French (task 4.2.9b) ---------------------------------------------------------

NNBSP = "\u202f"  # narrow no-break space: French thousands separator
NBSP = "\u00a0"
ENGLISH_GIVEAWAYS = re.compile(
    r"\b([Aa]sking|[Ss]old|[Mm]edian|sales?|listings?|apartments|houses|Low sample|"
    r"months?|No data|Month by month|Time between|negotiation|yet)\b"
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
    blocks += _captions(app) + [w.value for w in app.main.warning]
    blocks += [b for b in _html(app.main) if not b.lstrip().startswith("<style")]
    blocks += [item.value for item in app.main.markdown]
    return re.sub(r"<[^>]+>", " ", " ".join(blocks))


def test_page_in_french_translates_title_cards_and_note(fake_data):
    app = run_page_in_french()

    assert not app.exception
    assert app.title[0].value == "Affiché vs Vendu · Toulon"
    assert _cards(app) == {
        "Écart affiché / vendu": (f"+20,0{NBSP}%", None, "appartements à Toulon"),
        "Prix de vente médian au\u00a0m²": (
            f"2{NNBSP}500{NBSP}€",
            NAVY,
            f"2{NNBSP}582 ventes · 2025",
        ),
        "Prix affiché médian au\u00a0m²": (
            f"3{NNBSP}000{NBSP}€",
            TERRACOTTA,
            "35 annonces · 20 nov. 2026",
        ),
        "Décalage entre les deux": ("≈ 11 mois", None, "Ventes jusqu&#x27;à déc. 2025"),
    }
    assert [w.value for w in app.main.warning] == [
        "**«\u00a0En ligne\u00a0» ne veut pas dire «\u00a0encore à vendre\u00a0».** Les prix "
        "affichés viennent des annonces encore visibles ; certaines ont peut-être déjà disparu."
    ]
    texts = _texts(app)
    assert "Le prix affiché typique à côté du prix de vente typique" in texts
    assert "Prix médian au\u00a0m², vendu et affiché" in texts
    assert "Vendu (DVF)" in texts and "Affiché (annonces)" in texts
    assert f'<span class="tm-gap">+20,0{NBSP}%</span>' in texts
    # Each row of the per-type panel is described for screen readers, in French.
    assert f'aria-label="appartements à Toulon : médiane vendue 2{NNBSP}500, médiane' in texts
    assert 'aria-label="maisons à Toulon : médiane vendue' in texts
    assert (
        "Aucun pour l'instant : le premier devrait arriver quand DVF couvrira novembre 2026."
        in texts
    )
    assert "**pas une marge de négociation**" in texts
    assert "les ventes s'arrêtent au 31 déc. 2025, les annonces datent du 20 nov. 2026" in texts
    assert [item.value for item in app.main.subheader] == ["Mois par mois · appartements"]
    assert ENGLISH_GIVEAWAYS.findall(_visible_text(app)) == []


def test_sidebar_labels_and_choices_in_french(fake_data):
    app = run_page_in_french()

    assert app.selectbox(key="cmp_commune").label == "Commune"
    assert app.selectbox(key="cmp_segment").label == "Type de bien"
    assert app.selectbox(key="cmp_segment").options == ["Appartement", "Maison"]
    window = app.selectbox(key="cmp_window")
    assert window.label == "Période des prix de vente"
    assert window.options == [
        "Les 6 derniers mois (juil. – déc. 2025)",
        "Les 12 derniers mois (2025)",
        "Les 24 derniers mois (2024 – 2025)",
    ]


def test_low_sample_and_a_commune_without_listings_in_french(fake_data):
    app = run_page_in_french()
    with i18n.use("fr"):
        app.selectbox(key="cmp_commune").set_value(LE_REVEST)
        app.selectbox(key="cmp_segment").set_value("house")
        app.run()

    assert not app.exception
    assert _cards(app)["Écart affiché / vendu"][2] == "maisons au Revest-les-Eaux"
    badges = [item.value for item in app.main.markdown if "Échantillon faible (" in item.value]
    assert len(badges) == 1 and "Échantillon faible (12 ventes, 1 annonce)" in badges[0]
    # The stored values stay codes, so the readers get the same arguments in French.
    assert fake_data["comparables"][-1] == (LE_REVEST, "house", 12, LATEST)

    with i18n.use("fr"):
        app.selectbox(key="cmp_commune").set_value(CARQUEIRANNE)
        app.selectbox(key="cmp_segment").set_value("apartment")
        app.run()
    assert _cards(app)["Prix affiché médian au\u00a0m²"][:3:2] == ("—", "Pas encore d&#x27;annonce")
    assert '<span class="tm-gap tm-muted-gap">Pas de données</span>' in _texts(app)
    assert (
        "Pas encore de prix affichés pour les appartements à Carqueiranne, donc pas d'écart "
        "à montrer." in _captions(app)
    )


def test_french_words_of_the_page_3_helpers():
    with i18n.use("fr"):
        assert view.months_label(1) == "≈ 1 mois"
        assert view.sales_word(2582) == f"2{NNBSP}582 ventes"
        assert view.sales_word(1) == "1 vente"
        assert (
            view.delay_text(_timestamp("2026-01-01", tz=None)) == "Pas encore de ventes pour 2026"
        )
        assert view.delay_text(_timestamp("2026-03-01", tz=None)) == (
            "Pas encore de ventes depuis mars 2026"
        )
        assert view.window_label(12, LATEST) == "Les 12 derniers mois (2025)"


def test_monthly_caption_counts_months_in_each_language():
    months = pd.DataFrame(
        {
            "gap_pct": [5.0, None],
            "asking_median": [3000.0, None],
            "month_start": [pd.Timestamp("2025-11-01"), pd.Timestamp("2025-12-01")],
        }
    )
    assert view.monthly_caption(months).endswith("1 month does so far.")
    assert view.monthly_caption(months.assign(gap_pct=[5.0, 6.0])).endswith("2 months do so far.")
    with i18n.use("fr"):
        assert view.monthly_caption(months).endswith(" : 1 mois pour l'instant.")


def test_dot_rows_and_chart_in_french():
    pair = _pair()  # sold 2,500, asking 3,000
    scale = view.shared_scale([pair])
    assert scale is not None
    with i18n.use("fr"):
        svg = view.dot_svg(pair, scale, "appartements à Toulon")
        empty = view.dot_svg(replace(pair, asking_median=None), scale, "maisons à Toulon")
        spec = view.monthly_chart(
            monthly_asking_vs_sold(_sold_months((date(2025, 11, 5), 2500.0)), _asking_months())
        ).to_dict()
    assert (
        f"appartements à Toulon : médiane vendue 2{NNBSP}500, médiane affichée 3{NNBSP}000 "
        "euros le mètre carré" in svg
    )
    assert "pas de médiane affichée" in empty
    assert spec["config"]["locale"]["number"]["decimal"] == ","
    titles = {
        tip["title"]
        for layer in spec["layer"]
        for tip in layer.get("encoding", {}).get("tooltip", [])
    }
    assert titles == {
        "Mois",
        "Médiane vendue\u00a0€/m²",
        "Ventes",
        "Médiane affichée\u00a0€/m²",
        "Annonces avec surface",
    }


def test_row_counts_break_only_between_counts():
    # French counts are longer; "2 582 ventes · 102 annonces" must not split "102" from
    # "annonces" in the narrow first column.
    with i18n.use("fr"):
        html = view.type_panel_html([_pair(sold_count=2582)], "Toulon")
    assert (
        f'<span style="white-space:nowrap">2{NNBSP}582 ventes</span> · '
        '<span style="white-space:nowrap">35 annonces</span>' in html
    )

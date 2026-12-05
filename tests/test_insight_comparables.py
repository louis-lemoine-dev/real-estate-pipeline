"""Tests for the comparable sales of a matched listing (roadmap 5.2.1 and 5.2.2).

Sales frames are built with the real `_sales_frame` (pure tests) or stored
through the real cleaning and loading code into an in-memory SQLite table shaped
like the real one (database tests), so their dtypes match production.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from typing import Any

import pandas as pd
import pytest
from sqlalchemy import (
    Boolean,
    Column,
    Date,
    Float,
    Integer,
    MetaData,
    String,
    Table,
    create_engine,
)
from sqlalchemy.engine import Engine

from real_estate_pipeline.analysis.market import _sales_frame
from real_estate_pipeline.dvf.cleaning import clean_transactions
from real_estate_pipeline.dvf.load import load_transactions
from real_estate_pipeline.dvf.models import Transaction
from real_estate_pipeline.insights.comparables import (
    EXAMPLE_COUNT,
    MIN_SAMPLE,
    SURFACE_TOLERANCE_M2,
    WINDOW_MONTHS,
    build_context,
    closest_examples,
    comparable_contexts,
    format_context,
    listing_key,
    sales_in_band,
)

TOULON = "83137"
START, END = date(2025, 1, 1), date(2025, 12, 31)


def sales(*rows: tuple[int, date, float, float]) -> pd.DataFrame:
    """A sales frame from (id, date, price, surface) rows, through the real builder."""
    return _sales_frame(
        [{"id_mutation": i, "date": d, "price": p, "surface_bati": s} for i, d, p, s in rows]
    )


def listing(**changes: Any) -> dict[str, Any]:
    """A matched Toulon studio: 25 m2 at 70,000 euros (2,800 EUR/m2)."""
    base = {
        "id": "L1",
        "property_type": "Appartement",
        "location": "Toulon (83)",
        "rooms": 1,
        "surface_m2": 25.0,
        "price": 70_000,
    }
    return {**base, **changes}


# --- settings ---


def test_settings_match_the_approved_design():
    assert SURFACE_TOLERANCE_M2 == 10
    assert WINDOW_MONTHS == 12
    assert EXAMPLE_COUNT == 10
    assert MIN_SAMPLE == 30


# --- which listing, which sales ---


def test_listing_key_reads_commune_and_segment():
    assert listing_key(listing()) == (TOULON, "apartment")
    assert listing_key(listing(property_type="Villa", location="Hyères (83)")) == (
        "83069",
        "house",
    )


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"location": "Marseille (13)"}, "no known commune"),
        ({"location": None}, "no known commune"),
        ({"property_type": "Parking / Garage"}, "no sold-price segment"),
    ],
)
def test_listing_key_refuses_what_has_no_sales(changes, message):
    with pytest.raises(ValueError, match=message):
        listing_key(listing(**changes))


def test_band_includes_both_ends_and_nothing_outside():
    frame = sales(
        (1, date(2025, 5, 1), 50_000, 14.9),
        (2, date(2025, 5, 1), 50_000, 15.0),
        (3, date(2025, 5, 1), 50_000, 25.0),
        (4, date(2025, 5, 1), 50_000, 35.0),
        (5, date(2025, 5, 1), 50_000, 35.1),
    )
    assert list(sales_in_band(frame, 25.0, 10.0)["id_mutation"]) == [2, 3, 4]


def test_examples_are_closest_in_size_then_most_recent_then_by_id():
    frame = sales(
        (1, date(2025, 2, 1), 60_000, 30.0),  # 5 m2 away
        (2, date(2025, 3, 1), 60_000, 24.0),  # 1 m2 away, older
        (3, date(2025, 9, 1), 60_000, 26.0),  # 1 m2 away, newer
        (4, date(2025, 9, 1), 60_000, 24.0),  # 1 m2 away, same date as 3, higher id
        (5, date(2025, 1, 1), 60_000, 25.0),  # exact
    )
    examples = closest_examples(frame, 25.0, 4)
    assert [sale.id_mutation for sale in examples] == [5, 3, 4, 2]
    assert examples[0].date == date(2025, 1, 1)
    assert examples[0].price_per_m2 == pytest.approx(2_400.0)


def test_examples_are_capped():
    frame = sales(*[(i, date(2025, 6, 1), 60_000, 25.0) for i in range(1, 16)])
    assert len(closest_examples(frame, 25.0, EXAMPLE_COUNT)) == EXAMPLE_COUNT


# --- the figures (computed in code, never by the model) ---


def test_context_figures_come_from_the_band_only():
    frame = sales(
        (1, date(2025, 3, 1), 60_000, 20.0),  # 3,000
        (2, date(2025, 4, 1), 75_000, 25.0),  # 3,000
        (3, date(2025, 5, 1), 105_000, 30.0),  # 3,500
        (4, date(2025, 6, 1), 66_000, 33.0),  # 2,000
        (5, date(2025, 7, 1), 200_000, 80.0),  # outside the band: 2,500
    )
    context = build_context(listing(), frame, START, END)

    assert context.surface_min_m2 == 15.0
    assert context.surface_max_m2 == 35.0
    assert context.stats.sale_count == 4
    assert context.stats.median_price_per_m2 == pytest.approx(3_000.0)
    assert context.stats.q25_price_per_m2 == pytest.approx(2_750.0)
    assert context.stats.q75_price_per_m2 == pytest.approx(3_125.0)
    assert context.stats.low_sample  # 4 < 30
    assert context.stats.window_start == START and context.stats.window_end == END
    assert context.listing_price_per_m2 == pytest.approx(2_800.0)
    assert context.gap_pct == pytest.approx(-100 / 15)  # 2,800 vs 3,000
    assert {sale.id_mutation for sale in context.examples} == {1, 2, 3, 4}


def test_a_large_enough_sample_is_not_flagged():
    frame = sales(*[(i, date(2025, 6, 1), 75_000, 25.0) for i in range(1, MIN_SAMPLE + 1)])
    context = build_context(listing(), frame, START, END)
    assert context.stats.sale_count == MIN_SAMPLE
    assert not context.stats.low_sample
    assert len(context.examples) == EXAMPLE_COUNT


def test_other_settings_are_applied():
    frame = sales(
        (1, date(2025, 3, 1), 60_000, 20.0),
        (2, date(2025, 4, 1), 60_000, 24.0),
        (3, date(2025, 5, 1), 60_000, 29.0),
    )
    context = build_context(
        listing(), frame, START, END, tolerance=2, example_count=1, min_sample=1
    )
    assert context.stats.sale_count == 1
    assert [sale.id_mutation for sale in context.examples] == [2]
    assert not context.stats.low_sample


def test_example_count_is_applied():
    frame = sales(*[(i, date(2025, 6, 1), 75_000, 20.0 + i) for i in range(1, 6)])
    context = build_context(listing(), frame, START, END, example_count=2)
    assert context.stats.sale_count == 5
    assert [sale.id_mutation for sale in context.examples] == [5, 4]  # 25 m2, then 24 m2


def test_no_sale_in_the_band_gives_no_figures():
    frame = sales((1, date(2025, 3, 1), 300_000, 90.0))
    context = build_context(listing(), frame, START, END)
    assert context.stats.sale_count == 0
    assert context.stats.median_price_per_m2 is None
    assert context.gap_pct is None
    assert context.examples == ()


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"surface_m2": None}, "surface"),
        ({"surface_m2": float("nan")}, "surface"),
        ({"surface_m2": 0.0}, "surface"),
        ({"price": None}, "price"),
        ({"price": 0}, "price"),
    ],
)
def test_a_listing_without_surface_or_price_is_refused(changes, message):
    with pytest.raises(ValueError, match=message):
        build_context(listing(**changes), sales(), START, END)


# --- the text block for the model (5.2.2) ---


def test_text_block_states_figures_sample_period_and_location_caveat():
    frame = sales(
        (1, date(2025, 3, 1), 60_000, 20.0),
        (2, date(2025, 4, 1), 75_000, 25.0),
        (3, date(2025, 5, 1), 105_000, 30.0),
        (4, date(2025, 6, 1), 66_000, 33.0),
    )
    text = format_context(build_context(listing(), frame, START, END))

    assert "Listing: 25 m2 for 70,000 EUR = 2,800 EUR/m2." in text
    assert "apartment resales in Toulon of 15 to 35 m2" in text
    assert "from 2025-01-01 to 2025-12-31" in text
    assert "whole commune" in text and "neighbourhood" in text
    assert "Sample size: 4 sales." in text
    assert "small sample" in text
    assert "Median price: 3,000 EUR/m2." in text
    assert "2,750 EUR/m2 to 3,125 EUR/m2" in text
    assert "Listing vs median: -6.7%." in text
    assert "Examples (4 sales closest in size):" in text
    assert "- 2025-04-01: 25 m2, 75,000 EUR, 3,000 EUR/m2" in text
    # Every example in the band is listed; the sale outside it never is.
    assert text.count("\n- ") == 4


def test_text_block_shows_a_plus_sign_above_the_median():
    frame = sales((1, date(2025, 3, 1), 50_000, 25.0))  # 2,000 EUR/m2
    text = format_context(build_context(listing(), frame, START, END))
    assert "Listing vs median: +40.0%." in text


def test_text_block_without_a_small_sample_has_no_warning():
    frame = sales(*[(i, date(2025, 6, 1), 75_000, 25.0) for i in range(1, MIN_SAMPLE + 1)])
    text = format_context(build_context(listing(), frame, START, END))
    assert "small sample" not in text
    assert f"Sample size: {MIN_SAMPLE} sales." in text
    assert text.count("\n- ") == EXAMPLE_COUNT


def test_text_block_with_no_sale_says_the_price_cannot_be_judged():
    text = format_context(build_context(listing(), sales(), START, END))
    assert "Sample size: 0 sales." in text
    assert "cannot be judged" in text
    assert "Median" not in text


# --- reading the database ---


def _transaction(id_mutation: int, **overrides: Any) -> Transaction:
    """A Toulon resale apartment of 25 m2 at 75,000 euros, sold in June 2025."""
    base = Transaction(
        id_mutation=id_mutation,
        date=date(2025, 6, 15),
        year=2025,
        price=75_000.0,
        is_vefa=False,
        nature_mutation_code=1,
        nature_mutation_label="Vente",
        property_type_code="121",
        property_type_label="UN APPARTEMENT",
        surface_bati=25.0,
        surface_terrain=0.0,
        rooms=1,
        commune_code=TOULON,
    )
    return replace(base, **overrides)


@pytest.fixture
def engine() -> Engine:
    """In-memory `transactions` table shaped like the real one (Integer for the
    bigint key, Float for numeric)."""
    engine = create_engine("sqlite:///:memory:")
    metadata = MetaData()
    Table(
        "transactions",
        metadata,
        Column("id_mutation", Integer, primary_key=True, autoincrement=False),
        Column("date", Date, nullable=False),
        Column("year", Integer, nullable=False),
        Column("price", Float, nullable=True),
        Column("is_vefa", Boolean, nullable=False),
        Column("nature_mutation_code", Integer, nullable=False),
        Column("nature_mutation_label", String, nullable=False),
        Column("property_type_code", String, nullable=False),
        Column("property_type_label", String, nullable=False),
        Column("surface_bati", Float, nullable=False),
        Column("surface_terrain", Float, nullable=False),
        Column("rooms", Integer, nullable=True),
        Column("commune_code", String, nullable=False),
    )
    metadata.create_all(engine)
    return engine


def _store(engine: Engine, *transactions: Transaction) -> None:
    load_transactions(clean_transactions(list(transactions)), engine)


def test_contexts_use_the_last_twelve_months_and_the_market_rules(engine):
    _store(
        engine,
        _transaction(1),  # counts
        _transaction(2, date=date(2025, 12, 31), price=90_000.0),  # latest sale: window end
        _transaction(3, date=date(2025, 1, 1)),  # first day of the window: counts
        _transaction(4, date=date(2024, 12, 31), year=2024),  # before the window
        _transaction(5, is_vefa=True),  # new-build: never counted
        _transaction(6, surface_bati=60.0),  # outside the size band
        _transaction(7, commune_code="83069"),  # another commune
        _transaction(8, property_type_code="111", property_type_label="UNE MAISON"),  # a house
        _transaction(9, rooms=None),  # no room count: still counted (surface decides)
    )
    listings = pd.DataFrame([listing(id="A"), listing(id="B", surface_m2=60.0, price=150_000)])

    first, second = comparable_contexts(engine, listings)

    assert first.listing_id == "A"
    assert first.stats.window_start == date(2025, 1, 1)
    assert first.stats.window_end == date(2025, 12, 31)
    assert {sale.id_mutation for sale in first.examples} == {1, 2, 3, 9}
    assert first.stats.sale_count == 4
    assert second.listing_id == "B"
    assert [sale.id_mutation for sale in second.examples] == [6]


def test_each_commune_gets_its_own_sales(engine):
    _store(
        engine,
        _transaction(1),  # Toulon
        _transaction(2, commune_code="83069"),  # Hyères
    )
    listings = pd.DataFrame(
        [listing(id="T"), listing(id="H", location="Hyères (83)"), listing(id="T2")]
    )
    toulon, hyeres, toulon_again = comparable_contexts(engine, listings)
    assert [sale.id_mutation for sale in toulon.examples] == [1]
    assert [sale.id_mutation for sale in hyeres.examples] == [2]
    assert hyeres.stats.commune_code == "83069"
    assert [sale.id_mutation for sale in toulon_again.examples] == [1]


def test_contexts_accept_an_explicit_window(engine):
    _store(engine, _transaction(1, date=date(2025, 6, 15)), _transaction(2, date=date(2025, 3, 30)))
    (context,) = comparable_contexts(
        engine, pd.DataFrame([listing()]), as_of=date(2025, 6, 30), window_months=3
    )
    # The dashboard's own window rule: 30 Jun minus 3 months is 30 Mar, plus one day.
    assert context.stats.window_start == date(2025, 3, 31)
    assert [sale.id_mutation for sale in context.examples] == [1]

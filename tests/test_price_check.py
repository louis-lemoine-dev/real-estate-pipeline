"""Tests for src/real_estate_pipeline/analysis/price_check.py (pure, no database).

Both sides are built through the real summary functions, so the inputs have the
shapes and types production gives them. Sold prices per m2 of 2,000, 2,500,
3,000, 3,500 and 4,000 give a middle half of 2,500 to 3,500 and a median of
3,000 (linear quartiles, as Postgres' percentile_cont); listings at 3,000, 3,400
and 3,800 per m2 give 3,200 to 3,600 and a median of 3,400.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pandas as pd
import pytest

from real_estate_pipeline.analysis.listings import (
    ListingStats,
    match_listings,
    summarize_listings,
)
from real_estate_pipeline.analysis.market import _sales_frame, summarize_comparables
from real_estate_pipeline.analysis.price_check import Band, check_price, position

TOULON = "83137"
LE_REVEST = "83103"
WINDOW = (date(2025, 1, 1), date(2025, 12, 31))
SOLD_PRICES = (2000.0, 2500.0, 3000.0, 3500.0, 4000.0)
ASKING_PRICES = (3000.0, 3400.0, 3800.0)


def _sold(*prices: float, commune: str = TOULON, segment: str = "apartment", min_sample=30):
    rows = [
        {"id_mutation": i, "date": date(2025, 6, 1), "price": p * 100.0, "surface_bati": 100.0}
        for i, p in enumerate(prices, start=1)
    ]
    return summarize_comparables(
        _sales_frame(rows), commune, segment, *WINDOW, min_sample=min_sample
    )


def _asking(*prices_per_m2: float, extra: list[dict] | None = None, min_sample=30):
    """Toulon apartments of 50 m2 at the given prices per m2, plus any extra rows."""
    defaults = {
        "property_type": "Appartement",
        "location": "Toulon (83)",
        "surface_m2": Decimal("50"),
        "first_seen_at": pd.Timestamp("2026-11-20 21:57", tz="UTC"),
        "last_seen_at": pd.Timestamp("2026-11-20 21:59", tz="UTC"),
    }
    rows = [{**defaults, "price": int(p * 50)} for p in prices_per_m2] + [
        {**defaults, **row} for row in (extra or [])
    ]
    listings = pd.DataFrame([{"id": f"L{i}", **row} for i, row in enumerate(rows, start=1)])
    events = pd.DataFrame({"listing_id": [], "delta_eur": []})
    table = summarize_listings(match_listings(listings), events, min_sample)
    return ListingStats(by_segment=table, live_total=len(listings), unmatched=0, as_of=None)


NO_LISTINGS = ListingStats(by_segment=pd.DataFrame(), live_total=0, unmatched=0, as_of=None)


# --- position ---


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (2499.99, "below"),
        (2500.0, "inside"),
        (3000.0, "inside"),
        (3500.0, "inside"),
        (3500.01, "above"),
    ],
)
def test_position_includes_both_ends_of_the_middle_half(value, expected):
    assert position(value, 2500.0, 3500.0) == expected


@pytest.mark.parametrize(("q25", "q75"), [(None, 3500.0), (2500.0, None), (None, None)])
def test_no_position_without_a_middle_half(q25, q75):
    assert position(3000.0, q25, q75) is None


# --- check_price ---


def test_a_price_inside_both_ranges():
    result = check_price(_sold(*SOLD_PRICES), _asking(*ASKING_PRICES), 50, 160_000)

    assert result.commune_code == TOULON
    assert result.segment == "apartment"
    assert result.surface == 50
    assert result.price == 160_000
    assert result.price_per_m2 == pytest.approx(3200.0)
    assert result.sold == Band(q25=2500.0, median=3000.0, q75=3500.0, count=5, low_sample=True)
    assert (result.sold_window_start, result.sold_window_end) == WINDOW
    assert result.asking.q25 == pytest.approx(3200.0)
    assert result.asking.median == pytest.approx(3400.0)
    assert result.asking.q75 == pytest.approx(3600.0)
    assert (result.asking.count, result.asking.low_sample, result.asking_live) == (3, True, 3)
    assert result.sold_position == "inside"
    assert result.asking_position == "inside"
    assert result.vs_typical_pct == pytest.approx(3200 / 3000 * 100 - 100)  # +6.67 %
    assert result.vs_typical_eur == pytest.approx(10_000.0)  # 160,000 against 150,000
    assert result.vs_asking_pct == pytest.approx(3200 / 3400 * 100 - 100)  # -5.88 %


@pytest.mark.parametrize(
    ("price", "sold_position", "asking_position"),
    [
        (120_000, "below", "below"),  # 2,400 per m2
        (125_000, "inside", "below"),  # 2,500: exactly on the sold 25th percentile
        (175_000, "inside", "inside"),  # 3,500: exactly on the sold 75th percentile
        (180_000, "above", "inside"),  # 3,600: exactly on the asking 75th percentile
        (185_000, "above", "above"),  # 3,700
    ],
)
def test_positions_against_each_side(price, sold_position, asking_position):
    result = check_price(_sold(*SOLD_PRICES), _asking(*ASKING_PRICES), 50, price)

    assert (result.sold_position, result.asking_position) == (sold_position, asking_position)


def test_a_price_below_the_typical_sale_gives_negative_gaps():
    result = check_price(_sold(*SOLD_PRICES), _asking(*ASKING_PRICES), 80, 200_000)  # 2,500

    assert result.vs_typical_pct == pytest.approx(-100 / 6)  # 2,500 against 3,000
    assert result.vs_typical_eur == pytest.approx(-40_000.0)  # 200,000 against 240,000
    assert result.vs_asking_pct == pytest.approx(2500 / 3400 * 100 - 100)


def test_the_asking_side_counts_listings_without_a_surface_as_live_only():
    asking = _asking(*ASKING_PRICES, extra=[{"surface_m2": None, "price": 99_000}])
    result = check_price(_sold(*SOLD_PRICES), asking, 50, 160_000)

    assert (result.asking.count, result.asking_live) == (3, 4)
    assert result.asking.median == pytest.approx(3400.0)


def test_the_asking_side_is_the_same_commune_and_type_only():
    other = [{"location": "Le Revest-les-Eaux (83)", "price": 50 * 9000}]
    house = [{"property_type": "Maison", "price": 50 * 9000}]
    asking = _asking(*ASKING_PRICES, extra=other + house)
    result = check_price(_sold(*SOLD_PRICES), asking, 50, 160_000)

    assert result.asking.median == pytest.approx(3400.0)
    assert result.asking_live == 3


def test_no_listing_for_this_commune_leaves_the_asking_side_empty():
    sold = _sold(*SOLD_PRICES, commune=LE_REVEST)
    result = check_price(sold, _asking(*ASKING_PRICES), 50, 160_000)

    assert result.asking == Band(None, None, None, count=0, low_sample=True)
    assert result.asking_live == 0
    assert result.asking_position is None
    assert result.vs_asking_pct is None
    assert result.sold_position == "inside"  # the sold side still answers


def test_an_empty_listing_table_leaves_the_asking_side_empty():
    result = check_price(_sold(*SOLD_PRICES), NO_LISTINGS, 50, 160_000)

    assert result.asking.count == 0 and result.asking_position is None


def test_no_sale_in_the_window_leaves_the_sold_side_empty():
    result = check_price(_sold(), _asking(*ASKING_PRICES), 50, 160_000)

    assert result.sold == Band(None, None, None, count=0, low_sample=True)
    assert result.sold_position is None
    assert result.vs_typical_pct is None
    assert result.vs_typical_eur is None
    assert result.asking_position == "inside"  # the asking side still answers


def test_low_sample_flags_come_from_each_side():
    result = check_price(
        _sold(*SOLD_PRICES, min_sample=5), _asking(*ASKING_PRICES, min_sample=4), 50, 160_000
    )

    assert result.sold.low_sample is False  # 5 sales, threshold 5
    assert result.asking.low_sample is True  # 3 listings, threshold 4


@pytest.mark.parametrize(("surface", "price"), [(0, 160_000), (-5, 160_000), (50, 0), (50, -1)])
def test_a_surface_or_price_of_zero_or_less_is_refused(surface, price):
    with pytest.raises(ValueError, match="must be above 0"):
        check_price(_sold(*SOLD_PRICES), _asking(*ASKING_PRICES), surface, price)


# --- Band.total ---


def test_a_band_figure_as_a_total_price():
    band = Band(q25=2123.0, median=2692.0, q75=3415.0, count=2582, low_sample=False)

    assert band.total(band.q25, 62) == pytest.approx(131_626.0)
    assert band.total(band.median, 62) == pytest.approx(166_904.0)
    assert band.total(None, 62) is None

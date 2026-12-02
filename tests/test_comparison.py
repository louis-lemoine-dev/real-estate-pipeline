"""Tests for src/real_estate_pipeline/analysis/comparison.py (pure, no database).

Both sides are built through the real summary functions, so the inputs have the
shapes and types production gives them.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pandas as pd
import pytest

from real_estate_pipeline.analysis.comparison import (
    MONTHLY_COLUMNS,
    asking_vs_sold,
    gap_percent,
    monthly_asking_vs_sold,
    months_between,
)
from real_estate_pipeline.analysis.listings import (
    ListingStats,
    match_listings,
    summarize_listing_months,
    summarize_listings,
)
from real_estate_pipeline.analysis.market import (
    _sales_frame,
    median_price_per_m2_by_period,
    summarize_comparables,
)

TOULON = "83137"
LE_REVEST = "83103"
WINDOW = (date(2025, 1, 1), date(2025, 12, 31))


def _sales(*pairs: tuple[date, float]) -> pd.DataFrame:
    """Market sales of 100 m2 at the given price per m2."""
    rows = [
        {"id_mutation": i, "date": d, "price": ppm2 * 100.0, "surface_bati": 100.0}
        for i, (d, ppm2) in enumerate(pairs, start=1)
    ]
    return _sales_frame(rows)


def _sold(*prices: float, commune: str = TOULON, segment: str = "apartment", min_sample=30):
    sales = _sales(*[(date(2025, 6, 1), p) for p in prices])
    return summarize_comparables(sales, commune, segment, *WINDOW, min_sample=min_sample)


def _listings(*rows: dict) -> pd.DataFrame:
    defaults = {
        "property_type": "Appartement",
        "location": "Toulon (83)",
        "surface_m2": Decimal("50"),
        "price": 150000,
        "first_seen_at": pd.Timestamp("2026-11-20 21:57", tz="UTC"),
        "last_seen_at": pd.Timestamp("2026-11-20 21:59", tz="UTC"),
    }
    return pd.DataFrame([{"id": f"L{i}", **defaults, **row} for i, row in enumerate(rows, start=1)])


def _asking(listings: pd.DataFrame, min_sample: int = 30) -> ListingStats:
    events = pd.DataFrame({"listing_id": [], "delta_eur": []})
    table = summarize_listings(match_listings(listings), events, min_sample)
    return ListingStats(by_segment=table, live_total=len(listings), unmatched=0, as_of=None)


def _at(price_per_m2: float, **row) -> dict:
    return {"price": int(price_per_m2 * 50), **row}


# --- gap_percent ---


@pytest.mark.parametrize(
    ("asking", "sold", "gap"),
    [(3000.0, 2500.0, 20.0), (2000.0, 2500.0, -20.0), (2500.0, 2500.0, 0.0)],
)
def test_gap_percent(asking, sold, gap):
    assert gap_percent(asking, sold) == pytest.approx(gap)


def test_gap_percent_of_the_toulon_example():
    assert gap_percent(3102.0308, 2691.6084) == pytest.approx(15.248, abs=0.001)


@pytest.mark.parametrize(
    ("asking", "sold"), [(None, 2500.0), (3000.0, None), (float("nan"), 2500.0), (3000.0, 0.0)]
)
def test_no_gap_without_both_figures(asking, sold):
    assert gap_percent(asking, sold) is None


# --- asking_vs_sold ---


def test_both_sides_and_the_gap():
    sold = _sold(*[2500.0] * 40)
    asking = _asking(_listings(*[_at(3000.0) for _ in range(35)], {"surface_m2": None}))

    pair = asking_vs_sold(sold, asking)

    assert (pair.commune_code, pair.segment) == (TOULON, "apartment")
    assert (pair.sold_median, pair.sold_count, pair.sold_low_sample) == (2500.0, 40, False)
    assert (pair.asking_median, pair.asking_count, pair.asking_live) == (3000.0, 35, 36)
    assert pair.asking_low_sample is False
    assert pair.gap_pct == pytest.approx(20.0)
    assert pair.low_sample is False


@pytest.mark.parametrize(("sold_n", "asking_n"), [(10, 35), (40, 10), (10, 10)])
def test_the_pair_is_low_sample_when_either_side_is(sold_n: int, asking_n: int):
    sold = _sold(*[2500.0] * sold_n)
    asking = _asking(_listings(*[_at(3000.0) for _ in range(asking_n)]))

    pair = asking_vs_sold(sold, asking)

    assert pair.low_sample is True
    assert pair.sold_low_sample is (sold_n < 30)
    assert pair.asking_low_sample is (asking_n < 30)
    assert pair.gap_pct == pytest.approx(20.0)  # still given, but flagged


def test_the_asking_side_is_read_for_the_same_commune_and_segment():
    sold = _sold(*[2500.0] * 40, commune=LE_REVEST, segment="house")
    asking = _asking(
        _listings(
            _at(9000.0),  # Toulon apartment: not this pair
            _at(9000.0, property_type="Maison"),  # Toulon house: not this pair
            _at(3000.0, property_type="Maison", location="Le Revest-les-Eaux (83)"),
            _at(9000.0, location="Le Revest-les-Eaux (83)"),  # Le Revest apartment
        )
    )

    pair = asking_vs_sold(sold, asking)

    assert pair.asking_median == 3000.0
    assert pair.asking_live == 1


def test_no_listing_gives_no_asking_figures_and_no_gap():
    sold = _sold(*[2500.0] * 40, commune=LE_REVEST)
    asking = _asking(_listings(_at(3000.0)))  # Toulon only

    pair = asking_vs_sold(sold, asking)

    assert (pair.asking_median, pair.asking_count, pair.asking_live) == (None, 0, 0)
    assert pair.gap_pct is None
    assert pair.low_sample is True


def test_an_empty_asking_table_gives_no_gap():
    asking = _asking(_listings({"location": "Nice (06)"}))  # nothing matched: empty table
    assert asking.by_segment.empty

    pair = asking_vs_sold(_sold(*[2500.0] * 40), asking)

    assert pair.asking_median is None
    assert pair.gap_pct is None


def test_no_sale_in_the_window_gives_no_gap():
    pair = asking_vs_sold(_sold(), _asking(_listings(_at(3000.0))))

    assert (pair.sold_median, pair.sold_count) == (None, 0)
    assert pair.gap_pct is None
    assert pair.low_sample is True


def test_asking_listings_without_a_surface_give_no_median_and_no_gap():
    pair = asking_vs_sold(_sold(*[2500.0] * 40), _asking(_listings({"surface_m2": None})))

    assert (pair.asking_median, pair.asking_count, pair.asking_live) == (None, 0, 1)
    assert pair.gap_pct is None


# --- monthly_asking_vs_sold ---


def _sold_months(*pairs: tuple[date, float]) -> pd.DataFrame:
    return median_price_per_m2_by_period(_sales(*pairs), "month")


def _no_price_events() -> pd.DataFrame:
    return pd.DataFrame({"listing_id": [], "detected_at": [], "old_price": []})


def _asking_months(*rows: dict) -> pd.DataFrame:
    """Monthly asking figures; no rows gives the empty table listing_history returns."""
    return summarize_listing_months(_listings(*rows), _no_price_events())


def _seen(first: str, last: str, **row) -> dict:
    return {
        "first_seen_at": pd.Timestamp(first, tz="UTC"),
        "last_seen_at": pd.Timestamp(last, tz="UTC"),
        **row,
    }


def test_months_run_from_the_first_sold_month_to_the_last_asking_month_with_the_gap_between():
    sold = _sold_months((date(2025, 11, 5), 2500.0), (date(2025, 12, 5), 2600.0))
    asking = _asking_months(_seen("2026-02-10", "2026-02-12", **_at(3000.0)))

    months = monthly_asking_vs_sold(sold, asking)

    assert list(months.columns) == MONTHLY_COLUMNS
    assert [m.strftime("%Y-%m") for m in months["month_start"]] == [
        "2025-11",
        "2025-12",
        "2026-01",
        "2026-02",
    ]
    assert months["sold_median"].tolist()[:2] == [2500.0, 2600.0]
    assert months["sold_median"].iloc[2:].isna().all()
    assert months["asking_median"].iloc[:3].isna().all()
    assert months["asking_median"].iloc[3] == 3000.0
    january = months.iloc[2]  # neither side: a row with no figures, counts 0
    assert (january["sold_count"], january["asking_count"]) == (0, 0)
    assert bool(january["sold_low_sample"]) and bool(january["asking_low_sample"])
    assert bool(months["gap_pct"].isna().all())  # no month has both


def test_the_gap_is_given_only_for_months_with_both():
    sold = _sold_months((date(2026, 10, 5), 2500.0), (date(2026, 11, 5), 2500.0))
    asking = _asking_months(_seen("2026-11-10", "2026-12-12", **_at(3000.0)))

    months = monthly_asking_vs_sold(sold, asking)

    assert [m.strftime("%Y-%m") for m in months["month_start"]] == ["2026-10", "2026-11", "2026-12"]
    gaps = months["gap_pct"].tolist()
    assert pd.isna(gaps[0])  # sold only
    assert gaps[1] == pytest.approx(20.0)  # both
    assert pd.isna(gaps[2])  # asking only


def test_counts_and_flags_are_carried_from_each_side():
    sold = _sold_months(*[(date(2025, 12, 5), 2500.0)] * 31)
    asking = _asking_months(*[_seen("2025-12-10", "2025-12-11", **_at(3000.0))] * 3)

    row = monthly_asking_vs_sold(sold, asking).iloc[0]

    assert (row["sold_count"], row["asking_count"]) == (31, 3)
    assert (bool(row["sold_low_sample"]), bool(row["asking_low_sample"])) == (False, True)


def test_one_side_empty_still_gives_its_months():
    sold = _sold_months((date(2025, 12, 5), 2500.0))
    months = monthly_asking_vs_sold(sold, _asking_months())

    assert len(months) == 1
    assert months["sold_median"].tolist() == [2500.0]
    assert bool(months["asking_median"].isna().all())


def test_both_sides_empty_give_an_empty_frame_with_the_columns():
    no_sold = median_price_per_m2_by_period(_sales(), "month")
    months = monthly_asking_vs_sold(no_sold, _asking_months())

    assert months.empty
    assert list(months.columns) == MONTHLY_COLUMNS


# --- months_between ---


@pytest.mark.parametrize(
    ("sold_end", "as_of", "months"),
    [
        (date(2025, 12, 31), pd.Timestamp("2026-11-20 21:59", tz="UTC"), 11),
        (date(2025, 12, 31), date(2026, 1, 2), 1),
        (date(2025, 12, 31), date(2025, 12, 31), 0),
        (date(2025, 6, 30), date(2026, 6, 1), 12),
    ],
)
def test_months_between(sold_end, as_of, months):
    assert months_between(sold_end, as_of) == months


def test_months_between_without_an_asking_date():
    assert months_between(date(2025, 12, 31), None) is None

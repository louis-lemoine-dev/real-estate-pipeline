"""Tests for src/real_estate_pipeline/analysis/opportunities.py.

The ranking is pure and tested on frames built through the real
`live_listing_frame` (so they have production's columns and types); loading is
tested against in-memory SQLite tables shaped like the real ones.
"""

from __future__ import annotations

from datetime import date, datetime

import pandas as pd
import pytest
from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Float,
    Integer,
    MetaData,
    String,
    Table,
    create_engine,
)
from sqlalchemy.engine import Engine

from real_estate_pipeline.analysis.market import ComparableStats
from real_estate_pipeline.analysis.opportunities import (
    LIVE_COLUMNS,
    RANKED_COLUMNS,
    live_listing_frame,
    load_live_listings,
    rank_listings,
)

TOULON = "83137"
LE_REVEST = "83103"
NOW = datetime(2026, 11, 20, 21, 59)
EARLIER = datetime(2026, 11, 20, 21, 57)


def _sold(commune=TOULON, segment="apartment", median: float | None = 2500.0, count=2582):
    return ComparableStats(
        commune_code=commune,
        segment=segment,
        window_start=date(2025, 1, 1),
        window_end=date(2025, 12, 31),
        sale_count=count,
        median_price_per_m2=median,
        q25_price_per_m2=None if median is None else median * 0.8,
        q75_price_per_m2=None if median is None else median * 1.2,
        low_sample=count < 30,
    )


def _stored(*rows: dict) -> pd.DataFrame:
    defaults = {
        "property_type": "Appartement",
        "location": "Toulon (83)",
        "rooms": 3,
        "surface_m2": 50.0,
        "price": 125_000,  # 2,500 per m2
        "first_seen_at": EARLIER,
        "last_seen_at": NOW,
        "delisted_at": None,
    }
    return pd.DataFrame(
        [
            {"id": f"L{i}", "url": f"https://x/L{i}", **defaults, **row}
            for i, row in enumerate(rows, 1)
        ]
    )


def _events(*changes: tuple[str, int]) -> pd.DataFrame:
    return pd.DataFrame(
        {"listing_id": [c[0] for c in changes], "delta_eur": [c[1] for c in changes]}
    )


def _live(*rows: dict, events: pd.DataFrame | None = None) -> pd.DataFrame:
    return live_listing_frame(_stored(*rows), events if events is not None else _events())


# --- live_listing_frame ---


def test_live_frame_leaves_out_listings_marked_gone_and_adds_the_matching():
    live = _live(
        {},  # L1
        {"delisted_at": NOW},  # L2 marked gone
        {"property_type": "Maison", "location": "Le Revest-les-Eaux (83)"},  # L3
        {"property_type": "Immeuble"},  # L4 no segment
        {"surface_m2": None},  # L5 no surface
    )

    assert list(live.columns) == LIVE_COLUMNS
    assert list(live["id"]) == ["L1", "L3", "L4", "L5"]
    assert list(live["commune_code"]) == [TOULON, LE_REVEST, TOULON, TOULON]
    assert live["segment"].tolist()[:2] == ["apartment", "house"]
    assert pd.isna(live["segment"].iloc[2])
    assert live["price_per_m2"].iloc[0] == pytest.approx(2500.0)
    assert pd.isna(live["price_per_m2"].iloc[3])
    assert str(live["first_seen_at"].dt.tz) == "UTC"


def test_live_frame_counts_price_drops_per_listing_and_ignores_rises():
    events = _events(("L1", -5000), ("L1", -2000), ("L2", 3000), ("L2", -1000), ("L9", -500))
    live = _live({}, {}, {}, events=events)

    assert list(live["price_drops"]) == [2, 1, 0]


# --- rank_listings ---


def test_listings_are_ranked_furthest_below_the_sold_median_first():
    live = _live(
        {"price": 125_000},  # L1: 2,500 per m2, on the median
        {"price": 100_000},  # L2: 2,000, -20 %
        {"price": 150_000},  # L3: 3,000, +20 %
    )
    result = rank_listings(live, _sold())

    assert list(result.rows.columns) == RANKED_COLUMNS
    assert list(result.rows["id"]) == ["L2", "L1", "L3"]
    assert list(result.rows["rank"]) == [1, 2, 3]
    assert result.rows["gap_pct"].tolist() == pytest.approx([-20.0, 0.0, 20.0])
    assert result.rows["price_per_m2"].tolist() == pytest.approx([2000.0, 2500.0, 3000.0])
    assert (result.commune_code, result.segment, result.order) == (TOULON, "apartment", "gap")
    assert (result.live_count, result.ranked_count) == (3, 3)
    assert (result.without_surface, result.outside_range) == (0, 0)
    assert result.sold == _sold()


def test_only_the_commune_and_segment_of_the_sold_figures_are_ranked():
    live = _live(
        {},
        {"location": "Le Revest-les-Eaux (83)"},
        {"property_type": "Maison"},
        {"property_type": "Villa", "price": 100_000},
        {"location": "Marseille (13)"},
    )

    apartments = rank_listings(live, _sold())
    houses = rank_listings(live, _sold(segment="house"))

    assert list(apartments.rows["id"]) == ["L1"]
    assert list(houses.rows["id"]) == ["L4", "L3"]  # a villa is a house


def test_listings_without_a_surface_are_counted_not_ranked():
    live = _live({}, {"surface_m2": None}, {"surface_m2": 0.0})
    result = rank_listings(live, _sold())

    assert list(result.rows["id"]) == ["L1"]
    assert (result.live_count, result.ranked_count, result.without_surface) == (3, 1, 2)


def test_the_size_range_includes_both_ends_and_counts_what_it_leaves_out():
    live = _live(
        {"surface_m2": 24.9, "price": 62_250},  # L1 below
        {"surface_m2": 25.0, "price": 62_500},  # L2 on the lower end
        {"surface_m2": 90.0, "price": 225_000},  # L3 on the upper end
        {"surface_m2": 90.1, "price": 225_250},  # L4 above
        {"surface_m2": None},  # L5 no surface
    )
    result = rank_listings(live, _sold(), surface_min=25, surface_max=90)

    assert sorted(result.rows["id"]) == ["L2", "L3"]
    assert (result.ranked_count, result.outside_range, result.without_surface) == (2, 2, 1)
    only_min = rank_listings(live, _sold(), surface_min=25)
    assert sorted(only_min.rows["id"]) == ["L2", "L3", "L4"]
    only_max = rank_listings(live, _sold(), surface_max=90)
    assert sorted(only_max.rows["id"]) == ["L1", "L2", "L3"]


def test_order_by_price_per_m2_and_by_newest():
    live = _live(
        {"price": 150_000, "first_seen_at": datetime(2026, 11, 18)},  # L1 3,000
        {"price": 100_000, "first_seen_at": datetime(2026, 11, 20)},  # L2 2,000
        {"price": 125_000, "first_seen_at": datetime(2026, 11, 19)},  # L3 2,500
    )

    by_price = rank_listings(live, _sold(), order="price_per_m2")
    newest = rank_listings(live, _sold(), order="newest")

    assert list(by_price.rows["id"]) == ["L2", "L3", "L1"] and by_price.order == "price_per_m2"
    assert list(newest.rows["id"]) == ["L2", "L3", "L1"] and newest.order == "newest"
    assert list(newest.rows["first_seen_at"].dt.day) == [20, 19, 18]


def test_ties_are_broken_by_listing_id():
    live = _live({}, {}, {})  # all at 2,500, seen at the same moment
    ids = ["L1", "L2", "L3"]

    assert list(rank_listings(live, _sold()).rows["id"]) == ids
    assert list(rank_listings(live, _sold(), order="price_per_m2").rows["id"]) == ids
    assert list(rank_listings(live, _sold(), order="newest").rows["id"]) == ids


def test_without_a_sold_median_the_gap_is_empty_and_the_order_is_by_price_per_m2():
    live = _live({"price": 150_000}, {"price": 100_000})
    result = rank_listings(live, _sold(median=None, count=0))

    assert list(result.rows["id"]) == ["L2", "L1"]
    assert bool(result.rows["gap_pct"].isna().all())
    assert result.order == "price_per_m2"


def test_price_drops_and_listing_details_reach_the_rows():
    live = _live({"rooms": None, "price": 100_000}, {}, events=_events(("L1", -5000)))
    row = rank_listings(live, _sold()).rows.iloc[0]

    assert (row["id"], row["url"], row["property_type"]) == ("L1", "https://x/L1", "Appartement")
    assert pd.isna(row["rooms"])
    assert (row["surface_m2"], row["price"], row["price_drops"]) == (50.0, 100_000, 1)


def test_no_listing_gives_an_empty_ranking():
    result = rank_listings(_live({"location": "Marseille (13)"}), _sold())

    assert result.rows.empty and list(result.rows.columns) == RANKED_COLUMNS
    assert (result.live_count, result.ranked_count) == (0, 0)


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"order": "cheapest"}, "Unknown order"),
        ({"surface_min": -1}, "cannot be negative"),
        ({"surface_max": -5}, "cannot be negative"),
        ({"surface_min": 90, "surface_max": 25}, "above the maximum"),
    ],
)
def test_refused_inputs(kwargs, message):
    with pytest.raises(ValueError, match=message):
        rank_listings(_live({}), _sold(), **kwargs)


def test_equal_minimum_and_maximum_are_allowed():
    result = rank_listings(_live({}), _sold(), surface_min=50, surface_max=50)

    assert result.ranked_count == 1


# --- load_live_listings, on SQLite ---


@pytest.fixture
def sqlite_engine() -> Engine:
    """In-memory `listings` and `price_change_events` tables shaped like the real
    ones. The only stand-ins: `amenities` and `photo_urls` are JSON (SQLite has no arrays)."""
    engine = create_engine("sqlite:///:memory:")
    metadata = MetaData()
    Table(
        "listings",
        metadata,
        Column("id", String, primary_key=True),
        Column("url", String, nullable=False),
        Column("property_type", String, nullable=True),
        Column("rooms", Integer, nullable=True),
        Column("surface_m2", Float, nullable=True),
        Column("chambres", Integer, nullable=True),
        Column("dpe", String, nullable=True),
        Column("terrain_m2", Float, nullable=True),
        Column("has_garage", Boolean, nullable=False, server_default="0"),
        Column("has_ascenseur", Boolean, nullable=False, server_default="0"),
        Column("has_balcon", Boolean, nullable=False, server_default="0"),
        Column("price", Integer, nullable=False),
        Column("has_asterisk", Boolean, nullable=False, server_default="0"),
        Column("location", String, nullable=True),
        Column("amenities", JSON, nullable=True),
        Column("photo_urls", JSON, nullable=False, server_default="[]"),
        Column("description", String, nullable=True),
        Column("first_seen_at", DateTime, nullable=False),
        Column("last_seen_at", DateTime, nullable=False),
        Column("delisted_at", DateTime, nullable=True),
    )
    Table(
        "price_change_events",
        metadata,
        Column("id", Integer, primary_key=True, autoincrement=True),
        Column("listing_id", String, nullable=False),
        Column("detected_at", DateTime, nullable=False),
        Column("old_price", Integer, nullable=False),
        Column("new_price", Integer, nullable=False),
        Column("delta_eur", Integer, nullable=False),
        Column("delta_pct", Float, nullable=True),
    )
    metadata.create_all(engine)
    return engine


def test_load_live_listings_reads_the_database(sqlite_engine: Engine):
    listings = Table("listings", MetaData(), autoload_with=sqlite_engine)
    events = Table("price_change_events", MetaData(), autoload_with=sqlite_engine)
    base = {
        "url": "https://x",
        "property_type": "Appartement",
        "location": "Toulon (83)",
        "surface_m2": 50.0,
        "price": 100_000,
        "amenities": [],
        "photo_urls": [],
        "first_seen_at": EARLIER,
        "last_seen_at": NOW,
        # Every row names every column: a multi-row insert takes its columns from the
        # first row, so a key only the second row has would be silently dropped.
        "delisted_at": None,
    }
    with sqlite_engine.begin() as connection:
        connection.execute(
            listings.insert(),
            [
                {**base, "id": "A"},
                {**base, "id": "B", "delisted_at": NOW},
                {**base, "id": "C", "price": 110_000},
            ],
        )
        connection.execute(
            events.insert(),
            [
                {
                    "listing_id": "C",
                    "detected_at": NOW,
                    "old_price": 115_000,
                    "new_price": 110_000,
                    "delta_eur": -5000,
                    "delta_pct": -4.35,
                },
            ],
        )

    live = load_live_listings(sqlite_engine)

    assert list(live["id"]) == ["A", "C"]
    assert list(live["price_drops"]) == [0, 1]
    assert live["price_per_m2"].tolist() == pytest.approx([2000.0, 2200.0])


def test_load_live_listings_on_an_empty_database(sqlite_engine: Engine):
    live = load_live_listings(sqlite_engine)

    assert live.empty and list(live.columns) == LIVE_COLUMNS

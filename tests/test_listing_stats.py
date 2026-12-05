"""Tests for src/real_estate_pipeline/analysis/listings.py."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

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

from real_estate_pipeline.analysis.listings import (
    COMMUNE_NAMES,
    MONTH_COLUMNS,
    PROPERTY_TYPE_SEGMENTS,
    SUMMARY_COLUMNS,
    commune_code_from_location,
    filter_listings,
    listing_history,
    listing_stats,
    match_listings,
    prices_at,
    room_bucket,
    summarize_listing_months,
    summarize_listings,
)
from real_estate_pipeline.analysis.market import SEGMENTS
from real_estate_pipeline.dvf.orchestrator import DEFAULT_COMMUNE_CODES

TOULON = "83137"
LE_REVEST = "83103"


# --- the two lookup tables ---


def test_the_name_table_covers_exactly_the_twelve_communes():
    assert set(COMMUNE_NAMES) == set(DEFAULT_COMMUNE_CODES)


def test_the_commune_names_are_the_expected_ones():
    """Spelled out, so a typo in a name cannot hide behind a test that reads
    the same table."""
    assert COMMUNE_NAMES == {
        "83034": "Carqueiranne",
        "83047": "La Crau",
        "83062": "La Garde",
        "83069": "Hyères",
        "83090": "Ollioules",
        "83098": "Le Pradet",
        "83103": "Le Revest-les-Eaux",
        "83126": "La Seyne-sur-Mer",
        "83129": "Six-Fours-les-Plages",
        "83137": "Toulon",
        "83144": "La Valette-du-Var",
        "83153": "Saint-Mandrier-sur-Mer",
    }


def test_the_property_type_labels_are_the_expected_ones():
    assert PROPERTY_TYPE_SEGMENTS == {
        "Appartement": "apartment",
        "Maison": "house",
        "Villa": "house",
    }


def test_every_mapped_segment_is_a_sold_price_segment():
    assert set(PROPERTY_TYPE_SEGMENTS.values()) <= set(SEGMENTS)


@pytest.mark.parametrize(("code", "name"), list(COMMUNE_NAMES.items()))
def test_each_commune_is_found_from_its_location_text(code: str, name: str):
    assert commune_code_from_location(f"{name} (83)") == code


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("TOULON (83)", TOULON),  # capitals do not matter
        ("toulon (83)", TOULON),
        ("Hyeres (83)", "83069"),  # nor accents
        ("Hyères(83)", "83069"),  # nor the space before the bracket
        ("La Seyne sur Mer (83)", "83126"),  # nor hyphens
        ("  Toulon (83)  ", TOULON),  # nor spaces around
        ("Le Revest-les-Eaux (83)", LE_REVEST),
    ],
)
def test_location_text_variants(text: str, code: str):
    assert commune_code_from_location(text) == code


@pytest.mark.parametrize(
    "text",
    [
        "Toulon (13)",  # another department
        "Marseille (83)",  # a commune outside the twelve
        "Toulon",  # no department
        "Toulon (83) centre",  # not the expected shape
        "(83)",  # no name
        "",
        None,
    ],
)
def test_location_text_that_cannot_be_matched(text: str | None):
    assert commune_code_from_location(text) is None


# --- match_listings ---


def _listings(*rows: dict) -> pd.DataFrame:
    """Stored-listing rows with neutral defaults: a 50 m2 apartment in Toulon."""
    defaults = {
        "property_type": "Appartement",
        "location": "Toulon (83)",
        "surface_m2": Decimal("50"),
        "price": 100000,
    }
    return pd.DataFrame([{"id": f"L{i}", **defaults, **row} for i, row in enumerate(rows, start=1)])


def _at(price_per_m2: float, **row) -> dict:
    """A 50 m2 listing whose price per m2 is the given value."""
    return {"price": int(price_per_m2 * 50), **row}


def test_property_types_map_to_segments():
    listings = _listings(
        {"property_type": "Appartement"},
        {"property_type": "Maison"},
        {"property_type": "Villa"},
        {"property_type": "Immeuble"},
        {"property_type": "Parking / Garage"},
        {"property_type": None},
    )

    segments = match_listings(listings)["segment"]

    assert segments.iloc[:3].tolist() == ["apartment", "house", "house"]
    assert segments.iloc[3:].isna().all()  # building, parking and no label: no segment


def test_the_commune_code_is_added():
    listings = _listings({}, {"location": "Le Revest-les-Eaux (83)"}, {"location": "Nice (06)"})

    codes = match_listings(listings)["commune_code"]

    assert codes.iloc[:2].tolist() == [TOULON, LE_REVEST]
    assert pd.isna(codes.iloc[2])


def test_price_per_m2_from_a_decimal_surface():
    """Postgres returns the surface as a Decimal; it must become a plain float."""
    listings = _listings({"price": 150000, "surface_m2": Decimal("62.50")})

    price_per_m2 = match_listings(listings)["price_per_m2"]

    assert price_per_m2.dtype == "float64"
    assert price_per_m2.iloc[0] == 2400.0


def test_no_price_per_m2_without_a_usable_surface():
    listings = _listings({"surface_m2": None}, {"surface_m2": Decimal("0")}, {})

    price_per_m2 = match_listings(listings)["price_per_m2"]

    assert pd.isna(price_per_m2.iloc[0])
    assert pd.isna(price_per_m2.iloc[1])
    assert price_per_m2.iloc[2] == 2000.0


def test_matching_does_not_change_the_input():
    listings = _listings({})

    match_listings(listings)

    assert list(listings.columns) == ["id", "property_type", "location", "surface_m2", "price"]


# --- summarize_listings: pure pandas, no database ---


def _no_events() -> pd.DataFrame:
    return pd.DataFrame({"listing_id": [], "delta_eur": []})


def _events(*pairs: tuple[str, int]) -> pd.DataFrame:
    return pd.DataFrame(pairs, columns=["listing_id", "delta_eur"])


def _summary(listings: pd.DataFrame, events: pd.DataFrame | None = None, **kwargs):
    events = _no_events() if events is None else events
    return summarize_listings(match_listings(listings), events, **kwargs)


def test_median_and_quartiles_interpolate_linearly():
    """1,000 to 4,000 euros/m2 give 2,500 and the quartiles 1,750 and 3,250."""
    listings = _listings(*[_at(ppm2) for ppm2 in (1000.0, 2000.0, 3000.0, 4000.0)])

    row = _summary(listings).iloc[0]

    assert list(_summary(listings).columns) == SUMMARY_COLUMNS
    assert (row["commune_code"], row["segment"]) == (TOULON, "apartment")
    assert row["median_price_per_m2"] == 2500.0
    assert row["q25_price_per_m2"] == 1750.0
    assert row["q75_price_per_m2"] == 3250.0


def test_the_median_is_not_pulled_by_one_exceptional_listing():
    listings = _listings(*[_at(ppm2) for ppm2 in (2000.0, 2100.0, 2200.0, 90000.0)])

    assert _summary(listings).iloc[0]["median_price_per_m2"] == 2150.0


def test_listings_without_a_surface_count_as_live_but_not_in_the_price_figures():
    listings = _listings(_at(2000.0), _at(4000.0), {"surface_m2": None})

    row = _summary(listings).iloc[0]

    assert (row["live_count"], row["with_surface_count"]) == (3, 2)
    assert row["median_price_per_m2"] == 3000.0


@pytest.mark.parametrize(("n", "expected_low"), [(29, True), (30, False)])
def test_low_sample_switches_at_the_threshold(n: int, expected_low: bool):
    listings = _listings(*[_at(3000.0) for _ in range(n)])

    assert bool(_summary(listings).iloc[0]["low_sample"]) is expected_low


def test_the_threshold_is_a_parameter_and_the_median_is_still_given():
    listings = _listings(*[_at(3000.0) for _ in range(5)])

    assert bool(_summary(listings, min_sample=5).iloc[0]["low_sample"]) is False
    low = _summary(listings, min_sample=6).iloc[0]
    assert bool(low["low_sample"]) is True
    assert low["median_price_per_m2"] == 3000.0


def test_a_group_where_no_listing_has_a_surface_has_no_figures():
    listings = _listings({"surface_m2": None}, {"surface_m2": None})

    row = _summary(listings).iloc[0]

    assert (row["live_count"], row["with_surface_count"]) == (2, 0)
    assert row["median_price_per_m2"] is None
    assert row["q25_price_per_m2"] is None
    assert row["q75_price_per_m2"] is None
    assert bool(row["low_sample"]) is True


def test_one_row_per_commune_and_segment_and_unmatched_rows_are_left_out():
    listings = _listings(
        {},
        {},
        {"property_type": "Maison"},
        {"property_type": "Villa"},
        {"location": "Le Revest-les-Eaux (83)", "property_type": "Maison"},
        {"property_type": "Immeuble"},  # no segment
        {"location": "Nice (06)"},  # no commune
    )

    table = _summary(listings)

    assert list(zip(table["commune_code"], table["segment"], table["live_count"], strict=True)) == [
        (LE_REVEST, "house", 1),
        (TOULON, "apartment", 2),
        (TOULON, "house", 2),
    ]


def test_price_drops_count_listings_and_events_and_ignore_increases():
    listings = _listings(_at(2000.0), _at(2000.0), _at(2000.0), _at(2000.0))
    events = _events(
        ("L1", -5000),  # two drops on the same listing
        ("L1", -3000),
        ("L2", 2000),  # an increase does not count
        ("L3", -1000),
    )

    row = _summary(listings, events).iloc[0]

    assert row["listings_with_price_drop"] == 2  # L1 and L3
    assert row["price_drop_events"] == 3


def test_price_drops_of_another_group_or_an_unknown_listing_are_not_counted():
    listings = _listings(_at(2000.0), {"property_type": "Maison"})
    events = _events(("L2", -1000), ("GONE", -2000))  # L2 is a house; GONE is not a live listing

    table = _summary(listings, events)
    apartment = table.loc[table["segment"] == "apartment"].iloc[0]
    house = table.loc[table["segment"] == "house"].iloc[0]

    assert (apartment["listings_with_price_drop"], apartment["price_drop_events"]) == (0, 0)
    assert (house["listings_with_price_drop"], house["price_drop_events"]) == (1, 1)


def test_nothing_to_summarize_gives_an_empty_table_with_the_columns():
    table = _summary(_listings({"location": "Nice (06)"}))

    assert table.empty
    assert list(table.columns) == SUMMARY_COLUMNS


# --- listing_stats: real query behaviour, against in-memory SQLite ---

NOW = datetime(2026, 11, 22, 12, 0, 0)
EARLIER = datetime(2026, 11, 20, 9, 0, 0)


@pytest.fixture
def sqlite_engine() -> Engine:
    """In-memory `listings` and `price_change_events` tables shaped like the
    real ones. The only stand-ins: `amenities` and `photo_urls` are JSON (SQLite has no arrays).
    """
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


def _store(engine: Engine, *rows: dict) -> None:
    """Insert listings straight into the table; each row spells out only what it needs."""
    table = Table("listings", MetaData(), autoload_with=engine)
    defaults = {
        "property_type": "Appartement",
        "location": "Toulon (83)",
        "surface_m2": 50.0,
        "price": 100000,
        "amenities": [],
        "photo_urls": [],
        "first_seen_at": EARLIER,
        "last_seen_at": NOW,
        "delisted_at": None,
    }
    records = [
        {"id": f"L{i}", "url": f"https://x/L{i}", **defaults, **row}
        for i, row in enumerate(rows, start=1)
    ]
    with engine.begin() as connection:
        connection.execute(table.insert(), records)


def _store_drop(
    engine: Engine,
    listing_id: str,
    old_price: int,
    new_price: int,
    detected_at: datetime = NOW,
) -> None:
    table = Table("price_change_events", MetaData(), autoload_with=engine)
    with engine.begin() as connection:
        connection.execute(
            table.insert(),
            {
                "listing_id": listing_id,
                "detected_at": detected_at,
                "old_price": old_price,
                "new_price": new_price,
                "delta_eur": new_price - old_price,
                "delta_pct": (new_price - old_price) / old_price * 100,
            },
        )


def test_listing_stats_leaves_out_listings_marked_gone_and_accounts_for_every_live_one(
    sqlite_engine: Engine,
):
    _store(
        sqlite_engine,
        {"price": 100000},  # L1 apartment, Toulon
        {"price": 150000},  # L2 apartment, Toulon
        {"surface_m2": None},  # L3 apartment, Toulon, no surface
        {"delisted_at": EARLIER},  # L4 marked gone
        {"property_type": "Maison", "location": "Le Revest-les-Eaux (83)"},  # L5
        {"property_type": "Villa"},  # L6 counts as a house in Toulon
        {"property_type": "Immeuble"},  # L7 unmatched type
        {"location": "Marseille (13)"},  # L8 unmatched commune
    )

    stats = listing_stats(sqlite_engine)

    assert stats.live_total == 7
    assert stats.unmatched == 2
    table = stats.by_segment
    assert list(zip(table["commune_code"], table["segment"], table["live_count"], strict=True)) == [
        (LE_REVEST, "house", 1),
        (TOULON, "apartment", 3),
        (TOULON, "house", 1),
    ]
    apartments = table.loc[table["segment"] == "apartment"].iloc[0]
    assert apartments["with_surface_count"] == 2
    assert apartments["median_price_per_m2"] == 2500.0  # 2,000 and 3,000 per m2


def test_as_of_is_the_latest_last_seen_among_the_live_listings(sqlite_engine: Engine):
    _store(
        sqlite_engine,
        {"last_seen_at": EARLIER},
        {"last_seen_at": NOW},
        {"last_seen_at": datetime(2026, 12, 25), "delisted_at": EARLIER},  # gone: ignored
    )

    stats = listing_stats(sqlite_engine)

    assert stats.as_of == pd.Timestamp(NOW, tz="UTC")


def test_price_drops_come_from_the_events_of_live_listings_only(sqlite_engine: Engine):
    _store(sqlite_engine, {}, {}, {"delisted_at": EARLIER})
    _store_drop(sqlite_engine, "L1", 100000, 95000)
    _store_drop(sqlite_engine, "L1", 95000, 90000)
    _store_drop(sqlite_engine, "L2", 100000, 105000)  # an increase
    _store_drop(sqlite_engine, "L3", 100000, 80000)  # a listing that is gone

    row = listing_stats(sqlite_engine).by_segment.iloc[0]

    assert row["listings_with_price_drop"] == 1
    assert row["price_drop_events"] == 2


def test_min_sample_is_passed_through(sqlite_engine: Engine):
    _store(sqlite_engine, {}, {})

    default = listing_stats(sqlite_engine).by_segment.iloc[0]
    custom = listing_stats(sqlite_engine, min_sample=2).by_segment.iloc[0]

    assert (bool(default["low_sample"]), bool(custom["low_sample"])) == (True, False)


def test_an_empty_database_gives_an_empty_table_and_zeros(sqlite_engine: Engine):
    stats = listing_stats(sqlite_engine)

    assert stats.by_segment.empty
    assert list(stats.by_segment.columns) == SUMMARY_COLUMNS
    assert (stats.live_total, stats.unmatched) == (0, 0)
    assert stats.as_of is None


# --- room and DPE filters ---


@pytest.mark.parametrize(
    ("rooms", "bucket"),
    [(None, None), (float("nan"), None), (0, None), (1, 1), (4, 4), (4.0, 4), (5, 5), (11, 5)],
)
def test_room_bucket(rooms, bucket):
    assert room_bucket(rooms) == bucket


def _with_rooms_and_dpe(*pairs: tuple[int | None, str | None]) -> pd.DataFrame:
    return match_listings(_listings(*[{"rooms": r, "dpe": d} for r, d in pairs]))


def _ids(frame: pd.DataFrame) -> list[str]:
    return frame["id"].tolist()


@pytest.mark.parametrize("empty", [None, (), []])
def test_no_filter_keeps_everything(empty):
    matched = _with_rooms_and_dpe((1, "A"), (None, None), (7, "G"))

    assert _ids(filter_listings(matched, empty, empty)) == ["L1", "L2", "L3"]


def test_the_rooms_filter_keeps_the_chosen_buckets_and_five_means_five_or_more():
    matched = _with_rooms_and_dpe((2, None), (3, None), (5, None), (6, None), (11, None))

    assert _ids(filter_listings(matched, rooms=[3])) == ["L2"]
    assert _ids(filter_listings(matched, rooms=[5])) == ["L3", "L4", "L5"]
    assert _ids(filter_listings(matched, rooms=[2, 5])) == ["L1", "L3", "L4", "L5"]


def test_a_listing_with_no_room_count_is_left_out_only_when_rooms_are_filtered():
    matched = _with_rooms_and_dpe((3, "C"), (None, "C"))

    assert _ids(filter_listings(matched, rooms=[3])) == ["L1"]
    assert _ids(filter_listings(matched, dpe=["C"])) == ["L1", "L2"]


def test_the_dpe_filter_keeps_the_chosen_letters_and_leaves_out_unknown_ratings():
    matched = _with_rooms_and_dpe((1, "A"), (1, "C"), (1, None), (1, "D"))

    assert _ids(filter_listings(matched, dpe=["C", "D"])) == ["L2", "L4"]


def test_both_filters_must_match():
    matched = _with_rooms_and_dpe((3, "C"), (3, "E"), (2, "C"))

    assert _ids(filter_listings(matched, rooms=[3], dpe=["C"])) == ["L1"]


@pytest.mark.parametrize(("rooms", "dpe"), [([0], None), ([6], None), (None, ["H"]), (None, ["c"])])
def test_unknown_filter_values_are_refused(rooms, dpe):
    with pytest.raises(ValueError, match="Unknown"):
        filter_listings(_with_rooms_and_dpe((3, "C")), rooms, dpe)


def test_listing_stats_filters_and_accounts_for_every_listing(sqlite_engine: Engine):
    _store(
        sqlite_engine,
        {"rooms": 3, "dpe": "C"},  # L1 kept
        {"rooms": 3, "dpe": "E"},  # L2 filtered out (DPE)
        {"rooms": None, "dpe": "C"},  # L3 filtered out (no room count)
        {"rooms": 3, "dpe": "C", "property_type": "Immeuble"},  # L4 unmatched type
        {"rooms": 3, "dpe": "C", "delisted_at": EARLIER},  # L5 gone
    )

    stats = listing_stats(sqlite_engine, rooms=[3], dpe=["C"])

    assert (stats.live_total, stats.unmatched, stats.filtered_out) == (4, 1, 2)
    assert stats.by_segment["live_count"].tolist() == [1]
    unfiltered = listing_stats(sqlite_engine)
    assert (unfiltered.unmatched, unfiltered.filtered_out) == (1, 0)
    assert unfiltered.by_segment["live_count"].tolist() == [3]


# --- prices_at: the price as it stood at a moment ---


def _timestamp(text: str) -> pd.Timestamp:
    # pandas' type hints allow NaT ("not a time") here; these are real times.
    value = pd.Timestamp(text)
    assert isinstance(value, pd.Timestamp)
    return value


MOMENT = _timestamp("2026-12-01")


def _price_events(*rows: tuple[str, str, int]) -> pd.DataFrame:
    """(listing_id, detected_at, old_price) rows."""
    return pd.DataFrame(
        {
            "listing_id": [r[0] for r in rows],
            "detected_at": pd.to_datetime([r[1] for r in rows]),
            "old_price": [r[2] for r in rows],
        }
    )


def test_without_a_later_change_the_price_is_the_stored_one():
    listings = _listings({"price": 100000})
    events = _price_events(("L1", "2026-11-25", 120000))  # before the moment

    assert prices_at(listings, events, MOMENT).tolist() == [100000.0]


def test_a_change_at_or_after_the_moment_gives_back_the_old_price():
    listings = _listings({"price": 90000}, {"price": 80000})
    events = _price_events(("L1", "2026-12-01", 100000), ("L2", "2026-12-10", 85000))

    assert prices_at(listings, events, MOMENT).tolist() == [100000.0, 85000.0]


def test_with_several_later_changes_the_first_one_tells_the_price():
    listings = _listings({"price": 80000})
    events = _price_events(("L1", "2026-12-20", 90000), ("L1", "2026-12-05", 100000))

    assert prices_at(listings, events, MOMENT).tolist() == [100000.0]


# --- summarize_listing_months: pure pandas ---


def _seen(first: str, last: str, **row) -> dict:
    return {
        "first_seen_at": pd.Timestamp(first, tz="UTC"),
        "last_seen_at": pd.Timestamp(last, tz="UTC"),
        **row,
    }


def _no_price_events() -> pd.DataFrame:
    return _price_events()


def _months(listings: pd.DataFrame, events: pd.DataFrame | None = None, **kwargs) -> pd.DataFrame:
    events = _no_price_events() if events is None else events
    return summarize_listing_months(listings, events, **kwargs)


def test_one_scrape_day_gives_one_month():
    listings = _listings(
        _seen("2026-11-20 21:57", "2026-11-20 21:59", **_at(2000.0)),
        _seen("2026-11-20 21:57", "2026-11-20 21:59", **_at(4000.0)),
        _seen("2026-11-20 21:57", "2026-11-20 21:59", surface_m2=None),
    )

    months = _months(listings)

    assert list(months.columns) == MONTH_COLUMNS
    assert len(months) == 1
    row = months.iloc[0]
    assert row["month_start"] == pd.Timestamp("2026-11-01")
    assert (row["listing_count"], row["with_surface_count"]) == (3, 2)
    assert row["median_price_per_m2"] == 3000.0
    assert (row["q25_price_per_m2"], row["q75_price_per_m2"]) == (2500.0, 3500.0)


def test_a_listing_counts_in_every_month_it_was_seen_and_gaps_stay():
    listings = _listings(
        _seen("2026-11-20", "2027-01-10"),  # L1: November, December, January
        _seen("2027-03-05", "2027-03-06"),  # L2: March only; February is empty
    )

    months = _months(listings)

    assert months["month_start"].dt.month.tolist() == [11, 12, 1, 2, 3]
    assert months["listing_count"].tolist() == [1, 1, 1, 0, 1]
    february = months.iloc[3]
    assert pd.isna(february["median_price_per_m2"])
    assert bool(february["low_sample"]) is True


def test_month_boundaries_are_inclusive_at_the_start_and_exclusive_at_the_end():
    """Last seen exactly at the start of December counts in December; first
    seen exactly at the start of December does not count in November. Times
    are given in UTC and December starts at 23:00 UTC in Paris."""
    listings = _listings(
        _seen("2026-11-10", "2026-11-30 23:00"),  # L1: last seen at the very start of December
        _seen("2026-11-30 23:00", "2026-12-05"),  # L2: first seen at the very start of December
    )

    months = _months(listings)

    assert months["listing_count"].tolist() == [1, 2]


def test_months_are_paris_months_not_utc_months():
    listings = _listings(_seen("2026-11-30 23:30", "2026-11-30 23:30"))  # 00:30 on 1 Dec in Toulon

    months = _months(listings)

    assert months["month_start"].tolist() == [pd.Timestamp("2026-12-01")]


def test_each_month_uses_the_price_that_stood_at_its_end():
    """Listed at 100,000 in November, cut to 90,000 on 3 Dec (stored price)."""
    listings = _listings(_seen("2026-11-20", "2026-12-10", price=90000, surface_m2=Decimal("50")))
    events = _price_events(("L1", "2026-12-03 08:00", 100000))

    months = _months(listings, events)

    assert months["median_price_per_m2"].tolist() == [2000.0, 1800.0]


@pytest.mark.parametrize(("n", "expected_low"), [(29, True), (30, False)])
def test_monthly_low_sample_switches_at_the_threshold(n: int, expected_low: bool):
    listings = _listings(*[_seen("2026-11-20", "2026-11-20") for _ in range(n)])

    assert bool(_months(listings).iloc[0]["low_sample"]) is expected_low
    assert bool(_months(listings, min_sample=n + 1).iloc[0]["low_sample"]) is True


def test_no_listing_gives_an_empty_month_table():
    months = _months(_listings().iloc[0:0])

    assert months.empty
    assert list(months.columns) == MONTH_COLUMNS


# --- listing_history: against in-memory SQLite ---


def test_listing_history_keeps_gone_listings_for_the_months_they_were_seen(sqlite_engine: Engine):
    _store(
        sqlite_engine,
        {"first_seen_at": datetime(2026, 11, 20), "last_seen_at": datetime(2026, 12, 15)},
        {
            "first_seen_at": datetime(2026, 11, 20),
            "last_seen_at": datetime(2026, 11, 21),
            "delisted_at": datetime(2026, 11, 23),
        },
        {"property_type": "Maison", "first_seen_at": datetime(2026, 11, 20)},  # other segment
        {"location": "Le Revest-les-Eaux (83)"},  # other commune
    )

    months = listing_history(sqlite_engine, TOULON, "apartment")

    assert months["month_start"].dt.month.tolist() == [11, 12]
    assert months["listing_count"].tolist() == [2, 1]


def test_listing_history_applies_the_filters_and_the_logged_price_changes(sqlite_engine: Engine):
    _store(
        sqlite_engine,
        {
            "rooms": 3,
            "price": 90000,
            "first_seen_at": datetime(2026, 11, 20),
            "last_seen_at": datetime(2026, 12, 10),
        },
        {
            "rooms": 2,
            "first_seen_at": datetime(2026, 11, 20),
            "last_seen_at": datetime(2026, 12, 10),
        },
    )
    _store_drop(sqlite_engine, "L1", 100000, 90000, detected_at=datetime(2026, 12, 3))

    months = listing_history(sqlite_engine, TOULON, "apartment", rooms=[3], min_sample=1)

    assert months["listing_count"].tolist() == [1, 1]
    assert months["median_price_per_m2"].tolist() == [2000.0, 1800.0]
    assert months["low_sample"].tolist() == [False, False]


@pytest.mark.parametrize(("commune", "segment"), [("13055", "apartment"), (TOULON, "building")])
def test_listing_history_refuses_an_unknown_commune_or_segment(
    sqlite_engine: Engine, commune: str, segment: str
):
    with pytest.raises(ValueError, match="Unknown"):
        listing_history(sqlite_engine, commune, segment)

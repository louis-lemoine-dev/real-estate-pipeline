"""Single live listings ranked against the sold median (roadmap task 4.2.8).

The "Opportunities" view of the dashboard: the live listings of one commune and
property type, each with its price per m2 and how far that is from the sold
median of the same commune and type (`comparable_stats`, market.py). A plain
rule, no score: the AI judgement of a listing is Phase 5.

The size range filters the listings only, never the sold median: the median is
the commune's, as on the other pages. "Live" means "not marked gone", which is
not "still for sale" (see listings.py and docs/decisions.md). Nothing is written.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import pandas as pd
from sqlalchemy.engine import Engine

from real_estate_pipeline.analysis.comparison import gap_percent
from real_estate_pipeline.analysis.listings import load_price_change_events, match_listings
from real_estate_pipeline.analysis.market import ComparableStats
from real_estate_pipeline.paruvendu.runner import load_stored_listings

Order = Literal["gap", "price_per_m2", "newest"]
ORDERS: tuple[Order, ...] = ("gap", "price_per_m2", "newest")

LIVE_COLUMNS = [
    "id",
    "url",
    "property_type",
    "rooms",
    "surface_m2",
    "price",
    "first_seen_at",
    "commune_code",
    "segment",
    "price_per_m2",
    "price_drops",
]
RANKED_COLUMNS = [
    "rank",
    "id",
    "url",
    "property_type",
    "rooms",
    "surface_m2",
    "price",
    "price_per_m2",
    "gap_pct",
    "price_drops",
    "first_seen_at",
]


def live_listing_frame(stored: pd.DataFrame, events: pd.DataFrame) -> pd.DataFrame:
    """The live listings (not marked gone) with commune, segment, price per m2 and
    their number of price drops (logged changes with a negative amount; rises are
    not counted). Pure pandas, so it is tested without a database."""
    live = match_listings(stored.loc[stored["delisted_at"].isna()])
    drops = events.loc[events["delta_eur"] < 0].groupby("listing_id").size()
    live["price_drops"] = live["id"].map(drops).fillna(0).astype(int)
    live["first_seen_at"] = pd.to_datetime(live["first_seen_at"], utc=True)
    live["surface_m2"] = live["surface_m2"].astype("float64")
    return live.reindex(columns=LIVE_COLUMNS).reset_index(drop=True)


def load_live_listings(engine: Engine) -> pd.DataFrame:
    """The live listings of the database, as `live_listing_frame` returns them."""
    return live_listing_frame(load_stored_listings(engine), load_price_change_events(engine))


@dataclass(frozen=True)
class RankedListings:
    """The listings of one commune and segment, ranked, with what was left out.

    live_count = ranked_count + without_surface + outside_range: a listing with no
    surface cannot have a price per m2 and is never ranked; outside_range counts
    listings with a surface left out by the size range.
    """

    rows: pd.DataFrame  # RANKED_COLUMNS, in display order
    commune_code: str
    segment: str
    live_count: int
    ranked_count: int
    without_surface: int
    outside_range: int
    sold: ComparableStats  # the sold figures the gaps compare with
    order: Order  # the order applied ("price_per_m2" when "gap" has no sold median)


def rank_listings(
    listings: pd.DataFrame,
    sold: ComparableStats,
    surface_min: float | None = None,
    surface_max: float | None = None,
    order: Order = "gap",
) -> RankedListings:
    """Rank the live listings of `sold`'s commune and segment.

    `listings` is what `load_live_listings` returns. The size range keeps
    surfaces from `surface_min` to `surface_max`, both ends included; None means
    no limit on that side. "gap" puts the furthest below the sold median first;
    with no sold median it falls back to "price_per_m2" (the same order within
    one commune and segment). "newest" puts the latest first seen first. Ties are
    broken by listing id, so the order is stable.

    Raises:
        ValueError: an unknown order, a negative surface, or a minimum above the maximum.
    """
    if order not in ORDERS:
        raise ValueError(f"Unknown order {order!r}. Known: {ORDERS}")
    for bound in (surface_min, surface_max):
        if bound is not None and bound < 0:
            raise ValueError(f"A surface cannot be negative, not {bound}.")
    if surface_min is not None and surface_max is not None and surface_min > surface_max:
        raise ValueError(f"The minimum surface {surface_min} is above the maximum {surface_max}.")

    chosen = listings.loc[
        (listings["commune_code"] == sold.commune_code) & (listings["segment"] == sold.segment)
    ]
    has_surface = chosen["price_per_m2"].notna()
    in_range = pd.Series(True, index=chosen.index)
    if surface_min is not None:
        in_range &= chosen["surface_m2"] >= surface_min
    if surface_max is not None:
        in_range &= chosen["surface_m2"] <= surface_max
    ranked = chosen.loc[has_surface & in_range].copy()
    ranked["gap_pct"] = [
        gap_percent(value, sold.median_price_per_m2) for value in ranked["price_per_m2"]
    ]

    applied: Order = (
        "price_per_m2" if order == "gap" and sold.median_price_per_m2 is None else order
    )
    if applied == "gap":
        ranked = ranked.sort_values(["gap_pct", "id"], kind="mergesort")
    elif applied == "price_per_m2":
        ranked = ranked.sort_values(["price_per_m2", "id"], kind="mergesort")
    else:
        ranked = ranked.sort_values(
            ["first_seen_at", "id"], ascending=[False, True], kind="mergesort"
        )
    ranked["rank"] = range(1, len(ranked) + 1)

    return RankedListings(
        rows=ranked.reindex(columns=RANKED_COLUMNS).reset_index(drop=True),
        commune_code=sold.commune_code,
        segment=sold.segment,
        live_count=len(chosen),
        ranked_count=len(ranked),
        without_surface=int((~has_surface).sum()),
        outside_range=int((has_surface & ~in_range).sum()),
        sold=sold,
        order=applied,
    )

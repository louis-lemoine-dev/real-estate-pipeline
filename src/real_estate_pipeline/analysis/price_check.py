"""Check one property's price against the market (roadmap task 4.2.7).

A pure function: the user types a commune, a property type, a surface and a
price, and `check_price` says where that price sits against the comparable
sold prices (`comparable_stats`, market.py) and against the live listings of the
same commune and type (`listing_stats`, listings.py). Nothing here reads the
database, and no new statistic is computed: totals are the per-m2 figures
times the surface (decided in docs/dashboard-design.md).

It gives a range from data, never a valuation: the data has no address, floor,
condition or view, so a property can sit outside the range for good reasons.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

import pandas as pd

from real_estate_pipeline.analysis.comparison import gap_percent, listing_row
from real_estate_pipeline.analysis.listings import ListingStats
from real_estate_pipeline.analysis.market import ComparableStats

Position = Literal["below", "inside", "above"]


@dataclass(frozen=True)
class Band:
    """One side of the market in euros per m2: the middle half and the median.

    count is the sample behind the figures: sales on the sold side, listings
    with a surface on the asking side. The figures are None when there is no
    sample.
    """

    q25: float | None
    median: float | None
    q75: float | None
    count: int
    low_sample: bool

    def total(self, value: float | None, surface: float) -> float | None:
        """A per-m2 figure of this band as a total price for `surface` m2."""
        return None if value is None else value * surface


@dataclass(frozen=True)
class PriceCheck:
    """Where one price sits against the sold prices and the live listings.

    Positions are "below" (under the 25th percentile), "inside" (both ends
    included) or "above" (over the 75th percentile), and None when that side
    has no figures. The gaps are None when the median they compare with is
    missing.
    """

    commune_code: str
    segment: str
    surface: float
    price: float
    price_per_m2: float
    sold: Band
    sold_window_start: date
    sold_window_end: date
    asking: Band
    asking_live: int  # every live listing, with or without a surface
    sold_position: Position | None
    asking_position: Position | None
    vs_typical_pct: float | None  # the price against the typical sale, in percent
    vs_typical_eur: float | None  # the same, in euros for this surface
    vs_asking_pct: float | None  # the price against the median asking price, in percent


def position(value: float, q25: float | None, q75: float | None) -> Position | None:
    """Where a price per m2 falls against a middle half; None without one."""
    if q25 is None or q75 is None:
        return None
    if value < q25:
        return "below"
    if value > q75:
        return "above"
    return "inside"


def _number(value: Any) -> float | None:
    return None if value is None or pd.isna(value) else float(value)


def _asking_band(asking: ListingStats, commune_code: str, segment: str) -> tuple[Band, int]:
    row = listing_row(asking, commune_code, segment)
    if row is None:
        return Band(None, None, None, count=0, low_sample=True), 0
    band = Band(
        q25=_number(row["q25_price_per_m2"]),
        median=_number(row["median_price_per_m2"]),
        q75=_number(row["q75_price_per_m2"]),
        count=int(row["with_surface_count"]),
        low_sample=bool(row["low_sample"]),
    )
    return band, int(row["live_count"])


def check_price(
    sold: ComparableStats, asking: ListingStats, surface: float, price: float
) -> PriceCheck:
    """Where `price` for `surface` m2 sits in the commune and segment of `sold`.

    `sold` is the comparable_stats of one commune and segment; the asking side
    is that commune and segment's row of `asking` (none if it has no listing).
    A surface or price of zero or less is refused (ValueError).
    """
    if surface <= 0:
        raise ValueError(f"The surface must be above 0 m2, not {surface}.")
    if price <= 0:
        raise ValueError(f"The price must be above 0 euros, not {price}.")
    per_m2 = price / surface
    sold_band = Band(
        q25=sold.q25_price_per_m2,
        median=sold.median_price_per_m2,
        q75=sold.q75_price_per_m2,
        count=sold.sale_count,
        low_sample=sold.low_sample,
    )
    asking_band, asking_live = _asking_band(asking, sold.commune_code, sold.segment)
    typical = sold_band.total(sold_band.median, surface)
    return PriceCheck(
        commune_code=sold.commune_code,
        segment=sold.segment,
        surface=surface,
        price=price,
        price_per_m2=per_m2,
        sold=sold_band,
        sold_window_start=sold.window_start,
        sold_window_end=sold.window_end,
        asking=asking_band,
        asking_live=asking_live,
        sold_position=position(per_m2, sold_band.q25, sold_band.q75),
        asking_position=position(per_m2, asking_band.q25, asking_band.q75),
        vs_typical_pct=gap_percent(per_m2, sold_band.median),
        vs_typical_eur=None if typical is None else price - typical,
        vs_asking_pct=gap_percent(per_m2, asking_band.median),
    )

"""Asking prices next to sold prices (roadmap task 4.2.5c).

Pure functions that put the two sides already computed elsewhere next to each
other: `comparable_stats` (sold prices, market.py) and `listing_stats` /
`listing_history` (asking prices, listings.py). Nothing here reads the database.

The gap is "asking above sold", never a negotiation margin: the two data sets
cannot be matched property by property (sold data has no address, listings have
no "sold" status), and the gap also holds the price movement between the two
data sets' dates and a different mix of properties (see docs/decisions.md).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, cast

import pandas as pd

from real_estate_pipeline.analysis.listings import ListingStats
from real_estate_pipeline.analysis.market import ComparableStats

MONTHLY_COLUMNS = [
    "month_start",
    "sold_median",
    "sold_count",
    "sold_low_sample",
    "asking_median",
    "asking_count",
    "asking_low_sample",
    "gap_pct",
]


def gap_percent(asking: float | None, sold: float | None) -> float | None:
    """How far the asking median is above the sold median, in percent.

    3,102 asked against 2,692 sold gives about +15.2. None when either side is
    missing, or when the sold median is zero (no division by zero).
    """
    if asking is None or sold is None or pd.isna(asking) or pd.isna(sold) or sold == 0:
        return None
    return (asking / sold - 1) * 100


@dataclass(frozen=True)
class AskingVsSold:
    """One commune and segment, asking and sold side by side.

    The asking fields are None or 0 when no live listing matches. gap_pct is
    None unless both medians exist. low_sample is True when EITHER side is
    below its threshold (or missing), so a gap is never shown as solid when
    one of its two figures is thin.
    """

    commune_code: str
    segment: str
    sold_median: float | None
    sold_count: int
    sold_low_sample: bool
    asking_median: float | None
    asking_count: int  # listings with a surface: the asking sample
    asking_live: int  # every live listing, with or without a surface
    asking_low_sample: bool
    gap_pct: float | None
    low_sample: bool


def _number(value: Any) -> float | None:
    return None if value is None or pd.isna(value) else float(value)


def listing_row(asking: ListingStats, commune_code: str, segment: str) -> dict[str, Any] | None:
    """The row of the listing statistics for one commune and segment, as column -> value,
    or None if it has no live listing."""
    table = asking.by_segment
    if table.empty:
        return None
    rows = table.loc[(table["commune_code"] == commune_code) & (table["segment"] == segment)]
    if rows.empty:
        return None
    return cast(dict[str, Any], rows.iloc[0].to_dict())


def asking_vs_sold(sold: ComparableStats, asking: ListingStats) -> AskingVsSold:
    """Pair the sold figures of one commune and segment with its asking figures."""
    row = listing_row(asking, sold.commune_code, sold.segment)
    if row is None:
        asking_median, asking_count, asking_live, asking_low = None, 0, 0, True
    else:
        asking_median = _number(row["median_price_per_m2"])
        asking_count = int(row["with_surface_count"])
        asking_live = int(row["live_count"])
        asking_low = bool(row["low_sample"])
    return AskingVsSold(
        commune_code=sold.commune_code,
        segment=sold.segment,
        sold_median=sold.median_price_per_m2,
        sold_count=sold.sale_count,
        sold_low_sample=sold.low_sample,
        asking_median=asking_median,
        asking_count=asking_count,
        asking_live=asking_live,
        asking_low_sample=asking_low,
        gap_pct=gap_percent(asking_median, sold.median_price_per_m2),
        low_sample=sold.low_sample or asking_low,
    )


def monthly_asking_vs_sold(sold_months: pd.DataFrame, asking_months: pd.DataFrame) -> pd.DataFrame:
    """Month by month, the sold median next to the asking median.

    `sold_months` is a monthly trend (`price_trend(period="month")`: period_start,
    median_price_per_m2, sale_count, low_sample); `asking_months` is what
    `listing_history` returns (month_start, median_price_per_m2,
    with_surface_count, low_sample). The result runs from the earliest month of
    either side to the latest, every month in between included: a month with
    neither side stays as a row with no figures, so a chart shows the empty
    stretch instead of hiding it. gap_pct is given only for months with both
    medians. Both inputs empty gives an empty frame with the columns.
    """
    sold = pd.DataFrame(
        {
            "month_start": pd.to_datetime(sold_months["period_start"]),
            "sold_median": sold_months["median_price_per_m2"].astype("float64"),
            "sold_count": sold_months["sale_count"],
            "sold_low_sample": sold_months["low_sample"],
        }
    )
    asking = pd.DataFrame(
        {
            "month_start": pd.to_datetime(asking_months["month_start"]),
            "asking_median": asking_months["median_price_per_m2"].astype("float64"),
            "asking_count": asking_months["with_surface_count"],
            "asking_low_sample": asking_months["low_sample"],
        }
    )
    starts = pd.concat([sold["month_start"], asking["month_start"]])
    if starts.empty:
        return pd.DataFrame(columns=MONTHLY_COLUMNS)

    every_month = pd.date_range(starts.min(), starts.max(), freq="MS", name="month_start")
    merged = (
        pd.DataFrame(index=every_month)
        .join(sold.set_index("month_start"))
        .join(asking.set_index("month_start"))
        .reset_index()
    )
    merged["sold_count"] = merged["sold_count"].fillna(0).astype("int64")
    merged["asking_count"] = merged["asking_count"].fillna(0).astype("int64")
    merged["sold_low_sample"] = merged["sold_low_sample"].fillna(True).astype(bool)
    merged["asking_low_sample"] = merged["asking_low_sample"].fillna(True).astype(bool)
    merged["gap_pct"] = [
        gap_percent(asking_median, sold_median)
        for asking_median, sold_median in zip(
            merged["asking_median"], merged["sold_median"], strict=True
        )
    ]
    merged["gap_pct"] = merged["gap_pct"].astype("float64")
    return cast(pd.DataFrame, merged[MONTHLY_COLUMNS])


def months_between(sold_end: date, asking_as_of: date | pd.Timestamp | None) -> int | None:
    """Calendar months from the end of the sold data to the asking data's date.

    31 Dec 2025 to 20 Nov 2026 gives 11. None when there is no asking date.
    """
    if asking_as_of is None:
        return None
    return (asking_as_of.year - sold_end.year) * 12 + (asking_as_of.month - sold_end.month)

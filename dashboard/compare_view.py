"""Pure helpers for the asking-versus-sold page: figures, labels and charts.

Kept out of the page script so they can be tested without a running app. They
only reshape what analysis/comparison.py returns; no statistic is computed here.
Navy is always sold, terracotta always asking; the gap is neutral text.
"""

from __future__ import annotations

from datetime import date

import altair as alt
import pandas as pd
from sold_view import SEGMENT_LABELS, euros, percent
from theme import BORDER, NAVY, TERRACOTTA

from real_estate_pipeline.analysis.comparison import AskingVsSold

NOT_A_MARGIN = [
    "The two data sets cannot be matched property by property: sold data has no "
    'address, and listings have no "sold" status (a listing that disappears is not '
    "known to have sold).",
    "The gap also holds the price movement between the two dates: sold data ends in "
    "December 2025, the listings are from November 2026.",
    "The two sides are not the same homes: what is for sale now is a different mix "
    "(size, condition, area) from what sold.",
    "So it says how far typical asking prices sit above typical sale prices, not how "
    "much a given seller will accept.",
]


def gap_label(pair: AskingVsSold) -> str:
    """ "+15.2 %" or "—" when either side is missing."""
    return percent(pair.gap_pct)


def months_label(months: int | None) -> str:
    if months is None:
        return "—"
    return "1 month" if months == 1 else f"{months} months"


def low_sample_text(pair: AskingVsSold) -> str:
    """ "Low sample (27 sales, 1 listing)": both counts, so the thin side shows."""
    sales = "1 sale" if pair.sold_count == 1 else f"{pair.sold_count:,} sales"
    listings = "1 listing" if pair.asking_count == 1 else f"{pair.asking_count} listings"
    return f"Low sample ({sales}, {listings})"


def _note(pair: AskingVsSold) -> str:
    if pair.asking_live == 0:
        return "No asking prices yet"
    if pair.sold_count == 0:
        return "No sale in the window"
    if pair.gap_pct is None:
        return "No surface on the listings"
    return "Low sample" if pair.low_sample else ""


def type_table(pairs: list[AskingVsSold]) -> pd.DataFrame:
    """One row per property type: both medians, the gap and both counts."""
    return pd.DataFrame(
        {
            "Type": [SEGMENT_LABELS[pair.segment] for pair in pairs],
            "Sold €/m²": [euros(pair.sold_median) for pair in pairs],
            "Asking €/m²": [euros(pair.asking_median) for pair in pairs],
            "Asking above sold": [gap_label(pair) for pair in pairs],
            "Sales": [pair.sold_count for pair in pairs],
            "Listings": [pair.asking_count for pair in pairs],
            "Note": [_note(pair) for pair in pairs],
        }
    )


def dot_frame(pairs: list[AskingVsSold]) -> pd.DataFrame:
    """Long form for the dot chart: one row per type and side that has a median."""
    rows = []
    for pair in pairs:
        for side, median, count in (
            ("Sold", pair.sold_median, pair.sold_count),
            ("Asking", pair.asking_median, pair.asking_count),
        ):
            if median is not None:
                rows.append(
                    {
                        "type": SEGMENT_LABELS[pair.segment],
                        "side": side,
                        "median": median,
                        "count": count,
                    }
                )
    return pd.DataFrame(rows, columns=["type", "side", "median", "count"])


def dot_chart(pairs: list[AskingVsSold]) -> alt.LayerChart | alt.FacetChart:
    """Sold median as a navy circle, asking median as a terracotta square, on one scale."""
    data = dot_frame(pairs)
    y = alt.Y("type:N", title=None, sort=list(SEGMENT_LABELS.values()))
    x = alt.X("median:Q", title="Median € per m²", scale=alt.Scale(zero=False, padding=30))
    tooltip = [
        alt.Tooltip("type:N", title="Type"),
        alt.Tooltip("side:N", title="Side"),
        alt.Tooltip("median:Q", title="Median €/m²", format=",.0f"),
        alt.Tooltip("count:Q", title="Sales or listings"),
    ]
    base = alt.Chart(data).encode(y=y, x=x, tooltip=tooltip)
    link = (
        alt.Chart(data)
        .mark_line(color=BORDER, strokeWidth=3)
        .encode(y=y, x="median:Q", detail="type:N")
    )
    sold = base.transform_filter("datum.side == 'Sold'").mark_circle(
        color=NAVY, size=180, opacity=1
    )
    asking = base.transform_filter("datum.side == 'Asking'").mark_square(
        color=TERRACOTTA, size=180, opacity=1
    )
    return alt.layer(link, sold, asking).properties(height=60 * max(data["type"].nunique(), 1))


def window_months(sold_months: pd.DataFrame, window_start: date) -> pd.DataFrame:
    """The monthly sold trend cut to the months of the key-figure window."""
    return sold_months.loc[sold_months["period_start"] >= pd.Timestamp(window_start)]


def empty_months(months: pd.DataFrame) -> pd.DataFrame:
    """Months with neither a sold nor an asking median, with their end, for the shaded zone."""
    empty = months.loc[months["sold_median"].isna() & months["asking_median"].isna()].copy()
    empty["month_end"] = empty["month_start"] + pd.offsets.MonthBegin(1)
    return empty


def has_any_month(months: pd.DataFrame) -> bool:
    """True when at least one month has a median on either side."""
    return not months.empty and bool(
        (months["sold_median"].notna() | months["asking_median"].notna()).any()
    )


def months_with_both(months: pd.DataFrame) -> int:
    """How many months have both a sold and an asking median (so a gap)."""
    return int(months["gap_pct"].notna().to_numpy().sum())


def monthly_chart(months: pd.DataFrame) -> alt.LayerChart | alt.FacetChart:
    """Sold months in navy (circles), asking months in terracotta (squares), and a
    shaded zone over the months with no data on either side."""
    data = months.copy()
    data["label"] = [f"{start:%b %Y}" for start in data["month_start"]]
    x_axis = alt.Axis(format="%b %Y", labelAngle=0, tickCount=8)
    shaded = (
        alt.Chart(empty_months(months))
        .mark_rect(color=BORDER, opacity=0.6)
        .encode(x=alt.X("month_start:T", title=None, axis=x_axis), x2="month_end:T")
    )
    y = alt.Y("median:Q", title="€ per m²", scale=alt.Scale(zero=False))
    sold_data = data.loc[data["sold_median"].notna()].rename(columns={"sold_median": "median"})
    asking_data = data.loc[data["asking_median"].notna()].rename(
        columns={"asking_median": "median"}
    )
    sold_tooltip = [
        alt.Tooltip("label:N", title="Month"),
        alt.Tooltip("median:Q", title="Sold median €/m²", format=",.0f"),
        alt.Tooltip("sold_count:Q", title="Sales"),
    ]
    asking_tooltip = [
        alt.Tooltip("label:N", title="Month"),
        alt.Tooltip("median:Q", title="Asking median €/m²", format=",.0f"),
        alt.Tooltip("asking_count:Q", title="Listings with a surface"),
    ]
    sold_base = alt.Chart(sold_data).encode(x=alt.X("month_start:T", axis=x_axis), y=y)
    sold_line = sold_base.mark_line(color=NAVY, strokeWidth=2)
    sold_points = sold_base.mark_circle(color=NAVY, size=60, opacity=1).encode(tooltip=sold_tooltip)
    asking_points = (
        alt.Chart(asking_data)
        .mark_square(color=TERRACOTTA, size=90, opacity=1)
        .encode(x=alt.X("month_start:T", axis=x_axis), y=y, tooltip=asking_tooltip)
    )
    return alt.layer(shaded, sold_line, sold_points, asking_points).properties(height=280)

"""Pure helpers for the asking-prices page: figures, labels and charts.

Kept out of the page script so they can be tested without a running app. They
only reshape what the analysis functions return (listing_stats and
listing_history); no statistic is computed here.
"""

from __future__ import annotations

from dataclasses import dataclass

import altair as alt
import pandas as pd
from theme import TERRACOTTA

from real_estate_pipeline.analysis.listings import DPE_LETTERS, ROOM_BUCKETS, ListingStats

ROOM_LABELS = {bucket: f"T{bucket}" for bucket in ROOM_BUCKETS} | {ROOM_BUCKETS[-1]: "T5+"}
DPE_OPTIONS = list(DPE_LETTERS)

# The always-visible banner of every page that uses listings (pages 2 and 3).
LIVE_BANNER_TITLE = "Live does not mean still for sale"
LIVE_BANNER_TEXT = (
    "Only about 140 Toulon results can be reached and the list shifts between runs, "
    'so a listing can drop out of view without being sold. "Live" means "not marked gone".'
)


@dataclass(frozen=True)
class SegmentFigures:
    """What one card shows for a commune and a property type."""

    live_count: int
    with_surface_count: int
    median: float | None
    q25: float | None
    q75: float | None
    low_sample: bool
    listings_with_price_drop: int
    price_drop_events: int


def listings_word(count: int, adjective: str = "") -> str:
    """3 -> "3 listings", 1 -> "1 listing"; an optional word goes before the noun."""
    noun = "listing" if count == 1 else "listings"
    return f"{count} {adjective} {noun}" if adjective else f"{count} {noun}"


def _number(value: object) -> float | None:
    return None if value is None or pd.isna(value) else float(value)  # type: ignore[arg-type]


def segment_figures(stats: ListingStats, commune_code: str, segment: str) -> SegmentFigures | None:
    """The row of listing_stats for this commune and type, or None if it has no listing."""
    table = stats.by_segment
    if table.empty:
        return None
    rows = table.loc[(table["commune_code"] == commune_code) & (table["segment"] == segment)]
    if rows.empty:
        return None
    row = rows.iloc[0]
    return SegmentFigures(
        live_count=int(row["live_count"]),
        with_surface_count=int(row["with_surface_count"]),
        median=_number(row["median_price_per_m2"]),
        q25=_number(row["q25_price_per_m2"]),
        q75=_number(row["q75_price_per_m2"]),
        low_sample=bool(row["low_sample"]),
        listings_with_price_drop=int(row["listings_with_price_drop"]),
        price_drop_events=int(row["price_drop_events"]),
    )


def filter_summary(rooms: tuple[int, ...], dpe: tuple[str, ...]) -> str | None:
    """ "Rooms T2, T3 · DPE C" for the subtitle; None when no filter is set."""
    parts = []
    if rooms:
        parts.append("Rooms " + ", ".join(ROOM_LABELS[bucket] for bucket in sorted(rooms)))
    if dpe:
        parts.append("DPE " + ", ".join(sorted(dpe)))
    return " · ".join(parts) if parts else None


def not_counted_lines(stats: ListingStats, figures: list[SegmentFigures]) -> list[str]:
    """What the page leaves out, in plain words; `figures` are the cards shown."""
    lines = []
    if stats.unmatched:
        lines.append(
            f"{listings_word(stats.unmatched, 'live')} of other types (buildings, parking) "
            "or outside the twelve communes: counted, not priced."
        )
    without_surface = sum(card.live_count - card.with_surface_count for card in figures)
    if without_surface:
        verb = "has" if without_surface == 1 else "have"
        lines.append(
            f"{listings_word(without_surface)} shown above {verb} no surface, so no price per m²."
        )
    if stats.filtered_out:
        lines.append(
            f"{listings_word(stats.filtered_out)} left out by the rooms or DPE filters "
            "(another value, or none stated)."
        )
    lines.append("Listings marked gone (not seen in two runs): left out, never shown as sold.")
    return lines


def price_drop_text(figures: list[SegmentFigures]) -> str:
    """One sentence on price drops for the cards shown."""
    events = sum(card.price_drop_events for card in figures)
    if not events:
        return "No price drop recorded yet: none of these listings has lowered its price so far."
    listings = sum(card.listings_with_price_drop for card in figures)
    verb = "has lowered its" if listings == 1 else "have lowered their"
    drops = "1 drop" if events == 1 else f"{events} drops"
    return f"{listings_word(listings)} {verb} price ({drops} in all)."


def has_median(months: pd.DataFrame) -> bool:
    """True when at least one month has a median asking price to draw."""
    return not months.empty and bool(months["median_price_per_m2"].notna().any())


def month_label(start: pd.Timestamp) -> str:
    return f"{start:%b %Y}"


def range_chart(figures: SegmentFigures) -> alt.LayerChart | alt.FacetChart:
    """A thin terracotta bar from the 25th to the 75th percentile, a square at the median."""
    data = pd.DataFrame(
        {"q25": [figures.q25], "median": [figures.median], "q75": [figures.q75], "y": [""]}
    )
    x_scale = alt.Scale(zero=False, nice=False, padding=12)
    base = alt.Chart(data).encode(y=alt.Y("y:N", title=None, axis=None))
    bar = base.mark_bar(color=TERRACOTTA, opacity=0.25, height=10, cornerRadius=5).encode(
        x=alt.X("q25:Q", title=None, scale=x_scale, axis=alt.Axis(format=",.0f", tickCount=3)),
        x2="q75:Q",
    )
    median = base.mark_square(color=TERRACOTTA, size=110, opacity=1).encode(
        x="median:Q",
        tooltip=[
            alt.Tooltip("q25:Q", title="25th pct", format=",.0f"),
            alt.Tooltip("median:Q", title="Median €/m²", format=",.0f"),
            alt.Tooltip("q75:Q", title="75th pct", format=",.0f"),
        ],
    )
    return alt.layer(bar, median).properties(height=60)


def _months_frame(months: pd.DataFrame) -> pd.DataFrame:
    data = months.copy()
    data["label"] = [month_label(start) for start in data["month_start"]]
    data["note"] = ["Low sample" if low else "" for low in data["low_sample"]]
    return data


_MONTH_AXIS = alt.Axis(format="%b %Y", tickCount="month", labelAngle=0)


def listings_count_chart(months: pd.DataFrame) -> alt.Chart:
    """Live listings per month, terracotta bars."""
    data = _months_frame(months)
    return (
        alt.Chart(data)
        .mark_bar(color=TERRACOTTA, cornerRadiusEnd=4, size=28)
        .encode(
            x=alt.X("month_start:T", title=None, axis=_MONTH_AXIS),
            y=alt.Y("listing_count:Q", title="Listings"),
            tooltip=[
                alt.Tooltip("label:N", title="Month"),
                alt.Tooltip("listing_count:Q", title="Listings seen"),
                alt.Tooltip("with_surface_count:Q", title="With a surface"),
            ],
        )
        .properties(height=220)
    )


def median_month_chart(months: pd.DataFrame) -> alt.LayerChart | alt.FacetChart:
    """Median asking price per month: terracotta squares (hollow when low sample),
    joined by a line, with the 25th-75th band."""
    data = _months_frame(months.loc[months["median_price_per_m2"].notna()])
    x = alt.X("month_start:T", title=None, axis=_MONTH_AXIS)
    y_scale = alt.Scale(zero=False)
    tooltip = [
        alt.Tooltip("label:N", title="Month"),
        alt.Tooltip("median_price_per_m2:Q", title="Median €/m²", format=",.0f"),
        alt.Tooltip("q25_price_per_m2:Q", title="25th pct", format=",.0f"),
        alt.Tooltip("q75_price_per_m2:Q", title="75th pct", format=",.0f"),
        alt.Tooltip("with_surface_count:Q", title="Listings with a surface"),
        alt.Tooltip("note:N", title="Note"),
    ]
    base = alt.Chart(data).encode(x=x)
    band = base.mark_area(color=TERRACOTTA, opacity=0.12).encode(
        y=alt.Y("q25_price_per_m2:Q", title="€ per m²", scale=y_scale), y2="q75_price_per_m2:Q"
    )
    whiskers = base.mark_rule(color=TERRACOTTA, opacity=0.35, strokeWidth=6).encode(
        y="q25_price_per_m2:Q", y2="q75_price_per_m2:Q"
    )
    line = base.mark_line(color=TERRACOTTA, strokeWidth=2.5).encode(y="median_price_per_m2:Q")
    solid = (
        base.transform_filter("!datum.low_sample")
        .mark_square(color=TERRACOTTA, size=80, opacity=1)
        .encode(y="median_price_per_m2:Q", tooltip=tooltip)
    )
    hollow = (
        base.transform_filter("datum.low_sample")
        .mark_point(shape="square", color=TERRACOTTA, size=80, filled=False, strokeWidth=2)
        .encode(y="median_price_per_m2:Q", tooltip=tooltip)
    )
    return alt.layer(band, whiskers, line, solid, hollow).properties(height=220)

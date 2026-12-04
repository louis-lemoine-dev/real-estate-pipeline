"""Pure helpers for the asking-prices page: figures, labels and charts.

Kept out of the page script so they can be tested without a running app. They
only reshape what the analysis functions return (listing_stats and
listing_history); no statistic is computed here.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from html import escape
from typing import cast

import altair as alt
import pandas as pd
from formatting import euros
from theme import AMBER, MUTED, TERRACOTTA
from ui import AXIS_STYLE, BEIGE, GRID, WHITE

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


# --- The type card, drawn as in the design --------------------------------------
# The range bar is an SVG of 320 x 46 units scaled to the card's width, as on the
# canvas: a grey track, the middle half of the listings (25th to 75th percentile)
# as a pale terracotta pill, the median as a terracotta square, and the two range
# ends written under the pill.

_BAR_WIDTH, _BAR_LEFT, _BAR_RIGHT = 320, 10, 310
_PILL_MIN = 18.0  # a pill never narrower than its own height
_LABELS_APART = 44.0  # closer than this, the two end labels are pushed apart


@dataclass(frozen=True)
class CardScale:
    """The € per m² scale shared by the type cards, so they compare at a glance."""

    low: float
    high: float

    def x(self, value: float) -> float:
        return _BAR_LEFT + (value - self.low) / (self.high - self.low) * (_BAR_RIGHT - _BAR_LEFT)


def card_scale(figures: list[SegmentFigures]) -> CardScale | None:
    """From the thousand below the lowest 25th percentile to the thousand above the
    highest 75th (2,581 and 4,560 give 2,000 to 5,000), or None without a median."""
    ends = [
        value
        for item in figures
        if item.median is not None
        for value in (item.q25, item.q75, item.median)
        if value is not None
    ]
    if not ends:
        return None
    low = math.floor(min(ends) / 1000) * 1000
    high = math.ceil(max(ends) / 1000) * 1000
    return CardScale(low, high if high > low else low + 1000)


def range_svg(figures: SegmentFigures, scale: CardScale, plural: str) -> str:
    """The range bar of one card (a median is required)."""
    median = figures.median if figures.median is not None else 0.0
    q25 = figures.q25 if figures.q25 is not None else median
    q75 = figures.q75 if figures.q75 is not None else median
    left, right, mid = scale.x(q25), scale.x(q75), scale.x(median)
    width = right - left
    if width < _PILL_MIN:  # one listing, or all at one price: a round pill at its place
        left, width = (left + right) / 2 - _PILL_MIN / 2, _PILL_MIN
    anchors = ("middle", "middle")
    if scale.x(q75) - scale.x(q25) < _LABELS_APART:
        anchors = ("end", "start")
    label = (
        f"Typical asking range for {plural}: {q25:,.0f} to {q75:,.0f} euros per square "
        f"metre, median {median:,.0f}"
    )
    return (
        f'<svg viewBox="0 0 {_BAR_WIDTH} 46" role="img" aria-label="{escape(label)}" '
        'style="width:100%;height:auto;display:block">'
        f'<line x1="{_BAR_LEFT}" x2="{_BAR_RIGHT}" y1="18" y2="18" stroke="{GRID}" '
        'stroke-width="6" stroke-linecap="round"/>'
        f'<rect x="{left:.1f}" y="9" width="{width:.1f}" height="18" rx="9" '
        f'fill="{TERRACOTTA}" fill-opacity="0.18"/>'
        f'<rect x="{mid - 7:.1f}" y="11" width="14" height="14" rx="2" fill="{TERRACOTTA}"/>'
        f'<g font-family="Inter, sans-serif" font-size="12" fill="{MUTED}">'
        f'<text x="{scale.x(q25):.1f}" y="43" text-anchor="{anchors[0]}">{q25:,.0f}</text>'
        f'<text x="{scale.x(q75):.1f}" y="43" text-anchor="{anchors[1]}">{q75:,.0f}</text>'
        "</g></svg>"
    )


def sample_stat(figures: SegmentFigures) -> tuple[str, str, str | None]:
    """The third small figure: ("OK", "sample size") or, in amber, ("Low", "under 30 …")."""
    if figures.low_sample:
        return "Low", f"sample size, {listings_word(figures.with_surface_count)}", AMBER
    return "OK", "sample size", None


def _stat(value: str, label: str, color: str | None = None) -> str:
    style = f' style="color:{color}"' if color else ""
    return (
        '<div style="display:flex;flex-direction:column;gap:2px">'
        f'<b style="font-size:17px"><span{style}>{escape(value)}</span></b>'
        f'<span style="font-size:12px;color:{MUTED}">{escape(label)}</span></div>'
    )


def _card_header(title: str, right: str) -> str:
    return (
        '<div style="display:flex;justify-content:space-between;align-items:center">'
        f'<div style="font-size:17px;font-weight:600">{escape(title)}</div>'
        f'<span style="font-size:13px;color:{MUTED}">{escape(right)}</span></div>'
    )


def type_card_html(
    figures: SegmentFigures | None, plural: str, commune_name: str, scale: CardScale | None
) -> str:
    """One type card as in the design: header with the live count, the median, the
    range bar, then three small figures under a divider."""
    title = plural.capitalize()
    if figures is None:
        return (
            '<div style="display:flex;flex-direction:column;gap:12px">'
            f"{_card_header(title, '0 live')}"
            f'<div style="font-size:14px;color:{MUTED}">'
            f"No live {escape(plural)} listed in {escape(commune_name)} yet.</div></div>"
        )
    value = (
        f'<div style="display:flex;align-items:baseline;gap:8px">'
        f'<span style="font-size:36px;font-weight:700;color:{TERRACOTTA};'
        f'letter-spacing:-.02em;line-height:1.1">{euros(figures.median)}</span>'
        f'<span style="color:{MUTED}">median per m²</span></div>'
    )
    bar = (
        range_svg(figures, scale, plural)
        if figures.median is not None and scale is not None
        else f'<div style="font-size:14px;color:{MUTED}">No listing has a surface, so no '
        "price per m².</div>"
    )
    stats = (
        '<div style="display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px;'
        f'border-top:1px solid {GRID};padding-top:12px">'
        f"{_stat(str(figures.with_surface_count), 'with a surface')}"
        f"{_stat(str(figures.listings_with_price_drop), 'with a price drop')}"
        f"{_stat(*sample_stat(figures))}</div>"
    )
    return (
        '<div style="display:flex;flex-direction:column;gap:12px">'
        f"{_card_header(title, f'{figures.live_count} live')}{value}{bar}{stats}</div>"
    )


def _months_frame(months: pd.DataFrame) -> pd.DataFrame:
    data = months.copy()
    data["label"] = [month_label(start) for start in data["month_start"]]
    data["note"] = ["Low sample" if low else "" for low in data["low_sample"]]
    return data


# --- Month by month, as in the design ---------------------------------------------
# The month axis follows the data ("Nov 2026" while there is one month). Only the
# latest month carries its value, written beside its mark.

_CHART_HEIGHT = 200
_LABEL_COLOR = "#1F1B16"


def collecting_badge(months: pd.DataFrame) -> str | None:
    """ "Collecting since Nov 2026" (the first month seen), or None with no data."""
    if months.empty:
        return None
    return f"Collecting since {month_label(cast(pd.Timestamp, months['month_start'].min()))}"


def chart_header_html(title: str, badge: str | None) -> str:
    """A panel title with the grey "Collecting since" pill beside it (wraps when narrow)."""
    pill = (
        f'<span style="display:inline-block;padding:2px 9px;border-radius:999px;'
        f'background:{BEIGE};font-size:12px;color:{MUTED};white-space:nowrap">'
        f"{escape(badge)}</span>"
        if badge
        else ""
    )
    return (
        '<div style="display:flex;justify-content:space-between;align-items:baseline;'
        'gap:10px;flex-wrap:wrap">'
        f'<div style="font-size:17px;font-weight:600">{escape(title)}</div>{pill}</div>'
    )


def _month_x(months: pd.DataFrame) -> alt.X:
    """The month axis: one label per month with data, "Nov 2026", as the data grows."""
    return alt.X(
        "month_start:T",
        title=None,
        axis=alt.Axis(
            format="%b %Y",
            tickCount="month",
            labelAngle=0,
            labelFontSize=11,
            grid=False,
            **{key: value for key, value in AXIS_STYLE.items() if key != "labelFontSize"},
        ),
    )


def _y_axis(format_: str) -> alt.Axis:
    return alt.Axis(
        format=format_,
        tickCount=4,
        labelFontSize=11,
        labelPadding=8,
        **{key: value for key, value in AXIS_STYLE.items() if key != "labelFontSize"},
    )


def _white(chart: alt.LayerChart | alt.FacetChart) -> alt.LayerChart | alt.FacetChart:
    return chart.configure(background=WHITE).configure_view(stroke=None)


def listings_count_chart(months: pd.DataFrame) -> alt.LayerChart | alt.FacetChart:
    """Live listings per month: a terracotta line with dots, the latest value beside it."""
    data = _months_frame(months)
    x = _month_x(months)
    y = alt.Y("listing_count:Q", title=None, scale=alt.Scale(zero=True), axis=_y_axis(",.0f"))
    tooltip = [
        alt.Tooltip("label:N", title="Month"),
        alt.Tooltip("listing_count:Q", title="Listings seen"),
        alt.Tooltip("with_surface_count:Q", title="With a surface"),
    ]
    base = alt.Chart(data).encode(x=x, y=y)
    line = base.mark_line(color=TERRACOTTA, strokeWidth=2.5)
    dots = base.mark_circle(color=TERRACOTTA, size=110, opacity=1).encode(tooltip=tooltip)
    latest = (
        base.transform_window(
            rank="rank()", sort=[alt.SortField("month_start", order="descending")]
        )
        .transform_filter("datum.rank == 1")
        .mark_text(align="right", dx=-10, dy=20, fontSize=12, fontWeight=600, color=_LABEL_COLOR)
        .encode(text=alt.Text("listing_count:Q", format=",.0f"))
    )
    return _white(alt.layer(line, dots, latest).properties(height=_CHART_HEIGHT))


def median_month_chart(months: pd.DataFrame) -> alt.LayerChart | alt.FacetChart:
    """Median asking price per month: terracotta squares (hollow when low sample) joined
    by a line, each on a pale pill from the 25th to the 75th percentile, and the latest
    median written above its square."""
    data = _months_frame(months.loc[months["median_price_per_m2"].notna()])
    x = _month_x(months)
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
    median_y = alt.Y("median_price_per_m2:Q", title=None, scale=y_scale, axis=_y_axis(",.0f"))
    band = base.mark_bar(color=TERRACOTTA, opacity=0.18, size=16, cornerRadius=8).encode(
        y=alt.Y("q25_price_per_m2:Q", title=None, scale=y_scale, axis=_y_axis(",.0f")),
        y2="q75_price_per_m2:Q",
        tooltip=tooltip,
    )
    line = base.mark_line(color=TERRACOTTA, strokeWidth=2.5).encode(y=median_y)
    solid = (
        base.transform_filter("!datum.low_sample")
        .mark_square(color=TERRACOTTA, size=150, opacity=1)
        .encode(y=median_y, tooltip=tooltip)
    )
    hollow = (
        base.transform_filter("datum.low_sample")
        .mark_point(shape="square", color=TERRACOTTA, size=150, filled=False, strokeWidth=2)
        .encode(y=median_y, tooltip=tooltip)
    )
    latest = (
        base.transform_window(
            rank="rank()", sort=[alt.SortField("month_start", order="descending")]
        )
        .transform_filter("datum.rank == 1")
        .mark_text(align="right", dx=-10, dy=-12, fontSize=12, fontWeight=600, color=TERRACOTTA)
        .encode(y=median_y, text=alt.Text("median_price_per_m2:Q", format=",.0f"))
    )
    return _white(alt.layer(band, line, solid, hollow, latest).properties(height=_CHART_HEIGHT))


def count_caption(months: pd.DataFrame, plural: str, commune_name: str) -> str:
    """ "One point so far: 109 live apartments in Toulon. The line grows …"."""
    latest = months.loc[months["month_start"].idxmax()]
    count = f"{int(latest['listing_count'])} live {plural} in {commune_name}"
    if len(months) == 1:
        return (
            f"One point so far: {count}. The line grows as the scraper runs over the coming months."
        )
    return (
        f"{count} in {month_label(latest['month_start'])}. A listing counts in every month "
        "it was seen."
    )


def median_caption(months: pd.DataFrame, plural: str) -> str:
    """ "Apartments. Shows whether asking prices rise or fall …", plus what the marks mean."""
    hollow = (
        " Hollow squares: fewer than 30 listings with a surface."
        if bool(months.loc[months["median_price_per_m2"].notna(), "low_sample"].any())
        else ""
    )
    return (
        f"{plural.capitalize()}. Shows whether asking prices rise or fall once a few months "
        f"are in. The pale pill holds the middle half of the listings (25th to 75th "
        f"percentile).{hollow}"
    )

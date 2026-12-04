"""Pure helpers for the asking-versus-sold page: labels, the per-type rows and the chart.

Kept out of the page script so they can be tested without a running app. They
only reshape what analysis/comparison.py returns; no statistic is computed here.
The layout copies the approved design (Claude Design canvas, "Compare" artboard):
navy circle = sold, terracotta square = asking, the gap in a neutral grey pill.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from html import escape

import altair as alt
import pandas as pd
from asking_view import listings_word
from formatting import (
    chart_locale,
    long_month_year,
    month_year,
    number,
    percent,
    short_date,
    window_period,
)
from i18n import count_noun, place, segment_label, t, t_count
from theme import GREY_BAR, MUTED, NAVY, TERRACOTTA
from ui import AXIS_STYLE, BEIGE, GRID, WHITE, gap_pill_html

from real_estate_pipeline.analysis.comparison import AskingVsSold
from real_estate_pipeline.analysis.market import _window_start


def banner_title() -> str:
    return t("compare.banner.title")


def banner_text() -> str:
    return t("compare.banner.text")


def subtitle() -> str:
    return t("compare.subtitle")


def note_title() -> str:
    return t("compare.note.title")


# --- Cards ---------------------------------------------------------------------------


def gap_label(pair: AskingVsSold) -> str:
    """ "+15.2 %" or "—" when either side is missing."""
    return percent(pair.gap_pct)


def months_label(months: int | None) -> str:
    """ "≈ 11 months": approximate, since both data sets cover a stretch of time."""
    if months is None:
        return "—"
    return f"≈ {count_noun(months, 'month', number(months))}"


def sales_word(count: int) -> str:
    """ "1 sale", "2,582 sales" / "2 582 ventes"."""
    return count_noun(count, "sale", number(count))


def window_label(months: int, latest_sale: date) -> str:
    """The window select's option: "Last 12 months (2025)", "Last 24 months (2024 – 2025)"."""
    period = window_period(_window_start(latest_sale, months), latest_sale)
    return t("compare.window.option", months=months, period=period)


def sold_sub(pair: AskingVsSold, start: date, end: date) -> str:
    """ "2,582 sales · 2025"."""
    return f"{sales_word(pair.sold_count)} · {window_period(start, end)}"


def asking_sub(pair: AskingVsSold, as_of: date | None) -> str:
    """ "102 listings · 20 Nov 2026": the listings with a surface, so the median's sample."""
    if pair.asking_live == 0 or as_of is None:
        return t("compare.no_listings_yet")
    return f"{listings_word(pair.asking_count)} · {short_date(as_of)}"


def low_sample_text(pair: AskingVsSold) -> str:
    """ "Low sample (27 sales, 1 listing)": both counts, so the thin side shows."""
    return t(
        "compare.low_sample",
        sales=sales_word(pair.sold_count),
        listings=listings_word(pair.asking_count),
    )


def note_text(sold_end: date, as_of: date | None) -> str:
    """The prose of the beige panel, with the real dates of both data sets (markdown)."""
    dates = (
        t("compare.note.dates", sold_end=short_date(sold_end), as_of=short_date(as_of))
        if as_of is not None
        else ""
    )
    return t("compare.note.text", dates=dates)


# --- Per-type rows: a dot plot on one shared axis ---------------------------------------

_NICE_STEPS = (50, 100, 125, 250, 500, 750, 1000, 1500, 2000, 2500, 5000)
_TICKS = 5
_WIDTH, _LEFT, _RIGHT = 620, 30, 590  # SVG units; margins keep end labels inside
# Each row is 8 units taller than on the canvas (52, not 44), so the value labels above
# the markers are never clipped at the top (agreed with Louis, 3 Dec 2026).
_ROW_HEIGHT, _MID, _LABEL_Y = 52, 30, 16


@dataclass(frozen=True)
class Scale:
    """A shared € per m² axis: five round ticks from low to high."""

    low: float
    high: float

    @property
    def ticks(self) -> list[float]:
        step = (self.high - self.low) / (_TICKS - 1)
        return [self.low + step * i for i in range(_TICKS)]

    def x(self, value: float) -> float:
        """Position of a value along the SVG width."""
        return _LEFT + (value - self.low) / (self.high - self.low) * (_RIGHT - _LEFT)


def _medians(pairs: list[AskingVsSold]) -> list[float]:
    return [
        value
        for pair in pairs
        for value in (pair.sold_median, pair.asking_median)
        if value is not None and not pd.isna(value)
    ]


def shared_scale(pairs: list[AskingVsSold]) -> Scale | None:
    """The smallest round axis (5 ticks) that holds every median, or None without any.

    2,692 and 4,195 give 2,500 to 4,500 in steps of 500.
    """
    values = _medians(pairs)
    if not values:
        return None
    low_value, high_value = min(values), max(values)
    for step in _NICE_STEPS:
        low = (low_value // step) * step
        high = low + step * (_TICKS - 1)
        if high > high_value:  # strictly: a median never sits on the right edge
            return Scale(low, high)
    step = _NICE_STEPS[-1]
    low = (low_value // step) * step
    return Scale(low, max(low + step * (_TICKS - 1), high_value + step))


def _number(value: float) -> str:
    return number(value)


def _gridlines(scale: Scale, height: int) -> str:
    lines = "".join(
        f'<line x1="{scale.x(t):.1f}" x2="{scale.x(t):.1f}" y1="0" y2="{height}"/>'
        for t in scale.ticks
    )
    return f'<g stroke="{GRID}">{lines}</g>'


def axis_svg(scale: Scale) -> str:
    """The shared axis above the rows: the five tick values."""
    labels = "".join(f'<text x="{scale.x(t):.1f}" y="14">{_number(t)}</text>' for t in scale.ticks)
    return (
        f'<svg viewBox="0 0 {_WIDTH} 20" style="width:100%;height:auto" aria-hidden="true">'
        f'<g font-family="Inter, sans-serif" font-size="12" fill="{MUTED}" '
        f'text-anchor="middle">{labels}</g></svg>'
    )


def _value_labels(sold_x: float | None, asking_x: float | None, pair: AskingVsSold) -> str:
    """Value labels above the markers; pushed apart when the markers are close."""
    anchors = {"sold": "middle", "asking": "middle"}
    if sold_x is not None and asking_x is not None and abs(sold_x - asking_x) < 48:
        left, right = ("sold", "asking") if sold_x <= asking_x else ("asking", "sold")
        anchors[left], anchors[right] = "end", "start"
    parts = []
    for side, x, value, color in (
        ("sold", sold_x, pair.sold_median, NAVY),
        ("asking", asking_x, pair.asking_median, TERRACOTTA),
    ):
        if x is not None and value is not None:
            parts.append(
                f'<text x="{x:.1f}" y="{_LABEL_Y}" text-anchor="{anchors[side]}" fill="{color}">'
                f"{_number(value)}</text>"
            )
    return (
        f'<g font-family="Inter, sans-serif" font-size="12" font-weight="600">{"".join(parts)}</g>'
    )


def _position(scale: Scale, value: float | None) -> float | None:
    return None if value is None or pd.isna(value) else scale.x(value)


def _describe(side: str, value: float | None) -> str:
    """ "sold median 2,692" / "médiane vendue 2 692", or "no sold median"."""
    if value is None or pd.isna(value):
        return t(f"compare.dot.no_{side}")
    return t(f"compare.dot.{side}", value=_number(value))


def dot_svg(pair: AskingVsSold, scale: Scale, place: str) -> str:
    """One row's dot plot: navy circle (sold), terracotta square (asking), a grey link."""
    sold_x = _position(scale, pair.sold_median)
    asking_x = _position(scale, pair.asking_median)
    shapes = []
    if sold_x is not None and asking_x is not None:
        shapes.append(
            f'<line x1="{sold_x:.1f}" x2="{asking_x:.1f}" y1="{_MID}" y2="{_MID}" '
            f'stroke="{GREY_BAR}" stroke-width="3" stroke-linecap="round"/>'
        )
    if sold_x is not None:
        shapes.append(f'<circle cx="{sold_x:.1f}" cy="{_MID}" r="8" fill="{NAVY}"/>')
    if asking_x is not None:
        shapes.append(
            f'<rect x="{asking_x - 7.5:.1f}" y="{_MID - 7.5}" width="15" height="15" rx="2" '
            f'fill="{TERRACOTTA}"/>'
        )
    label = t(
        "compare.dot.label",
        place=place,
        sold=_describe("sold", pair.sold_median),
        asking=_describe("asking", pair.asking_median),
    )
    return (
        f'<svg viewBox="0 0 {_WIDTH} {_ROW_HEIGHT}" role="img" aria-label="{escape(label)}" '
        f'style="width:100%;height:auto">{_gridlines(scale, _ROW_HEIGHT)}{"".join(shapes)}'
        f"{_value_labels(sold_x, asking_x, pair)}</svg>"
    )


def counts_text(pair: AskingVsSold) -> str:
    """ "2,582 sales · 102 listings", with "low sample" when either side is thin."""
    listings = (
        t("compare.no_listings") if pair.asking_live == 0 else listings_word(pair.asking_count)
    )
    text = f"{sales_word(pair.sold_count)} · {listings}"
    low = pair.low_sample and pair.gap_pct is not None
    return text + t("compare.counts.low") if low else text


def _counts_html(pair: AskingVsSold) -> str:
    """The counts of a row, each kept whole ("102 annonces" never splits), so a narrow
    column breaks the line only after a "·"."""
    return " · ".join(
        f'<span style="white-space:nowrap">{escape(part)}</span>'
        for part in counts_text(pair).split(" · ")
    )


def legend_html() -> str:
    """Navy circle = sold, terracotta square = asking."""
    return (
        f'<div style="display:flex;gap:18px;font-size:13px;color:{MUTED};flex-wrap:wrap">'
        f'<span><svg width="12" height="12" aria-hidden="true"><circle cx="6" cy="6" r="5" '
        f'fill="{NAVY}"/></svg> {escape(t("compare.legend.sold"))}</span>'
        f'<span><svg width="12" height="12" aria-hidden="true"><rect x="1" y="1" width="10" '
        f'height="10" rx="2" fill="{TERRACOTTA}"/></svg> '
        f"{escape(t('compare.legend.asking'))}</span></div>"
    )


def type_panel_html(pairs: list[AskingVsSold], commune_name: str) -> str:
    """The "Median price per m², sold and asking" panel: header, legend and one row per type."""
    header = (
        '<div style="display:flex;justify-content:space-between;align-items:center;gap:16px;'
        'flex-wrap:wrap;margin-bottom:14px"><div style="font-size:17px;font-weight:600">'
        f"{escape(t('compare.types.title'))}</div>{legend_html()}</div>"
    )
    scale = shared_scale(pairs)
    if scale is None:
        empty = t("compare.types.empty", commune=commune_name)
        return header + f'<div class="tm-muted">{escape(empty)}</div>'
    cells = [
        "<span></span>",
        f'<span style="font-size:12px;font-weight:600;color:{MUTED}">'
        f"{escape(t('compare.card.gap'))}</span>",
        axis_svg(scale),
    ]
    for pair in pairs:
        name = segment_label(pair.segment)
        pill = (
            gap_pill_html(gap_label(pair))
            if pair.gap_pct is not None
            else gap_pill_html(t("compare.no_data"), muted=True)
        )
        cells += [
            f'<div><div style="font-weight:600">{name}</div>'
            f'<div class="tm-muted">{_counts_html(pair)}</div></div>',
            f"<span>{pill}</span>",
            dot_svg(pair, scale, place(commune_name, pair.segment)),
        ]
    grid = (
        '<div style="display:grid;grid-template-columns:150px 130px minmax(0,1fr);'
        f'gap:8px 18px;align-items:center;font-size:14px">{"".join(cells)}</div>'
    )
    return header + grid


# --- Month by month --------------------------------------------------------------------


def window_months(sold_months: pd.DataFrame, window_start: date) -> pd.DataFrame:
    """The monthly sold trend cut to the months of the key-figure window."""
    return sold_months.loc[sold_months["period_start"] >= pd.Timestamp(window_start)]


def empty_months(months: pd.DataFrame) -> pd.DataFrame:
    """Months with neither a sold nor an asking median, with their end, for the shaded zone."""
    empty = months.loc[months["sold_median"].isna() & months["asking_median"].isna()].copy()
    empty["month_end"] = empty["month_start"] + pd.offsets.MonthBegin(1)
    return empty


def delay_zone(months: pd.DataFrame) -> tuple[pd.Timestamp, pd.Timestamp] | None:
    """The stretch after the last sold month with no data at all: DVF's publication delay.

    Its start and end (the first day after it), or None when there is no such stretch.
    """
    sold = months.loc[months["sold_median"].notna(), "month_start"]
    if sold.empty:
        return None
    after = months.loc[months["month_start"] > sold.max()]
    run = []
    for _, row in after.iterrows():
        if pd.isna(row["asking_median"]):
            run.append(row["month_start"])
        else:
            break
    if not run:
        return None
    return run[0], run[-1] + pd.offsets.MonthBegin(1)


def delay_text(start: pd.Timestamp) -> str:
    """ "No sold data yet for 2026", or "… from Mar 2026" when the gap starts mid-year."""
    if start.month == 1:
        return t("compare.delay.year", year=start.year)
    return t("compare.delay.month", month=month_year(start))


def has_any_month(months: pd.DataFrame) -> bool:
    """True when at least one month has a median on either side."""
    return not months.empty and bool(
        (months["sold_median"].notna() | months["asking_median"].notna()).any()
    )


def months_with_both(months: pd.DataFrame) -> int:
    """How many months have both a sold and an asking median (so a gap)."""
    return int(months["gap_pct"].notna().to_numpy().sum())


def monthly_caption(months: pd.DataFrame) -> str:
    """The text under the monthly chart: how many months have a gap, or when the first will."""
    both = months_with_both(months)
    if both:
        return t_count("compare.months.both", both, count=both)
    asking = months.loc[months["asking_median"].notna(), "month_start"]
    first = (
        t("compare.months.first", month=long_month_year(asking.min())) if not asking.empty else ""
    )
    return t("compare.months.none", first=first)


_PLOT_HEIGHT = 260


_Y_AXIS = alt.Axis(format=",.0f", tickCount=5, **AXIS_STYLE)
# January carries its year, other months only their name: "Jan 2025, Jul, Jan 2026".
_MONTH_LABEL = (
    "month(datum.value) == 0 ? timeFormat(datum.value, '%b %Y') : timeFormat(datum.value, '%b')"
)


def month_ticks(months: pd.DataFrame) -> list[pd.Timestamp]:
    """Axis labels as in the design: every January and July of the range, and the
    last month (the listings), unless it falls within two months of a July/January."""
    first, last = months["month_start"].min(), months["month_start"].max()
    ticks = [start for start in pd.date_range(first, last, freq="MS") if start.month in (1, 7)]
    if not ticks or (last - ticks[-1]).days > 62:
        ticks.append(last)
    return ticks


def _x_axis(ticks: list[pd.Timestamp]) -> alt.Axis:
    return alt.Axis(
        values=[tick.isoformat() for tick in ticks],
        labelExpr=_MONTH_LABEL,
        labelAngle=0,
        **AXIS_STYLE,
    )


def monthly_chart(months: pd.DataFrame) -> alt.LayerChart | alt.FacetChart:
    """Sold months as a navy line with circles, asking months as terracotta squares with
    their value, and DVF's delay shaded in beige with a short explanation inside."""
    data = months.copy()
    data["label"] = [month_year(start) for start in data["month_start"]]
    axis = _x_axis(month_ticks(months))

    def _x(field: str) -> alt.X:
        """The same month axis on every layer, so they share one scale and one axis."""
        return alt.X(f"{field}:T", title=None, axis=axis)

    x = _x("month_start")
    # Padding keeps the top point's value label inside the chart.
    y = alt.Y("median:Q", title=None, scale=alt.Scale(zero=False, padding=28), axis=_Y_AXIS)

    zone = delay_zone(months)
    zone_frame = pd.DataFrame(
        [{"start": zone[0], "end": zone[1], "mid": zone[0] + (zone[1] - zone[0]) / 2}]
        if zone
        else [],
        columns=["start", "end", "mid"],
    )
    shaded = (
        alt.Chart(zone_frame).mark_rect(color=BEIGE, opacity=1).encode(x=_x("start"), x2="end:T")
    )
    title = delay_text(zone[0]) if zone else ""
    zone_title = (
        alt.Chart(zone_frame)
        .mark_text(fontSize=13, color=MUTED, dy=-9)
        .encode(x=_x("mid"), y=alt.value(_PLOT_HEIGHT / 2), text=alt.value(title))
    )
    zone_detail = (
        alt.Chart(zone_frame)
        .mark_text(fontSize=12, color=MUTED, dy=9)
        .encode(x=_x("mid"), y=alt.value(_PLOT_HEIGHT / 2), text=alt.value(t("compare.delay.why")))
    )

    sold_data = data.loc[data["sold_median"].notna()].rename(columns={"sold_median": "median"})
    asking_data = data.loc[data["asking_median"].notna()].rename(
        columns={"asking_median": "median"}
    )
    sold_tooltip = [
        alt.Tooltip("label:N", title=t("common.month")),
        alt.Tooltip("median:Q", title=t("compare.tip.sold"), format=",.0f"),
        alt.Tooltip("sold_count:Q", title=t("common.sales"), format=",.0f"),
    ]
    asking_tooltip = [
        alt.Tooltip("label:N", title=t("common.month")),
        alt.Tooltip("median:Q", title=t("compare.tip.asking"), format=",.0f"),
        alt.Tooltip("asking_count:Q", title=t("common.listings_with_surface"), format=",.0f"),
    ]
    sold_base = alt.Chart(sold_data).encode(x=x, y=y)
    sold_line = sold_base.mark_line(color=NAVY, strokeWidth=2.5)
    sold_points = sold_base.mark_point(
        shape="circle", filled=True, color=NAVY, stroke="#FFFFFF", strokeWidth=2, size=70, opacity=1
    ).encode(tooltip=sold_tooltip)
    asking_base = alt.Chart(asking_data).encode(x=x, y=y)
    asking_points = asking_base.mark_square(color=TERRACOTTA, size=196, opacity=1).encode(
        tooltip=asking_tooltip
    )
    asking_labels = asking_base.mark_text(
        dy=-16, fontSize=12, fontWeight=600, color=TERRACOTTA
    ).encode(text=alt.Text("median:Q", format=",.0f"))
    return (
        alt.layer(
            shaded, zone_title, zone_detail, sold_line, sold_points, asking_points, asking_labels
        )
        .properties(height=_PLOT_HEIGHT)
        # The axis labels count inside the chart's width, so none is clipped.
        .properties(autosize=alt.AutoSizeParams(type="fit-x", contains="padding"))
        .configure(background=WHITE, locale=chart_locale())
        .configure_view(stroke=None)
    )

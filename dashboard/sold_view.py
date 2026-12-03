"""Pure helpers for the sold-prices page: figures, labels and charts.

Kept out of the page script so they can be tested without a running app. They
only reshape what the analysis functions return; no statistic is computed here
except the percentage change between two medians.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from html import escape

import altair as alt
import pandas as pd
from theme import AMBER, GREY_BAR, MUTED, NAVY
from ui import AXIS_STYLE, WHITE

from real_estate_pipeline.analysis.listings import COMMUNE_NAMES

# The stored DVF sales start on 2 Jan 2014.
FIRST_YEAR = 2014

SEGMENT_LABELS = {"apartment": "Apartment", "house": "House"}
SEGMENT_PLURALS = {"apartment": "apartments", "house": "houses"}
PERIOD_LABELS = {"year": "Year", "quarter": "Quarter"}
WINDOW_CHOICES = (6, 12, 24)
# The key-figure window select, in the design's order and words.
KEY_WINDOW_LABELS = {
    12: "The last 12 months of the period",
    6: "The last 6 months",
    24: "The last 24 months",
}
MIN_SAMPLE = 30  # the low-sample threshold of the analysis functions
TOULON = "83137"


def commune_options() -> list[str]:
    """The twelve commune codes, Toulon first, then the others by name."""
    others = sorted(
        (code for code in COMMUNE_NAMES if code != TOULON), key=lambda code: COMMUNE_NAMES[code]
    )
    return [TOULON, *others]


def euros(value: float | None) -> str:
    """2691.6 -> "2,692 €"; no value -> "—"."""
    return "—" if value is None or pd.isna(value) else f"{value:,.0f} €"


def euro_range(low: float | None, high: float | None) -> str:
    """2123.3, 3414.6 -> "2,123 – 3,415 €": one euro sign, so it fits in a card."""
    if low is None or high is None or pd.isna(low) or pd.isna(high):
        return "—"
    return f"{low:,.0f} – {high:,.0f} €"


def short_date(value: date) -> str:
    return f"{value.day} {value:%b %Y}"


def key_figures_end(to_year: int, latest_sale: date) -> date:
    """The window of the key figures ends on 31 Dec of the last chosen year, or
    on the latest sale in the data if that comes earlier."""
    return min(date(to_year, 12, 31), latest_sale)


@dataclass(frozen=True)
class YearChange:
    """Change of the yearly median: on the year before, and since the first year."""

    last_year: int
    on_previous: float | None  # percent; None when either year has no median
    first_year: int
    since_first: float | None
    previous_median: float | None = None
    last_median: float | None = None


def _percent(new: float, old: float) -> float | None:
    if pd.isna(new) or pd.isna(old) or old == 0:
        return None
    return (new / old - 1) * 100


def year_change(yearly: pd.DataFrame) -> YearChange | None:
    """From a yearly trend (median_price_per_m2_by_period with period "year").

    None when the trend has fewer than two years.
    """
    if len(yearly) < 2:
        return None
    years = yearly["period_start"].dt.year.tolist()
    medians = yearly["median_price_per_m2"].tolist()
    return YearChange(
        last_year=years[-1],
        on_previous=_percent(medians[-1], medians[-2]),
        first_year=years[0],
        since_first=_percent(medians[-1], medians[0]),
        previous_median=None if pd.isna(medians[-2]) else float(medians[-2]),
        last_median=None if pd.isna(medians[-1]) else float(medians[-1]),
    )


def percent(value: float | None) -> str:
    return "—" if value is None else f"{value:+.1f} %"


def window_period(start: date, end: date) -> str:
    """ "2025" for a calendar year, else "Jul – Dec 2025" or "Jan 2024 – Dec 2025"."""
    if start == date(start.year, 1, 1) and end == date(end.year, 12, 31):
        return str(start.year) if start.year == end.year else f"{start.year} – {end.year}"
    first = f"{start:%b}" if start.year == end.year else f"{start:%b %Y}"
    return f"{first} – {end:%b %Y}"


def window_dates(start: date, end: date) -> str:
    """ "1 Jan – 31 Dec 2025", the year written once when both ends share it."""
    first = f"{start.day} {start:%b}" if start.year == end.year else short_date(start)
    return f"{first} – {short_date(end)}"


def sample_sub(sale_count: int, low_sample: bool) -> str:
    """The sub-line of the sales card."""
    if sale_count == 0:
        return "No sale in this window"
    if low_sample:
        return f"Below the {MIN_SAMPLE}-sale threshold: low sample"
    return f"Above the {MIN_SAMPLE}-sale threshold"


def change_sub(change: YearChange) -> str:
    """ "2,609 → 2,692 € · +25.1 % since 2014" (parts left out when missing)."""
    parts = []
    if change.previous_median is not None and change.last_median is not None:
        parts.append(f"{change.previous_median:,.0f} → {change.last_median:,.0f} €")
    # Only when the first year is earlier than the previous one: else it repeats the change.
    if change.since_first is not None and change.first_year < change.last_year - 1:
        parts.append(f"{percent(change.since_first)} since {change.first_year}")
    return " · ".join(parts)


def period_label(start: pd.Timestamp, period: str) -> str:
    """2025-01-01 -> "2025" (year) or "Q1 2025" (quarter)."""
    if period == "quarter":
        return f"Q{start.quarter} {start.year}"
    return str(start.year)


def with_line_runs(trend: pd.DataFrame) -> pd.DataFrame:
    """The periods that have a median, each tagged with the run it belongs to.

    A period with no sales ends a run, so the chart draws one line per run and
    never joins across a gap.
    """
    has_median = trend["median_price_per_m2"].notna()
    runs = (~has_median).cumsum()
    shown = trend.loc[has_median].copy()
    shown["run"] = runs[has_median]
    return shown


# Year labels as in the design: "2014, 15, 16 … 2025".
def _year_axis(trend: pd.DataFrame, period: str) -> alt.Axis:
    """One label per year; by year, the first and last in full and the others short."""
    years = _years(trend)
    expr = "timeFormat(datum.value, '%Y')"
    if period == "year" and years:
        expr = (
            f"year(datum.value) == {years[0]} || year(datum.value) == {years[-1]} "
            f"? {expr} : timeFormat(datum.value, '%y')"
        )
    return alt.Axis(
        values=[pd.Timestamp(year=year, month=1, day=1).isoformat() for year in years],
        labelExpr=expr,
        labelAngle=0,
        labelFontSize=11,
        grid=False,
        **{key: value for key, value in AXIS_STYLE.items() if key != "labelFontSize"},
    )


def _years(trend: pd.DataFrame) -> list[int]:
    if trend.empty:
        return []
    return list(
        range(
            int(trend["period_start"].dt.year.min()), int(trend["period_start"].dt.year.max()) + 1
        )
    )


def trend_chart(trend: pd.DataFrame, period: str) -> alt.LayerChart | alt.FacetChart:
    """As in the design: a pale navy band for the middle half of the sales, the navy
    median line with its points (hollow when low sample), the latest values written
    at the right end, faint gridlines, on white."""
    data = with_line_runs(trend)
    data["label"] = [period_label(start, period) for start in data["period_start"]]
    data["note"] = ["Low sample" if low else "" for low in data["low_sample"]]

    x = alt.X("period_start:T", title=None, axis=_year_axis(trend, period))
    y_axis = alt.Axis(
        format=",.0f",
        tickCount=5,
        labelFontSize=11,
        **{key: value for key, value in AXIS_STYLE.items() if key != "labelFontSize"},
    )
    y_scale = alt.Scale(zero=False)
    tooltip = [
        alt.Tooltip("label:N", title="Period"),
        alt.Tooltip("median_price_per_m2:Q", title="Median €/m²", format=",.0f"),
        alt.Tooltip("q25_price_per_m2:Q", title="25th pct", format=",.0f"),
        alt.Tooltip("q75_price_per_m2:Q", title="75th pct", format=",.0f"),
        alt.Tooltip("sale_count:Q", title="Sales"),
        alt.Tooltip("note:N", title="Note"),
    ]
    base = alt.Chart(data).encode(x=x)
    band = base.mark_area(color=NAVY, opacity=0.10).encode(
        y=alt.Y("q25_price_per_m2:Q", title=None, scale=y_scale, axis=y_axis),
        y2="q75_price_per_m2:Q",
        detail="run:N",
    )
    line = base.mark_line(color=NAVY, strokeWidth=2.5).encode(
        y="median_price_per_m2:Q", detail="run:N"
    )
    solid = (
        base.transform_filter("!datum.low_sample")
        .mark_point(
            shape="circle",
            filled=True,
            color=NAVY,
            stroke=WHITE,
            strokeWidth=1.5,
            size=50,
            opacity=1,
        )
        .encode(y="median_price_per_m2:Q", tooltip=tooltip)
    )
    hollow = (
        base.transform_filter("datum.low_sample")
        .mark_point(shape="circle", color=NAVY, size=50, filled=False, strokeWidth=2)
        .encode(y="median_price_per_m2:Q", tooltip=tooltip)
    )
    last = base.transform_window(
        rank="rank()", sort=[alt.SortField("period_start", order="descending")]
    ).transform_filter("datum.rank == 1")
    end_labels = [
        last.mark_text(align="left", dx=10, fontSize=11, color=MUTED).encode(
            y=field, text=alt.Text(field, format=",.0f")
        )
        for field in ("q75_price_per_m2:Q", "q25_price_per_m2:Q")
    ]
    median_label = last.mark_text(
        align="left", dx=10, fontSize=11, fontWeight=600, color=NAVY
    ).encode(y="median_price_per_m2:Q", text=alt.Text("median_price_per_m2:Q", format=",.0f"))
    return (
        alt.layer(band, line, solid, hollow, *end_labels, median_label)
        .properties(
            height=260,
            padding={"left": 4, "right": 48, "top": 8, "bottom": 4},
            autosize=alt.AutoSizeParams(type="fit-x", contains="padding"),
        )
        .configure(background=WHITE)
        .configure_view(stroke=None)
    )


def trend_legend_html(trend: pd.DataFrame, commune_name: str, period: str) -> str:
    """The legend row under the trend chart, as in the design."""
    # Hollow points only: a period with no sale is a gap in the line, not a point.
    shown = trend.loc[trend["sale_count"] > 0]
    low = int(shown["low_sample"].to_numpy().sum())
    word = "year" if period == "year" else "quarter"
    low_text = f"none for {commune_name}" if low == 0 else f"{low} {word}{'' if low == 1 else 's'}"
    line = (
        f'<svg width="22" height="10" aria-hidden="true"><line x1="1" x2="21" y1="5" y2="5" '
        f'stroke="{NAVY}" stroke-width="2.5"/><circle cx="11" cy="5" r="3.5" fill="{NAVY}"/></svg>'
    )
    band = (
        f'<svg width="22" height="12" aria-hidden="true"><rect x="0" y="1" width="22" '
        f'height="10" rx="2" fill="{NAVY}" fill-opacity="0.10"/></svg>'
    )
    hollow = (
        f'<svg width="22" height="10" aria-hidden="true"><line x1="1" x2="21" y1="5" y2="5" '
        f'stroke="{NAVY}" stroke-width="2" stroke-dasharray="3 3"/><circle cx="11" cy="5" '
        f'r="3.5" fill="{WHITE}" stroke="{NAVY}" stroke-width="2"/></svg>'
    )
    items = [
        (line, "Median (sold)"),
        (band, "Typical range"),
        (hollow, f"Low sample (hollow): {escape(low_text)}"),
    ]
    spans = "".join(
        f'<span style="display:inline-flex;align-items:center;gap:6px">{icon}{text}</span>'
        for icon, text in items
    )
    return (
        f'<div style="display:flex;gap:18px;flex-wrap:wrap;font-size:13px;color:{MUTED}">'
        f"{spans}</div>"
    )


def sales_table_html(trend: pd.DataFrame, period: str) -> str:
    """Year (or quarter), median and sales, newest first, as a plain table."""
    rows = []
    for row in trend.iloc[::-1].to_dict("records"):
        median = row["median_price_per_m2"]
        chip = (
            ' <span class="tm-chip">Low sample</span>'
            if bool(row["low_sample"]) and row["sale_count"] > 0
            else ""
        )
        rows.append(
            f"<tr><td>{period_label(row['period_start'], period)}{chip}</td>"
            f'<td class="tm-num">{"—" if pd.isna(median) else f"{median:,.0f}"}</td>'
            f'<td class="tm-num">{int(row["sale_count"]):,}</td></tr>'
        )
    head = PERIOD_LABELS[period]
    return (
        f'<div class="{"tm-table-scroll" if period == "quarter" else ""}">'
        '<table class="tm-table"><thead><tr>'
        f'<th scope="col">{head}</th><th scope="col" class="tm-num">Median €/m²</th>'
        f'<th scope="col" class="tm-num">Sales</th></tr></thead>'
        f"<tbody>{''.join(rows)}</tbody></table></div>"
    )


def comparison_frame(comparison: pd.DataFrame) -> pd.DataFrame:
    """compare_communes' table with commune names, communes without a sale left out."""
    frame = comparison.loc[comparison["median_price_per_m2"].notna()].copy()
    frame["commune"] = frame["commune_code"].map(COMMUNE_NAMES)
    frame["note"] = ["Low sample" if low else "" for low in frame["low_sample"]]
    return frame


def communes_without_sales(comparison: pd.DataFrame) -> list[str]:
    missing = comparison.loc[comparison["median_price_per_m2"].isna(), "commune_code"]
    return [COMMUNE_NAMES[code] for code in missing]


def communes_html(comparison: pd.DataFrame, selected: str) -> str:
    """The twelve communes as in the design: rounded grey bars from the highest median
    down, the selected commune in navy and bold, low samples as a dashed outline with
    an amber tag in place of the value."""
    data = comparison_frame(comparison).sort_values("median_price_per_m2", ascending=False)
    if data.empty:
        return ""
    top = float(data["median_price_per_m2"].to_numpy().max())
    cells = []
    for row in data.to_dict("records"):
        median = float(row["median_price_per_m2"])
        width = f"{median / top * 100:.1f}%"
        chosen = row["commune_code"] == selected
        colour = NAVY if chosen else GREY_BAR
        name_style = f"font-weight:600;color:{NAVY}" if chosen else ""
        if bool(row["low_sample"]):
            bar = (
                f'<div style="height:14px;width:{width};border:2px dashed {colour};'
                'border-radius:7px;box-sizing:border-box"></div>'
            )
            value = (
                f'<span class="tm-chip" title="{median:,.0f} € per m², '
                f'{int(row["sale_count"])} sales">{_WARNING_ICON}Low sample</span>'
            )
        else:
            bar = (
                f'<div style="height:14px;width:{width};background:{colour};'
                'border-radius:7px"></div>'
            )
            value_style = f"font-weight:600;color:{NAVY}" if chosen else f"color:{MUTED}"
            value = f'<span style="{value_style}">{median:,.0f} €</span>'
        cells += [f'<span style="{name_style}">{escape(row["commune"])}</span>', bar, value]
    return (
        '<div style="display:grid;grid-template-columns:200px minmax(0,1fr) 120px;'
        f'gap:9px 14px;align-items:center;font-size:14px">{"".join(cells)}</div>'
    )


_WARNING_ICON = (
    f'<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="{AMBER}" '
    'stroke-width="2.4" aria-hidden="true"><path d="M12 3 2 21h20L12 3z"/>'
    '<path d="M12 10v5M12 18v.5"/></svg>'
)

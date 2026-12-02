"""Pure helpers for the sold-prices page: figures, labels and charts.

Kept out of the page script so they can be tested without a running app. They
only reshape what the analysis functions return; no statistic is computed here
except the percentage change between two medians.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import altair as alt
import pandas as pd
from theme import GREY_BAR, MUTED, NAVY

from real_estate_pipeline.analysis.listings import COMMUNE_NAMES

# The stored DVF sales start on 2 Jan 2014.
FIRST_YEAR = 2014

SEGMENT_LABELS = {"apartment": "Apartment", "house": "House"}
SEGMENT_PLURALS = {"apartment": "apartments", "house": "houses"}
PERIOD_LABELS = {"year": "Year", "quarter": "Quarter"}
WINDOW_CHOICES = (6, 12, 24)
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
    )


def percent(value: float | None) -> str:
    return "—" if value is None else f"{value:+.1f} %"


def period_label(start: pd.Timestamp, period: str) -> str:
    """2025-01-01 -> "2025" (year) or "Q1 2025" (quarter)."""
    if period == "quarter":
        return f"Q{start.quarter} {start.year}"
    return str(start.year)


def trend_table(trend: pd.DataFrame, period: str) -> pd.DataFrame:
    """The sales-per-period table, newest first."""
    table = pd.DataFrame(
        {
            "Period": [period_label(start, period) for start in trend["period_start"]],
            "Median €/m²": trend["median_price_per_m2"].round(0),
            "Sales": trend["sale_count"],
            "Note": ["Low sample" if low else "" for low in trend["low_sample"]],
        }
    )
    return table.iloc[::-1].reset_index(drop=True)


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


def trend_chart(trend: pd.DataFrame, period: str) -> alt.LayerChart | alt.FacetChart:
    """Navy median line, the 25th-75th band, low-sample periods as hollow points."""
    data = with_line_runs(trend)
    data["label"] = [period_label(start, period) for start in data["period_start"]]
    data["note"] = ["Low sample" if low else "" for low in data["low_sample"]]

    x = alt.X("period_start:T", title=None, axis=alt.Axis(format="%Y", tickCount="year"))
    tooltip = [
        alt.Tooltip("label:N", title="Period"),
        alt.Tooltip("median_price_per_m2:Q", title="Median €/m²", format=",.0f"),
        alt.Tooltip("q25_price_per_m2:Q", title="25th pct", format=",.0f"),
        alt.Tooltip("q75_price_per_m2:Q", title="75th pct", format=",.0f"),
        alt.Tooltip("sale_count:Q", title="Sales"),
        alt.Tooltip("note:N", title="Note"),
    ]
    base = alt.Chart(data).encode(x=x)
    band = base.mark_area(color=NAVY, opacity=0.12).encode(
        y=alt.Y("q25_price_per_m2:Q", title="€ per m²", scale=alt.Scale(zero=False)),
        y2="q75_price_per_m2:Q",
        detail="run:N",
    )
    line = base.mark_line(color=NAVY, strokeWidth=2.5).encode(
        y="median_price_per_m2:Q", detail="run:N"
    )
    solid = (
        base.transform_filter("!datum.low_sample")
        .mark_circle(color=NAVY, size=70, opacity=1)
        .encode(y="median_price_per_m2:Q", tooltip=tooltip)
    )
    hollow = (
        base.transform_filter("datum.low_sample")
        .mark_point(color=NAVY, size=70, filled=False, strokeWidth=2)
        .encode(y="median_price_per_m2:Q", tooltip=tooltip)
    )
    return alt.layer(band, line, solid, hollow).properties(height=320)


def comparison_frame(comparison: pd.DataFrame) -> pd.DataFrame:
    """compare_communes' table with commune names, communes without a sale left out."""
    frame = comparison.loc[comparison["median_price_per_m2"].notna()].copy()
    frame["commune"] = frame["commune_code"].map(COMMUNE_NAMES)
    frame["note"] = ["Low sample" if low else "" for low in frame["low_sample"]]
    return frame


def communes_without_sales(comparison: pd.DataFrame) -> list[str]:
    missing = comparison.loc[comparison["median_price_per_m2"].isna(), "commune_code"]
    return [COMMUNE_NAMES[code] for code in missing]


def comparison_chart(comparison: pd.DataFrame, selected: str) -> alt.LayerChart | alt.FacetChart:
    """Twelve-commune bars: the selected commune in navy, the others in grey,
    low-sample communes as outlined bars."""
    data = comparison_frame(comparison)
    data["selected"] = data["commune_code"] == selected
    order = data.sort_values("median_price_per_m2", ascending=False)["commune"].tolist()

    y = alt.Y("commune:N", title=None, sort=order)
    x = alt.X("median_price_per_m2:Q", title="Median € per m²")
    colour = alt.condition("datum.selected", alt.value(NAVY), alt.value(GREY_BAR))
    tooltip = [
        alt.Tooltip("commune:N", title="Commune"),
        alt.Tooltip("median_price_per_m2:Q", title="Median €/m²", format=",.0f"),
        alt.Tooltip("sale_count:Q", title="Sales"),
        alt.Tooltip("note:N", title="Note"),
    ]
    base = alt.Chart(data).encode(y=y, x=x, tooltip=tooltip)
    filled = (
        base.transform_filter("!datum.low_sample").mark_bar(cornerRadiusEnd=4).encode(color=colour)
    )
    outlined = (
        base.transform_filter("datum.low_sample")
        .mark_bar(cornerRadiusEnd=4, fillOpacity=0, strokeWidth=2, strokeDash=[4, 3])
        .encode(stroke=colour)
    )
    labels = base.mark_text(align="left", dx=6, color=MUTED).encode(
        text=alt.Text("median_price_per_m2:Q", format=",.0f")
    )
    return alt.layer(filled, outlined, labels).properties(height=34 * max(len(data), 1))

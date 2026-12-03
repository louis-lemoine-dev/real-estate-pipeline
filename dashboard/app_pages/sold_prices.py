"""Page 1: sold prices (DVF), following docs/dashboard-design.md ("1. Sold prices").

Every figure comes from the analysis functions through data_access; this script
only lays them out. Nothing is written to the database.
"""

import data_access
import sold_view as view
import streamlit as st

from real_estate_pipeline.analysis.listings import COMMUNE_NAMES

latest = data_access.read_or_stop(data_access.latest_sale)

# --- Filters (sidebar) -----------------------------------------------------------
with st.sidebar:
    commune = st.selectbox(
        "Commune",
        view.commune_options(),
        format_func=COMMUNE_NAMES.__getitem__,
        key="sold_commune",
    )
    segment = (
        st.segmented_control(
            "Property type",
            list(view.SEGMENT_LABELS),
            format_func=view.SEGMENT_LABELS.__getitem__,
            default="apartment",
            required=True,
            key="sold_segment",
        )
        or "apartment"
    )
    years = st.select_slider(
        "Years",
        options=list(range(view.FIRST_YEAR, latest.year + 1)),
        value=(view.FIRST_YEAR, latest.year),
        key="sold_years",
    )
    start_year, end_year = years if isinstance(years, tuple) else (years, years)
    period = (
        st.segmented_control(
            "Trend by",
            list(view.PERIOD_LABELS),
            format_func=view.PERIOD_LABELS.__getitem__,
            default="year",
            required=True,
            key="sold_period",
        )
        or "year"
    )
    window = (
        st.segmented_control(
            "Key figures over",
            list(view.WINDOW_CHOICES),
            format_func=lambda months: f"{months} months",
            default=12,
            required=True,
            key="sold_window",
        )
        or 12
    )

commune_name = COMMUNE_NAMES[commune]
plural = view.SEGMENT_PLURALS[segment]
window_end = view.key_figures_end(end_year, latest)

stats = data_access.read_or_stop(data_access.sold_comparables, commune, segment, window, window_end)
trend = data_access.read_or_stop(
    data_access.sold_trend, commune, segment, period, start_year, end_year
)
yearly = (
    trend
    if period == "year"
    else data_access.read_or_stop(
        data_access.sold_trend, commune, segment, "year", start_year, end_year
    )
)
change = view.year_change(yearly)

# --- Title and key figures -------------------------------------------------------
st.title(f"Sold prices · {commune_name} {plural}")
data_ends = " (the data ends there)" if window_end == latest else ""
st.caption(
    f"Median price per m² of resales, {start_year} to {end_year}. Key figures cover "
    f"{view.short_date(stats.window_start)} to {view.short_date(stats.window_end)}{data_ends}."
)

cards = st.columns(4)
cards[0].metric(
    "Median price per m²",
    view.euros(stats.median_price_per_m2),
    border=True,
    height="stretch",
    help="Half of the sales in the window sold above this price per m², half below.",
)
cards[1].metric(
    "Typical range (25th–75th pct)",
    view.euro_range(stats.q25_price_per_m2, stats.q75_price_per_m2),
    border=True,
    height="stretch",
    help="The middle half of the sales: a quarter sold below, a quarter above.",
)
cards[2].metric(
    "Sales behind these figures", f"{stats.sale_count:,}", border=True, height="stretch"
)
if change is None:
    cards[3].metric("Change on the previous year", "—", border=True, height="stretch")
else:
    since = (
        None
        if change.since_first is None
        else f"{view.percent(change.since_first)} since {change.first_year}"
    )
    cards[3].metric(
        f"Change vs {change.last_year - 1}",
        view.percent(change.on_previous),
        delta=since,
        delta_color="off",
        border=True,
        height="stretch",
        help="Yearly median of the last chosen year against the year before.",
    )
if stats.low_sample:
    st.badge(
        f"Low sample ({stats.sale_count} sales)",
        icon=":material/warning:",
        color="orange",
        help="Fewer than 30 sales: the figures are shown, but they move a lot "
        "from one sale to the next.",
    )

# --- Trend and sales per period --------------------------------------------------
period_word = "year" if period == "year" else "quarter"
left, right = st.columns([2.2, 1])
with left.container(key="panel-trend"):
    st.subheader(f"Median price per m², by {period_word}")
    if bool(trend["median_price_per_m2"].notna().any()):
        st.altair_chart(
            view.trend_chart(trend, period),
            alt=f"Median price per m² of {commune_name} {plural} by {period_word}, "
            f"{start_year} to {end_year}, with the middle half of sales as a band.",
        )
    else:
        st.info("No sale in these years.", icon=":material/info:")
    st.caption(
        "Line: median. Band: middle half of the sales (25th to 75th percentile). "
        "Hollow points: fewer than 30 sales. A gap means a period with no sale."
    )
with right.container(key="panel-table"):
    st.subheader(f"Sales per {period_word}")
    st.dataframe(
        view.trend_table(trend, period),
        hide_index=True,
        column_config={
            "Median €/m²": st.column_config.NumberColumn(format="localized"),
            "Sales": st.column_config.NumberColumn(format="localized"),
        },
        alt=f"Median price per m² and number of sales of {commune_name} {plural} "
        f"per {period_word}.",
    )

# --- The twelve communes ---------------------------------------------------------
comparison = data_access.read_or_stop(data_access.commune_comparison, segment, window, window_end)
with st.container(key="panel-communes"):
    st.subheader(f"The twelve communes · {plural} · median € per m²")
    st.caption(
        f"{view.short_date(stats.window_start)} to {view.short_date(stats.window_end)}, the "
        f"same window for every commune. {commune_name} in navy. Outlined bars: fewer "
        "than 30 sales."
    )
    if bool(comparison["median_price_per_m2"].notna().any()):
        st.altair_chart(
            view.comparison_chart(comparison, commune),
            alt=f"Median price per m² of {plural} in the twelve communes over the same window.",
        )
    missing = view.communes_without_sales(comparison)
    if missing:
        st.caption("No sale in this window: " + ", ".join(missing) + ".")

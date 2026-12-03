"""Page 1: sold prices (DVF), following docs/dashboard-design.md ("1. Sold prices").

Every figure comes from the analysis functions through data_access; this script
only lays them out. Nothing is written to the database.
"""

import data_access
import sold_view as view
import streamlit as st
import ui
from theme import NAVY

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
    segment = st.selectbox(
        "Property type",
        list(view.SEGMENT_LABELS),
        format_func=view.SEGMENT_LABELS.__getitem__,
        key="sold_segment",
    )
    from_column, to_column = st.columns(2)
    start_year = from_column.selectbox(
        "From year", list(range(view.FIRST_YEAR, latest.year + 1)), key="sold_from"
    )
    # Newest first, as in the design; never before the "from" year.
    end_year = to_column.selectbox(
        "To year", list(range(latest.year, start_year - 1, -1)), key="sold_to"
    )
    period = st.selectbox(
        "Trend by",
        list(view.PERIOD_LABELS),
        format_func=view.PERIOD_LABELS.__getitem__,
        key="sold_period",
    )
    window = st.selectbox(
        "Key figures over",
        list(view.KEY_WINDOW_LABELS),
        format_func=view.KEY_WINDOW_LABELS.__getitem__,
        key="sold_window",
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
data_ends = " (the data ends there)" if window_end == latest else ""
ui.page_header(
    f"Sold prices · {commune_name} {plural}",
    f"Median price per m² of resales, {start_year} to {end_year}. Key figures cover the "
    f"last {window} months: {view.window_dates(stats.window_start, stats.window_end)}"
    f"{data_ends}.",
)

cards = st.columns(4)
with cards[0]:
    ui.html(
        ui.card_html(
            "Median price per m²",
            view.euros(stats.median_price_per_m2),
            view.window_dates(stats.window_start, stats.window_end),
            color=NAVY,
        )
    )
with cards[1]:
    ui.html(
        ui.card_html(
            "Typical range (25th–75th pct)",
            view.euro_range(stats.q25_price_per_m2, stats.q75_price_per_m2),
            "Half of the sales fall here",
            small=True,
        )
    )
with cards[2]:
    ui.html(
        ui.card_html(
            "Sales behind these figures",
            f"{stats.sale_count:,}",
            view.sample_sub(stats.sale_count, stats.low_sample),
        )
    )
with cards[3]:
    if change is None:
        ui.html(ui.card_html("Change on the previous year", "—", "Needs two years of data"))
    else:
        ui.html(
            ui.card_html(
                f"Change vs {change.last_year - 1}",
                view.percent(change.on_previous),
                view.change_sub(change),
            )
        )
if stats.low_sample:
    st.badge(
        f"Low sample ({stats.sale_count} sales)",
        icon=":material/warning:",
        color="yellow",
        help="Fewer than 30 sales: the figures are shown, but they move a lot "
        "from one sale to the next.",
    )

# --- Trend and sales per period --------------------------------------------------
period_word = "year" if period == "year" else "quarter"
left, right = st.columns([2.2, 1])
with left.container(key="panel-trend", height="stretch"):
    st.subheader(f"Median price per m², by {period_word}", anchor=False)
    if bool(trend["median_price_per_m2"].notna().any()):
        st.altair_chart(
            view.trend_chart(trend, period),
            alt=f"Median price per m² of {commune_name} {plural} by {period_word}, "
            f"{start_year} to {end_year}, with the middle half of sales as a band.",
        )
        ui.html(view.trend_legend_html(trend, commune_name, period))
    else:
        ui.html('<div class="tm-muted">No sale in these years.</div>')
with right.container(key="panel-table", height="stretch"):
    st.subheader(f"Sales per {period_word}", anchor=False)
    ui.html(view.sales_table_html(trend, period))
    ui.html(
        f'<div class="tm-muted" style="font-size:12px">A {period_word} below 30 sales '
        "carries the low-sample tag.</div>"
    )

# --- The twelve communes ---------------------------------------------------------
comparison = data_access.read_or_stop(data_access.commune_comparison, segment, window, window_end)
with st.container(key="panel-communes"):
    st.subheader(
        f"The twelve communes · {plural} · median €/m², "
        f"{view.window_period(stats.window_start, stats.window_end)}",
        anchor=False,
    )
    ui.html(view.communes_html(comparison, commune))
    missing = view.communes_without_sales(comparison)
    ui.html(
        f'<div class="tm-muted" style="font-size:12px">Selected commune in navy, the others '
        f"in grey. Each bar uses the same {window}-month window, ending on the latest sale "
        "in the chosen period."
        + (" No sale in this window: " + ", ".join(missing) + "." if missing else "")
        + "</div>"
    )

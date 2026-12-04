"""Page 1: sold prices (DVF), following docs/dashboard-design.md ("1. Sold prices").

Every figure comes from the analysis functions through data_access; this script
only lays them out. Nothing is written to the database.
"""

from html import escape

import data_access
import formatting as fmt
import sold_view as view
import streamlit as st
import ui
from i18n import SEGMENTS, count_noun, place, segment_label, segment_plural, t
from theme import NAVY

from real_estate_pipeline.analysis.listings import COMMUNE_NAMES

latest = data_access.read_or_stop(data_access.latest_sale)

# --- Filters (sidebar) -----------------------------------------------------------
with st.sidebar:
    commune = st.selectbox(
        t("common.commune"),
        view.commune_options(),
        format_func=COMMUNE_NAMES.__getitem__,
        key="sold_commune",
    )
    segment = st.selectbox(
        t("common.type"),
        list(SEGMENTS),
        format_func=segment_label,
        key="sold_segment",
    )
    from_column, to_column = st.columns(2)
    start_year = from_column.selectbox(
        t("sold.from_year"), list(range(view.FIRST_YEAR, latest.year + 1)), key="sold_from"
    )
    # Newest first, as in the design; never before the "from" year.
    end_year = to_column.selectbox(
        t("sold.to_year"), list(range(latest.year, start_year - 1, -1)), key="sold_to"
    )
    period = st.selectbox(
        t("sold.trend_by"),
        list(view.PERIODS),
        format_func=view.period_name,
        key="sold_period",
    )
    window = st.selectbox(
        t("sold.key_over"),
        list(view.KEY_WINDOWS),
        format_func=view.key_window_label,
        key="sold_window",
    )

commune_name = COMMUNE_NAMES[commune]
plural = segment_plural(segment)
where = place(commune_name, segment)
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
data_ends = t("sold.data_ends") if window_end == latest else ""
ui.page_header(
    t("sold.title", place=where),
    t(
        "sold.subtitle",
        start=start_year,
        end=end_year,
        window=window,
        dates=fmt.window_dates(stats.window_start, stats.window_end),
        data_ends=data_ends,
    ),
)

cards = st.columns(4)
with cards[0]:
    ui.html(
        ui.card_html(
            t("sold.card.median"),
            fmt.euros(stats.median_price_per_m2),
            fmt.window_dates(stats.window_start, stats.window_end),
            color=NAVY,
        )
    )
with cards[1]:
    ui.html(
        ui.card_html(
            t("sold.card.range"),
            fmt.euro_range(stats.q25_price_per_m2, stats.q75_price_per_m2),
            t("sold.card.range.sub"),
            small=True,
        )
    )
with cards[2]:
    ui.html(
        ui.card_html(
            t("sold.card.sales"),
            fmt.number(stats.sale_count),
            view.sample_sub(stats.sale_count, stats.low_sample),
        )
    )
with cards[3]:
    if change is None:
        ui.html(ui.card_html(t("sold.card.change.none"), fmt.DASH, t("sold.card.change.none.sub")))
    else:
        ui.html(
            ui.card_html(
                t("sold.card.change", year=change.last_year - 1),
                fmt.percent(change.on_previous),
                view.change_sub(change),
            )
        )
if stats.low_sample:
    st.badge(
        t("sold.badge", sales=count_noun(stats.sale_count, "sale")),
        icon=":material/warning:",
        color="yellow",
        help=t("sold.badge.help"),
    )

# --- Trend and sales per period --------------------------------------------------
left, right = st.columns([2.2, 1])
with left.container(key="panel-trend", height="stretch"):
    st.subheader(t(f"sold.trend.title.{period}"), anchor=False)
    if bool(trend["median_price_per_m2"].notna().any()):
        st.altair_chart(
            view.trend_chart(trend, period),
            alt=t(f"sold.trend.alt.{period}", place=where, start=start_year, end=end_year),
        )
        ui.html(view.trend_legend_html(trend, commune_name, period))
    else:
        ui.html(f'<div class="tm-muted">{escape(t("sold.trend.empty"))}</div>')
with right.container(key="panel-table", height="stretch"):
    st.subheader(t(f"sold.table.title.{period}"), anchor=False)
    ui.html(view.sales_table_html(trend, period))
    ui.html(
        '<div class="tm-muted" style="font-size:12px">'
        f"{escape(t(f'sold.table.note.{period}'))}</div>"
    )

# --- The twelve communes ---------------------------------------------------------
comparison = data_access.read_or_stop(data_access.commune_comparison, segment, window, window_end)
with st.container(key="panel-communes"):
    st.subheader(
        t(
            "sold.communes.title",
            plural=plural,
            period=fmt.window_period(stats.window_start, stats.window_end),
        ),
        anchor=False,
    )
    ui.html(view.communes_html(comparison, commune))
    missing = view.communes_without_sales(comparison)
    note = t("sold.communes.note", window=window) + (
        t("sold.communes.missing", names=", ".join(missing)) if missing else ""
    )
    ui.html(f'<div class="tm-muted" style="font-size:12px">{escape(note)}</div>')

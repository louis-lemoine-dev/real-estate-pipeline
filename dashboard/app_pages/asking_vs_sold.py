"""Page 3: asking versus sold, laid out like the approved Claude Design canvas ("Compare").

Every figure comes from the analysis functions through data_access; this script
only lays them out. Nothing is written to the database. The gap is always
"asking above sold", never a negotiation margin.
"""

import compare_view as view
import data_access
import sold_view
import streamlit as st
import ui
from formatting import euros, month_year
from i18n import SEGMENTS, located, place, segment_label, segment_plural, t
from theme import NAVY, TERRACOTTA

from real_estate_pipeline.analysis.comparison import (
    asking_vs_sold,
    monthly_asking_vs_sold,
    months_between,
)
from real_estate_pipeline.analysis.listings import COMMUNE_NAMES

latest = data_access.read_or_stop(data_access.latest_sale)

# --- Filters (sidebar) -----------------------------------------------------------
with st.sidebar:
    commune = st.selectbox(
        t("common.commune"),
        sold_view.commune_options(),
        format_func=COMMUNE_NAMES.__getitem__,
        key="cmp_commune",
    )
    segment = st.selectbox(
        t("common.type"),
        list(SEGMENTS),
        format_func=segment_label,
        key="cmp_segment",
    )
    window = st.selectbox(
        t("compare.window"),
        list(sold_view.WINDOW_CHOICES),
        index=list(sold_view.WINDOW_CHOICES).index(12),
        format_func=lambda months: view.window_label(months, latest),
        key="cmp_window",
    )

commune_name = COMMUNE_NAMES[commune]
plural = segment_plural(segment)
where = place(commune_name, segment)  # "Toulon apartments" / "appartements à Toulon"

asking = data_access.read_or_stop(data_access.asking_stats, (), ())
sold = {
    name: data_access.read_or_stop(data_access.sold_comparables, commune, name, window, latest)
    for name in SEGMENTS
}
pairs = {name: asking_vs_sold(stats, asking) for name, stats in sold.items()}
pair = pairs[segment]
sold_stats = sold[segment]
# Only meaningful when this commune and type have listings to compare.
gap_months = months_between(sold_stats.window_end, asking.as_of) if pair.asking_live else None

# --- Title, subtitle and the always-visible warning --------------------------------
ui.page_header(t("compare.title", commune=commune_name), view.subtitle())
st.warning(f"**{view.banner_title()}** {view.banner_text()}", icon=":material/warning:")

# --- Key figures -------------------------------------------------------------------
cards = st.columns(4)
with cards[0]:
    ui.html(ui.card_html(t("compare.card.gap"), view.gap_label(pair), where))
with cards[1]:
    ui.html(
        ui.card_html(
            t("compare.card.sold"),
            euros(pair.sold_median),
            view.sold_sub(pair, sold_stats.window_start, sold_stats.window_end),
            color=NAVY,
        )
    )
with cards[2]:
    ui.html(
        ui.card_html(
            t("compare.card.asking"),
            euros(pair.asking_median),
            view.asking_sub(pair, asking.as_of),
            color=TERRACOTTA,
        )
    )
with cards[3]:
    ui.html(
        ui.card_html(
            t("compare.card.time"),
            view.months_label(gap_months),
            t("compare.card.time.sub", month=month_year(sold_stats.window_end)),
        )
    )
if pair.asking_live == 0:
    st.caption(t("compare.no_gap", place=where))
elif pair.low_sample and pair.gap_pct is not None:
    st.badge(
        view.low_sample_text(pair),
        icon=":material/warning:",
        color="yellow",
        help=t("compare.low_sample.help"),
    )

# --- By property type --------------------------------------------------------------
with st.container(key=f"{ui.PANEL}types"):
    ui.html(view.type_panel_html(list(pairs.values()), commune_name))

# --- Month by month ----------------------------------------------------------------
sold_months = view.window_months(
    data_access.read_or_stop(
        data_access.sold_trend,
        commune,
        segment,
        "month",
        sold_stats.window_start.year,
        sold_stats.window_end.year,
    ),
    sold_stats.window_start,
)
asking_months = data_access.read_or_stop(data_access.asking_history, commune, segment, (), ())
months = monthly_asking_vs_sold(sold_months, asking_months)
with st.container(key=f"{ui.PANEL}months"):
    st.subheader(t("compare.months.title", plural=plural))
    if view.has_any_month(months):
        st.altair_chart(
            view.monthly_chart(months),
            alt=t("compare.months.alt", plural=plural, located=located(commune_name)),
        )
        ui.html(f'<div class="tm-muted">{view.monthly_caption(months)}</div>')
    else:
        ui.html(f'<div class="tm-muted">{t("compare.months.empty", place=where)}</div>')

# --- What the gap is, and what it is not --------------------------------------------
with st.container(key=f"{ui.NOTE}gap"):
    ui.html(f'<div style="font-size:15px;font-weight:600">{view.note_title()}</div>')
    st.markdown(view.note_text(sold_stats.window_end, asking.as_of))

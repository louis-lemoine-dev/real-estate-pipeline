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
from theme import MUTED, NAVY, TERRACOTTA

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
        "Commune",
        sold_view.commune_options(),
        format_func=COMMUNE_NAMES.__getitem__,
        key="cmp_commune",
    )
    segment = st.selectbox(
        "Property type",
        list(sold_view.SEGMENT_LABELS),
        format_func=sold_view.SEGMENT_LABELS.__getitem__,
        key="cmp_segment",
    )
    window = st.selectbox(
        "Sold-price window",
        list(sold_view.WINDOW_CHOICES),
        index=list(sold_view.WINDOW_CHOICES).index(12),
        format_func=lambda months: view.window_label(months, latest),
        key="cmp_window",
        help="The window ends on the latest sale in the data.",
    )

commune_name = COMMUNE_NAMES[commune]
plural = sold_view.SEGMENT_PLURALS[segment]

asking = data_access.read_or_stop(data_access.asking_stats, (), ())
sold = {
    name: data_access.read_or_stop(data_access.sold_comparables, commune, name, window, latest)
    for name in sold_view.SEGMENT_LABELS
}
pairs = {name: asking_vs_sold(stats, asking) for name, stats in sold.items()}
pair = pairs[segment]
sold_stats = sold[segment]
# Only meaningful when this commune and type have listings to compare.
gap_months = months_between(sold_stats.window_end, asking.as_of) if pair.asking_live else None

# --- Title, subtitle and the always-visible warning --------------------------------
st.title(f"Asking versus sold · {commune_name}")
ui.html(f'<div style="font-size:15px;color:{MUTED}">{view.SUBTITLE}</div>')
st.warning(view.BANNER_TEXT, icon=":material/warning:", title=view.BANNER_TITLE)

# --- Key figures -------------------------------------------------------------------
cards = st.columns(4)
with cards[0]:
    ui.html(ui.card_html("Asking above sold", view.gap_label(pair), f"{commune_name} {plural}"))
with cards[1]:
    ui.html(
        ui.card_html(
            "Sold median per m²",
            sold_view.euros(pair.sold_median),
            view.sold_sub(pair, sold_stats.window_start, sold_stats.window_end),
            color=NAVY,
        )
    )
with cards[2]:
    ui.html(
        ui.card_html(
            "Asking median per m²",
            sold_view.euros(pair.asking_median),
            view.asking_sub(pair, asking.as_of),
            color=TERRACOTTA,
        )
    )
with cards[3]:
    ui.html(
        ui.card_html(
            "Time between the two",
            view.months_label(gap_months),
            f"Sold data ends {sold_stats.window_end:%b %Y}",
        )
    )
if pair.asking_live == 0:
    st.caption(f"No asking prices for {commune_name} {plural} yet, so there is no gap to show.")
elif pair.low_sample and pair.gap_pct is not None:
    st.badge(
        view.low_sample_text(pair),
        icon=":material/warning:",
        color="yellow",
        help="Fewer than 30 sales or 30 listings with a surface on one side: the gap is "
        "shown, but it can move a lot.",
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
    st.subheader(f"Month by month · {plural}")
    if view.has_any_month(months):
        st.altair_chart(
            view.monthly_chart(months),
            alt=f"Monthly median sold price and median asking price per m² of {plural} in "
            f"{commune_name}, with the months that have no sold data yet shaded.",
        )
        ui.html(f'<div class="tm-muted">{view.monthly_caption(months)}</div>')
    else:
        ui.html(f'<div class="tm-muted">No monthly figures for {commune_name} {plural} yet.</div>')

# --- What the gap is, and what it is not --------------------------------------------
with st.container(key=f"{ui.NOTE}gap"):
    ui.html(f'<div style="font-size:15px;font-weight:600">{view.NOTE_TITLE}</div>')
    st.markdown(view.note_text(sold_stats.window_end, asking.as_of))

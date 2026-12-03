"""Page 5: opportunities, the live listings ranked against the sold median. Laid out like
the approved Claude Design screen (project/Opportunities.dc.html on the canvas
"Toulon Market Dashboard").

A plain rule, no score: each listing's price per m² against the sold median of its
commune and type. Every figure comes from the analysis functions through
data_access; nothing is written to the database.
"""

from typing import cast

import data_access
import opportunities_view as view
import sold_view
import streamlit as st
import ui

from real_estate_pipeline.analysis.listings import COMMUNE_NAMES
from real_estate_pipeline.analysis.opportunities import Order, rank_listings

latest = data_access.read_or_stop(data_access.latest_sale)
listings = data_access.read_or_stop(data_access.live_listings)

# --- Filters (sidebar) -----------------------------------------------------------
with st.sidebar:
    segment = st.selectbox(
        "Property type",
        list(sold_view.SEGMENT_LABELS),
        format_func=sold_view.SEGMENT_LABELS.__getitem__,
        key="opp_segment",
    )
    commune = st.selectbox(
        "Commune",
        view.commune_options(listings),
        format_func=COMMUNE_NAMES.__getitem__,
        key="opp_commune",
    )
    low, high = st.columns(2)
    surface_min = low.number_input(
        "Surface from (m²)", min_value=0, max_value=10_000, value=None, step=5, key="opp_min"
    )
    surface_max = high.number_input(
        "to (m²)", min_value=0, max_value=10_000, value=None, step=5, key="opp_max"
    )
    order = st.selectbox(
        "Order by",
        list(view.ORDER_LABELS),
        format_func=view.ORDER_LABELS.__getitem__,
        key="opp_order",
    )

ui.page_header("Opportunities", view.SUBTITLE)
st.warning(view.BANNER, icon=":material/warning:")

sold = data_access.read_or_stop(data_access.sold_comparables, commune, segment, 12, latest)
surface_range = view.range_text(surface_min, surface_max)
if surface_min is not None and surface_max is not None and surface_min > surface_max:
    st.info(
        f"“Surface from” ({surface_min} m²) is above “to” ({surface_max} m²): no listing can "
        "match. Change one of the two.",
        icon=":material/info:",
    )
    st.stop()

result = rank_listings(listings, sold, surface_min, surface_max, cast(Order, order))

# --- What is ranked, and what it is compared with ------------------------------------
ui.html(view.summary_html(result, surface_range))

# --- The listings ----------------------------------------------------------------
with st.container(key=f"{ui.PANEL}listings"):
    if result.rows.empty:
        ui.html(
            f'<div class="tm-muted" style="padding:10px 4px">'
            f"{view.empty_text(result, surface_range)}</div>"
        )
    else:
        ui.html(view.table_html(result))
        ui.html(
            f'<div class="tm-muted" style="padding:10px 4px;font-size:13px">'
            f"{view.footer_text(result)}</div>"
        )

# --- How the order works, and what comes later ---------------------------------------
left, right = st.columns(2)
with left.container(key=f"{ui.PANEL}how", height="stretch"):
    ui.html(f'<div style="font-size:15px;font-weight:600">{view.HOW_TITLE}</div>')
    ui.html(f'<div style="font-size:14px;line-height:1.6">{view.how_text(result)}</div>')
with right.container(key=f"{ui.PANEL}later", height="stretch"):
    ui.html(f'<div style="font-size:15px;font-weight:600">{view.LATER_TITLE}</div>')
    ui.html(f'<div style="font-size:14px;line-height:1.6">{view.LATER_TEXT}</div>')

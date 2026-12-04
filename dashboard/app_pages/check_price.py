"""Page 4: check a price, buying or selling. Laid out like the approved Claude Design
screen (project/Check.dc.html on the canvas "Toulon Market Dashboard").

The user types a property's figures; check_price places them against the sold
prices of the last 12 months and the live listings of the same commune and type.
Every figure comes from the analysis functions through data_access; nothing is
written to the database and nothing typed is saved.
"""

import check_view as view
import data_access
import sold_view
import streamlit as st
import ui
from i18n import SEGMENTS, segment_label, t

from real_estate_pipeline.analysis.listings import COMMUNE_NAMES
from real_estate_pipeline.analysis.price_check import check_price

with st.sidebar:
    ui.html(f'<div class="tm-muted" style="line-height:1.6">{view.sidebar_note()}</div>')

latest = data_access.read_or_stop(data_access.latest_sale)

ui.page_header(t("frame.nav.check"), view.subtitle())

# --- Your property -----------------------------------------------------------------
with st.container(key=f"{ui.PANEL}{ui.FORM}property"):
    mode = (
        st.segmented_control(
            t("check.mode"),
            list(view.MODES),
            format_func=view.mode_label,
            default="buy",
            required=True,
            label_visibility="collapsed",
            key=f"{ui.PILL}mode",
        )
        or "buy"
    )
    fields = st.columns(4)
    commune = fields[0].selectbox(
        t("common.commune"),
        sold_view.commune_options(),
        format_func=COMMUNE_NAMES.__getitem__,
        key="check_commune",
    )
    segment = fields[1].selectbox(
        t("common.type"),
        list(SEGMENTS),
        format_func=segment_label,
        key="check_segment",
    )
    surface = fields[2].number_input(
        t("check.surface"),
        min_value=1,
        max_value=10_000,
        value=view.DEFAULT_SURFACE,
        step=1,
        key="check_surface",
    )
    price = fields[3].number_input(
        view.price_label(mode),
        min_value=1_000,
        max_value=100_000_000,
        value=view.DEFAULT_PRICE,
        step=1_000,
        key="check_price",
    )

sold = data_access.read_or_stop(data_access.sold_comparables, commune, segment, 12, latest)
asking = data_access.read_or_stop(data_access.asking_stats, (), ())
check = check_price(sold, asking, float(surface), float(price))

# --- Key figures -------------------------------------------------------------------
cards = view.buy_cards(check) if mode == "buy" else view.sell_cards(check)
columns = st.columns([1, 1, 1] if mode == "buy" else [1.4, 1, 1])
for column, card in zip(columns, cards, strict=True):
    with column:
        ui.html(ui.card_html(card.label, card.value, card.sub, color=card.color, small=card.small))
badge = view.low_sample_text(check)
if badge:
    st.badge(
        badge,
        icon=":material/warning:",
        color="yellow",
        help=t("check.low_sample.help"),
    )

# --- Where the price sits ----------------------------------------------------------
with st.container(key=f"{ui.PANEL}where"):
    title = t(f"check.where.{mode}")
    if mode == "buy":
        head, switch = st.columns([3, 1.3], vertical_alignment="center")
        head.subheader(title, anchor=False)
        unit = (
            switch.segmented_control(
                t("check.unit"),
                list(view.UNITS),
                format_func=view.unit_label,
                default="total",
                required=True,
                label_visibility="collapsed",
                key=f"{ui.PILL}unit-small",
            )
            or "total"
        )
    else:
        st.subheader(title, anchor=False)
        unit = "total"  # the design's selling screen shows totals only
    ui.html(view.where_panel_html(check, unit, mode, asking.as_of))

# --- The beige panel ---------------------------------------------------------------
if mode == "buy":
    with st.container(key=f"{ui.NOTE}anchor"):
        ui.html(f'<div style="font-size:15px;font-weight:600">{t("check.anchor.title")}</div>')
        st.markdown(view.anchor_text(check))
else:
    with st.container(key=f"{ui.NOTE}why"):
        ui.html(f'<div style="font-size:15px;font-weight:600">{t("check.why.title")}</div>')
        st.markdown("\n".join(f"- {line}" for line in view.why_lines(check)))

st.warning(view.banner(), icon=":material/warning:")

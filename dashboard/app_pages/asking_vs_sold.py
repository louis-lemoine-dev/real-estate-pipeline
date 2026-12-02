"""Page 3: asking versus sold, following docs/dashboard-design.md ("3. Asking versus sold").

Every figure comes from the analysis functions through data_access; this script
only lays them out. Nothing is written to the database. The gap is always
"asking above sold", never a negotiation margin.
"""

import asking_view
import compare_view as view
import data_access
import sold_view
import streamlit as st

from real_estate_pipeline.analysis.comparison import (
    asking_vs_sold,
    monthly_asking_vs_sold,
    months_between,
)
from real_estate_pipeline.analysis.listings import COMMUNE_NAMES

# --- Filters (sidebar) -----------------------------------------------------------
with st.sidebar:
    commune = st.selectbox(
        "Commune",
        sold_view.commune_options(),
        format_func=COMMUNE_NAMES.__getitem__,
        key="cmp_commune",
    )
    segment = (
        st.segmented_control(
            "Property type",
            list(sold_view.SEGMENT_LABELS),
            format_func=sold_view.SEGMENT_LABELS.__getitem__,
            default="apartment",
            required=True,
            key="cmp_segment",
        )
        or "apartment"
    )
    window = (
        st.segmented_control(
            "Sold prices over",
            list(sold_view.WINDOW_CHOICES),
            format_func=lambda months: f"{months} months",
            default=12,
            required=True,
            key="cmp_window",
            help="The sold-price window ends on the latest sale in the data.",
        )
        or 12
    )

commune_name = COMMUNE_NAMES[commune]
plural = sold_view.SEGMENT_PLURALS[segment]

latest = data_access.read_or_stop(data_access.latest_sale)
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
st.title(f"Asking versus sold · {commune_name} {plural}")
as_of = "" if asking.as_of is None else f" (as of {sold_view.short_date(asking.as_of)})"
st.caption(
    f"Median asking price per m² of live listings{as_of} against the median sold price per "
    f"m² of resales from {sold_view.short_date(sold_stats.window_start)} to "
    f"{sold_view.short_date(sold_stats.window_end)}."
)
st.warning(
    asking_view.LIVE_BANNER_TEXT,
    icon=":material/warning:",
    title=asking_view.LIVE_BANNER_TITLE,
)

# --- Key figures -------------------------------------------------------------------
cards = st.columns(4)
cards[0].metric(
    "Asking above sold",
    view.gap_label(pair),
    border=True,
    height="stretch",
    help="How far the median asking price sits above the median sold price. Not a "
    "negotiation margin: see the panel below.",
)
cards[1].metric(
    "Median asking price",
    sold_view.euros(pair.asking_median),
    border=True,
    height="stretch",
    help=f"{asking_view.listings_word(pair.asking_count)} with a surface.",
)
cards[2].metric(
    "Median sold price",
    sold_view.euros(pair.sold_median),
    border=True,
    height="stretch",
    help=f"{pair.sold_count:,} sales in the window.",
)
cards[3].metric(
    "Time between the data sets",
    view.months_label(gap_months),
    border=True,
    height="stretch",
    help="From the end of the sold data to the date of the listings. Prices can move "
    "in that time, and that movement is part of the gap.",
)
if pair.asking_live == 0:
    st.caption(f"No asking prices for {commune_name} {plural} yet, so there is no gap to show.")
elif pair.low_sample and pair.gap_pct is not None:
    st.badge(
        view.low_sample_text(pair),
        icon=":material/warning:",
        color="orange",
        help="Fewer than 30 sales or 30 listings with a surface on one side: the gap is "
        "shown, but it can move a lot.",
    )

# --- By property type --------------------------------------------------------------
pair_list = list(pairs.values())
with st.container(border=True):
    st.subheader(f"{commune_name} · by property type")
    st.dataframe(
        view.type_table(pair_list),
        hide_index=True,
        alt=f"Median sold and asking prices per m² and the gap, by property type, in "
        f"{commune_name}.",
    )
    if not view.dot_frame(pair_list).empty:
        st.altair_chart(
            view.dot_chart(pair_list),
            alt=f"Median sold price (circle) and median asking price (square) per m² of "
            f"each property type in {commune_name}, on one scale.",
        )
    st.caption("Navy circle: median sold price. Terracotta square: median asking price.")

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
with st.container(border=True):
    st.subheader(f"Month by month · {plural}")
    if view.has_any_month(months):
        st.altair_chart(
            view.monthly_chart(months),
            alt=f"Monthly median sold price and median asking price per m² of {plural} in "
            f"{commune_name}, with the months that have no data shaded.",
        )
    both = view.months_with_both(months)
    st.caption(
        "Navy: median sold price per month. Terracotta: median asking price per month. "
        + (
            f"Shaded: months with neither a sale nor a listing (sold data ends on "
            f"{sold_view.short_date(latest)}). "
            if not view.empty_months(months).empty
            else ""
        )
        + (
            f"{both} months have both figures."
            if both
            else "No month has both figures yet, so there is no monthly gap to show."
        )
    )

# --- Why the gap is not a negotiation margin ---------------------------------------
with st.container(border=True):
    st.subheader("Why this is not a negotiation margin")
    st.markdown("\n".join(f"- {line}" for line in view.NOT_A_MARGIN))

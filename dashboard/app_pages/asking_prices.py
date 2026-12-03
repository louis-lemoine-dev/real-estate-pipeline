"""Page 2: asking prices (ParuVendu listings), following docs/dashboard-design.md
("2. Asking prices").

Every figure comes from the analysis functions through data_access; this script
only lays them out. Nothing is written to the database.
"""

import asking_view as view
import data_access
import sold_view
import streamlit as st

from real_estate_pipeline.analysis.listings import COMMUNE_NAMES

# --- Filters (sidebar) -----------------------------------------------------------
with st.sidebar:
    commune = st.selectbox(
        "Commune",
        sold_view.commune_options(),
        format_func=COMMUNE_NAMES.__getitem__,
        key="asking_commune",
    )
    segment = (
        st.segmented_control(
            "Property type (monthly charts)",
            list(sold_view.SEGMENT_LABELS),
            format_func=sold_view.SEGMENT_LABELS.__getitem__,
            default="apartment",
            required=True,
            key="asking_segment",
        )
        or "apartment"
    )
    chosen_rooms = st.pills(
        "Rooms",
        list(view.ROOM_LABELS),
        selection_mode="multi",
        format_func=view.ROOM_LABELS.__getitem__,
        key="asking_rooms",
        help="None selected: every listing. Listings with no room count are left out "
        "when a choice is made.",
    )
    chosen_dpe = st.pills(
        "Energy rating (DPE)",
        view.DPE_OPTIONS,
        selection_mode="multi",
        key="asking_dpe",
        help="None selected: every listing. Listings with no rating are left out "
        "when a choice is made.",
    )
    st.selectbox(
        "Area within Toulon",
        ["Not available yet"],
        disabled=True,
        key="asking_area",
        help="The listings name only the commune. Whether they carry the area is "
        "still to be researched.",
    )

rooms = tuple(sorted(chosen_rooms or []))
dpe = tuple(sorted(chosen_dpe or []))
commune_name = COMMUNE_NAMES[commune]

stats = data_access.read_or_stop(data_access.asking_stats, rooms, dpe)

# --- Title, subtitle and the always-visible warning --------------------------------
st.title(f"Asking prices · {commune_name}")
as_of = "" if stats.as_of is None else f", as of {sold_view.short_date(stats.as_of)}"
filters = view.filter_summary(rooms, dpe)
st.caption(
    f"What sellers ask on ParuVendu per m², live listings{as_of}. Asking prices, "
    "not sale prices." + (f" Filtered: {filters}." if filters else "")
)
st.warning(view.LIVE_BANNER_TEXT, icon=":material/warning:", title=view.LIVE_BANNER_TITLE)

# --- One card per property type ----------------------------------------------------
segments = list(sold_view.SEGMENT_PLURALS.items())
all_figures = {name: view.segment_figures(stats, commune, name) for name, _ in segments}
shown = [figures for figures in all_figures.values() if figures is not None]
scale = view.card_scale(shown)  # one scale for both cards, so they compare at a glance
cards = st.columns(len(segments))
for column, (name, plural) in zip(cards, segments, strict=True):
    with column.container(key=f"panel-{name}", height="stretch"):
        st.markdown(
            view.type_card_html(all_figures[name], plural, commune_name, scale),
            unsafe_allow_html=True,
        )

# --- Month by month ----------------------------------------------------------------
plural = sold_view.SEGMENT_PLURALS[segment]
history = data_access.read_or_stop(data_access.asking_history, commune, segment, rooms, dpe)
if history.empty:
    collecting = "No listing seen yet for this commune and type."
else:
    collecting = (
        f"Collecting since {view.month_label(history['month_start'].iloc[0])}: one point "
        "per month, filling as the scraper runs."
    )
left, right = st.columns(2)
with left.container(key="panel-count-months"):
    st.subheader(f"Live {plural}, by month")
    if not history.empty:
        st.altair_chart(
            view.listings_count_chart(history),
            alt=f"Number of {plural} listings seen in {commune_name} each month.",
        )
    st.caption(collecting + " A listing counts in every month it was seen.")
with right.container(key="panel-median-months"):
    st.subheader("Median asking price per m², by month")
    if view.has_median(history):
        st.altair_chart(
            view.median_month_chart(history),
            alt=f"Median asking price per m² of {plural} in {commune_name} each month, "
            "with the middle half of the listings.",
        )
        st.caption(
            collecting + " Hollow squares: fewer than 30 listings with a surface. The price "
            "is the one at the end of each month."
        )
    else:
        st.caption(collecting)

# --- Price drops and what is not counted -------------------------------------------
left, right = st.columns(2)
with left.container(key="panel-drops", height="stretch"):
    st.subheader("Price drops")
    st.markdown(view.price_drop_text(shown))
    st.caption("A drop is a lower price seen on a later run. Rises are not counted.")
with right.container(key="panel-not-counted", height="stretch"):
    st.subheader("What is not counted")
    st.markdown("\n".join(f"- {line}" for line in view.not_counted_lines(stats, shown)))

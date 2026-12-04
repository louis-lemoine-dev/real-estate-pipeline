"""Page 2: asking prices (ParuVendu listings), following docs/dashboard-design.md
("2. Asking prices").

Every figure comes from the analysis functions through data_access; this script
only lays them out. Nothing is written to the database.
"""

import asking_view as view
import data_access
import sold_view
import streamlit as st
import ui
from formatting import short_date
from i18n import SEGMENTS, located, segment_label, segment_plural, t

from real_estate_pipeline.analysis.listings import COMMUNE_NAMES

# --- Filters (sidebar) -----------------------------------------------------------
with st.sidebar:
    commune = st.selectbox(
        t("common.commune"),
        sold_view.commune_options(),
        format_func=COMMUNE_NAMES.__getitem__,
        key="asking_commune",
    )
    segment = (
        st.segmented_control(
            t("asking.type"),
            list(SEGMENTS),
            format_func=segment_label,
            default="apartment",
            required=True,
            key="asking_segment",
        )
        or "apartment"
    )
    chosen_rooms = st.pills(
        t("asking.rooms"),
        list(view.ROOM_LABELS),
        selection_mode="multi",
        format_func=view.ROOM_LABELS.__getitem__,
        key="asking_rooms",
        help=t("asking.rooms.help"),
    )
    chosen_dpe = st.pills(
        t("asking.dpe"),
        view.DPE_OPTIONS,
        selection_mode="multi",
        key="asking_dpe",
        help=t("asking.dpe.help"),
    )
    st.selectbox(
        t("asking.area"),
        [t("asking.area.none")],
        disabled=True,
        key="asking_area",
        help=t("asking.area.help"),
    )

rooms = tuple(sorted(chosen_rooms or []))
dpe = tuple(sorted(chosen_dpe or []))
commune_name = COMMUNE_NAMES[commune]

stats = data_access.read_or_stop(data_access.asking_stats, rooms, dpe)

# --- Title, subtitle and the always-visible warning --------------------------------
st.title(t("asking.title", commune=commune_name))
as_of = "" if stats.as_of is None else t("asking.as_of", date=short_date(stats.as_of))
filters = view.filter_summary(rooms, dpe)
st.caption(
    t("asking.subtitle", as_of=as_of) + (t("asking.filtered", filters=filters) if filters else "")
)
st.warning(view.banner_text(), icon=":material/warning:", title=view.banner_title())

# --- One card per property type ----------------------------------------------------
segments = [(name, segment_plural(name)) for name in SEGMENTS]
all_figures = {name: view.segment_figures(stats, commune, name) for name, _ in segments}
shown = [figures for figures in all_figures.values() if figures is not None]
scale = view.card_scale(shown)  # one scale for both cards, so they compare at a glance
cards = st.columns(len(segments))
for column, (name, plural) in zip(cards, segments, strict=True):
    with column.container(key=f"panel-{name}", height="stretch"):
        ui.html(view.type_card_html(all_figures[name], plural, commune_name, scale))

# --- Month by month ----------------------------------------------------------------
plural = segment_plural(segment)
history = data_access.read_or_stop(data_access.asking_history, commune, segment, rooms, dpe)
badge = view.collecting_badge(history)
nothing_yet = f'<div class="tm-muted">{t("asking.months.empty")}</div>'
where = located(commune_name)
left, right = st.columns(2)
with left.container(key="panel-count-months", height="stretch"):
    ui.html(view.chart_header_html(t("asking.count.title"), badge))
    if history.empty:
        ui.html(nothing_yet)
    else:
        st.altair_chart(
            view.listings_count_chart(history),
            alt=t("asking.count.alt", plural=plural, located=where),
        )
        ui.html(f'<div class="tm-muted">{view.count_caption(history, plural, commune_name)}</div>')
with right.container(key="panel-median-months", height="stretch"):
    ui.html(view.chart_header_html(t("asking.median.title"), badge))
    if view.has_median(history):
        st.altair_chart(
            view.median_month_chart(history),
            alt=t("asking.median.alt", plural=plural, located=where),
        )
        ui.html(f'<div class="tm-muted">{view.median_caption(history, plural)}</div>')
    else:
        ui.html(nothing_yet)

# --- Price drops and what is not counted -------------------------------------------
left, right = st.columns(2)
with left.container(key="panel-drops", height="stretch"):
    st.subheader(t("asking.drops.title"))
    st.markdown(view.price_drop_text(shown))
    st.caption(t("asking.drops.note"))
with right.container(key="panel-not-counted", height="stretch"):
    st.subheader(t("asking.not_counted.title"))
    st.markdown("\n".join(f"- {line}" for line in view.not_counted_lines(stats, shown)))

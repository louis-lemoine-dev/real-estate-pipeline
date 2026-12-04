"""Entry point of the Toulon Market dashboard: page settings, navigation, data status.

Start it from the repo root, so Streamlit finds `.streamlit/config.toml`:

    poetry run streamlit run dashboard/app.py

The five views follow docs/dashboard-design.md. Texts come in English and French
(i18n.py), chosen with the FR | EN switch at the top of the sidebar.
"""

from pathlib import Path

import streamlit as st
from data_access import load_status, show_data_status
from i18n import (
    ENGLISH,
    LANGUAGES,
    SWITCH_LABELS,
    is_french,
    resolve_language,
    set_language,
    t,
    use,
)
from ui import PAGE, inject_global_css

st.set_page_config(page_title="Toulon Market", page_icon=":material/home:", layout="wide")

# --- Language ----------------------------------------------------------------------
# The FR | EN switch sits in the sidebar. A visit starts in the language of the address
# (?lang=fr), else of the browser, else English (i18n.resolve_language); the address
# then follows the switch, so a copied link opens in the language on screen.
LANGUAGE_KEY = "language"

if st.session_state.get(LANGUAGE_KEY) is None:
    # First run of this visit, or the visitor clicked the language already selected,
    # which empties a segmented control. The address always carries the language on
    # screen (set below), so reading it again keeps the language they had.
    st.session_state[LANGUAGE_KEY] = resolve_language(
        st.query_params.get("lang"), st.context.locale
    )
st.sidebar.segmented_control(
    "Language / Langue",
    LANGUAGES,
    format_func=SWITCH_LABELS.__getitem__,
    key=LANGUAGE_KEY,
    label_visibility="collapsed",
)
language = st.session_state[LANGUAGE_KEY]
set_language(language)
st.query_params["lang"] = language

# Pages live in app_pages/ (Streamlit's convention; a pages/ folder would trigger
# its older automatic menu). `help` is the tooltip shown in the navigation. Built after
# the language is known, since the menu shows the titles.
PAGES = [
    st.Page(
        "app_pages/sold_prices.py",
        title=t("frame.nav.sold"),
        icon=":material/show_chart:",
        default=True,
        help=t("frame.nav.sold.help"),
    ),
    st.Page(
        "app_pages/asking_prices.py",
        title=t("frame.nav.asking"),
        icon=":material/sell:",
        help=t("frame.nav.asking.help"),
    ),
    st.Page(
        "app_pages/asking_vs_sold.py",
        title=t("frame.nav.compare"),
        icon=":material/compare_arrows:",
        help=t("frame.nav.compare.help"),
    ),
    st.Page(
        "app_pages/check_price.py",
        title=t("frame.nav.check"),
        icon=":material/calculate:",
        help=t("frame.nav.check.help"),
    ),
    st.Page(
        "app_pages/opportunities.py",
        title=t("frame.nav.opportunities"),
        icon=":material/search:",
        help=t("frame.nav.opportunities.help"),
    ),
]
PAGE_FILES = [
    "app_pages/sold_prices.py",
    "app_pages/asking_prices.py",
    "app_pages/asking_vs_sold.py",
    "app_pages/check_price.py",
    "app_pages/opportunities.py",
]

# The house icon and "Toulon Market" at the top of the sidebar, as in the design.
LOGO = Path(__file__).parent / "static" / "logo.svg"

inject_global_css(PAGE_FILES)
st.logo(str(LOGO), size="large")
navigation = st.navigation(PAGES)
# Pages still written in English only (until tasks 4.2.9b and 4.2.9c). In French they
# run wholly in English, with a note, rather than as a half-translated mix.
TRANSLATED = {"app_pages/sold_prices.py"}
translated = PAGE_FILES[PAGES.index(navigation)] in TRANSLATED
if is_french() and not translated:
    st.sidebar.caption(t("frame.not_translated"))
status = load_status()
if status is None:
    # Before the page: a page that cannot reach the database stops early (st.stop),
    # and nothing drawn after that would show.
    show_data_status(None)
# Every page runs in one keyed container, so the stylesheet can space its sections.
with st.container(key=PAGE), use(language if translated else ENGLISH):
    navigation.run()
if status is not None:
    # After the page, so the data sources sit below the page's filters, as designed.
    show_data_status(status)

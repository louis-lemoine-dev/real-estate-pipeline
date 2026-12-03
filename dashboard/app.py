"""Entry point of the Toulon Market dashboard: page settings, navigation, data status.

Start it from the repo root, so Streamlit finds `.streamlit/config.toml`:

    poetry run streamlit run dashboard/app.py

The five views follow docs/dashboard-design.md. They are placeholders until
tasks 4.2.5 (pages 1 to 3), 4.2.7 (check a price) and 4.2.8 (opportunities).
"""

from pathlib import Path

import streamlit as st
from data_access import load_status, show_data_status
from ui import PAGE, inject_global_css

st.set_page_config(page_title="Toulon Market", page_icon=":material/home:", layout="wide")

# Pages live in app_pages/ (Streamlit's convention; a pages/ folder would trigger
# its older automatic menu). `help` is the tooltip shown in the navigation.
PAGES = [
    st.Page(
        "app_pages/sold_prices.py",
        title="Sold prices",
        icon=":material/show_chart:",
        default=True,
        help="Median price per m² of resales (DVF) by commune, type and year, with the "
        "number of sales behind each figure.",
    ),
    st.Page(
        "app_pages/asking_prices.py",
        title="Asking prices",
        icon=":material/sell:",
        help="What sellers ask on ParuVendu today, per m², by commune and type.",
    ),
    st.Page(
        "app_pages/asking_vs_sold.py",
        title="Asking versus sold",
        icon=":material/compare_arrows:",
        help="Typical asking price next to the typical sold price, and the gap between them.",
    ),
    st.Page(
        "app_pages/check_price.py",
        title="Check a price",
        icon=":material/calculate:",
        help="Type a property's figures to see how the market prices it, buying or selling.",
    ),
    st.Page(
        "app_pages/opportunities.py",
        title="Opportunities",
        icon=":material/search:",
        help="Live listings ordered by how far their price per m² is below the sold median.",
    ),
]

# The house icon and "Toulon Market" at the top of the sidebar, as in the design.
LOGO = Path(__file__).parent / "static" / "logo.svg"

inject_global_css([page.title for page in PAGES])
st.logo(str(LOGO), size="large")
navigation = st.navigation(PAGES)
status = load_status()
if status is None:
    # Before the page: a page that cannot reach the database stops early (st.stop),
    # and nothing drawn after that would show.
    show_data_status(None)
# Every page runs in one keyed container, so the stylesheet can space its sections.
with st.container(key=PAGE):
    navigation.run()
if status is not None:
    # After the page, so the data sources sit below the page's filters, as designed.
    show_data_status(status)

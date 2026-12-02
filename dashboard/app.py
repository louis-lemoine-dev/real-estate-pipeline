"""Entry point of the Toulon Market dashboard: page settings, navigation, data status.

Start it from the repo root, so Streamlit finds `.streamlit/config.toml`:

    poetry run streamlit run dashboard/app.py

The five views follow docs/dashboard-design.md. They are placeholders until
tasks 4.2.5 (pages 1 to 3), 4.2.7 (check a price) and 4.2.8 (opportunities).
"""

import streamlit as st
from data_access import show_data_status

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

navigation = st.navigation(PAGES)
show_data_status()
navigation.run()

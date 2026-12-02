"""Entry point of the Toulon Market dashboard: page settings, navigation, data status.

Start it from the repo root, so Streamlit finds `.streamlit/config.toml`:

    poetry run streamlit run dashboard/app.py

The five views follow docs/dashboard-design.md. They are placeholders until
tasks 4.2.5 (pages 1 to 3), 4.2.7 (check a price) and 4.2.8 (opportunities).
"""

import streamlit as st
from data_access import show_data_status

st.set_page_config(page_title="Toulon Market", page_icon=":material/home:", layout="wide")

PAGES = [
    st.Page(
        "views/sold_prices.py", title="Sold prices", icon=":material/show_chart:", default=True
    ),
    st.Page("views/asking_prices.py", title="Asking prices", icon=":material/sell:"),
    st.Page(
        "views/asking_vs_sold.py", title="Asking versus sold", icon=":material/compare_arrows:"
    ),
    st.Page("views/check_price.py", title="Check a price", icon=":material/calculate:"),
    st.Page("views/opportunities.py", title="Opportunities", icon=":material/search:"),
]

navigation = st.navigation(PAGES)
show_data_status()
navigation.run()

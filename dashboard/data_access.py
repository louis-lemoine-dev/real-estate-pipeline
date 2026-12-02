"""The one place the dashboard gets its data.

Every page goes through this module. It calls the existing analysis functions
(no SQL of its own) on one shared engine, and nothing is ever written.

Streamlit starts the app with only the `dashboard/` folder on the import path,
so the pages import this module as `data_access` (a sibling module), not as
`dashboard.data_access`.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date

import pandas as pd
import streamlit as st
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from real_estate_pipeline.analysis.listings import listing_stats
from real_estate_pipeline.analysis.market import latest_sale_date
from real_estate_pipeline.common.db import get_engine

logger = logging.getLogger(__name__)

DATABASE_UNREACHABLE_MESSAGE = (
    "The database is not reachable right now. If the Supabase project is paused, "
    "restore it in the Supabase dashboard, then reload this page."
)

# How long the data status is kept before being read again (seconds).
STATUS_TTL_SECONDS = 600


@dataclass(frozen=True)
class DataStatus:
    """How fresh the data behind the dashboard is."""

    latest_sale: date
    live_listings: int
    listings_as_of: pd.Timestamp | None


def read_status(engine: Engine) -> DataStatus:
    """Read the data status through the existing analysis functions (read-only)."""
    latest_sale = latest_sale_date(engine)
    stats = listing_stats(engine)
    return DataStatus(
        latest_sale=latest_sale,
        live_listings=stats.live_total,
        listings_as_of=stats.as_of,
    )


def _short_date(value: date) -> str:
    return f"{value.day} {value:%b %Y}"


def status_line(status: DataStatus) -> str:
    """One line for the sidebar, e.g. "Sold data up to 31 Dec 2025 · 143 live listings"."""
    listings = f"{status.live_listings} live listings"
    if status.listings_as_of is not None:
        listings += f" (as of {_short_date(status.listings_as_of)})"
    return f"Sold data up to {_short_date(status.latest_sale)} · {listings}"


@st.cache_resource(show_spinner=False)
def shared_engine() -> Engine:
    """One engine for the whole app, built by the pipeline's own get_engine()."""
    return get_engine()


@st.cache_data(ttl=STATUS_TTL_SECONDS, show_spinner=False)
def _cached_status() -> DataStatus:
    # A failure raises and is not cached, so the next page load tries again.
    return read_status(shared_engine())


def load_status() -> DataStatus | None:
    """The data status, or None when the database cannot be reached.

    None covers a missing DATABASE_URL (no .env) and any database error, such as
    a paused Supabase project. The reason goes to the terminal log, never to the
    page, so no connection detail appears on screen.
    """
    try:
        shared_engine()
    except KeyError:
        logger.warning("Dashboard: DATABASE_URL is not set, so the database cannot be reached.")
        return None
    try:
        return _cached_status()
    except SQLAlchemyError as error:
        logger.warning("Dashboard: database not reachable (%s).", type(error).__name__)
        return None


def show_data_status() -> None:
    """Show the data status in the sidebar, or a plain message if the database is down."""
    status = load_status()
    if status is None:
        st.sidebar.warning(DATABASE_UNREACHABLE_MESSAGE, icon=":material/cloud_off:")
    else:
        st.sidebar.caption(status_line(status))

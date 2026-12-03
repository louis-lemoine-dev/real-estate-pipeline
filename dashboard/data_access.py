"""The one place the dashboard gets its data.

Every page goes through this module. It calls the existing analysis functions
(no SQL of its own) on one shared engine, and nothing is ever written.

Streamlit starts the app with only the `dashboard/` folder on the import path,
so the pages import this module as `data_access` (a sibling module), not as
`dashboard.data_access`.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

import pandas as pd
import streamlit as st
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from ui import sidebar_footer_html

from real_estate_pipeline.analysis.listings import ListingStats, listing_history, listing_stats
from real_estate_pipeline.analysis.market import (
    ComparableStats,
    comparable_stats,
    compare_communes,
    latest_sale_date,
    price_trend,
)
from real_estate_pipeline.analysis.opportunities import load_live_listings
from real_estate_pipeline.common.db import get_engine

logger = logging.getLogger(__name__)

DATABASE_UNREACHABLE_MESSAGE = (
    "The database is not reachable right now. If the Supabase project is paused, "
    "restore it in the Supabase dashboard, then reload this page."
)

# How long the data status is kept before being read again (seconds).
STATUS_TTL_SECONDS = 600
# Sold data changes about twice a year, so its figures are kept for an hour.
SOLD_TTL_SECONDS = 3600
# Listings change at most once a day (one scrape), so ten minutes is fresh enough.
LISTINGS_TTL_SECONDS = 600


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


def show_data_status(status: DataStatus | None) -> None:
    """In the sidebar: where the data comes from, as at the foot of the design's sidebar,
    or a plain message when the database cannot be reached (status None)."""
    if status is None:
        st.sidebar.warning(DATABASE_UNREACHABLE_MESSAGE, icon=":material/cloud_off:")
    else:
        st.sidebar.html(sidebar_footer_html(status.latest_sale, status.listings_as_of))


# --- Sold prices (page 1) --------------------------------------------------------
# Each reader calls one analysis function on the shared engine. A failure raises
# and is not cached, so the next page load tries again.


@st.cache_data(ttl=SOLD_TTL_SECONDS, show_spinner=False)
def latest_sale() -> date:
    """The latest sale in the whole transactions table."""
    return latest_sale_date(shared_engine())


@st.cache_data(ttl=SOLD_TTL_SECONDS, show_spinner=False)
def sold_trend(
    commune_code: str, segment: str, period: str, start_year: int, end_year: int
) -> pd.DataFrame:
    """Median and quartiles per period, from 1 Jan of start_year to 31 Dec of end_year."""
    return price_trend(
        shared_engine(),
        commune_code,
        segment,
        period,
        start=date(start_year, 1, 1),
        end=date(end_year, 12, 31),
    )


@st.cache_data(ttl=SOLD_TTL_SECONDS, show_spinner=False)
def sold_comparables(
    commune_code: str, segment: str, window_months: int, as_of: date
) -> ComparableStats:
    """The key figures: comparable sales over window_months ending on as_of."""
    return comparable_stats(shared_engine(), commune_code, segment, window_months, as_of)


@st.cache_data(ttl=SOLD_TTL_SECONDS, show_spinner=False)
def commune_comparison(segment: str, window_months: int, as_of: date) -> pd.DataFrame:
    """The twelve communes over the same window."""
    return compare_communes(shared_engine(), segment, window_months, as_of)


# --- Asking prices (page 2) ------------------------------------------------------
# Filters are tuples (hashable, so Streamlit can cache on them); empty = no filter.


@st.cache_data(ttl=LISTINGS_TTL_SECONDS, show_spinner=False)
def asking_stats(rooms: tuple[int, ...], dpe: tuple[str, ...]) -> ListingStats:
    """Statistics of the live listings, per commune and type, with the filters applied."""
    return listing_stats(shared_engine(), rooms=rooms, dpe=dpe)


@st.cache_data(ttl=LISTINGS_TTL_SECONDS, show_spinner=False)
def asking_history(
    commune_code: str, segment: str, rooms: tuple[int, ...], dpe: tuple[str, ...]
) -> pd.DataFrame:
    """Month by month, the listings of one commune and type."""
    return listing_history(shared_engine(), commune_code, segment, rooms=rooms, dpe=dpe)


# --- Opportunities (page 5) --------------------------------------------------------


@st.cache_data(ttl=LISTINGS_TTL_SECONDS, show_spinner=False)
def live_listings() -> pd.DataFrame:
    """Every live listing with its commune, type, price per m² and price drops."""
    return load_live_listings(shared_engine())


def read_or_stop[T](reader: Callable[..., T], *args: object) -> T:
    """Run a reader; if the database cannot be reached, say so and stop the page.

    The message appears in the main area (the sidebar already carries it), and
    nothing below the failed read is drawn. The cause goes to the terminal log.
    """
    try:
        shared_engine()
    except KeyError:
        logger.warning("Dashboard: DATABASE_URL is not set, so the database cannot be reached.")
        st.warning(DATABASE_UNREACHABLE_MESSAGE, icon=":material/cloud_off:")
        st.stop()
    try:
        return reader(*args)
    except SQLAlchemyError as error:
        logger.warning("Dashboard: database not reachable (%s).", type(error).__name__)
        st.warning(DATABASE_UNREACHABLE_MESSAGE, icon=":material/cloud_off:")
        st.stop()

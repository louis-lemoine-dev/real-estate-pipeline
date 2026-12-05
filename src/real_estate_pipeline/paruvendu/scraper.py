"""
Fetch layer for the ParuVendu.fr scraper: raw HTTP GET only, no parsing.
"""

import logging
import time
from collections.abc import Callable
from urllib.parse import urlencode

import requests

from real_estate_pipeline.common.robots import USER_AGENT

logger = logging.getLogger(__name__)

REQUEST_TIMEOUT_SECONDS = 10
# A failed request is tried this many times in all (the first try plus two retries).
FETCH_ATTEMPTS = 3
RETRY_BACKOFF_SECONDS = 2  # doubles each retry: 2 s, then 4 s


def create_session() -> requests.Session:
    """
    Create a requests.Session for use across a single scraping run.

    Using a shared Session (rather than independent requests.get() calls)
    means cookies are preserved between requests, the same way a real
    browser behaves. Without this, ParuVendu's server treats every
    request as a brand-new visitor with no continuity, which was
    causing listing order to shift unpredictably between our page 1
    and page 2 fetches.
    """
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})
    return session


def build_search_url(base_url: str, price_min: int, price_max: int, page: int = 1) -> str:
    """
    The address of one page of a search limited to a price band.

    ParuVendu's public search pages accept `px0` (lowest price) and `px1`
    (highest price), both in euros and both included, and `p` for the page.
    Page 1 has no `p`, as on the site's own links.
    """
    params: dict[str, int] = {"px0": price_min, "px1": price_max}
    if page > 1:
        params["p"] = page
    return f"{base_url}?{urlencode(params)}"


def _is_worth_retrying(error: requests.RequestException) -> bool:
    """A timeout, a dropped connection or a server error (5xx) may pass on a
    second try. Anything else (a 404, a 403) will not, so it is not retried."""
    if isinstance(error, requests.Timeout | requests.ConnectionError):
        return True
    if isinstance(error, requests.HTTPError) and error.response is not None:
        return error.response.status_code >= 500
    return False


def fetch_with_retry(
    session: requests.Session,
    url: str,
    sleep: Callable[[float], None] = time.sleep,
) -> str:
    """
    GET a page and return its HTML, retrying a timeout, a dropped connection
    or a server error up to FETCH_ATTEMPTS tries in all, waiting longer each
    time. Any other failure (a 404, a 403) is raised at once.

    Raises:
        requests.RequestException: the last error, once the tries are used up,
            or at once for an error that a retry would not fix.
    """
    for attempt in range(FETCH_ATTEMPTS):
        try:
            response = session.get(url, timeout=REQUEST_TIMEOUT_SECONDS)
            response.raise_for_status()
            return response.text
        except requests.RequestException as error:
            if attempt == FETCH_ATTEMPTS - 1 or not _is_worth_retrying(error):
                raise
            wait = RETRY_BACKOFF_SECONDS * (2**attempt)
            logger.warning(
                "Request failed (attempt %d/%d): %s, retrying in %ds",
                attempt + 1,
                FETCH_ATTEMPTS,
                error,
                wait,
            )
            sleep(wait)
    raise RuntimeError("unreachable: the loop always returns or raises")

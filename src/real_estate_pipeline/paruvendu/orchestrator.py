"""
Orchestration layer for the ParuVendu.fr scraper: read every listing of a
search, not just its first pages.

Why price bands: any one ParuVendu search shows at most 5 pages of 30, sorted
by last update, so reading the plain Toulon search reached only about 135 of
its ~780 listings (probe of 5 Dec 2026). The public search pages accept a
price range, so the search is cut into price bands small enough to fit on one
page (30 listings or fewer). A band that holds more is cut in half and asked
again. Pages past the end of a band answer 404 and promoted listings repeat
across pages, so one page per band is also the most reliable way to see each
listing once.

Only the public `/immobilier/vente/...` pages are read: robots.txt disallows
the site's internal search endpoints, and is checked before any request.
"""

import logging
import math
import time
from collections.abc import Callable
from dataclasses import dataclass

from real_estate_pipeline.common.robots import is_scraping_allowed
from real_estate_pipeline.paruvendu.models import Listing
from real_estate_pipeline.paruvendu.parser import parse_page, parse_total_count
from real_estate_pipeline.paruvendu.scraper import (
    build_search_url,
    create_session,
    fetch_with_retry,
)

logger = logging.getLogger(__name__)

RATE_LIMIT_SECONDS = 1.5

PAGE_SIZE = 30  # listings on one result page
MAX_PAGES_PER_SEARCH = 5  # the site serves no page past the 5th of any search

# Starting price bands (lower edges, in euros). They follow the Toulon prices
# of Dec 2026, but only to save requests: a band that turns out too full is cut
# in half automatically, so the scrape stays complete when prices move.
BAND_EDGES: tuple[int, ...] = (
    *range(0, 60_000, 30_000),  # 0, 30k
    *range(60_000, 300_000, 10_000),  # dense where most listings are
    *range(300_000, 500_000, 20_000),
    *range(500_000, 1_000_000, 50_000),
    1_000_000,
    1_500_000,
)
TOP_PRICE = 100_000_000  # upper end of the last band: above any real listing

# A band narrower than this is not cut again (many listings can share one round
# price); its pages are read instead, up to MAX_PAGES_PER_SEARCH.
MIN_BAND_WIDTH = 1_000

# Guards against a bug that loops, not against a real need: a full Toulon scrape
# takes about 55 requests (53 on 5 Dec 2026).
MAX_REQUESTS = 150


class ScrapeLimitError(RuntimeError):
    """The scrape needed more than MAX_REQUESTS requests and was stopped."""


class ScrapeLayoutError(RuntimeError):
    """A page did not say how many listings its search holds (layout changed?)."""


@dataclass(frozen=True)
class BandResult:
    """One price band as it was read."""

    price_min: int
    price_max: int
    site_count: int  # what the site says the band holds
    found: int  # distinct listings parsed from its pages
    pages_read: int


@dataclass(frozen=True)
class FullScrape:
    """Everything one complete scrape found."""

    listings: list[Listing]  # distinct by id
    site_total: int  # what the plain search says it holds
    bands: list[BandResult]
    requests: int


def initial_bands(
    edges: tuple[int, ...] = BAND_EDGES, top: int = TOP_PRICE
) -> list[tuple[int, int]]:
    """Consecutive (lowest, highest) bands with no gap and no overlap: both
    ends are included, so each band ends one euro below the next one starts."""
    ends = [edge - 1 for edge in edges[1:]] + [top]
    return list(zip(edges, ends, strict=True))


def split_band(price_min: int, price_max: int) -> list[tuple[int, int]]:
    """The two halves of a band, with no gap and no overlap."""
    middle = (price_min + price_max) // 2
    return [(price_min, middle), (middle + 1, price_max)]


def pages_for(count: int) -> int:
    """How many pages a search of `count` listings has (at least 1, at most
    MAX_PAGES_PER_SEARCH)."""
    return max(1, min(MAX_PAGES_PER_SEARCH, math.ceil(count / PAGE_SIZE)))


def make_fetcher() -> Callable[[str], str]:
    """The real fetch: one shared session (cookies kept), retries included."""
    session = create_session()
    return lambda url: fetch_with_retry(session, url)


def scrape_all_listings(
    base_url: str,
    fetch: Callable[[str], str] | None = None,
    sleep: Callable[[float], None] = time.sleep,
    is_allowed: Callable[[str], bool] = is_scraping_allowed,
) -> FullScrape:
    """
    Read every priced listing of a ParuVendu search, band by band.

    `fetch`, `sleep` and `is_allowed` can be replaced so tests never touch the
    real site or wait.

    Raises:
        PermissionError: robots.txt disallows base_url (checked before any request).
        ScrapeLayoutError: a page did not say how many listings it holds.
        ScrapeLimitError: more than MAX_REQUESTS requests would be needed.
        requests.RequestException: a page failed even after its retries.
    """
    if not is_allowed(base_url):
        raise PermissionError(f"Scraping not allowed by robots.txt: {base_url}")
    get = fetch if fetch is not None else make_fetcher()

    requests_made = 0

    def read(url: str) -> str:
        nonlocal requests_made
        if requests_made >= MAX_REQUESTS:
            raise ScrapeLimitError(
                f"Stopped after {MAX_REQUESTS} requests: the scrape needs more than "
                "expected (a loop, or a much bigger search). Nothing was written."
            )
        if requests_made > 0:
            sleep(RATE_LIMIT_SECONDS)
        requests_made += 1
        return get(url)

    def count_of(html: str, url: str) -> int:
        count = parse_total_count(html)
        if count is None:
            raise ScrapeLayoutError(f"The page does not say how many listings it holds: {url}")
        return count

    by_id: dict[str, Listing] = {}

    def keep(listings: list[Listing]) -> set[str]:
        for listing in listings:
            by_id.setdefault(listing.id, listing)
        return {listing.id for listing in listings}

    # The plain search only gives the site's own total, the yardstick for
    # coverage: its listings are all in the bands too.
    site_total = count_of(read(base_url), base_url)

    bands: list[BandResult] = []
    queue = initial_bands()
    while queue:
        price_min, price_max = queue.pop(0)
        url = build_search_url(base_url, price_min, price_max)
        html = read(url)
        count = count_of(html, url)

        if count > PAGE_SIZE and price_max - price_min >= MIN_BAND_WIDTH:
            queue[0:0] = split_band(price_min, price_max)
            continue

        seen = keep(parse_page(html))
        pages = pages_for(count)
        for page in range(2, pages + 1):
            seen |= keep(parse_page(read(build_search_url(base_url, price_min, price_max, page))))

        bands.append(BandResult(price_min, price_max, count, len(seen), pages))
        if len(seen) < count:
            logger.info(
                "Band %d-%d: the site says %d, %d found", price_min, price_max, count, len(seen)
            )

    logger.info(
        "Scraped %d distinct listings in %d requests; the site says %d",
        len(by_id),
        requests_made,
        site_total,
    )
    return FullScrape(
        listings=list(by_id.values()),
        site_total=site_total,
        bands=bands,
        requests=requests_made,
    )

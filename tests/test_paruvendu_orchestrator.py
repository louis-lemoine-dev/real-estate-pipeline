"""Tests for the full ParuVendu scrape: price bands, page counts, the request
cap, and the pieces it relies on (search URLs, the site's total, retries).

No test touches the real site: a fake site serves pages built from a list of
(id, price) listings and behaves like ParuVendu as probed on 5 Dec 2026: the
`px0`/`px1` price filter includes both ends, 30 listings a page, no page past
the 5th (404), a "N annonces" heading, and a "no result" sentence for 0.
"""

from __future__ import annotations

from urllib.parse import parse_qs, urlsplit

import pytest
import requests

from real_estate_pipeline.paruvendu import orchestrator, scraper
from real_estate_pipeline.paruvendu.orchestrator import (
    BAND_EDGES,
    MAX_REQUESTS,
    TOP_PRICE,
    BandResult,
    ScrapeLayoutError,
    ScrapeLimitError,
    initial_bands,
    pages_for,
    scrape_all_listings,
    split_band,
)
from real_estate_pipeline.paruvendu.parser import parse_total_count
from real_estate_pipeline.paruvendu.scraper import build_search_url, fetch_with_retry

BASE = "https://www.paruvendu.fr/immobilier/vente/toulon/"


def _card(listing_id: str, price: int) -> str:
    return (
        f'<div class="blocAnnonce" data-id="{listing_id}">'
        f'<div class="encoded-lnk"><div>{price:,} €</div></div>'.replace(",", " ")
        + f'<h3><a href="/immobilier/vente/appartement/{listing_id}A"><span>Appartement'
        "</span></a></h3></div>"
    )


def _page(count: int, cards: list[str]) -> str:
    if count == 0:
        return "<html><p>Aucune annonce ne correspond à vos critères :</p></html>"
    heading = (
        f'<div class="nbannonces">\r\n<h2 class="text-xl">{count:,} annonces  </h2>\r\n</div>'
    ).replace(",", " ")
    return f"<html>{heading}{''.join(cards)}</html>"


class FakeSite:
    """Serves search pages for a fixed set of (id, price) listings."""

    def __init__(
        self, listings: list[tuple[str, int]], hide_count: bool = False, unparsable: int = 0
    ) -> None:
        self.listings = sorted(listings, key=lambda item: item[1])
        self.hide_count = hide_count
        # Listings the site counts in every search but whose card cannot be
        # parsed (as a card with no price is skipped by the parser).
        self.unparsable = unparsable
        self.urls: list[str] = []

    def __call__(self, url: str) -> str:
        self.urls.append(url)
        query = parse_qs(urlsplit(url).query)
        price_min = int(query.get("px0", ["0"])[0])
        price_max = int(query.get("px1", [str(TOP_PRICE * 10)])[0])
        page = int(query.get("p", ["1"])[0])
        matching = [item for item in self.listings if price_min <= item[1] <= price_max]
        if page > 5:
            response = requests.Response()
            response.status_code = 404
            raise requests.HTTPError("404 Client Error", response=response)
        shown = matching[(page - 1) * 30 : page * 30]
        html = _page(len(matching) + self.unparsable, [_card(i, p) for i, p in shown])
        return html.replace("nbannonces", "other") if self.hide_count else html


def _listings(prices: list[int]) -> list[tuple[str, int]]:
    return [(f"id{n}", price) for n, price in enumerate(prices)]


def _scrape(site: FakeSite, sleeps: list[float] | None = None):
    record = sleeps if sleeps is not None else []
    return scrape_all_listings(BASE, fetch=site, sleep=record.append, is_allowed=lambda _: True)


# --- search URLs ---


def test_page_1_of_a_band_has_the_price_range_and_no_page_number():
    assert build_search_url(BASE, 100000, 149999) == f"{BASE}?px0=100000&px1=149999"


def test_later_pages_of_a_band_carry_the_page_number():
    assert build_search_url(BASE, 0, 29999, 3) == f"{BASE}?px0=0&px1=29999&p=3"


# --- the site's total ---


def test_the_total_is_read_from_the_real_heading():
    # Copied from the real page of 5 Dec 2026, Windows line ends included.
    html = (
        '<div class="nbannonces">\r\n<h2 class=\'text-xl md:text-lg sm:text-base '
        "font-normal'>781 annonces  </h2>\r\n</div>"
    )
    assert parse_total_count(html) == 781


def test_a_total_with_a_thousands_space_is_read_whole():
    html = '<div class="nbannonces"><h2>1 803 annonces</h2></div>'
    assert parse_total_count(html) == 1803


def test_a_search_with_no_result_has_a_total_of_zero():
    html = "<p class='text-base'>Aucune annonce ne correspond à vos critères :</p>"
    assert parse_total_count(html) == 0


def test_a_page_that_gives_no_total_says_so():
    assert parse_total_count("<html><div class='nbannonces'><h2></h2></div></html>") is None
    assert parse_total_count("<html><body>something else</body></html>") is None


# --- bands ---


def test_the_starting_bands_cover_every_price_with_no_gap_or_overlap():
    bands = initial_bands()

    assert bands[0][0] == 0
    assert bands[-1][1] == TOP_PRICE
    for (_, end), (next_start, _) in zip(bands, bands[1:], strict=False):
        assert next_start == end + 1
    assert len(bands) == len(BAND_EDGES)


def test_starting_bands_are_built_from_the_given_edges():
    assert initial_bands((0, 100, 250), top=999) == [(0, 99), (100, 249), (250, 999)]


@pytest.mark.parametrize(
    ("band", "halves"), [((0, 99), [(0, 49), (50, 99)]), ((10, 11), [(10, 10), (11, 11)])]
)
def test_a_band_splits_into_two_halves_with_no_gap(band, halves):
    assert split_band(*band) == halves


@pytest.mark.parametrize(
    ("count", "pages"), [(0, 1), (1, 1), (30, 1), (31, 2), (60, 2), (61, 3), (150, 5), (400, 5)]
)
def test_the_page_count_follows_the_listing_count(count: int, pages: int):
    assert pages_for(count) == pages


# --- the full scrape ---


def test_every_listing_is_found_when_bands_must_be_split():
    # 200 listings between 100,000 and 109,999: one starting band holds them
    # all, so it must be cut until each piece fits on one page.
    prices = [100_000 + 50 * n for n in range(200)]
    site = FakeSite(_listings(prices))

    result = _scrape(site)

    assert {listing.id for listing in result.listings} == {f"id{n}" for n in range(200)}
    assert result.site_total == 200
    assert all(band.site_count <= 30 for band in result.bands)
    assert sum(band.site_count for band in result.bands) == 200


def test_listings_at_the_edges_of_bands_are_found_once():
    edges = [BAND_EDGES[3] - 1, BAND_EDGES[3], 0, TOP_PRICE]
    site = FakeSite(_listings(edges))

    result = _scrape(site)

    assert sorted(listing.id for listing in result.listings) == ["id0", "id1", "id2", "id3"]


def test_a_band_that_fits_on_one_page_is_read_with_one_request():
    site = FakeSite(_listings([150_000] * 3))

    result = _scrape(site)

    # One request for the plain search, one per starting band, no split, no page 2.
    assert result.requests == 1 + len(BAND_EDGES)
    assert result.requests == len(site.urls)
    assert not any("p=2" in url for url in site.urls)


def test_the_plain_search_is_read_first_for_the_total():
    site = FakeSite(_listings([150_000]))

    _scrape(site)

    assert site.urls[0] == BASE


def test_a_narrow_band_that_is_still_too_full_is_paged_instead_of_split():
    # 70 listings at one round price: no split can separate them.
    site = FakeSite(_listings([199_000] * 70))

    result = _scrape(site)

    assert len(result.listings) == 70
    full_band = next(band for band in result.bands if band.site_count == 70)
    assert full_band.pages_read == 3
    assert full_band.found == 70
    assert full_band.price_max - full_band.price_min < orchestrator.MIN_BAND_WIDTH


def test_a_band_reports_what_the_site_says_and_what_was_found():
    site = FakeSite(_listings([45_000, 46_000]))

    result = _scrape(site)

    assert BandResult(30_000, 59_999, 2, 2, 1) in result.bands


def test_a_band_counts_only_the_listings_really_found():
    site = FakeSite(_listings([45_000, 46_000]), unparsable=1)

    result = _scrape(site)

    assert BandResult(30_000, 59_999, 3, 2, 1) in result.bands


def test_a_band_one_listing_too_full_is_split():
    # 31 listings in the 100,000-109,999 starting band: one more than a page.
    site = FakeSite(_listings([100_000 + 300 * n for n in range(31)]))

    result = _scrape(site)

    assert len(result.listings) == 31
    assert all(band.site_count <= 30 for band in result.bands)
    assert all(band.pages_read == 1 for band in result.bands)


def test_requests_are_spaced_out():
    site = FakeSite(_listings([150_000]))
    sleeps: list[float] = []

    result = _scrape(site, sleeps)

    # A pause before every request but the first.
    assert sleeps == [orchestrator.RATE_LIMIT_SECONDS] * (result.requests - 1)


def test_robots_txt_is_checked_before_any_request():
    site = FakeSite(_listings([150_000]))

    with pytest.raises(PermissionError, match="robots.txt"):
        scrape_all_listings(BASE, fetch=site, sleep=lambda _: None, is_allowed=lambda _: False)

    assert site.urls == []


def test_a_page_without_a_total_stops_the_scrape():
    site = FakeSite(_listings([150_000]), hide_count=True)

    with pytest.raises(ScrapeLayoutError, match="how many listings"):
        _scrape(site)


def test_the_request_cap_stops_a_runaway_scrape(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(orchestrator, "MAX_REQUESTS", 5)
    site = FakeSite(_listings([150_000]))

    with pytest.raises(ScrapeLimitError, match="after 5 requests"):
        _scrape(site)

    assert len(site.urls) == 5


def test_the_request_cap_is_150():
    # A literal: a test that follows the constant would not notice it changing.
    assert MAX_REQUESTS == 150


def test_a_realistic_market_fits_well_under_the_cap():
    # About 780 listings spread like Toulon's (most between 60k and 500k).
    prices = (
        [20_000 + 1_000 * n for n in range(30)]
        + [60_000 + 600 * n for n in range(500)]
        + [360_000 + 1_500 * n for n in range(200)]
        + [1_000_000 + 40_000 * n for n in range(50)]
    )
    site = FakeSite(_listings(prices))

    result = _scrape(site)

    assert len(result.listings) == len(prices)
    assert result.requests < 100


# --- retries ---


class _FakeResponse:
    def __init__(self, status: int, text: str = "ok") -> None:
        self.status_code = status
        self.text = text

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            response = requests.Response()
            response.status_code = self.status_code
            raise requests.HTTPError(f"{self.status_code} error", response=response)


class _FakeSession:
    """Answers with the given outcomes in order: a status code or an exception."""

    def __init__(self, *outcomes: int | Exception) -> None:
        self.outcomes = list(outcomes)
        self.calls = 0

    def get(self, url: str, timeout: float) -> _FakeResponse:
        self.calls += 1
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return _FakeResponse(outcome)


def _fetch(session: _FakeSession, waits: list[float]) -> str:
    return fetch_with_retry(session, "https://x/", sleep=waits.append)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "first_failure",
    [requests.Timeout("read timed out"), requests.ConnectionError("reset"), 502, 503],
)
def test_a_passing_failure_is_retried(first_failure):
    session = _FakeSession(first_failure, 200)
    waits: list[float] = []

    assert _fetch(session, waits) == "ok"
    assert session.calls == 2
    assert waits == [scraper.RETRY_BACKOFF_SECONDS]


def test_the_wait_doubles_and_the_third_try_is_the_last():
    session = _FakeSession(requests.Timeout("1"), requests.Timeout("2"), requests.Timeout("3"))
    waits: list[float] = []

    with pytest.raises(requests.Timeout, match="3"):
        _fetch(session, waits)

    assert session.calls == 3
    assert waits == [2, 4]


def test_a_third_try_that_works_is_enough():
    session = _FakeSession(503, 503, 200)

    assert _fetch(session, []) == "ok"


@pytest.mark.parametrize("status", [404, 403])
def test_an_error_a_retry_cannot_fix_is_raised_at_once(status: int):
    session = _FakeSession(status, 200)
    waits: list[float] = []

    with pytest.raises(requests.HTTPError):
        _fetch(session, waits)

    assert session.calls == 1
    assert waits == []

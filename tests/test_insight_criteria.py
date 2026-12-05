"""Tests for the investment criteria and the insight filter (roadmap 5.1.1-5.1.3).

Test listings start from a real ParuVendu card (tests/fixtures/card_apartment.html,
parsed by the real parser) and go through the real diff (classify_listings), so
their columns and dtypes are the ones the pipeline will hand to the filter.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any, cast

import pandas as pd
import pytest
from bs4 import BeautifulSoup, Tag

from real_estate_pipeline.insights.criteria import (
    DEFAULT_CRITERIA,
    TOULON,
    InvestmentCriteria,
)
from real_estate_pipeline.insights.filter import (
    MATCH,
    NO_MATCH,
    REVIEW,
    listings_for_insight,
    screen_listings,
)
from real_estate_pipeline.paruvendu.cleaning import to_dataframe
from real_estate_pipeline.paruvendu.diff import classify_listings
from real_estate_pipeline.paruvendu.models import Listing
from real_estate_pipeline.paruvendu.parser import parse_listing_card

FIXTURES_DIR = Path(__file__).parent / "fixtures"
NOW = cast(pd.Timestamp, pd.Timestamp("2026-12-05T08:00:00Z"))


def _real_listing(filename: str) -> Listing:
    soup = BeautifulSoup((FIXTURES_DIR / filename).read_text(encoding="utf-8"), "html.parser")
    card = soup.find("div", class_="blocAnnonce")
    assert isinstance(card, Tag)
    listing = parse_listing_card(card)
    assert listing is not None
    return listing


REAL_APARTMENT = _real_listing("card_apartment.html")  # 5 rooms, 78 m2, Toulon (83)
REAL_HOUSE = _real_listing("card_maison.html")  # Maison, 4 rooms, 92 m2, Toulon (83)


def studio(listing_id: str, **changes: Any) -> Listing:
    """A Toulon studio of 25 m2 at 75,000 euros (exactly 3,000 EUR/m2), from the real card."""
    base = {
        "id": listing_id,
        "url": f"https://www.paruvendu.fr/immobilier/vente/appartement/{listing_id}",
        "rooms": 1,
        "chambres": None,
        "surface_m2": 25.0,
        "price": 75_000,
    }
    return dataclasses.replace(REAL_APARTMENT, **{**base, **changes})


def classified(new: list[Listing], existing: pd.DataFrame | None = None) -> pd.DataFrame:
    """Run the real diff on scraped listings against stored rows (none by default)."""
    if existing is None:
        existing = pd.DataFrame(columns=["id", "price", "last_seen_at"])
    return classify_listings(to_dataframe(new), existing, now=NOW)


def outcome(listing: Listing, criteria: InvestmentCriteria = DEFAULT_CRITERIA) -> tuple[str, str]:
    screened = screen_listings(classified([listing]), criteria)
    assert len(screened) == 1
    row = screened.iloc[0]
    return row["criteria_status"], row["criteria_reason"]


# --- criteria (5.1.1) ---


def test_default_criteria_are_a_studio_in_toulon_at_3000_per_m2():
    expected = InvestmentCriteria(
        property_type="Appartement", rooms=1, commune_code="83137", max_price_per_m2=3000
    )
    assert expected == DEFAULT_CRITERIA
    assert TOULON == "83137"


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"property_type": "Studio"}, "Unknown property type"),
        ({"rooms": 0}, "rooms must be at least 1"),
        ({"commune_code": "83999"}, "Unknown commune code"),
        ({"commune_code": "Toulon"}, "Unknown commune code"),
        ({"max_price_per_m2": 0}, "max_price_per_m2 must be positive"),
        ({"max_price_per_m2": -3000}, "max_price_per_m2 must be positive"),
    ],
)
def test_impossible_criteria_are_refused(changes, message):
    with pytest.raises(ValueError, match=message):
        dataclasses.replace(DEFAULT_CRITERIA, **changes)


def test_criteria_cannot_be_changed_by_accident():
    with pytest.raises(dataclasses.FrozenInstanceError):
        DEFAULT_CRITERIA.rooms = 2  # type: ignore[misc]


# --- screening one listing (5.1.2, boundary cases of 5.1.3) ---


def test_studio_exactly_at_the_ceiling_matches():
    assert outcome(studio("A")) == (MATCH, "meets every criterion")


def test_studio_one_euro_above_the_ceiling_does_not_match():
    status, reason = outcome(studio("A", price=75_001))
    assert status == NO_MATCH
    assert "above 3,000" in reason


def test_cheap_studio_matches():
    assert outcome(studio("A", price=50_000))[0] == MATCH


def test_studio_outside_toulon_does_not_match():
    status, reason = outcome(studio("A", location="La Seyne-sur-Mer (83)"))
    assert status == NO_MATCH
    assert "La Seyne-sur-Mer (83)" in reason


@pytest.mark.parametrize("location", [None, "Immeuble 466 m 2 Toulon (83)", "Toulon (13)"])
def test_unreadable_or_foreign_location_does_not_match(location):
    assert outcome(studio("A", location=location))[0] == NO_MATCH


def test_location_spelling_does_not_matter():
    assert outcome(studio("A", location="TOULON (83)"))[0] == MATCH


def test_two_rooms_do_not_match():
    status, reason = outcome(studio("A", rooms=2))
    assert status == NO_MATCH
    assert "2 rooms, not 1" in reason


def test_a_one_room_house_does_not_match():
    status, reason = outcome(studio("A", property_type="Maison"))
    assert status == NO_MATCH
    assert "'Maison'" in reason


@pytest.mark.parametrize("surface", [None, 0.0])
def test_matching_studio_with_no_surface_goes_to_review(surface):
    status, reason = outcome(studio("A", surface_m2=surface))
    assert status == REVIEW
    assert "no surface" in reason


def test_apartment_with_no_room_count_goes_to_review():
    status, reason = outcome(studio("A", rooms=None))
    assert status == REVIEW
    assert "no room count" in reason


def test_a_known_failure_wins_over_an_unknown():
    # Two rooms and no surface: the room count already rules it out.
    status, reason = outcome(studio("A", rooms=2, surface_m2=None))
    assert status == NO_MATCH
    assert "2 rooms" in reason


def test_every_failure_is_named():
    status, reason = outcome(studio("A", rooms=3, price=150_000, location="Hyères (83)"))
    assert status == NO_MATCH
    assert "3 rooms" in reason
    assert "Hyères" in reason
    assert "6,000 EUR/m2" in reason


def test_real_cards_do_not_match():
    # The real fixtures are a 5-room apartment and a house, both in Toulon.
    assert outcome(REAL_APARTMENT)[0] == NO_MATCH
    assert outcome(REAL_HOUSE)[0] == NO_MATCH


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"rooms": 2}, MATCH),  # a two-room search accepts a two-room flat
        ({"rooms": 3}, NO_MATCH),  # a three-room search rejects a two-room flat
        ({"max_price_per_m2": 2999}, NO_MATCH),  # a lower ceiling rejects 3,000
        ({"commune_code": "83126"}, NO_MATCH),  # a La Seyne search rejects Toulon
        ({"property_type": "Maison"}, NO_MATCH),  # a house search rejects a flat
    ],
)
def test_other_criteria_are_applied(changes, expected):
    criteria = dataclasses.replace(DEFAULT_CRITERIA, **changes)
    listing = studio("A", rooms=2) if "rooms" in changes else studio("A")
    assert outcome(listing, criteria)[0] == expected


# --- screening a diff (5.1.2) ---


def test_only_new_and_modified_listings_are_screened():
    stored = pd.DataFrame(
        {
            "id": ["UNCHANGED", "MODIFIED", "GONE"],
            "price": [60_000, 90_000, 60_000],
            "last_seen_at": [NOW - pd.Timedelta(days=1)] * 2 + [NOW - pd.Timedelta(days=3)],
        }
    )
    scraped = [studio("NEW"), studio("UNCHANGED", price=60_000), studio("MODIFIED", price=70_000)]
    result = classified(scraped, stored)
    assert set(result["diff_status"]) == {"new", "unchanged", "modified", "delisted"}

    screened = screen_listings(result)

    assert list(screened["id"]) == ["NEW", "MODIFIED"]
    assert list(screened["criteria_status"]) == [MATCH, MATCH]


def test_a_price_drop_can_turn_a_listing_into_a_match():
    stored = pd.DataFrame(
        {"id": ["A"], "price": [90_000], "last_seen_at": [NOW - pd.Timedelta(days=1)]}
    )
    screened = screen_listings(classified([studio("A", price=74_000)], stored))
    assert screened.iloc[0]["diff_status"] == "modified"
    assert screened.iloc[0]["criteria_status"] == MATCH


def test_columns_and_order_are_kept():
    result = classified([studio("B", rooms=2), studio("A"), studio("C", surface_m2=None)])
    screened = screen_listings(result)
    assert list(screened["id"]) == ["B", "A", "C"]
    assert list(screened["criteria_status"]) == [NO_MATCH, MATCH, REVIEW]
    assert set(result.columns) | {"criteria_status", "criteria_reason"} == set(screened.columns)


def test_nothing_new_gives_an_empty_result():
    stored = pd.DataFrame(
        {"id": ["A"], "price": [75_000], "last_seen_at": [NOW - pd.Timedelta(days=1)]}
    )
    screened = screen_listings(classified([studio("A")], stored))
    assert screened.empty
    assert {"criteria_status", "criteria_reason"} <= set(screened.columns)


def test_a_missing_column_is_refused():
    result = classified([studio("A")]).drop(columns=["surface_m2"])
    with pytest.raises(ValueError, match="surface_m2"):
        screen_listings(result)


def test_only_matches_go_to_the_ai_step():
    screened = screen_listings(
        classified([studio("A"), studio("B", rooms=2), studio("C", surface_m2=None)])
    )
    assert list(listings_for_insight(screened)["id"]) == ["A"]

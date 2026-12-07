"""Which listings deserve an AI insight (roadmap task 5.1.2).

The filter runs after the diff (`paruvendu.diff.classify_listings`) and looks
only at listings it tagged "new" or "modified", never at the whole stored set:
re-screening everything on every run would pay again for listings that have not
changed. That ordering, plus the criteria, is the project's main cost control.

Each screened listing gets one of three outcomes:

- "match": every criterion is met. It goes on to the AI step.
- "review": nothing seen contradicts the criteria, but one of them cannot be
  checked (no surface, so no price per m2; or no room count). It does not go
  to the AI step, and is kept so it can be shown to the owner, so a possible
  opportunity is never silently dropped.
- "no_match": at least one criterion is known to fail.

A reason in plain words goes with each outcome, so a surprising result can be
explained without re-running anything. Pure pandas: no database access.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import pandas as pd

from real_estate_pipeline.analysis.listings import commune_code_from_location
from real_estate_pipeline.insights.criteria import DEFAULT_CRITERIA, InvestmentCriteria

MATCH = "match"
REVIEW = "review"
NO_MATCH = "no_match"

# The diff outcomes worth screening. "unchanged" listings were screened when
# they were new; "delisted" ones are gone.
SCREENED_DIFF_STATUSES = ("new", "modified")

_REQUIRED_COLUMNS = (
    "id",
    "diff_status",
    "property_type",
    "rooms",
    "surface_m2",
    "price",
    "location",
)


def _is_missing(value: Any) -> bool:
    return value is None or bool(pd.isna(value))


def screen_listing(row: Mapping[str, Any], criteria: InvestmentCriteria) -> tuple[str, str]:
    """The outcome and the reason for one listing (see the module docstring).

    `row` holds one listing's values by column name (a dict or a pandas row).
    """
    failed: list[str] = []
    unknown: list[str] = []

    if row["property_type"] != criteria.property_type:
        failed.append(f"type is {row['property_type']!r}, not {criteria.property_type!r}")

    location = row["location"]
    commune = None if _is_missing(location) else commune_code_from_location(location)
    if commune != criteria.commune_code:
        failed.append(f"location {row['location']!r} is not commune {criteria.commune_code}")

    rooms = row["rooms"]
    if _is_missing(rooms):
        unknown.append("no room count")
    elif int(rooms) != criteria.rooms:
        failed.append(f"{int(rooms)} rooms, not {criteria.rooms}")

    surface = row["surface_m2"]
    if _is_missing(surface) or float(surface) <= 0:
        unknown.append("no surface, so no price per m2")
    else:
        price_per_m2 = float(row["price"]) / float(surface)
        if price_per_m2 > criteria.max_price_per_m2:
            failed.append(f"{price_per_m2:,.0f} EUR/m2 is above {criteria.max_price_per_m2:,.0f}")

    if failed:
        return NO_MATCH, "; ".join(failed)
    if unknown:
        return REVIEW, "cannot check: " + "; ".join(unknown)
    return MATCH, "meets every criterion"


def screen_listings(
    classified: pd.DataFrame,
    criteria: InvestmentCriteria = DEFAULT_CRITERIA,
) -> pd.DataFrame:
    """Screen the new and modified listings of a diff against the criteria.

    `classified` is what `classify_listings` returns. Only its "new" and
    "modified" rows are kept; each gets a `criteria_status` (MATCH, REVIEW or
    NO_MATCH) and a `criteria_reason`. Every original column is kept, and the
    order of the rows is unchanged.

    Raises:
        ValueError: a column the screening needs is missing.
    """
    missing = [column for column in _REQUIRED_COLUMNS if column not in classified.columns]
    if missing:
        raise ValueError(f"screen_listings: missing column(s) {missing}")

    screened = classified.loc[classified["diff_status"].isin(SCREENED_DIFF_STATUSES)].copy()
    outcomes = [screen_listing(row, criteria) for row in screened.to_dict(orient="records")]
    screened["criteria_status"] = pd.Series(
        [status for status, _ in outcomes], index=screened.index, dtype="object"
    )
    screened["criteria_reason"] = pd.Series(
        [reason for _, reason in outcomes], index=screened.index, dtype="object"
    )
    return screened


def listings_for_insight(screened: pd.DataFrame) -> pd.DataFrame:
    """The screened listings that go on to the AI step: the matches only."""
    return screened.loc[screened["criteria_status"] == MATCH]

"""Louis's investment criteria (roadmap task 5.1.1).

The criteria decide which listings are worth an AI insight, so they are what
keeps the cost of the Anthropic calls bounded. They change rarely, so they live
here as code, not in a settings table or a screen: editing them is editing this
file.

Today: a studio (an apartment with exactly one room), in Toulon, at no more than
3,000 euros per m2. A listing at exactly the ceiling matches.

**No "Toulon Centre" filter (decided by Louis on 5 Dec 2026).** Listing cards
give only the commune ("Toulon (83)"). The descriptions name a real Toulon area
in only about one listing in three (77 of the 259 stored on 5 Dec 2026), which
is too few to filter on without silently losing most of the candidates. So the
whole of Toulon is kept, and the area is extracted later by the AI step (5.3),
mapped onto Louis's fixed list of neighbourhoods, for information and for
filtering in Notion.
"""

from __future__ import annotations

from dataclasses import dataclass

from real_estate_pipeline.analysis.listings import COMMUNE_NAMES, PROPERTY_TYPE_SEGMENTS

TOULON = "83137"


@dataclass(frozen=True)
class InvestmentCriteria:
    """What a listing must be to deserve an AI insight.

    property_type is ParuVendu's own label ("Appartement"); rooms is the exact
    number of rooms (1 for a studio); commune_code is one of the twelve
    communes; max_price_per_m2 is the ceiling in euros, included.

    Impossible values are refused when the criteria are created, so a typo in
    this file stops the run loudly instead of quietly matching nothing.
    """

    property_type: str
    rooms: int
    commune_code: str
    max_price_per_m2: float

    def __post_init__(self) -> None:
        if self.property_type not in PROPERTY_TYPE_SEGMENTS:
            raise ValueError(
                f"Unknown property type {self.property_type!r}. "
                f"Known: {sorted(PROPERTY_TYPE_SEGMENTS)}"
            )
        if self.rooms < 1:
            raise ValueError(f"rooms must be at least 1, got {self.rooms}")
        if self.commune_code not in COMMUNE_NAMES:
            raise ValueError(
                f"Unknown commune code {self.commune_code!r}. Known: {sorted(COMMUNE_NAMES)}"
            )
        if not self.max_price_per_m2 > 0:
            raise ValueError(f"max_price_per_m2 must be positive, got {self.max_price_per_m2}")


STUDIO_IN_TOULON = InvestmentCriteria(
    property_type="Appartement",
    rooms=1,
    commune_code=TOULON,
    max_price_per_m2=3000,
)

# The criteria the pipeline uses. Change this line (or the values above) when
# the search changes.
DEFAULT_CRITERIA = STUDIO_IN_TOULON

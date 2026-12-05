"""Similar past sales for a matched listing (roadmap tasks 5.2.1 and 5.2.2).

The AI insight must rest on real sales, not on general knowledge, so each
listing that passed the criteria filter (filter.py) gets the sold prices of
similar homes, and a short text block that hands them to the model.

**Similar means: same commune and type, a surface within 10 m2 of the
listing's, over the latest 12 months of data** (Louis approved, 5 Dec 2026).
Size matters because small flats sell for more per m2: in Toulon in 2025 the
median studio (1 room) sold for about 3,190 EUR/m2 against 2,690 for all
apartments, so comparing a studio with every apartment would make it look
overpriced. The room count cannot be used instead: it is empty for about 73%
of sales, while a surface band gives nearly the same price (a 15-40 m2 band:
3,134 EUR/m2 over 564 sales in 2025, against 3,209 over 187 one-room sales).

Which sales count at all (resales only, a real price, a built surface) is
decided by `analysis.market.fetch_market_sales`, and the window ends on the
latest sale in the table, exactly as on the dashboard, so the two never
disagree. The window is never widened: a thin sample keeps its few sales and
says so (`low_sample`).

The figures (count, median, range, gap) are computed here, not by the model:
they are plain arithmetic, and the model only receives them. The sold data has
no address, so the sales cover the whole commune, never the neighbourhood, and
the text block says so.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

import pandas as pd
from sqlalchemy.engine import Engine

from real_estate_pipeline.analysis.comparison import gap_percent
from real_estate_pipeline.analysis.listings import (
    COMMUNE_NAMES,
    PROPERTY_TYPE_SEGMENTS,
    commune_code_from_location,
)
from real_estate_pipeline.analysis.market import (
    DEFAULT_MIN_SAMPLE,
    ComparableStats,
    _window_start,
    fetch_market_sales,
    latest_sale_date,
    summarize_comparables,
)

SURFACE_TOLERANCE_M2 = 10.0  # a 25 m2 listing is compared with sales of 15 to 35 m2
WINDOW_MONTHS = 12
EXAMPLE_COUNT = 10  # individual sales shown to the model, closest in size first
MIN_SAMPLE = DEFAULT_MIN_SAMPLE  # below this many sales the sample is flagged as small


@dataclass(frozen=True)
class ComparableSale:
    """One past sale shown to the model as an example."""

    id_mutation: int
    date: date
    surface_m2: float
    price: float
    price_per_m2: float


@dataclass(frozen=True)
class ComparableContext:
    """The similar sales of one listing, with the figures computed from them.

    `stats` holds the count, median and quartiles (euros per m2) of every sale
    in the band and the window; `gap_pct` is how far the listing's price per m2
    is from that median, in percent (negative = below), None without a median.
    `examples` are at most EXAMPLE_COUNT of those sales, closest in surface.
    """

    listing_id: str
    listing_surface_m2: float
    listing_price: float
    listing_price_per_m2: float
    surface_min_m2: float
    surface_max_m2: float
    stats: ComparableStats
    gap_pct: float | None
    examples: tuple[ComparableSale, ...]


def _number(value: Any) -> float | None:
    if value is None or pd.isna(value):
        return None
    return float(value)


def _sale_date(value: Any) -> date:
    """A sale's date as a plain date (the frame holds pandas timestamps; never missing)."""
    timestamp = pd.Timestamp(value)
    if not isinstance(timestamp, pd.Timestamp):  # NaT
        raise ValueError("A comparable sale has no date")
    return timestamp.date()


def listing_key(listing: Mapping[str, Any]) -> tuple[str, str]:
    """The commune code and segment of a listing, to know which sales to fetch.

    Raises:
        ValueError: the location is not one of the twelve communes, or the
            property type has no sold-price segment.
    """
    location = listing.get("location")
    commune = commune_code_from_location(location) if isinstance(location, str) else None
    if commune is None:
        raise ValueError(f"Listing {listing.get('id')}: no known commune in {location!r}")
    segment = PROPERTY_TYPE_SEGMENTS.get(str(listing.get("property_type")))
    if segment is None:
        raise ValueError(
            f"Listing {listing.get('id')}: type {listing.get('property_type')!r} has no "
            "sold-price segment"
        )
    return commune, segment


def sales_in_band(sales: pd.DataFrame, surface: float, tolerance: float) -> pd.DataFrame:
    """The sales whose built surface is within `tolerance` m2 of `surface`, both ends included."""
    lower, upper = surface - tolerance, surface + tolerance
    return sales.loc[sales["surface_bati"].between(lower, upper, inclusive="both")]


def closest_examples(band: pd.DataFrame, surface: float, count: int) -> tuple[ComparableSale, ...]:
    """At most `count` sales, closest in surface first, then the most recent, then by id."""
    ordered = band.assign(_distance=(band["surface_bati"] - surface).abs()).sort_values(
        ["_distance", "date", "id_mutation"], ascending=[True, False, True]
    )
    return tuple(
        ComparableSale(
            id_mutation=int(row["id_mutation"]),
            date=_sale_date(row["date"]),
            surface_m2=float(row["surface_bati"]),
            price=float(row["price"]),
            price_per_m2=float(row["price_per_m2"]),
        )
        for row in ordered.head(count).to_dict(orient="records")
    )


def build_context(
    listing: Mapping[str, Any],
    sales: pd.DataFrame,
    window_start: date,
    window_end: date,
    tolerance: float = SURFACE_TOLERANCE_M2,
    example_count: int = EXAMPLE_COUNT,
    min_sample: int = MIN_SAMPLE,
) -> ComparableContext:
    """The comparable context of one listing (pure, no database).

    `sales` is what `fetch_market_sales` returns for the listing's commune and
    segment, already limited to the window; `listing` holds the listing's
    columns (id, property_type, location, surface_m2, price), as a row of the
    criteria filter does.

    Raises:
        ValueError: no surface or a surface of zero or less, no price or a price
            of zero or less (only matched listings, which have both, should get
            here), or an unknown commune or type.
    """
    commune, segment = listing_key(listing)
    surface = _number(listing.get("surface_m2"))
    price = _number(listing.get("price"))
    if surface is None or surface <= 0:
        raise ValueError(f"Listing {listing.get('id')}: needs a surface above 0 m2")
    if price is None or price <= 0:
        raise ValueError(f"Listing {listing.get('id')}: needs a price above 0 euros")

    band = sales_in_band(sales, surface, tolerance)
    stats = summarize_comparables(band, commune, segment, window_start, window_end, min_sample)
    price_per_m2 = price / surface
    return ComparableContext(
        listing_id=str(listing.get("id")),
        listing_surface_m2=surface,
        listing_price=price,
        listing_price_per_m2=price_per_m2,
        surface_min_m2=surface - tolerance,
        surface_max_m2=surface + tolerance,
        stats=stats,
        gap_pct=gap_percent(price_per_m2, stats.median_price_per_m2),
        examples=closest_examples(band, surface, example_count),
    )


def comparable_contexts(
    engine: Engine,
    listings: pd.DataFrame,
    as_of: date | None = None,
    window_months: int = WINDOW_MONTHS,
) -> list[ComparableContext]:
    """The comparable context of every listing in `listings` (reads only).

    The window is `window_months` calendar months ending on `as_of`, which
    defaults to the latest sale in the table (the dashboard's rule). Sales are
    fetched once per commune and type, not once per listing.
    """
    window_end = as_of if as_of is not None else latest_sale_date(engine)
    window_start = _window_start(window_end, window_months)
    rows = listings.to_dict(orient="records")
    fetched: dict[tuple[str, str], pd.DataFrame] = {}
    contexts = []
    for row in rows:
        key = listing_key(row)
        if key not in fetched:
            fetched[key] = fetch_market_sales(engine, *key, window_start, window_end)
        contexts.append(build_context(row, fetched[key], window_start, window_end))
    return contexts


def _euros(value: float) -> str:
    return f"{value:,.0f} EUR"


def _per_m2(value: float | None) -> str:
    return "n/a" if value is None else f"{value:,.0f} EUR/m2"


def format_context(context: ComparableContext) -> str:
    """The comparable sales as a plain-text block for the model's prompt.

    It states the sample size and the period up front, flags a small sample,
    and says that the sales cover the whole commune, so the model can qualify
    its own confidence instead of treating a few sales as a firm market price.
    """
    stats = context.stats
    commune = COMMUNE_NAMES[stats.commune_code]
    lines = [
        "COMPARABLE SALES (official DVF records of past sales)",
        f"Listing: {context.listing_surface_m2:g} m2 for {_euros(context.listing_price)}"
        f" = {_per_m2(context.listing_price_per_m2)}.",
        f"Compared with: {stats.segment} resales in {commune} of"
        f" {context.surface_min_m2:g} to {context.surface_max_m2:g} m2,"
        f" sold from {stats.window_start.isoformat()} to {stats.window_end.isoformat()}.",
        "Location: these sales cover the whole commune. The records have no address,"
        " so they say nothing about the listing's neighbourhood.",
        f"Sample size: {stats.sale_count} sales.",
    ]
    if stats.sale_count == 0:
        lines.append("No comparable sale: the price cannot be judged against sales.")
        return "\n".join(lines)
    if stats.low_sample:
        lines.append(
            f"Warning: small sample (under {MIN_SAMPLE} sales). Treat these figures as"
            " indicative only."
        )
    lines += [
        f"Median price: {_per_m2(stats.median_price_per_m2)}.",
        f"Usual range (middle half of sales): {_per_m2(stats.q25_price_per_m2)}"
        f" to {_per_m2(stats.q75_price_per_m2)}.",
    ]
    if context.gap_pct is not None:
        lines.append(f"Listing vs median: {context.gap_pct:+.1f}%.")
    lines.append(f"Examples ({len(context.examples)} sales closest in size):")
    lines += [
        f"- {sale.date.isoformat()}: {sale.surface_m2:g} m2, {_euros(sale.price)},"
        f" {_per_m2(sale.price_per_m2)}"
        for sale in context.examples
    ]
    return "\n".join(lines)

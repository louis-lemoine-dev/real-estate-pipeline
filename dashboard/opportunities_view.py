"""Pure helpers for the Opportunities page: texts, the summary line and the listings table.

They follow the approved Claude Design screen (project/Opportunities.dc.html on the
canvas "Toulon Market Dashboard") and only lay out what `rank_listings` returns.
The gap is shown in a neutral grey pill, never red or green: it is information,
not a verdict.
"""

from __future__ import annotations

from html import escape

import pandas as pd
from formatting import percent, window_period
from i18n import segment_plural
from sold_view import TOULON
from theme import NAVY, TERRACOTTA
from ui import gap_pill_html

from real_estate_pipeline.analysis.listings import COMMUNE_NAMES, LOCAL_TIMEZONE
from real_estate_pipeline.analysis.opportunities import RankedListings

ORDER_LABELS = {
    "gap": "Furthest below the sold median",
    "price_per_m2": "Price per m², low to high",
    "newest": "Newest first",
}
SUBTITLE = (
    "Live listings ordered by how far their price per m² is below the sold median for "
    "their commune and type."
)
BANNER = (
    '**"Live" does not mean "still for sale".** Only about 140 Toulon results are reachable '
    "and the list shifts between runs. A low price per m² can also reflect condition, floor "
    "or view, which the data does not know."
)
HOW_TITLE = "How the order works"
LATER_TITLE = "Later"
LATER_TEXT = (
    "An AI score per listing is planned for a later phase and would appear as an extra "
    "column here. It is not part of this version."
)
# ParuVendu's labels, in English for the "Listing" column.
TYPE_LABELS = {"Appartement": "Apartment", "Maison": "House", "Villa": "Villa"}
_HEADERS = [
    ("#", ""),
    ("Listing", ""),
    ("Surface", "tm-num"),
    ("Rooms", "tm-num"),
    ("Price", "tm-num"),
    ("€/m²", "tm-num"),
    ("Vs sold median", ""),
    ("Price drops", ""),
    ("First seen", ""),
]


def commune_options(listings: pd.DataFrame) -> list[str]:
    """The communes that have live listings, Toulon first, then by name.

    Toulon alone when there is no listing at all, so the page still has a choice."""
    codes = {code for code in listings["commune_code"].dropna() if code in COMMUNE_NAMES}
    others = sorted(codes - {TOULON}, key=COMMUNE_NAMES.__getitem__)
    return [TOULON, *others] if TOULON in codes or not others else others


def how_text(result: RankedListings) -> str:
    """ "How the order works", with the real window and the size caveat."""
    period = window_period(result.sold.window_start, result.sold.window_end)
    return (
        "A plain rule: each listing's price per m² against the sold median of its commune and "
        f"type over {period}. The gap is information, not a verdict, so it carries no red or "
        "green. The sold median covers all sizes: small flats usually sell for more per m², so "
        "a size range narrows the listings, not the median."
    )


def range_text(surface_min: float | None, surface_max: float | None) -> str | None:
    """ "25–90 m²", "from 25 m²", "up to 90 m²"; None without a range."""
    if surface_min is not None and surface_max is not None:
        return f"{surface_min:g}–{surface_max:g} m²"
    if surface_min is not None:
        return f"from {surface_min:g} m²"
    if surface_max is not None:
        return f"up to {surface_max:g} m²"
    return None


def place(result: RankedListings) -> str:
    """ "Toulon apartments"."""
    return f"{COMMUNE_NAMES[result.commune_code]} {segment_plural(result.segment)}"


def summary_html(result: RankedListings, surface_range: str | None) -> str:
    """The line above the table: what is ranked, what is not, and what it is compared with."""
    left = f"<b>{result.ranked_count}</b> {escape(place(result))} with a surface"
    if surface_range:
        left += f", {escape(surface_range)}"
    extras = []
    if result.without_surface:
        verb = "is" if result.without_surface == 1 else "are"
        extras.append(f"{result.without_surface} without a surface {verb} not ranked")
    if result.outside_range:
        extras.append(f"{result.outside_range} outside {escape(surface_range or '')}")
    if extras:
        left += f' · <span class="tm-muted" style="font-size:14px">{" · ".join(extras)}</span>'
    sold = result.sold
    period = window_period(sold.window_start, sold.window_end)
    if sold.median_price_per_m2 is None:
        right = (
            f"No sold median for {escape(place(result))} in {period}, so listings are ordered "
            "by price per m²."
        )
    else:
        sales = "1 sale" if sold.sale_count == 1 else f"{sold.sale_count:,} sales"
        right = (
            f'Compared with: sold median <b style="color:{NAVY}">'
            f"{sold.median_price_per_m2:,.0f} €/m²</b>, {escape(place(result))}, {period} "
            f"({sales})"
        )
        if sold.low_sample:
            right += ' <span class="tm-chip">Low sample</span>'
    return (
        '<div style="display:flex;justify-content:space-between;align-items:center;gap:16px;'
        f'flex-wrap:wrap;font-size:14px"><div>{left}</div>'
        f'<div class="tm-muted" style="font-size:14px">{right}</div></div>'
    )


def listing_label(property_type: str, commune_code: str) -> str:
    """ "Apartment, Toulon"."""
    kind = TYPE_LABELS.get(property_type, property_type)
    return f"{kind}, {COMMUNE_NAMES[commune_code]}"


def surface_text(surface: float) -> str:
    """48.0 -> "48 m²", 47.5 -> "47.5 m²"."""
    return f"{surface:,.1f}".removesuffix(".0") + " m²"


def drops_text(count: int) -> str:
    return "none" if count == 0 else "1 drop" if count == 1 else f"{count} drops"


def first_seen_text(moment: pd.Timestamp, latest_year: int) -> str:
    """ "20 Nov" in Paris time; the year is added when it is not the current data year."""
    local = moment.tz_convert(LOCAL_TIMEZONE)
    text = f"{local.day} {local:%b}"
    return text if local.year == latest_year else f"{text} {local.year}"


def table_html(result: RankedListings) -> str:
    """The listings table, as in the design; it scrolls inside its panel when long."""
    rows = result.rows
    latest_year = (
        int(rows["first_seen_at"].max().tz_convert(LOCAL_TIMEZONE).year) if len(rows) else 0
    )
    head = "".join(
        f'<th scope="col" class="{cls}">{name}</th>' if cls else f'<th scope="col">{name}</th>'
        for name, cls in _HEADERS
    )
    body = []
    for row in rows.to_dict("records"):
        rooms = row["rooms"]
        gap = row["gap_pct"]
        gap_cell = (
            gap_pill_html(percent(float(gap)))
            if gap is not None and not pd.isna(gap)
            else '<span class="tm-muted">—</span>'
        )
        label = escape(listing_label(row["property_type"], result.commune_code))
        body.append(
            f'<tr><td class="tm-muted">{row["rank"]}</td>'
            f'<td><a href="{escape(row["url"])}" target="_blank" rel="noopener noreferrer">'
            f"{label}</a></td>"
            f'<td class="tm-num">{surface_text(float(row["surface_m2"]))}</td>'
            f'<td class="tm-num">{"—" if pd.isna(rooms) else int(rooms)}</td>'
            f'<td class="tm-num">{int(row["price"]):,} €</td>'
            f'<td class="tm-num" style="color:{TERRACOTTA};font-weight:600">'
            f"{float(row['price_per_m2']):,.0f}</td>"
            f"<td>{gap_cell}</td>"
            f'<td class="tm-muted">{drops_text(int(row["price_drops"]))}</td>'
            f'<td class="tm-muted">{first_seen_text(row["first_seen_at"], latest_year)}</td></tr>'
        )
    return (
        '<div class="tm-table-scroll tm-table-tall"><table class="tm-table tm-table-roomy">'
        f"<thead><tr>{head}</tr></thead><tbody>{''.join(body)}</tbody></table></div>"
    )


def footer_text(result: RankedListings) -> str:
    """ "Showing 102 of 102 · each listing links to its ParuVendu page"."""
    return (
        f"Showing {result.ranked_count} of {result.ranked_count} · each listing links to its "
        "ParuVendu page"
    )


def empty_text(result: RankedListings, surface_range: str | None) -> str:
    """What the table panel says when nothing is ranked."""
    if result.live_count == 0:
        commune = COMMUNE_NAMES[result.commune_code]
        return f"No live {segment_plural(result.segment)} listed in {commune} yet."
    if surface_range and result.outside_range:
        return f"No {place(result)} with a surface {surface_range}."
    return f"No {place(result)} with a surface, so none can be ranked."

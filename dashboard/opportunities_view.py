"""Pure helpers for the Opportunities page: texts, the summary line and the listings table.

They follow the approved Claude Design screen (project/Opportunities.dc.html on the
canvas "Toulon Market Dashboard") and only lay out what `rank_listings` returns.
The gap is shown in a neutral grey pill, never red or green: it is information,
not a verdict.
"""

from __future__ import annotations

from html import escape

import pandas as pd
from formatting import day, euros, month_short, number, percent, window_period
from i18n import UNIT_M2, count_noun, is_french, located, segment_plural, t, t_count
from i18n import place as place_words
from sold_view import TOULON
from theme import NAVY, TERRACOTTA
from ui import gap_pill_html

from real_estate_pipeline.analysis.listings import COMMUNE_NAMES, LOCAL_TIMEZONE
from real_estate_pipeline.analysis.opportunities import RankedListings

ORDERS = ("gap", "price_per_m2", "newest")
# ParuVendu's labels, in English for the "Listing" column (French keeps the source's).
TYPE_LABELS = {"Appartement": "Apartment", "Maison": "House", "Villa": "Villa"}
_HEADERS = [
    ("#", ""),
    ("opp.col.listing", ""),
    ("opp.col.surface", "tm-num"),
    ("asking.rooms", "tm-num"),
    ("opp.col.price", "tm-num"),
    ("€/m²", "tm-num"),
    ("opp.col.gap", ""),
    ("asking.drops.title", ""),
    ("opp.col.first_seen", ""),
]


def order_label(order: str) -> str:
    """ "Furthest below the sold median" / "Le plus sous la médiane des ventes"."""
    return t(f"opp.order.{order}")


def subtitle() -> str:
    return t("opp.subtitle")


def banner() -> str:
    return t("opp.banner")


def how_title() -> str:
    return t("opp.how.title")


def later_title() -> str:
    return t("opp.later.title")


def later_text() -> str:
    return t("opp.later")


def bad_range_text(low: float, high: float) -> str:
    """When "Surface from" is above "to"."""
    return t("opp.bad_range", low=f"{low:g}", high=f"{high:g}")


def commune_options(listings: pd.DataFrame) -> list[str]:
    """The communes that have live listings, Toulon first, then by name.

    Toulon alone when there is no listing at all, so the page still has a choice."""
    codes = {code for code in listings["commune_code"].dropna() if code in COMMUNE_NAMES}
    others = sorted(codes - {TOULON}, key=COMMUNE_NAMES.__getitem__)
    return [TOULON, *others] if TOULON in codes or not others else others


def how_text(result: RankedListings) -> str:
    """ "How the order works", with the real window and the size caveat."""
    period = window_period(result.sold.window_start, result.sold.window_end)
    return t("opp.how", period=period)


def range_text(surface_min: float | None, surface_max: float | None) -> str | None:
    """ "25–90 m²", "from 25 m²", "up to 90 m²"; None without a range."""
    if surface_min is not None and surface_max is not None:
        return f"{surface_min:g}–{surface_max:g}{UNIT_M2}"
    if surface_min is not None:
        return t("opp.range.from", low=f"{surface_min:g}")
    if surface_max is not None:
        return t("opp.range.to", high=f"{surface_max:g}")
    return None


def place(result: RankedListings) -> str:
    """ "Toulon apartments" / "appartements à Toulon"."""
    return place_words(COMMUNE_NAMES[result.commune_code], result.segment)


def summary_html(result: RankedListings, surface_range: str | None) -> str:
    """The line above the table: what is ranked, what is not, and what it is compared with."""
    left = t(
        "opp.summary.ranked",
        count=f"<b>{number(result.ranked_count)}</b>",
        place=escape(place(result)),
    )
    if surface_range:
        left += f", {escape(surface_range)}"
    extras = []
    if result.without_surface:
        extras.append(
            t_count(
                "opp.summary.no_surface",
                result.without_surface,
                count=number(result.without_surface),
            )
        )
    if result.outside_range:
        extras.append(
            t(
                "opp.summary.outside",
                count=number(result.outside_range),
                range=escape(surface_range or ""),
            )
        )
    if extras:
        left += f' · <span class="tm-muted" style="font-size:14px">{" · ".join(extras)}</span>'
    sold = result.sold
    period = window_period(sold.window_start, sold.window_end)
    if sold.median_price_per_m2 is None:
        right = t("opp.summary.no_median", place=escape(place(result)), period=period)
    else:
        median = f'<b style="color:{NAVY}">{number(sold.median_price_per_m2)} €/m²</b>'
        right = t(
            "opp.summary.compared",
            median=median,
            place=escape(place(result)),
            period=period,
            sales=count_noun(sold.sale_count, "sale", number(sold.sale_count)),
        )
        if sold.low_sample:
            right += f' <span class="tm-chip">{escape(t("common.low_sample"))}</span>'
    return (
        '<div style="display:flex;justify-content:space-between;align-items:center;gap:16px;'
        f'flex-wrap:wrap;font-size:14px"><div>{left}</div>'
        f'<div class="tm-muted" style="font-size:14px">{right}</div></div>'
    )


def listing_label(property_type: str, commune_code: str) -> str:
    """ "Apartment, Toulon"."""
    kind = property_type if is_french() else TYPE_LABELS.get(property_type, property_type)
    return f"{kind}, {COMMUNE_NAMES[commune_code]}"


def surface_text(surface: float) -> str:
    """48.0 -> "48 m²", 47.5 -> "47.5 m²" / "47,5 m²"."""
    text = number(surface, 1)
    return text.removesuffix(",0" if is_french() else ".0") + UNIT_M2


def drops_text(count: int) -> str:
    """ "none", "1 drop", "2 drops" / "aucune", "1 baisse", "2 baisses"."""
    return t("opp.drops.none") if count == 0 else count_noun(count, "drop", number(count))


def first_seen_text(moment: pd.Timestamp, latest_year: int) -> str:
    """ "20 Nov" in Paris time; the year is added when it is not the current data year."""
    local = moment.tz_convert(LOCAL_TIMEZONE)
    text = f"{day(local)} {month_short(local)}"
    return text if local.year == latest_year else f"{text} {local.year}"


def _header(key: str) -> str:
    """A column title: a catalogue key, or a symbol shown as it is ("#", "€/m²")."""
    return escape(t(key)) if "." in key else key


def table_html(result: RankedListings) -> str:
    """The listings table, as in the design; it scrolls inside its panel when long."""
    rows = result.rows
    latest_year = (
        int(rows["first_seen_at"].max().tz_convert(LOCAL_TIMEZONE).year) if len(rows) else 0
    )
    head = "".join(
        f'<th scope="col" class="{cls}">{_header(key)}</th>'
        if cls
        else f'<th scope="col">{_header(key)}</th>'
        for key, cls in _HEADERS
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
            f'<td class="tm-num">{euros(int(row["price"]))}</td>'
            f'<td class="tm-num" style="color:{TERRACOTTA};font-weight:600">'
            f"{number(float(row['price_per_m2']))}</td>"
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
    return t("opp.footer", count=number(result.ranked_count))


def empty_text(result: RankedListings, surface_range: str | None) -> str:
    """What the table panel says when nothing is ranked."""
    if result.live_count == 0:
        commune = COMMUNE_NAMES[result.commune_code]
        return t(
            "asking.card.none", plural=segment_plural(result.segment), located=located(commune)
        )
    if surface_range and result.outside_range:
        return t("opp.empty.range", place=place(result), range=surface_range)
    return t("opp.empty.no_surface", place=place(result))

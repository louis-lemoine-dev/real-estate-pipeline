"""Pure helpers for the "Check a price" page: texts, rounding and the two range bars.

They follow the approved Claude Design screen (project/Check.dc.html on the canvas
"Toulon Market Dashboard"). They only reshape what `check_price` returns: totals
are its per-m2 figures times the surface, rounded to the nearest 1,000 euros as in
the design; no statistic is computed here.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from html import escape

from asking_view import listings_word
from formatting import percent, window_period
from i18n import segment_plural
from theme import MUTED, NAVY, TERRACOTTA, TEXT
from ui import GRID

from real_estate_pipeline.analysis.listings import COMMUNE_NAMES
from real_estate_pipeline.analysis.price_check import Band, Position, PriceCheck

MODES = {"buy": "I am buying", "sell": "I am selling"}
UNITS = {"total": "Total price", "m2": "Per m²"}
DEFAULT_SURFACE = 62  # the design's example: a 62 m² flat at 175,000 €
DEFAULT_PRICE = 175_000
PRICE_LABELS = {"buy": "Advertised price (€)", "sell": "Price you hope for (€)"}
SIDEBAR_NOTE = (
    "Type the figures of any property, even one that is not on ParuVendu. Nothing is saved."
)
SUBTITLE = (
    "How the market prices a property, from recent sales and current listings of the same "
    "commune and type."
)
BANNER = (
    "**Read with care.** Listing figures come from listings we can still see, which may "
    "already be sold. A commune or type with fewer than 30 sales or listings shows a "
    "low-sample tag next to its figures."
)
NOT_IN_DATA = "floor, condition, view and exact location"
NOUNS = {"apartment": "flat", "house": "house"}
POSITION_WORDS: dict[Position, str] = {
    "below": "below the range",
    "inside": "inside the range",
    "above": "above the range",
}
# Under this many euros (or this many percent), a gap reads "about the same".
SAME_EUROS = 500
SAME_PERCENT = 0.5


def thousand(value: float) -> int:
    """The nearest 1,000 euros (halves go up): 166,904 -> 167,000."""
    return int(math.floor(value / 1000 + 0.5) * 1000)


def money(value: float) -> str:
    """175000 -> "175,000 €"."""
    return f"{value:,.0f} €"


def total_range(band: Band, surface: float) -> str:
    """The middle half as totals for this surface: "132,000 – 212,000 €"; "—" without one."""
    low, high = band.total(band.q25, surface), band.total(band.q75, surface)
    if low is None or high is None:
        return "—"
    return f"{thousand(low):,} – {thousand(high):,} €"


def typical_total(band: Band, surface: float) -> int | None:
    """The typical (median) price for this surface, to the nearest 1,000 euros."""
    value = band.total(band.median, surface)
    return None if value is None else thousand(value)


def sold_period(check: PriceCheck) -> str:
    """ "2025" for the default window; "Jul – Dec 2025" for a shorter one."""
    return window_period(check.sold_window_start, check.sold_window_end)


def place(check: PriceCheck) -> str:
    """ "Toulon apartments"."""
    return f"{COMMUNE_NAMES[check.commune_code]} {segment_plural(check.segment)}"


def gap_euros_text(gap: float | None) -> str:
    """ "About 8,000 € above" / "About 3,000 € below" / "About the typical sale"."""
    if gap is None:
        return "No typical sale to compare with"
    if abs(gap) < SAME_EUROS:
        return "About the typical sale"
    side = "above" if gap > 0 else "below"
    return f"About {thousand(abs(gap)):,} € {side}"


# --- The three cards ----------------------------------------------------------------


@dataclass(frozen=True)
class Card:
    label: str
    value: str
    sub: str
    color: str | None = None
    small: bool = False  # a range ("132,000 – 212,000 €"): smaller, so it fits, as on page 1


def buy_cards(check: PriceCheck) -> list[Card]:
    """Advertised at · the market prices it at · advertised vs typical sale."""
    typical = typical_total(check.sold, check.surface)
    return [
        Card("Advertised at", money(check.price), f"{check.price_per_m2:,.0f} € per m²"),
        Card(
            "The market prices it at",
            total_range(check.sold, check.surface),
            "No sale in this window" if typical is None else f"Typical sale ≈ {typical:,} €",
            color=NAVY,
            small=True,
        ),
        Card(
            "Advertised vs typical sale",
            percent(check.vs_typical_pct),
            gap_euros_text(check.vs_typical_eur),
        ),
    ]


def hoped_sub(check: PriceCheck) -> str:
    """ "+4.9 % above typical · inside the range"."""
    if check.vs_typical_pct is None or check.sold_position is None:
        return "No sale to compare with"
    pct = check.vs_typical_pct
    if abs(pct) < SAME_PERCENT:
        compared = "about the typical sale"
    else:
        compared = f"{percent(pct)} {'above' if pct > 0 else 'below'} typical"
    return f"{compared} · {POSITION_WORDS[check.sold_position]}"


def sell_cards(check: PriceCheck) -> list[Card]:
    """You can expect roughly · most likely around · your hoped-for price."""
    typical = typical_total(check.sold, check.surface)
    median = check.sold.median
    return [
        Card(
            "You can expect roughly",
            total_range(check.sold, check.surface),
            "No sale in this window"
            if typical is None
            else f"Middle half of {sold_period(check)} sales, for {check.surface:,.0f} m²",
            color=NAVY,
            small=True,
        ),
        Card(
            "Most likely around",
            "—" if typical is None else f"{typical:,} €",
            "No typical sale" if median is None else f"The typical sale, {median:,.0f} € per m²",
        ),
        Card("Your hoped-for price", money(check.price), hoped_sub(check)),
    ]


def sales_word(count: int) -> str:
    return "1 sale" if count == 1 else f"{count:,} sales"


def low_sample_text(check: PriceCheck) -> str | None:
    """ "Low sample (27 sales, 1 listing)" when a side that has figures is thin, else None.
    A side with no listing at all is absent, not thin, so it is not named."""
    sold_thin = check.sold.count > 0 and check.sold.low_sample
    asking_thin = check.asking.count > 0 and check.asking.low_sample
    if not (sold_thin or asking_thin):
        return None
    parts = [sales_word(check.sold.count)]
    if check.asking.count:
        parts.append(listings_word(check.asking.count))
    return f"Low sample ({', '.join(parts)})"


# --- The two range bars ---------------------------------------------------------------

_WIDTH, _LEFT, _RIGHT = 620, 10, 610  # the design's SVG: 620 x 56, track from 10 to 610
_PILL_MIN = 20.0  # a band never narrower than its own height
_LABELS_APART = 54.0  # closer than this, two value labels are pushed apart
_NICE = (1, 2, 2.5, 5)


@dataclass(frozen=True)
class BarScale:
    """One scale for both bars, so the price line sits at the same place on each."""

    low: float
    high: float

    def x(self, value: float) -> float:
        return _LEFT + (value - self.low) / (self.high - self.low) * (_RIGHT - _LEFT)


def _nice_step(span: float) -> float:
    """A round step close to a quarter of the span: 1, 2, 2.5 or 5 times a power of ten."""
    rough = span / 4
    power = 10 ** math.floor(math.log10(rough))
    for factor in _NICE:
        if factor * power >= rough:
            return factor * power
    return 10 * power


def bar_values(band: Band, unit: str, surface: float) -> tuple[float, float, float] | None:
    """The 25th, median and 75th of a band in the chosen unit, or None without them."""
    if band.q25 is None or band.median is None or band.q75 is None:
        return None
    if unit == "total":
        return (band.q25 * surface, band.median * surface, band.q75 * surface)
    return (band.q25, band.median, band.q75)


def bar_scale(values: list[float]) -> BarScale:
    """Round ends a little beyond the lowest and highest value (both bands and the price),
    so nothing touches the ends of the track."""
    low_value, high_value = min(values), max(values)
    span = high_value - low_value or abs(high_value) or 1.0
    step = _nice_step(span)
    low = math.floor((low_value - span * 0.1) / step) * step
    high = math.ceil((high_value + span * 0.1) / step) * step
    return BarScale(max(low, 0.0), high)


def value_label(value: float, unit: str) -> str:
    """Totals to the nearest 1,000 ("132,000"), per m² to the euro ("2,123")."""
    return f"{thousand(value):,}" if unit == "total" else f"{value:,.0f}"


def _labels(
    left: float, mid: float, right: float, values: tuple[float, float, float]
) -> list[tuple[float, float, str]]:
    """Where to write the three values: centred under their marks, as in the design. A label
    too close to the median is pushed outwards; on a very narrow band (one listing, or all at
    one price) only the median is written, since the three would overlap."""
    q25, median, q75 = values
    if right - left < _LABELS_APART:
        return [(mid, median, "middle")]
    return [
        (left, q25, "end" if mid - left < _LABELS_APART else "middle"),
        (mid, median, "middle"),
        (right, q75, "start" if right - mid < _LABELS_APART else "middle"),
    ]


def bar_svg(
    values: tuple[float, float, float],
    price_value: float,
    scale: BarScale,
    color: str,
    marker: str,
    label: str,
    unit: str,
) -> str:
    """One bar as in the design: grey track, pale band for the middle half, the median as
    a dot (sold) or a square (asking), a dark line for the price, the three values under it."""
    q25, median, q75 = values
    left, right, mid, line = scale.x(q25), scale.x(q75), scale.x(median), scale.x(price_value)
    band_left, band_width = left, right - left
    if band_width < _PILL_MIN:
        band_left, band_width = (left + right) / 2 - _PILL_MIN / 2, _PILL_MIN
    opacity = "0.14" if color == NAVY else "0.16"
    shape = (
        f'<circle cx="{mid:.1f}" cy="26" r="7" fill="{color}"/>'
        if marker == "dot"
        else f'<rect x="{mid - 7:.1f}" y="19" width="14" height="14" rx="2" fill="{color}"/>'
    )
    texts = "".join(
        f'<text x="{x:.1f}" y="54" text-anchor="{anchor}">{value_label(v, unit)}</text>'
        for x, v, anchor in _labels(left, mid, right, values)
    )
    return (
        f'<svg viewBox="0 0 {_WIDTH} 58" role="img" aria-label="{escape(label)}" '
        'style="width:100%;height:auto;display:block">'
        f'<line x1="{_LEFT}" x2="{_RIGHT}" y1="26" y2="26" stroke="{GRID}" stroke-width="6" '
        'stroke-linecap="round"/>'
        f'<rect x="{band_left:.1f}" y="16" width="{band_width:.1f}" height="20" rx="10" '
        f'fill="{color}" fill-opacity="{opacity}"/>'
        f"{shape}"
        f'<line x1="{line:.1f}" x2="{line:.1f}" y1="4" y2="48" stroke="{TEXT}" '
        'stroke-width="2.5" stroke-linecap="round"/>'
        f'<g font-family="Inter, sans-serif" font-size="12" fill="{MUTED}">{texts}</g></svg>'
    )


def _row_label(title: str, color: str, detail: str, low_sample: bool) -> str:
    chip = ' <span class="tm-chip">Low sample</span>' if low_sample else ""
    return (
        f'<div><div style="font-weight:600;color:{color}">{escape(title)}{chip}</div>'
        f'<div class="tm-muted" style="font-size:13px">{escape(detail)}</div></div>'
    )


def _describe(
    name: str,
    values: tuple[float, float, float],
    unit: str,
    price_name: str,
    price_value: float,
    position: Position | None,
) -> str:
    what = "euros" if unit == "total" else "euros per square metre"
    where = f"; {price_name} of {value_label(price_value, unit)} is " + (
        POSITION_WORDS[position] if position else "not placed"
    )
    return (
        f"{name}: typical range {value_label(values[0], unit)} to {value_label(values[2], unit)} "
        f"{what}, median {value_label(values[1], unit)}{where}"
    )


def where_panel_html(check: PriceCheck, unit: str, mode: str, as_of: date | None) -> str:
    """The two bars (sold, then asking) with their labels, and the legend."""
    surface = check.surface
    for_surface = f", for {surface:,.0f} m²" if unit == "total" else ""
    price_value = check.price if unit == "total" else check.price_per_m2
    price_name = "this price" if mode == "buy" else "your price"
    sold_values = bar_values(check.sold, unit, surface)
    asking_values = bar_values(check.asking, unit, surface)
    shown = [v for vals in (sold_values, asking_values) if vals for v in vals] + [price_value]
    scale = bar_scale(shown)
    sold_title = f"Sold, {sold_period(check)}"
    asking_title = (
        "Your competition"
        if mode == "sell"
        else f"Asking, {as_of:%b %Y}"
        if as_of is not None
        else "Asking"
    )
    where = place(check)
    cells = []
    if sold_values is None:
        cells += [
            _row_label(sold_title, NAVY, "No sales", False),
            f'<div class="tm-muted">No sale of {escape(where)} in this window.</div>',
        ]
    else:
        cells += [
            _row_label(
                sold_title,
                NAVY,
                f"{sales_word(check.sold.count)}{for_surface}",
                check.sold.low_sample,
            ),
            bar_svg(
                sold_values,
                price_value,
                scale,
                NAVY,
                "dot",
                _describe(
                    "Sold prices", sold_values, unit, price_name, price_value, check.sold_position
                ),
                unit,
            ),
        ]
    if asking_values is None:
        cells += [
            _row_label(asking_title, TERRACOTTA, "No listings", False),
            f'<div class="tm-muted">No listings for {escape(where)} yet.</div>',
        ]
    else:
        cells += [
            _row_label(
                asking_title,
                TERRACOTTA,
                f"{listings_word(check.asking.count)}{for_surface}",
                check.asking.low_sample,
            ),
            bar_svg(
                asking_values,
                price_value,
                scale,
                TERRACOTTA,
                "square",
                _describe(
                    "Asking prices",
                    asking_values,
                    unit,
                    price_name,
                    price_value,
                    check.asking_position,
                ),
                unit,
            ),
        ]
    grid = (
        '<div style="display:grid;grid-template-columns:170px minmax(0,1fr);gap:14px 18px;'
        f'align-items:center;font-size:14px">{"".join(cells)}</div>'
    )
    legend = (
        f'<div style="display:flex;gap:18px;flex-wrap:wrap;font-size:13px;color:{MUTED}">'
        f'<span><svg width="4" height="14" aria-hidden="true"><rect width="3" height="14" '
        f'rx="1.5" fill="{TEXT}"/></svg> {"This price" if mode == "buy" else "Your price"}'
        "</span><span>Shaded: middle half (25th–75th pct)</span>"
        "<span>Dot / square: typical (median)</span></div>"
    )
    return grid + legend


# --- The beige panel ------------------------------------------------------------------


def anchor_text(check: PriceCheck) -> str:
    """Buying: "A range from our data to anchor your offer" (markdown, bold figures)."""
    end = f"This is a range from data, not advice: {NOT_IN_DATA} are not in the data."
    typical = typical_total(check.sold, check.surface)
    if typical is None or check.vs_typical_pct is None or check.vs_typical_eur is None:
        return f"There is no sale of {place(check)} in {sold_period(check)} to compare with. {end}"
    noun = NOUNS[check.segment]
    text = (
        f"Recent sales of {place(check)} put a {check.surface:,.0f} m² {noun} at "
        f"**{total_range(check.sold, check.surface)}**, typically **{typical:,} €**. "
    )
    gap = check.vs_typical_eur
    if abs(gap) < SAME_EUROS:
        text += "This one is advertised at about the typical sale"
    else:
        side = "above" if gap > 0 else "below"
        text += (
            f"This one is advertised about {thousand(abs(gap)):,} € "
            f"({abs(check.vs_typical_pct):.1f} %) {side} the typical sale"
        )
    asking = check.vs_asking_pct
    if asking is None:
        text += ". "
    elif abs(asking) < SAME_PERCENT:
        text += ", and in line with what similar listings ask today. "
    else:
        text += (
            f", and {abs(asking):.0f} % {'above' if asking > 0 else 'below'} what similar "
            "listings ask today. "
        )
    return text + end


def why_lines(check: PriceCheck) -> list[str]:
    """Selling: the "Why this range" list."""
    commune = COMMUNE_NAMES[check.commune_code]
    plural = segment_plural(check.segment)
    period = sold_period(check)
    surface = f"{check.surface:,.0f} m²"
    sold = check.sold
    lines = []
    if sold.q25 is None or sold.median is None or sold.q75 is None:
        lines.append(f"No {commune} {plural} were resold in {period}, so there is no range.")
    else:
        verb = "was" if sold.count == 1 else "were"
        noun = plural[:-1] if sold.count == 1 else plural
        lines += [
            f"{sold.count:,} {commune} {noun} {verb} resold in {period} (new-build left out).",
            f"Half of them sold between {sold.q25:,.0f} and {sold.q75:,.0f} € per m². For "
            f"{surface}, that is about {thousand(sold.q25 * check.surface):,} to "
            f"{thousand(sold.q75 * check.surface):,} €.",
            f"The typical sale was {sold.median:,.0f} € per m², about "
            f"{thousand(sold.median * check.surface):,} € for {surface}.",
        ]
    asking = check.asking
    if asking.q25 is None or asking.q75 is None:
        lines.append(f"No live listing of {commune} {plural} today, so no competition to show.")
    else:
        lines.append(
            f"Today, {listings_word(asking.count, 'similar')} ask {asking.q25:,.0f} to "
            f"{asking.q75:,.0f} € per m² ({thousand(asking.q25 * check.surface):,} to "
            f"{thousand(asking.q75 * check.surface):,} €): they are your competition."
        )
    lines.append(
        f"Not in the data: {NOT_IN_DATA} within {commune}. A property can sit outside the "
        "range for good reasons."
    )
    return lines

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
from formatting import euro_range, euros, month_year, number, percent, window_period
from i18n import count_noun, of_place, t, t_count, within
from i18n import place as place_words
from theme import MUTED, NAVY, TERRACOTTA, TEXT
from ui import GRID

from real_estate_pipeline.analysis.listings import COMMUNE_NAMES
from real_estate_pipeline.analysis.price_check import Band, Position, PriceCheck

MODES = ("buy", "sell")
UNITS = ("total", "m2")
DEFAULT_SURFACE = 62  # the design's example: a 62 m² flat at 175,000 €
DEFAULT_PRICE = 175_000


def mode_label(mode: str) -> str:
    """ "I am buying" / "J'achète"."""
    return t(f"check.mode.{mode}")


def unit_label(unit: str) -> str:
    """ "Total price" / "Prix total"."""
    return t(f"check.unit.{unit}")


def price_label(mode: str) -> str:
    """The price box: "Advertised price (€)" when buying, "Price you hope for (€)" selling."""
    return t(f"check.price.{mode}")


def sidebar_note() -> str:
    return t("check.sidebar")


def subtitle() -> str:
    return t("check.subtitle")


def banner() -> str:
    return t("check.banner")


def position_words(position: Position) -> str:
    """ "inside the range" / "dans la fourchette"."""
    return t(f"check.position.{position}")


# Under this many euros (or this many percent), a gap reads "about the same".
SAME_EUROS = 500
SAME_PERCENT = 0.5


def thousand(value: float) -> int:
    """The nearest 1,000 euros (halves go up): 166,904 -> 167,000."""
    return int(math.floor(value / 1000 + 0.5) * 1000)


def money(value: float) -> str:
    """175000 -> "175,000 €" / "175 000 €"."""
    return euros(value)


def total_range(band: Band, surface: float) -> str:
    """The middle half as totals for this surface: "132,000 – 212,000 €"; "—" without one."""
    low, high = band.total(band.q25, surface), band.total(band.q75, surface)
    if low is None or high is None:
        return "—"
    return euro_range(thousand(low), thousand(high))


def typical_total(band: Band, surface: float) -> int | None:
    """The typical (median) price for this surface, to the nearest 1,000 euros."""
    value = band.total(band.median, surface)
    return None if value is None else thousand(value)


def sold_period(check: PriceCheck) -> str:
    """ "2025" for the default window; "Jul – Dec 2025" for a shorter one."""
    return window_period(check.sold_window_start, check.sold_window_end)


def place(check: PriceCheck) -> str:
    """ "Toulon apartments" / "appartements à Toulon"."""
    return place_words(COMMUNE_NAMES[check.commune_code], check.segment)


def _of_place(check: PriceCheck, count: int = 2) -> str:
    """ "Toulon apartments" / "d'appartements à Toulon", after "sale of" / "vente"."""
    return of_place(COMMUNE_NAMES[check.commune_code], check.segment, count)


def gap_euros_text(gap: float | None) -> str:
    """ "About 8,000 € above" / "About 3,000 € below" / "About the typical sale"."""
    if gap is None:
        return t("check.gap.none")
    if abs(gap) < SAME_EUROS:
        return t("check.gap.same")
    side = "above" if gap > 0 else "below"
    return t(f"check.gap.{side}", amount=euros(thousand(abs(gap))))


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
        Card(
            t("check.card.advertised"),
            money(check.price),
            t("check.per_m2", amount=number(check.price_per_m2)),
        ),
        Card(
            t("check.card.market"),
            total_range(check.sold, check.surface),
            t("sold.sample.none")
            if typical is None
            else t("check.card.typical", amount=euros(typical)),
            color=NAVY,
            small=True,
        ),
        Card(
            t("check.card.vs_typical"),
            percent(check.vs_typical_pct),
            gap_euros_text(check.vs_typical_eur),
        ),
    ]


def hoped_sub(check: PriceCheck) -> str:
    """ "+4.9 % above typical · inside the range"."""
    if check.vs_typical_pct is None or check.sold_position is None:
        return t("check.hoped.none")
    pct = check.vs_typical_pct
    if abs(pct) < SAME_PERCENT:
        compared = t("check.hoped.same")
    else:
        compared = t(f"check.hoped.{'above' if pct > 0 else 'below'}", percent=percent(pct))
    return f"{compared} · {position_words(check.sold_position)}"


def sell_cards(check: PriceCheck) -> list[Card]:
    """You can expect roughly · most likely around · your hoped-for price."""
    typical = typical_total(check.sold, check.surface)
    median = check.sold.median
    return [
        Card(
            t("check.card.expect"),
            total_range(check.sold, check.surface),
            t("sold.sample.none")
            if typical is None
            else t(
                "check.card.expect.sub",
                period=sold_period(check),
                surface=number(check.surface),
            ),
            color=NAVY,
            small=True,
        ),
        Card(
            t("check.card.likely"),
            "—" if typical is None else euros(typical),
            t("check.card.likely.none")
            if median is None
            else t("check.card.likely.sub", amount=number(median)),
        ),
        Card(t("check.card.hoped"), money(check.price), hoped_sub(check)),
    ]


def sales_word(count: int) -> str:
    """ "1 sale", "2,582 sales" / "2 582 ventes"."""
    return count_noun(count, "sale", number(count))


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
    return t("check.low_sample", counts=", ".join(parts))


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
    return number(thousand(value)) if unit == "total" else number(value)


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
    chip = f' <span class="tm-chip">{escape(t("common.low_sample"))}</span>' if low_sample else ""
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
    where = t(
        "check.describe.where",
        price_name=price_name,
        value=value_label(price_value, unit),
        position=position_words(position) if position else t("check.describe.not_placed"),
    )
    return t(
        "check.describe",
        name=name,
        low=value_label(values[0], unit),
        high=value_label(values[2], unit),
        unit=t("check.describe.euros" if unit == "total" else "check.describe.euros_m2"),
        median=value_label(values[1], unit),
        where=where,
    )


def where_panel_html(check: PriceCheck, unit: str, mode: str, as_of: date | None) -> str:
    """The two bars (sold, then asking) with their labels, and the legend."""
    surface = check.surface
    for_surface = t("check.for_surface", surface=number(surface)) if unit == "total" else ""
    price_value = check.price if unit == "total" else check.price_per_m2
    price_name = t(f"check.price_name.{mode}")
    sold_values = bar_values(check.sold, unit, surface)
    asking_values = bar_values(check.asking, unit, surface)
    shown = [v for vals in (sold_values, asking_values) if vals for v in vals] + [price_value]
    scale = bar_scale(shown)
    sold_title = t("check.row.sold", period=sold_period(check))
    asking_title = (
        t("check.row.competition")
        if mode == "sell"
        else t("check.row.asking", month=month_year(as_of))
        if as_of is not None
        else t("check.row.asking.undated")
    )
    cells = []
    if sold_values is None:
        no_sales = t("check.row.no_sales.text", of_place=_of_place(check))
        cells += [
            _row_label(sold_title, NAVY, t("check.row.no_sales"), False),
            f'<div class="tm-muted">{escape(no_sales)}</div>',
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
                    t("check.describe.sold"),
                    sold_values,
                    unit,
                    price_name,
                    price_value,
                    check.sold_position,
                ),
                unit,
            ),
        ]
    if asking_values is None:
        no_listings = t("check.row.no_listings.text", place=place(check))
        cells += [
            _row_label(asking_title, TERRACOTTA, t("check.row.no_listings"), False),
            f'<div class="tm-muted">{escape(no_listings)}</div>',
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
                    t("check.describe.asking"),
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
        f'rx="1.5" fill="{TEXT}"/></svg> {escape(t(f"check.legend.{mode}"))}</span>'
        f"<span>{escape(t('check.legend.shaded'))}</span>"
        f"<span>{escape(t('check.legend.marks'))}</span></div>"
    )
    return grid + legend


# --- The beige panel ------------------------------------------------------------------


def anchor_text(check: PriceCheck) -> str:
    """Buying: "A range from our data to anchor your offer" (markdown, bold figures)."""
    end = t("check.anchor.end", not_in_data=t("check.not_in_data"))
    typical = typical_total(check.sold, check.surface)
    if typical is None or check.vs_typical_pct is None or check.vs_typical_eur is None:
        return t("check.anchor.none", of_place=_of_place(check), period=sold_period(check), end=end)
    text = t(
        f"check.anchor.lead.{check.segment}",
        of_place=_of_place(check),
        surface=number(check.surface),
        range=total_range(check.sold, check.surface),
        typical=euros(typical),
    )
    gap = check.vs_typical_eur
    if abs(gap) < SAME_EUROS:
        text += t("check.anchor.same")
    else:
        text += t(
            f"check.anchor.{'above' if gap > 0 else 'below'}",
            amount=euros(thousand(abs(gap))),
            percent=percent(abs(check.vs_typical_pct), sign=False),
        )
    asking = check.vs_asking_pct
    if asking is None:
        text += t("check.anchor.asking.none")
    elif abs(asking) < SAME_PERCENT:
        text += t("check.anchor.asking.same")
    else:
        text += t(
            f"check.anchor.asking.{'above' if asking > 0 else 'below'}",
            percent=percent(abs(asking), 0, sign=False),
        )
    return text + end


def why_lines(check: PriceCheck) -> list[str]:
    """Selling: the "Why this range" list."""
    commune = COMMUNE_NAMES[check.commune_code]
    period = sold_period(check)
    surface = f"{number(check.surface)} m²"  # t() holds "m²" to the number
    sold = check.sold
    lines = []
    if sold.q25 is None or sold.median is None or sold.q75 is None:
        lines.append(t("check.why.none", of_place=_of_place(check), period=period))
    else:
        lines += [
            t_count(
                "check.why.count",
                sold.count,
                count=number(sold.count),
                of_place=_of_place(check, sold.count),
                period=period,
            ),
            t(
                "check.why.half",
                q25=number(sold.q25),
                q75=number(sold.q75),
                surface=surface,
                low=number(thousand(sold.q25 * check.surface)),
                high=number(thousand(sold.q75 * check.surface)),
            ),
            t(
                "check.why.typical",
                median=number(sold.median),
                total=number(thousand(sold.median * check.surface)),
                surface=surface,
            ),
        ]
    asking = check.asking
    if asking.q25 is None or asking.q75 is None:
        lines.append(t("check.why.no_asking", of_place=_of_place(check)))
    else:
        similar = t_count("check.similar", asking.count, count=number(asking.count))
        lines.append(
            t_count(
                "check.why.asking",
                asking.count,
                listings=similar,
                q25=number(asking.q25),
                q75=number(asking.q75),
                low=number(thousand(asking.q25 * check.surface)),
                high=number(thousand(asking.q75 * check.surface)),
            )
        )
    lines.append(
        t("check.why.not_in_data", not_in_data=t("check.not_in_data"), within=within(commune))
    )
    return lines

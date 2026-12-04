"""Numbers, money, percentages and dates written the way the current language writes them.

English: "2,692 €", "+15.2 %", "31 Dec 2025".
French (as in France): "2 692 €", "+15,2 %", "31 déc. 2025", "1er janv. 2025".

Everything is done by hand from fixed tables, never through the computer's locale,
so the result does not depend on the machine the app runs on. The French thousands
separator is a narrow no-break space and the space before € and % a no-break space,
so a figure is never split across two lines.
"""

from __future__ import annotations

import math
from datetime import date

import altair as alt
import pandas as pd
from i18n import is_french

DASH = "—"
NARROW_NBSP = " "  # French thousands separator
NBSP = " "

MONTHS_SHORT = {
    "en": ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"),
    "fr": (
        "janv.",
        "févr.",
        "mars",
        "avr.",
        "mai",
        "juin",
        "juil.",
        "août",
        "sept.",
        "oct.",
        "nov.",
        "déc.",
    ),
}
MONTHS_LONG = {
    "en": (
        "January",
        "February",
        "March",
        "April",
        "May",
        "June",
        "July",
        "August",
        "September",
        "October",
        "November",
        "December",
    ),
    "fr": (
        "janvier",
        "février",
        "mars",
        "avril",
        "mai",
        "juin",
        "juillet",
        "août",
        "septembre",
        "octobre",
        "novembre",
        "décembre",
    ),
}


def _missing(value: float | None) -> bool:
    return value is None or pd.isna(value)


def number(value: float, decimals: int = 0, sign: bool = False) -> str:
    """2691.6 -> "2,692" / "2 692"; with decimals=1 and sign=True, 15.24 -> "+15.2" / "+15,2".

    Rounding is Python's own (the same as the English figures before translation).
    """
    text = f"{value:{'+' if sign else ''},.{decimals}f}"
    if not is_french():
        return text
    # Swap the English separators for the French ones, in two steps so they do not mix.
    return text.replace(",", NARROW_NBSP).replace(".", ",")


def euros(value: float | None) -> str:
    """2691.6 -> "2,692 €" / "2 692 €"; no value -> "—"."""
    if _missing(value):
        return DASH
    assert value is not None
    return f"{number(value)}{NBSP if is_french() else ' '}€"


def euro_range(low: float | None, high: float | None) -> str:
    """2123.3, 3414.6 -> "2,123 – 3,415 €": one euro sign, so it fits in a card."""
    if _missing(low) or _missing(high):
        return DASH
    assert low is not None and high is not None
    return f"{number(low)} – {euros(high)}"


def percent(value: float | None, decimals: int = 1, sign: bool = True) -> str:
    """15.24 -> "+15.2 %" / "+15,2 %" ("15.2 %" with sign=False); no value -> "—"."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return DASH
    return f"{number(value, decimals, sign=sign)}{NBSP if is_french() else ' '}%"


def _lang() -> str:
    return "fr" if is_french() else "en"


def month_short(value: date) -> str:
    """ "Dec" / "déc."."""
    return MONTHS_SHORT[_lang()][value.month - 1]


def month_long(value: date) -> str:
    """ "December" / "décembre"."""
    return MONTHS_LONG[_lang()][value.month - 1]


def day(value: date) -> str:
    """ "1" in English; "1er" in French for the first of the month, as French writes it."""
    return "1er" if is_french() and value.day == 1 else str(value.day)


def short_date(value: date) -> str:
    """ "31 Dec 2025" / "31 déc. 2025", "1er janv. 2025"."""
    return f"{day(value)} {month_short(value)} {value.year}"


def month_year(value: date) -> str:
    """ "Dec 2025" / "déc. 2025"."""
    return f"{month_short(value)} {value.year}"


def long_month_year(value: date) -> str:
    """ "December 2025" / "décembre 2025"."""
    return f"{month_long(value)} {value.year}"


def window_period(start: date, end: date) -> str:
    """ "2025" for a calendar year, else "Jul – Dec 2025" or "Jan 2024 – Dec 2025"."""
    if start == date(start.year, 1, 1) and end == date(end.year, 12, 31):
        return str(start.year) if start.year == end.year else f"{start.year} – {end.year}"
    first = month_short(start) if start.year == end.year else month_year(start)
    return f"{first} – {month_year(end)}"


def window_dates(start: date, end: date) -> str:
    """ "1 Jan – 31 Dec 2025" / "1er janv. – 31 déc. 2025", the year written once when
    both ends share it."""
    first = f"{day(start)} {month_short(start)}" if start.year == end.year else short_date(start)
    return f"{first} – {short_date(end)}"


# --- Charts ------------------------------------------------------------------------
# Vega-Lite formats chart numbers and dates itself, in English unless told otherwise.
# These are d3's own settings for France (fr-FR), with the same separators as above.

_FRENCH_CHART_LOCALE = alt.Locale(
    number=alt.NumberLocale(
        decimal=",",
        thousands=NARROW_NBSP,
        grouping=[3],
        currency=["", f"{NBSP}€"],
    ),
    time=alt.TimeLocale(
        dateTime="%A %e %B %Y à %X",
        date="%d/%m/%Y",
        time="%H:%M:%S",
        periods=["AM", "PM"],
        days=["dimanche", "lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi"],
        shortDays=["dim.", "lun.", "mar.", "mer.", "jeu.", "ven.", "sam."],
        months=list(MONTHS_LONG["fr"]),
        shortMonths=list(MONTHS_SHORT["fr"]),
    ),
)
_ENGLISH_CHART_LOCALE = alt.Locale(
    number=alt.NumberLocale(decimal=".", thousands=",", grouping=[3], currency=["", " €"]),
    time=alt.TimeLocale(
        dateTime="%a %b %e %X %Y",
        date="%m/%d/%Y",
        time="%H:%M:%S",
        periods=["AM", "PM"],
        days=["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"],
        shortDays=["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"],
        months=list(MONTHS_LONG["en"]),
        shortMonths=list(MONTHS_SHORT["en"]),
    ),
)


def chart_locale() -> alt.Locale:
    """The chart settings for the current language, for `chart.configure(locale=...)`."""
    return _FRENCH_CHART_LOCALE if is_french() else _ENGLISH_CHART_LOCALE

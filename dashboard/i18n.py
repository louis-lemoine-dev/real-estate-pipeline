"""The dashboard's two languages: English and French.

Short texts live in TEXTS, each with its English and its French side by side, and
are read with t(key, **values). Sentences whose grammar differs between the two
languages (plurals, gender, word order) are small functions below instead, so the
catalogue never has to fake French grammar with English tricks.

The current language is set once per run by app.py (set_language) and read by every
helper (language()). It is kept in a context variable, not a plain global, because
Streamlit runs each visitor's page in its own thread: one visitor switching to French
must not switch anyone else. Outside a running app (in the tests) it is English
unless a test asks for French with `use("fr")`.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

ENGLISH = "en"
FRENCH = "fr"
LANGUAGES = (FRENCH, ENGLISH)  # the order of the language list
DEFAULT = ENGLISH
# Each language under its own name, the usual convention: a visitor finds their
# language even on a page written in one they cannot read. Never translated.
LANGUAGE_NAMES = {FRENCH: "Français", ENGLISH: "English"}

_current: ContextVar[str] = ContextVar("dashboard_language", default=DEFAULT)


def language() -> str:
    """The language of the current run: "en" or "fr"."""
    return _current.get()


def is_french() -> bool:
    return _current.get() == FRENCH


def set_language(code: str) -> None:
    """Make `code` the language of the current run. Anything unknown is refused."""
    if code not in LANGUAGES:
        raise ValueError(f"Unknown language {code!r}; expected one of {LANGUAGES}")
    _current.set(code)


@contextmanager
def use(code: str) -> Iterator[None]:
    """Run a block in one language, then go back (for tests)."""
    if code not in LANGUAGES:
        raise ValueError(f"Unknown language {code!r}; expected one of {LANGUAGES}")
    token = _current.set(code)
    try:
        yield
    finally:
        _current.reset(token)


def resolve_language(query_value: str | None, browser_locale: str | None) -> str:
    """The language a new visit starts in.

    The address wins (`?lang=fr`), so a shared link opens as it was sent; then the
    browser's language ("fr-CH", "fr" ... give French); then English.
    """
    if query_value is not None and query_value.strip().lower() in LANGUAGES:
        return query_value.strip().lower()
    if browser_locale and browser_locale.strip().lower().startswith(FRENCH):
        return FRENCH
    return DEFAULT


def t(key: str, **values: object) -> str:
    """The text for `key` in the current language, with its {placeholders} filled."""
    english, french = TEXTS[key]
    text = french if is_french() else english
    return text.format(**values) if values else text


# --- Grammar ---------------------------------------------------------------------

# Singular and plural of the nouns that are counted on screen, in each language.
NOUNS: dict[str, tuple[tuple[str, str], tuple[str, str]]] = {
    "sale": (("sale", "sales"), ("vente", "ventes")),
    "listing": (("listing", "listings"), ("annonce", "annonces")),
    "year": (("year", "years"), ("année", "années")),
    "quarter": (("quarter", "quarters"), ("trimestre", "trimestres")),
    "month": (("month", "months"), ("mois", "mois")),
}


def noun(name: str, count: int) -> str:
    """The word for `count` items: "sale"/"sales", "vente"/"ventes".

    French uses the singular for 0 and 1 ("0 vente"), English only for 1.
    """
    english, french = NOUNS[name]
    singular, plural = french if is_french() else english
    one = count in (0, 1) if is_french() else count == 1
    return singular if one else plural


def count_noun(count: int, name: str, number: str | None = None) -> str:
    """ "1 sale", "2,582 sales"; "1 vente", "2 582 ventes".

    `number` is the count already formatted; the caller passes it so this module
    needs no number formatting of its own.
    """
    shown = str(count) if number is None else number
    return f"{shown} {noun(name, count)}"


# Property types: label (for menus), plural (in sentences) and grammatical gender.
SEGMENTS = ("apartment", "house")
_SEGMENT_WORDS = {
    "apartment": (("Apartment", "apartments"), ("Appartement", "appartements")),
    "house": (("House", "houses"), ("Maison", "maisons")),
}


def segment_label(segment: str) -> str:
    """ "Apartment" / "Appartement", as in the type menu."""
    english, french = _SEGMENT_WORDS[segment]
    return (french if is_french() else english)[0]


def segment_plural(segment: str) -> str:
    """ "apartments" / "appartements", lower case, for use inside a sentence."""
    english, french = _SEGMENT_WORDS[segment]
    return (french if is_french() else english)[1]


def in_commune(commune_name: str) -> str:
    """ "à Toulon", "au Pradet", "au Revest-les-Eaux", "à La Garde" (French only).

    French joins "à" and "le" into "au", and "à" and "les" into "aux".
    """
    if commune_name.startswith("Le "):
        return "au " + commune_name[3:]
    if commune_name.startswith("Les "):
        return "aux " + commune_name[4:]
    return "à " + commune_name


def place(commune_name: str, segment: str) -> str:
    """ "Toulon apartments" / "appartements à Toulon", "maisons au Pradet"."""
    if is_french():
        return f"{segment_plural(segment)} {in_commune(commune_name)}"
    return f"{commune_name} {segment_plural(segment)}"


# --- The catalogue -----------------------------------------------------------------
# key: (English, French). Keys start with where the text appears: "frame." for the
# app around the pages (menu, sidebar, messages), "sold." for page 1.

TEXTS: dict[str, tuple[str, str]] = {
    # The app frame
    "frame.language": ("Language", "Langue"),
    "frame.nav.sold": ("Sold prices", "Prix de vente"),
    "frame.nav.sold.help": (
        "Median price per m² of resales (DVF) by commune, type and year, with the number "
        "of sales behind each figure.",
        "Prix médian au m² des reventes (DVF) par commune, type et année, avec le nombre "
        "de ventes derrière chaque chiffre.",
    ),
    "frame.nav.asking": ("Asking prices", "Prix affichés"),
    "frame.nav.asking.help": (
        "What sellers ask on ParuVendu today, per m², by commune and type.",
        "Ce que demandent les vendeurs sur ParuVendu aujourd'hui, au m², par commune et type.",
    ),
    "frame.nav.compare": ("Asking versus sold", "Affiché vs Vendu"),
    "frame.nav.compare.help": (
        "Typical asking price next to the typical sold price, and the gap between them.",
        "Le prix affiché typique à côté du prix de vente typique, et l'écart entre les deux.",
    ),
    "frame.nav.check": ("Check a price", "Évaluer un prix"),
    "frame.nav.check.help": (
        "Type a property's figures to see how the market prices it, buying or selling.",
        "Saisissez les chiffres d'un bien pour voir comment le marché l'évalue, à l'achat "
        "ou à la vente.",
    ),
    "frame.nav.opportunities": ("Opportunities", "Opportunités"),
    "frame.nav.opportunities.help": (
        "Live listings ordered by how far their price per m² is below the sold median.",
        "Les annonces en ligne, classées selon l'écart de leur prix au m² sous la médiane "
        "des ventes.",
    ),
    "frame.unreachable": (
        "The database is not reachable right now. If the Supabase project is paused, "
        "restore it in the Supabase dashboard, then reload this page.",
        "La base de données est inaccessible pour le moment. Si le projet Supabase est en "
        "pause, réactivez-le dans le tableau de bord Supabase, puis rechargez cette page.",
    ),
    "frame.footer.sold": (
        "Sold prices: DVF, resales only, data up to {date}.",
        "Prix de vente : DVF, reventes uniquement, données jusqu'au {date}.",
    ),
    "frame.footer.listings": (
        "Listings: ParuVendu, as of {date}.",
        "Annonces : ParuVendu, au {date}.",
    ),
    "frame.not_translated": (
        "This page is not translated yet.",
        "Cette page n'est pas encore traduite : elle s'affiche en anglais.",
    ),
    "frame.footer.no_listings": (
        "Listings: ParuVendu, none recorded yet.",
        "Annonces : ParuVendu, aucune enregistrée pour l'instant.",
    ),
    # Words shared by several pages
    "common.low_sample": ("Low sample", "Échantillon faible"),
    "common.median_per_m2": ("Median €/m²", "Médiane €/m²"),
    # Page 1, sold prices: sidebar
    "sold.commune": ("Commune", "Commune"),
    "sold.type": ("Property type", "Type de bien"),
    "sold.from_year": ("From year", "Année de début"),
    "sold.to_year": ("To year", "Année de fin"),
    "sold.trend_by": ("Trend by", "Évolution par"),
    "sold.period.year": ("Year", "Année"),
    "sold.period.quarter": ("Quarter", "Trimestre"),
    "sold.key_over": ("Key figures over", "Chiffres clés sur"),
    "sold.window.12": ("The last 12 months of the period", "Les 12 derniers mois de la période"),
    "sold.window.6": ("The last 6 months", "Les 6 derniers mois"),
    "sold.window.24": ("The last 24 months", "Les 24 derniers mois"),
    # Page 1: title and cards
    "sold.title": ("Sold prices · {place}", "Prix de vente · {place}"),
    "sold.subtitle": (
        "Median price per m² of resales, {start} to {end}. Key figures cover the last "
        "{window} months: {dates}{data_ends}.",
        "Prix médian au m² des reventes, de {start} à {end}. Les chiffres clés couvrent "
        "les {window} derniers mois : {dates}{data_ends}.",
    ),
    "sold.data_ends": (" (the data ends there)", " (les données s'arrêtent là)"),
    "sold.card.median": ("Median price per m²", "Prix médian au m²"),
    "sold.card.range": ("Typical range (25th–75th pct)", "Fourchette courante (25e–75e)"),
    "sold.card.range.sub": ("Half of the sales fall here", "La moitié des ventes s'y trouve"),
    "sold.card.sales": ("Sales behind these figures", "Ventes derrière ces chiffres"),
    "sold.sample.none": ("No sale in this window", "Aucune vente sur cette période"),
    "sold.sample.low": (
        "Below the {threshold}-sale threshold: low sample",
        "Sous le seuil de {threshold} ventes : échantillon faible",
    ),
    "sold.sample.ok": (
        "Above the {threshold}-sale threshold",
        "Au-dessus du seuil de {threshold} ventes",
    ),
    "sold.card.change.none": ("Change on the previous year", "Évolution sur un an"),
    "sold.card.change.none.sub": ("Needs two years of data", "Il faut deux années de données"),
    "sold.card.change": ("Change vs {year}", "Évolution vs {year}"),
    "sold.change.since": ("{percent} since {year}", "{percent} depuis {year}"),
    "sold.badge": ("Low sample ({sales})", "Échantillon faible ({sales})"),
    "sold.badge.help": (
        "Fewer than 30 sales: the figures are shown, but they move a lot from one sale "
        "to the next.",
        "Moins de 30 ventes : les chiffres sont affichés, mais ils varient beaucoup d'une "
        "vente à l'autre.",
    ),
    # Page 1: trend and table (one entry per period where the French gender differs)
    "sold.trend.title.year": ("Median price per m², by year", "Prix médian au m², par année"),
    "sold.trend.title.quarter": (
        "Median price per m², by quarter",
        "Prix médian au m², par trimestre",
    ),
    "sold.trend.alt.year": (
        "Median price per m² of {place} by year, {start} to {end}, with the middle half "
        "of sales as a band.",
        "Prix médian au m² des {place} par année, de {start} à {end}, avec la moitié "
        "centrale des ventes en bande.",
    ),
    "sold.trend.alt.quarter": (
        "Median price per m² of {place} by quarter, {start} to {end}, with the middle "
        "half of sales as a band.",
        "Prix médian au m² des {place} par trimestre, de {start} à {end}, avec la moitié "
        "centrale des ventes en bande.",
    ),
    "sold.trend.empty": ("No sale in these years.", "Aucune vente sur ces années."),
    "sold.table.title.year": ("Sales per year", "Ventes par année"),
    "sold.table.title.quarter": ("Sales per quarter", "Ventes par trimestre"),
    "sold.table.note.year": (
        "A year below 30 sales carries the low-sample tag.",
        "Une année sous 30 ventes porte l'étiquette «\u00a0Échantillon faible\u00a0».",
    ),
    "sold.table.note.quarter": (
        "A quarter below 30 sales carries the low-sample tag.",
        "Un trimestre sous 30 ventes porte l'étiquette «\u00a0Échantillon faible\u00a0».",
    ),
    "sold.table.sales": ("Sales", "Ventes"),
    "sold.quarter": ("Q{quarter} {year}", "T{quarter} {year}"),
    # Page 1: chart legend and tooltips
    "sold.legend.median": ("Median (sold)", "Médiane (ventes)"),
    "sold.legend.range": ("Typical range", "Fourchette courante"),
    "sold.legend.low": (
        "Low sample (hollow): {detail}",
        "Échantillon faible (point creux) : {detail}",
    ),
    "sold.legend.low.none.year": ("none for {commune}", "aucune pour {commune}"),
    "sold.legend.low.none.quarter": ("none for {commune}", "aucun pour {commune}"),
    "sold.tip.period": ("Period", "Période"),
    "sold.tip.q25": ("25th pct", "25e centile"),
    "sold.tip.q75": ("75th pct", "75e centile"),
    "sold.tip.sales": ("Sales", "Ventes"),
    "sold.tip.note": ("Note", "Note"),
    # Page 1: the twelve communes
    "sold.communes.title": (
        "The twelve communes · {plural} · median €/m², {period}",
        "Les douze communes · {plural} · médiane €/m², {period}",
    ),
    "sold.communes.note": (
        "Selected commune in navy, the others in grey. Each bar uses the same "
        "{window}-month window, ending on the latest sale in the chosen period.",
        "Commune choisie en bleu marine, les autres en gris. Chaque barre porte sur la "
        "même période de {window} mois, qui se termine à la dernière vente de la période "
        "choisie.",
    ),
    "sold.communes.missing": (
        " No sale in this window: {names}.",
        " Aucune vente sur cette période : {names}.",
    ),
    "sold.communes.bar_tip": ("{median} € per m², {sales}", "{median} € le m², {sales}"),
}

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


def t_count(key: str, items: int, /, **values: object) -> str:
    """The singular or plural text of `key` for `items` things: `key.one` or `key.many`
    (as each language counts: French uses the singular for 0 and 1)."""
    return t(f"{key}.{'one' if is_singular(items) else 'many'}", **values)


# --- Grammar ---------------------------------------------------------------------

# Singular and plural of the nouns that are counted on screen, in each language.
NOUNS: dict[str, tuple[tuple[str, str], tuple[str, str]]] = {
    "sale": (("sale", "sales"), ("vente", "ventes")),
    "listing": (("listing", "listings"), ("annonce", "annonces")),
    "year": (("year", "years"), ("année", "années")),
    "quarter": (("quarter", "quarters"), ("trimestre", "trimestres")),
    "month": (("month", "months"), ("mois", "mois")),
    "drop": (("drop", "drops"), ("baisse", "baisses")),
}


def is_singular(count: int) -> bool:
    """French uses the singular for 0 and 1 ("0 vente"), English only for 1."""
    return count in (0, 1) if is_french() else count == 1


def noun(name: str, count: int) -> str:
    """The word for `count` items: "sale"/"sales", "vente"/"ventes".

    French uses the singular for 0 and 1 ("0 vente"), English only for 1.
    """
    english, french = NOUNS[name]
    singular, plural = french if is_french() else english
    return singular if is_singular(count) else plural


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


def located(commune_name: str) -> str:
    """ "in Toulon" / "à Toulon", "au Pradet": where something is, inside a sentence."""
    return in_commune(commune_name) if is_french() else f"in {commune_name}"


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
    "common.commune": ("Commune", "Commune"),
    "common.type": ("Property type", "Type de bien"),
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
    "common.q25": ("25th pct", "25e centile"),
    "common.q75": ("75th pct", "75e centile"),
    "common.sales": ("Sales", "Ventes"),
    "common.note": ("Note", "Note"),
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
    # Words shared by pages 2 and 3
    "common.month": ("Month", "Mois"),
    "common.with_surface": ("With a surface", "Avec surface"),
    "common.listings_with_surface": ("Listings with a surface", "Annonces avec surface"),
    "common.live_listings.one": ("{count} live listing", "{count} annonce en ligne"),
    "common.live_listings.many": ("{count} live listings", "{count} annonces en ligne"),
    # Page 2, asking prices: sidebar
    "asking.type": ("Property type (monthly charts)", "Type de bien (graphiques mensuels)"),
    "asking.rooms": ("Rooms", "Pièces"),
    "asking.rooms.help": (
        "None selected: every listing. Listings with no room count are left out when a "
        "choice is made.",
        "Aucune sélection : toutes les annonces. Les annonces sans nombre de pièces sont "
        "écartées dès qu'un choix est fait.",
    ),
    "asking.dpe": ("Energy rating (DPE)", "Classe énergie (DPE)"),
    "asking.dpe.help": (
        "None selected: every listing. Listings with no rating are left out when a choice is made.",
        "Aucune sélection : toutes les annonces. Les annonces sans classe énergie sont "
        "écartées dès qu'un choix est fait.",
    ),
    "asking.area": ("Area within Toulon", "Quartier de Toulon"),
    "asking.area.none": ("Not available yet", "Pas encore disponible"),
    "asking.area.help": (
        "The listings name only the commune. Whether they carry the area is still to be "
        "researched.",
        "Les annonces ne donnent que la commune. Reste à vérifier si elles indiquent le quartier.",
    ),
    # Page 2: title, subtitle and banner
    "asking.title": ("Asking prices · {commune}", "Prix affichés · {commune}"),
    "asking.subtitle": (
        "What sellers ask on ParuVendu per m², live listings{as_of}. Asking prices, not "
        "sale prices.",
        "Ce que demandent les vendeurs sur ParuVendu au m², annonces en ligne{as_of}. Des "
        "prix affichés, pas des prix de vente.",
    ),
    "asking.as_of": (", as of {date}", ", au {date}"),
    "asking.filtered": (" Filtered: {filters}.", " Filtres : {filters}."),
    "asking.filter.rooms": ("Rooms {rooms}", "Pièces {rooms}"),
    "asking.banner.title": (
        "Live does not mean still for sale",
        "«\u00a0En ligne\u00a0» ne veut pas dire «\u00a0encore à vendre\u00a0»",
    ),
    "asking.banner.text": (
        "Only about 140 Toulon results can be reached and the list shifts between runs, so "
        'a listing can drop out of view without being sold. "Live" means "not marked gone".',
        "Seuls environ 140 résultats pour Toulon sont accessibles et la liste change d'un "
        "passage à l'autre : une annonce peut disparaître de la vue sans avoir été vendue. "
        "«\u00a0En ligne\u00a0» signifie «\u00a0pas marquée comme disparue\u00a0».",
    ),
    # Page 2: the type cards
    "asking.card.live": ("{count} live", "{count} en ligne"),
    "asking.card.none": (
        "No live {plural} listed {located} yet.",
        "Pas encore d'annonce en ligne pour les {plural} {located}.",
    ),
    "asking.card.median": ("median per m²", "médiane au m²"),
    "asking.card.no_surface": (
        "No listing has a surface, so no price per m².",
        "Aucune annonce n'indique de surface, donc pas de prix au m².",
    ),
    "asking.card.range_label": (
        "Typical asking range for {plural}: {q25} to {q75} euros per square metre, median {median}",
        "Fourchette courante des prix affichés pour les {plural} : de {q25} à {q75} euros "
        "le mètre carré, médiane {median}",
    ),
    "asking.card.with_surface": ("with a surface", "avec surface"),
    "asking.card.with_drop": ("with a price drop", "avec baisse de prix"),
    "asking.sample.ok": ("OK", "Correct"),
    "asking.sample.low": ("Low", "Faible"),
    "asking.sample.label": ("sample size", "échantillon"),
    "asking.sample.low_label": ("sample size, {listings}", "échantillon, {listings}"),
    # Page 2: month by month
    "asking.collecting": ("Collecting since {month}", "Collecte depuis {month}"),
    "asking.count.title": ("Live listings, month by month", "Annonces en ligne, mois par mois"),
    "asking.median.title": (
        "Median asking price, month by month",
        "Prix affiché médian, mois par mois",
    ),
    "asking.months.empty": (
        "No listing seen yet for this commune and type.",
        "Aucune annonce vue pour l'instant pour cette commune et ce type.",
    ),
    "asking.count.alt": (
        "Number of {plural} listings seen {located} each month, over the last twelve months.",
        "Nombre d'annonces de {plural} vues {located} chaque mois, sur les douze derniers mois.",
    ),
    "asking.median.alt": (
        "Median asking price per m² of {plural} {located} each month, with the middle half "
        "of the listings.",
        "Prix affiché médian au m² des {plural} {located} chaque mois, avec la moitié "
        "centrale des annonces.",
    ),
    "asking.count.what": ("{count} live {plural} {located}", "{count} {plural} en ligne {located}"),
    "asking.count.first": (
        "One point so far: {what}. The line grows as the scraper runs over the coming months.",
        "Un seul point pour l'instant : {what}. La courbe s'allongera au fil des passages "
        "du scraper dans les mois à venir.",
    ),
    "asking.count.more": (
        "{what} in {month}. A listing counts in every month it was seen.",
        "{what} en {month}. Une annonce compte dans chaque mois où elle a été vue.",
    ),
    "asking.median.caption": (
        "{plural}. Shows whether asking prices rise or fall once a few months are in. The "
        "pale pill holds the middle half of the listings (25th to 75th percentile).{hollow}",
        "{plural}. Montre si les prix affichés montent ou baissent, une fois quelques mois "
        "réunis. La pastille pâle contient la moitié centrale des annonces (du 25e au 75e "
        "centile).{hollow}",
    ),
    "asking.median.hollow": (
        " Hollow squares: fewer than 30 listings with a surface.",
        " Carrés creux : moins de 30 annonces avec surface.",
    ),
    "asking.tip.seen": ("Listings seen", "Annonces vues"),
    # Page 2: price drops and what is not counted
    "asking.drops.title": ("Price drops", "Baisses de prix"),
    "asking.drops.none": (
        "No price drop recorded yet: none of these listings has lowered its price so far.",
        "Aucune baisse de prix enregistrée : aucune de ces annonces n'a baissé son prix "
        "pour l'instant.",
    ),
    "asking.drops.one": (
        "{listings} has lowered its price ({drops} in all).",
        "{listings} a baissé son prix ({drops} au total).",
    ),
    "asking.drops.many": (
        "{listings} have lowered their price ({drops} in all).",
        "{listings} ont baissé leur prix ({drops} au total).",
    ),
    "asking.drops.note": (
        "A drop is a lower price seen on a later run. Rises are not counted.",
        "Une baisse est un prix plus bas vu lors d'un passage suivant. Les hausses ne sont "
        "pas comptées.",
    ),
    "asking.not_counted.title": ("What is not counted", "Ce qui n'est pas compté"),
    "asking.not_counted.unmatched": (
        "{listings} of other types (buildings, parking) or outside the twelve communes: "
        "counted, not priced.",
        "{listings} d'autres types (immeubles, parkings) ou hors des douze communes : dans "
        "le décompte, sans prix.",
    ),
    "asking.not_counted.no_surface.one": (
        "{listings} shown above has no surface, so no price per m².",
        "{listings} ci-dessus sans surface, donc sans prix au m².",
    ),
    "asking.not_counted.no_surface.many": (
        "{listings} shown above have no surface, so no price per m².",
        "{listings} ci-dessus sans surface, donc sans prix au m².",
    ),
    "asking.not_counted.filtered": (
        "{listings} left out by the rooms or DPE filters (another value, or none stated).",
        "Filtres pièces ou DPE : {listings} hors sélection (autre valeur, ou non renseignée).",
    ),
    "asking.not_counted.gone": (
        "Listings marked gone (not seen in two runs): left out, never shown as sold.",
        "Annonces marquées comme disparues (absentes de deux passages) : écartées, jamais "
        "présentées comme vendues.",
    ),
    # Page 3, asking versus sold: sidebar
    "compare.window": ("Sold-price window", "Période des prix de vente"),
    "compare.window.option": (
        "Last {months} months ({period})",
        "Les {months} derniers mois ({period})",
    ),
    # Page 3: title, subtitle, banner
    "compare.title": ("Asking versus sold · {commune}", "Affiché vs Vendu · {commune}"),
    "compare.subtitle": (
        "Typical asking price next to the typical sold price, per m², for the same commune "
        "and type.",
        "Le prix affiché typique à côté du prix de vente typique, au m², pour la même "
        "commune et le même type.",
    ),
    "compare.banner.title": (
        '"Live" does not mean "still for sale".',
        "«\u00a0En ligne\u00a0» ne veut pas dire «\u00a0encore à vendre\u00a0».",
    ),
    "compare.banner.text": (
        "Asking prices come from the listings we can still see; some may already be gone.",
        "Les prix affichés viennent des annonces encore visibles ; certaines ont peut-être "
        "déjà disparu.",
    ),
    # Page 3: cards
    "compare.card.gap": ("Asking above sold", "Écart affiché / vendu"),
    "compare.card.sold": ("Sold median per m²", "Prix de vente médian au m²"),
    "compare.card.asking": ("Asking median per m²", "Prix affiché médian au m²"),
    "compare.card.time": ("Time between the two", "Décalage entre les deux"),
    "compare.card.time.sub": ("Sold data ends {month}", "Les ventes s'arrêtent en {month}"),
    "compare.no_listings_yet": ("No listings yet", "Pas encore d'annonce"),
    "compare.no_gap": (
        "No asking prices for {place} yet, so there is no gap to show.",
        "Pas encore de prix affichés pour les {place}, donc pas d'écart à montrer.",
    ),
    "compare.low_sample": (
        "Low sample ({sales}, {listings})",
        "Échantillon faible ({sales}, {listings})",
    ),
    "compare.low_sample.help": (
        "Fewer than 30 sales or 30 listings with a surface on one side: the gap is shown, "
        "but it can move a lot.",
        "Moins de 30 ventes ou de 30 annonces avec surface d'un côté : l'écart est affiché, "
        "mais il peut varier beaucoup.",
    ),
    # Page 3: the per-type panel
    "compare.types.title": (
        "Median price per m², sold and asking",
        "Prix médian au m², vendu et affiché",
    ),
    "compare.legend.sold": ("Sold (DVF)", "Vendu (DVF)"),
    "compare.legend.asking": ("Asking (listings)", "Affiché (annonces)"),
    "compare.types.empty": (
        "No sold or asking median for {commune} yet.",
        "Pas encore de médiane, vendue ou affichée, pour {commune}.",
    ),
    "compare.no_data": ("No data", "Pas de données"),
    "compare.no_listings": ("no listings", "aucune annonce"),
    "compare.counts.low": (" · low sample", " · échantillon faible"),
    "compare.dot.label": (
        "{place}: {sold}, {asking} euros per square metre",
        "{place} : {sold}, {asking} euros le mètre carré",
    ),
    "compare.dot.sold": ("sold median {value}", "médiane vendue {value}"),
    "compare.dot.no_sold": ("no sold median", "pas de médiane vendue"),
    "compare.dot.asking": ("asking median {value}", "médiane affichée {value}"),
    "compare.dot.no_asking": ("no asking median", "pas de médiane affichée"),
    # Page 3: month by month
    "compare.months.title": ("Month by month · {plural}", "Mois par mois · {plural}"),
    "compare.months.alt": (
        "Monthly median sold price and median asking price per m² of {plural} {located}, "
        "with the months that have no sold data yet shaded.",
        "Prix de vente médian et prix affiché médian au m² des {plural} {located}, mois par "
        "mois, avec en grisé les mois encore sans données de vente.",
    ),
    "compare.months.empty": (
        "No monthly figures for {place} yet.",
        "Pas encore de chiffres mensuels pour les {place}.",
    ),
    "compare.delay.year": ("No sold data yet for {year}", "Pas encore de ventes pour {year}"),
    "compare.delay.month": ("No sold data yet from {month}", "Pas encore de ventes depuis {month}"),
    "compare.delay.why": (
        "DVF is published with a delay of several months",
        "DVF est publié avec plusieurs mois de retard",
    ),
    "compare.months.both.one": (
        "The monthly gap appears for months that have both a sold and an asking figure: "
        "{count} month does so far.",
        "L'écart mensuel apparaît pour les mois qui ont à la fois un chiffre vendu et un "
        "chiffre affiché : {count} mois pour l'instant.",
    ),
    "compare.months.both.many": (
        "The monthly gap appears for months that have both a sold and an asking figure: "
        "{count} months do so far.",
        "L'écart mensuel apparaît pour les mois qui ont à la fois un chiffre vendu et un "
        "chiffre affiché : {count} mois pour l'instant.",
    ),
    "compare.months.none": (
        "The monthly gap appears for months that have both a sold and an asking figure. "
        "None does yet{first}.",
        "L'écart mensuel apparaît pour les mois qui ont à la fois un chiffre vendu et un "
        "chiffre affiché. Aucun pour l'instant{first}.",
    ),
    "compare.months.first": (
        ": the first should come when DVF covers {month}",
        " : le premier devrait arriver quand DVF couvrira {month}",
    ),
    "compare.tip.sold": ("Sold median €/m²", "Médiane vendue €/m²"),
    "compare.tip.asking": ("Asking median €/m²", "Médiane affichée €/m²"),
    # Page 3: the note
    "compare.note.title": (
        "What this gap is, and what it is not",
        "Ce que mesure cet écart, et ce qu'il ne mesure pas",
    ),
    "compare.note.dates": (
        " (sold data ends on {sold_end}, the listings are from {as_of})",
        " (les ventes s'arrêtent au {sold_end}, les annonces datent du {as_of})",
    ),
    "compare.note.text": (
        "It is the difference between the typical asking price and the typical sold price. "
        "It is **not a negotiation margin**: we cannot match a listing to its sale (the sold "
        "data has no address, and a listing that disappears is not known to be sold). It "
        "also contains price movement over time{dates} and a different mix of properties.",
        "C'est la différence entre le prix affiché typique et le prix de vente typique. Ce "
        "n'est **pas une marge de négociation** : on ne peut pas relier une annonce à sa "
        "vente (les données de vente n'ont pas d'adresse, et une annonce qui disparaît n'est "
        "pas forcément vendue). L'écart contient aussi l'évolution des prix dans le "
        "temps{dates} et un mélange de biens différent.",
    ),
}

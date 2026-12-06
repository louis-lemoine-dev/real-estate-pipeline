"""From a listing and its insight to the content of a Notion card (roadmap 6.2.2).

Pure functions: nothing here contacts Notion or the database. The caller reads the rows
(a listing, its current `ok` insight, its price-change events) and gets back what to send:
the card's pipeline-owned fields, its cover, and a dated section for the page body. Sending
it is `notion/client.py`; choosing between creating and updating is 6.3.

Design and its reasons: `decisions.md`, "Notion sync, step 6.2.2".

**The owner's own fields are never produced here:** Triage, Notes, the "Démarrer le process" button,
"Bien" and "Re-post possible de" are not in the result, so an update cannot overwrite them.
"Prix au m²" is a Notion formula, so it is not sent either.

**Statut annonce comes from the caller:** whether a card is Nouvelle, Prix modifié, Retirée or
Réapparue depends on the card already in Notion (6.3).

The field names are constants, and `schema_problems` compares a card with the real field
names, types and choices of the Pipeline database (a copy is saved for the tests).
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from real_estate_pipeline.insights.prompt import vision_photo_url
from real_estate_pipeline.insights.store import tidy_description

PARIS = ZoneInfo("Europe/Paris")

# --- Pipeline database field names (exactly as in Notion) -------------------------------------

F_NAME = "Nom"
F_ID = "ID ParuVendu"
F_URL = "Lien annonce"
F_PRICE = "Prix affiché"
F_SURFACE = "Surface"
F_ROOMS = "# Pièces"
F_BEDROOMS = "# Chambres"
F_TYPE = "Type de bien"
F_DPE = "DPE"
F_FEATURES = "Caractéristiques"
F_LAND = "Terrain"
F_LOCATION = "Localisation (Annonce)"
F_SEEN = "Vue le"
F_STATUS = "Statut annonce"
F_WITHDRAWN = "Retirée le"
F_INITIAL_PRICE = "Prix initial"
F_DROPS = "Nb baisses"
F_LAST_CHANGE = "Dernière variation"
F_PHOTOS = "Photos"
F_MEDIAN = "Médiane des ventes"
F_GAP = "Écart vs ventes"
F_RANGE_LOW = "Fourchette basse"
F_RANGE_HIGH = "Fourchette haute"
F_COMPARABLES = "Nb ventes comparables"
F_LOW_SAMPLE = "Échantillon faible"
F_VERDICT = "Verdict"
F_STRENGTHS = "Points forts"
F_WEAKNESSES = "Points faibles"
F_ACTION = "Action suggérée"
F_REASON = "Raison de l'action"
F_QUARTIER = "Quartier"
F_QUOTE = "Citation quartier"
F_MODEL = "Modèle"
F_INSIGHT_DATE = "Insight du"
F_ANALYSED_PRICE = "Prix analysé"

# The fields this module sends. Everything else in the database is the owner's, a Notion formula,
# a button or filled by later work, and is never sent.
PIPELINE_FIELDS = (
    F_NAME, F_ID, F_URL, F_PRICE, F_SURFACE, F_ROOMS, F_BEDROOMS, F_TYPE, F_DPE, F_FEATURES,
    F_LAND, F_LOCATION, F_SEEN, F_STATUS, F_WITHDRAWN, F_INITIAL_PRICE, F_DROPS, F_LAST_CHANGE,
    F_PHOTOS, F_MEDIAN, F_GAP, F_RANGE_LOW, F_RANGE_HIGH, F_COMPARABLES, F_LOW_SAMPLE, F_VERDICT,
    F_STRENGTHS, F_WEAKNESSES, F_ACTION, F_REASON, F_QUARTIER, F_QUOTE, F_MODEL, F_INSIGHT_DATE,
    F_ANALYSED_PRICE,
)  # fmt: skip
LOUIS_FIELDS = ("Triage", "Notes", "Démarrer le process", "Bien", "Re-post possible de")
FORMULA_FIELDS = ("Prix au m²",)

STATUS_NEW = "Nouvelle"
STATUS_PRICE_CHANGED = "Prix modifié"
STATUS_WITHDRAWN = "Retirée"
STATUS_REAPPEARED = "Réapparue"
STATUSES = (STATUS_NEW, STATUS_PRICE_CHANGED, STATUS_WITHDRAWN, STATUS_REAPPEARED)

VERDICT_LABELS = {
    "attractive": "Attractif",
    "fair": "Correct",
    "expensive": "Cher",
    "cannot_judge": "Impossible à juger",
}
ACTION_LABELS = {
    "visit": "Visiter",
    "ask_questions": "Poser des questions",
    "watch": "Surveiller",
    "skip": "Passer",
}
SOURCE_LABELS = {"listing": "annonce", "sales": "ventes", "photos": "photos"}
UNKNOWN_QUARTIER = "unknown"

DPE_LETTERS = ("A", "B", "C", "D", "E", "F", "G")
PHOTO_WIDTH = 1000
MAX_TEXT = 2000  # Notion: characters in one text object
MAX_PROPERTY_TEXT = 1900  # a little under it, so an ellipsis always fits
MONTHS = (
    "janv.", "févr.", "mars", "avr.", "mai", "juin",
    "juil.", "août", "sept.", "oct.", "nov.", "déc.",
)  # fmt: skip


@dataclass
class Card:
    """What to send to Notion for one listing."""

    properties: dict[str, Any]
    cover_url: str | None
    section: list[dict[str, Any]]  # dated page-body section, to append when the insight is new
    warnings: list[str] = field(default_factory=list)


# --- small value helpers ----------------------------------------------------------------------


def _number(value: Any) -> float | None:
    if value is None:
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(result) or math.isinf(result) else result


def _integer(value: Any) -> int | None:
    number = _number(value)
    return None if number is None else round(number)


def _paris_date(value: Any) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        moment = value if value.tzinfo else value.replace(tzinfo=ZoneInfo("UTC"))
        return moment.astimezone(PARIS).date()
    if isinstance(value, date):
        return value
    return None


def french_number(value: float, decimals: int = 0) -> str:
    """12345.6 -> "12 346": spaces between thousands, a comma for decimals, like the dashboard."""
    text = f"{abs(value):,.{decimals}f}".replace(",", " ").replace(".", ",")
    return f"-{text}" if round(value, decimals) < 0 else text


def french_euros(value: float) -> str:
    """An amount in French style: "58 164 €"."""
    return f"{french_number(value)} €"


def french_date(value: date) -> str:
    """A date in short French form: "5 déc. 2026"."""
    return f"{value.day} {MONTHS[value.month - 1]} {value.year}"


def _truncate(text: str, limit: int = MAX_PROPERTY_TEXT) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _text(text: str) -> dict[str, Any]:
    return {"rich_text": [{"type": "text", "text": {"content": _truncate(text)}}] if text else []}


def _number_value(value: float | None) -> dict[str, Any]:
    return {"number": value}


def _select(name: str | None) -> dict[str, Any]:
    return {"select": {"name": name} if name else None}


def _date_value(value: date | None) -> dict[str, Any]:
    return {"date": {"start": value.isoformat()} if value else None}


# --- the fields -------------------------------------------------------------------------------


def property_type_label(listing: Mapping[str, Any]) -> str | None:
    """Studio, T2, T3, T4+ or Maison; None for anything else (land, garage...)."""
    kind = listing.get("property_type")
    rooms = _integer(listing.get("rooms"))
    if kind == "Maison":
        return "Maison"
    if kind != "Appartement" or rooms is None or rooms < 1:
        return None
    return "Studio" if rooms == 1 else f"T{rooms}" if rooms <= 3 else "T4+"


def town(location: Any) -> str:
    """ "(10€/m²) Le Revest-les-Eaux (83)" -> "Le Revest-les-Eaux"."""
    if not isinstance(location, str):
        return ""
    text = re.sub(r"^\s*\([^)]*€\s*/\s*m²\)\s*", "", location)
    return re.sub(r"\s*\(\d{2,3}\)\s*$", "", text).strip()


def card_title(listing: Mapping[str, Any]) -> str:
    """ "Studio 35 m² · Toulon · 99 900 €"; parts the listing does not have are left out."""
    label = property_type_label(listing) or str(listing.get("property_type") or "Bien")
    surface = _number(listing.get("surface_m2"))
    parts = []
    if surface:
        digits = 0 if surface == int(surface) else 1
        parts.append(f"{label} {french_number(surface, digits)} m²")
    else:
        parts.append(label)
    if place := town(listing.get("location")):
        parts.append(place)
    price = _number(listing.get("price"))
    if price is not None:
        parts.append(french_euros(price))
    return " · ".join(parts)


def price_history(
    listing: Mapping[str, Any], events: Sequence[Mapping[str, Any]]
) -> tuple[float | None, int, float | None]:
    """(initial price, number of drops, last change as a fraction), from the price events."""
    ordered = sorted(events, key=lambda event: event["detected_at"])
    initial = _number(ordered[0]["old_price"]) if ordered else _number(listing.get("price"))
    drops = sum(1 for event in ordered if (_number(event.get("delta_eur")) or 0) < 0)
    last = None
    if ordered:
        pct = _number(ordered[-1].get("delta_pct"))
        last = None if pct is None else round(pct / 100, 6)
    return initial, drops, last


def points_text(points: Any) -> str:
    """One line per point with its source: "Quiet street (annonce)"."""
    lines = []
    for point in points or []:
        source = SOURCE_LABELS.get(str(point.get("source")), str(point.get("source")))
        lines.append(f"• {point.get('text', '').strip()} ({source})")
    return "\n".join(lines)


def photo_files(listing: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The listing's photos as Notion "files" values (external links, in the card's order)."""
    urls = _photo_links(listing)
    return [
        {
            "name": f"Photo {number}",
            "type": "external",
            "external": {"url": vision_photo_url(url, PHOTO_WIDTH)},
        }
        for number, url in enumerate(urls, start=1)
    ]


def _photo_links(listing: Mapping[str, Any]) -> list[str]:
    value = listing.get("photo_urls")
    if value is None or isinstance(value, (str, float)):
        return []
    return [url for url in list(value) if isinstance(url, str) and url]


def build_card(
    listing: Mapping[str, Any],
    insight: Mapping[str, Any],
    events: Sequence[Mapping[str, Any]],
    quartier_pages: Mapping[str, str],
    *,
    status: str,
) -> Card:
    """The pipeline-owned content of one card.

    `insight` is the listing's current `ok` row of `listing_insights`; `events` its
    `price_change_events`; `quartier_pages` maps each Quartiers page title to its page id;
    `status` is the Statut annonce chosen by the caller.

    Raises:
        ValueError: the status or the insight's verdict or action is not a known value.
    """
    if status not in STATUSES:
        raise ValueError(f"Statut annonce {status!r} is not one of {STATUSES}")
    if insight.get("status") != "ok":
        raise ValueError("a card needs a current successful insight")
    verdict = VERDICT_LABELS.get(str(insight.get("verdict")))
    action = ACTION_LABELS.get(str(insight.get("suggested_action")))
    if verdict is None or action is None:
        raise ValueError(
            f"unknown verdict {insight.get('verdict')!r}"
            f" or action {insight.get('suggested_action')!r}"
        )

    warnings: list[str] = []
    listing_id = str(listing["id"])
    surface = _number(listing.get("surface_m2"))
    initial, drops, last_change = price_history(listing, events)

    def total(per_m2: Any) -> float | None:
        value = _number(per_m2)
        return None if value is None or surface is None else round(value * surface)

    gap = _number(insight.get("gap_pct"))
    quartier = str(insight.get("quartier") or "")
    quartier_ids: list[dict[str, str]] = []
    if quartier and quartier != UNKNOWN_QUARTIER:
        if quartier in quartier_pages:
            quartier_ids = [{"id": quartier_pages[quartier]}]
        else:
            warnings.append(f"{listing_id}: quartier {quartier!r} is not in the Quartiers database")

    features = [
        label
        for label, key in (
            ("Balcon", "has_balcon"),
            ("Ascenseur", "has_ascenseur"),
            ("Garage", "has_garage"),
        )
        if listing.get(key)
    ]
    dpe = listing.get("dpe")
    files = photo_files(listing)

    properties: dict[str, Any] = {
        F_NAME: {"title": [{"type": "text", "text": {"content": card_title(listing)}}]},
        F_ID: _text(listing_id),
        F_URL: {"url": listing.get("url") or None},
        F_PRICE: _number_value(_integer(listing.get("price"))),
        F_SURFACE: _number_value(surface),
        F_ROOMS: _number_value(_integer(listing.get("rooms"))),
        F_BEDROOMS: _number_value(_integer(listing.get("chambres"))),
        F_TYPE: _select(property_type_label(listing)),
        F_DPE: _select(dpe if dpe in DPE_LETTERS else None),
        F_FEATURES: {"multi_select": [{"name": name} for name in features]},
        F_LAND: _number_value(_number(listing.get("terrain_m2"))),
        F_LOCATION: _text(str(listing.get("location") or "")),
        F_SEEN: _date_value(_paris_date(listing.get("first_seen_at"))),
        F_STATUS: {"status": {"name": status}},
        F_WITHDRAWN: _date_value(_paris_date(listing.get("delisted_at"))),
        F_INITIAL_PRICE: _number_value(initial),
        F_DROPS: _number_value(drops),
        F_LAST_CHANGE: _number_value(last_change),
        F_PHOTOS: {"files": files},
        F_MEDIAN: _number_value(_number(insight.get("median_price_m2"))),
        F_GAP: _number_value(None if gap is None else round(gap / 100, 6)),
        F_RANGE_LOW: _number_value(total(insight.get("range_low_price_m2"))),
        F_RANGE_HIGH: _number_value(total(insight.get("range_high_price_m2"))),
        F_COMPARABLES: _number_value(_integer(insight.get("comparable_count"))),
        F_LOW_SAMPLE: {"checkbox": bool(insight.get("low_sample"))},
        F_VERDICT: _select(verdict),
        F_STRENGTHS: _text(points_text(insight.get("strengths"))),
        F_WEAKNESSES: _text(points_text(insight.get("weaknesses"))),
        F_ACTION: _select(action),
        F_REASON: _text(str(insight.get("action_reason") or "")),
        F_QUARTIER: {"relation": quartier_ids},
        F_QUOTE: _text(str(insight.get("quartier_quote") or "")),
        F_MODEL: _text(str(insight.get("model") or "")),
        F_INSIGHT_DATE: _date_value(_paris_date(insight.get("created_at"))),
        F_ANALYSED_PRICE: _number_value(_integer(insight.get("price_analysed"))),
    }
    for name in ("strengths", "weaknesses"):
        full = points_text(insight.get(name))
        if len(full) > MAX_PROPERTY_TEXT:
            warnings.append(f"{listing_id}: {name} cut short in the field (full text in the page)")
    cover = files[0]["external"]["url"] if files else None
    return Card(properties, cover, insight_section(listing, insight), warnings)


# --- page body --------------------------------------------------------------------------------


def _rich(text: str, *, bold: bool = False) -> list[dict[str, Any]]:
    """Text as rich-text objects of at most 2,000 characters each."""
    pieces = [text[i : i + MAX_TEXT] for i in range(0, len(text), MAX_TEXT)] or [""]
    return [
        {
            "type": "text",
            "text": {"content": piece},
            **({"annotations": {"bold": True}} if bold else {}),
        }
        for piece in pieces
    ]


def _block(kind: str, text: str, *, bold: bool = False) -> dict[str, Any]:
    return {"object": "block", "type": kind, kind: {"rich_text": _rich(text, bold=bold)}}


def insight_section(listing: Mapping[str, Any], insight: Mapping[str, Any]) -> list[dict[str, Any]]:
    """A dated section for the bottom of the page: the analysis and the listing's description.

    New sections are added below the old ones and nothing is deleted, so the history of
    opinions, and anything the owner writes in the page, stays.
    """
    when = _paris_date(insight.get("created_at"))
    surface = _number(listing.get("surface_m2"))
    price = _number(insight.get("price_analysed"))
    heading = f"Insight du {french_date(when)}" if when else "Insight"
    blocks: list[dict[str, Any]] = [
        {"object": "block", "type": "divider", "divider": {}},
        _block("heading_2", f"{heading} · {insight.get('model', '')}".rstrip(" ·")),
        _block(
            "paragraph",
            f"Verdict : {VERDICT_LABELS.get(str(insight.get('verdict')), '?')}"
            f" · Action suggérée : {ACTION_LABELS.get(str(insight.get('suggested_action')), '?')}",
            bold=True,
        ),
    ]
    if insight.get("action_reason"):
        blocks.append(_block("paragraph", str(insight["action_reason"])))

    figures = []
    if price is not None:
        per_m2 = f" ({french_euros(price / surface)}/m²)" if surface else ""
        figures.append(f"Prix analysé : {french_euros(price)}{per_m2}")
    median = _number(insight.get("median_price_m2"))
    if median is not None:
        figures.append(f"Médiane des ventes : {french_euros(median)}/m²")
    gap = _number(insight.get("gap_pct"))
    if gap is not None:
        figures.append(f"Écart : {'+' if gap > 0 else ''}{french_number(gap, 1)} %")
    low, high = (
        _number(insight.get("range_low_price_m2")),
        _number(insight.get("range_high_price_m2")),
    )
    if low is not None and high is not None and surface:
        figures.append(
            f"Fourchette (25e à 75e centile) : {french_euros(round(low * surface))}"
            f" à {french_euros(round(high * surface))}"
        )
    count = _integer(insight.get("comparable_count"))
    if count is not None:
        sales_from, sales_to = insight.get("sales_from"), insight.get("sales_to")
        period = (
            f" du {french_date(sales_from)} au {french_date(sales_to)}"
            if isinstance(sales_from, date) and isinstance(sales_to, date)
            else ""
        )
        figures.append(f"{count} ventes comparables{period}")
    if insight.get("low_sample"):
        figures.append("Échantillon faible : à prendre avec prudence")
    blocks.append(_block("paragraph", "\n".join(figures)))

    for title, name in (("Points forts", "strengths"), ("Points faibles", "weaknesses")):
        blocks.append(_block("heading_3", title))
        for point in insight.get(name) or []:
            source = SOURCE_LABELS.get(str(point.get("source")), str(point.get("source")))
            blocks.append(
                _block("bulleted_list_item", f"{point.get('text', '').strip()} ({source})")
            )

    quartier = str(insight.get("quartier") or "")
    if quartier and quartier != UNKNOWN_QUARTIER:
        quote = insight.get("quartier_quote")
        blocks.append(
            _block("paragraph", f"Quartier : {quartier}" + (f" — « {quote} »" if quote else ""))
        )

    description = tidy_description(listing.get("description"))
    if description:
        blocks.append(_block("heading_3", "Description de l'annonce"))
        blocks.append(_block("paragraph", description))
    return blocks


# --- checking a card against the real database -------------------------------------------------


def schema_problems(
    properties: Mapping[str, Any], schema: Mapping[str, Mapping[str, Any]]
) -> list[str]:
    """What would make Notion refuse these fields, found without calling Notion.

    `schema` maps each field name to {"type": ..., "options": [...]} (the Pipeline data source
    as `NotionClient.retrieve_data_source` returns it, boiled down; see `schema_from_data_source`).
    """
    problems = []
    for name, value in properties.items():
        spec = schema.get(name)
        if spec is None:
            problems.append(f"{name}: no such field in the database")
            continue
        kind = spec["type"]
        if kind not in value:
            problems.append(f"{name}: the database field is {kind!r}, the value is {sorted(value)}")
            continue
        options = spec.get("options")
        if options is None:
            continue
        inner = value[kind]
        chosen = inner if isinstance(inner, list) else [inner]
        for item in chosen:
            if item is not None and item.get("name") not in options:
                problems.append(f"{name}: {item.get('name')!r} is not one of {options}")
    return problems


def schema_from_data_source(data_source: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Boil `retrieve_data_source`'s answer down to field name -> type and choices."""
    schema: dict[str, dict[str, Any]] = {}
    for name, spec in data_source["properties"].items():
        entry: dict[str, Any] = {"type": spec["type"]}
        if spec["type"] in ("select", "multi_select", "status"):
            entry["options"] = [option["name"] for option in spec[spec["type"]]["options"]]
        schema[name] = entry
    return schema

"""One sync run from Supabase to the Notion Pipeline database (roadmap 6.3.1 to 6.3.3).

Design and its reasons: `decisions.md`, "Notion sync, step 6.3".

A run reads both sides, then handles each listing on its own:

1. **Supabase:** every listing with a successful insight, its newest `ok` insight and its
   price changes.
2. **Notion:** every Pipeline card (the fields compared below) and the Quartiers pages.
3. **Before any write,** one card is checked against the live database fields; a mismatch
   stops the run with nothing written.
4. **Per listing,** matched by "ID ParuVendu" only (6.3.1):
   - no card: create one with its first analysis in the page, unless the listing is already
     withdrawn (nothing to triage);
   - a card: choose the Statut annonce, compare every pipeline-owned field with the card and
     send only what differs (6.3.2). A price change, a withdrawal or a reappearance adds a dated
     note at the bottom of the page; a new insight adds a new analysis section. Nothing in the
     page is deleted and the owner's own fields are never sent.
   - two cards with the same ID (should not happen): the oldest is updated, a warning names the
     others, and no third is created.
5. A Notion error on one listing marks that listing failed and the run goes on; the next run
   compares again and fixes what is still different. There is no sync table.

**Order of writes on an update:** the page notes and section first, then the fields. If the
fields then fail, the next run sees the insight still differing and adds the section again: a
possible duplicate section was preferred to a possibly missing analysis.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any, Protocol

from sqlalchemy import MetaData, Table, select
from sqlalchemy.engine import Engine

from real_estate_pipeline.notion.cards import (
    F_ACTION,
    F_ANALYSED_PRICE,
    F_ID,
    F_INSIGHT_DATE,
    F_MODEL,
    F_PRICE,
    F_QUOTE,
    F_REASON,
    F_STATUS,
    F_STRENGTHS,
    F_VERDICT,
    F_WEAKNESSES,
    PARIS,
    PIPELINE_FIELDS,
    STATUS_NEW,
    STATUS_PRICE_CHANGED,
    STATUS_REAPPEARED,
    STATUS_WITHDRAWN,
    Card,
    build_card,
    french_date,
    french_euros,
    french_number,
    schema_from_data_source,
    schema_problems,
)
from real_estate_pipeline.notion.client import NotionError

logger = logging.getLogger(__name__)

# Not secrets: these ids are useless without the key and the sharing the owner controls.
PIPELINE_DATA_SOURCE_ID = "42d50849-ad7e-8154-a173-000b14d593c8"
QUARTIERS_DATA_SOURCE_ID = "27050849-ad7e-801b-83b3-000bf873f3a3"

# A change in any of these means the card shows a different insight: add a new section.
INSIGHT_FIELDS = (
    F_INSIGHT_DATE,
    F_ANALYSED_PRICE,
    F_VERDICT,
    F_ACTION,
    F_REASON,
    F_STRENGTHS,
    F_WEAKNESSES,
    F_MODEL,
    F_QUOTE,
)

CREATED = "created"
UPDATED = "updated"
UNCHANGED = "unchanged"
FAILED = "failed"
SKIPPED_WITHDRAWN = "skipped_withdrawn"
WOULD_CREATE = "would_create"
WOULD_UPDATE = "would_update"
NOT_RUN_LIMIT = "not_run_limit"


class NotionApi(Protocol):
    """The calls of `NotionClient` the sync uses (a fake in the tests)."""

    def retrieve_data_source(self, data_source_id: str) -> dict[str, Any]: ...

    def query_data_source(
        self,
        data_source_id: str,
        *,
        properties: Sequence[str],
        filter: Mapping[str, Any] | None = None,
    ) -> list[dict[str, Any]]: ...

    def create_page(
        self,
        data_source_id: str,
        properties: Mapping[str, Any],
        *,
        cover_url: str | None = None,
        children: Sequence[Mapping[str, Any]] = (),
    ) -> dict[str, Any]: ...

    def update_page(
        self, page_id: str, properties: Mapping[str, Any], *, cover_url: str | None = None
    ) -> dict[str, Any]: ...

    def append_blocks(self, block_id: str, children: Sequence[Mapping[str, Any]]) -> int: ...


class SyncAborted(RuntimeError):
    """The run stopped before writing anything (the database does not match the code)."""


@dataclass
class SyncItem:
    """One listing to sync: the listing row, its newest `ok` insight and its price changes."""

    listing: dict[str, Any]
    insight: dict[str, Any]
    events: list[dict[str, Any]] = field(default_factory=list)

    @property
    def listing_id(self) -> str:
        """The ParuVendu id, as text (the key that matches a card to its listing)."""
        return str(self.listing["id"])


@dataclass
class ExistingCard:
    """A card already in the Pipeline database, as read at the start of the run."""

    page_id: str
    created_time: str
    properties: dict[str, Any]
    cover_url: str | None


@dataclass
class SyncOutcome:
    """What happened to one listing: its outcome, the fields sent and any error or warning."""

    listing_id: str
    outcome: str
    status: str | None = None
    fields: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    new_section: bool = False
    error: str | None = None
    warnings: list[str] = field(default_factory=list)


@dataclass
class SyncResult:
    """A whole sync run: one outcome per listing, plus the run-level warnings."""

    dry_run: bool
    outcomes: list[SyncOutcome] = field(default_factory=list)
    cards_in_notion: int = 0
    warnings: list[str] = field(default_factory=list)

    def count(self, outcome: str) -> int:
        """How many listings ended with `outcome` (one of the outcome constants)."""
        return sum(1 for item in self.outcomes if item.outcome == outcome)


# --- comparing a value we would send with the value Notion holds ------------------------------


def _plain_text(pieces: Iterable[Mapping[str, Any]] | None) -> str:
    text = ""
    for piece in pieces or []:
        if "plain_text" in piece:
            text += str(piece["plain_text"])
        else:
            text += str((piece.get("text") or {}).get("content", ""))
    return text


def _page_id(value: str) -> str:
    return value.replace("-", "").lower()


def comparable(value: Mapping[str, Any] | None) -> Any:
    """A property value reduced to a plain Python value, the same for what we send and what
    Notion returns (which adds plain_text, annotations, ids, dashes in page ids...).

    Empty text and empty lists count as no value, like a field Notion leaves out.
    """
    reduced = _reduce(value)
    return None if reduced in ("", []) else reduced


def _reduce(value: Mapping[str, Any] | None) -> Any:
    if not value:
        return None
    kind = value.get("type") or next(iter(value))
    inner = value.get(kind)
    if kind in ("title", "rich_text"):
        return _plain_text(inner)
    if kind == "number":
        return None if inner is None else round(float(inner), 6)
    if kind in ("select", "status"):
        return None if not inner else inner.get("name")
    if kind == "multi_select":
        return sorted(item.get("name") for item in inner or [])
    if kind == "date":
        return None if not inner else inner.get("start")
    if kind == "checkbox":
        return bool(inner)
    if kind == "url":
        return inner or None
    if kind == "files":
        urls = []
        for item in inner or []:
            source = item.get("external") or item.get("file") or {}
            urls.append(source.get("url"))
        return urls
    if kind == "relation":
        return sorted(_page_id(str(item.get("id"))) for item in inner or [])
    return inner


def changed_fields(desired: Mapping[str, Any], current: Mapping[str, Any]) -> dict[str, Any]:
    """The desired fields whose value differs from the card's current one."""
    return {
        name: value
        for name, value in desired.items()
        if comparable(value) != comparable(current.get(name))
    }


# --- status and dated notes -------------------------------------------------------------------


def _is_withdrawn(listing: Mapping[str, Any]) -> bool:
    value = listing.get("delisted_at")
    return value is not None and value == value  # NaN/NaT compare unequal to themselves


def choose_status(card: ExistingCard | None, listing: Mapping[str, Any]) -> str:
    """Nouvelle for a new card; then Retirée, Réapparue or Prix modifié; else unchanged."""
    if card is None:
        return STATUS_NEW
    current = comparable(card.properties.get(F_STATUS)) or STATUS_NEW
    if _is_withdrawn(listing):
        return STATUS_WITHDRAWN
    if current == STATUS_WITHDRAWN:
        return STATUS_REAPPEARED
    card_price = comparable(card.properties.get(F_PRICE))
    listing_price = listing.get("price")
    if (
        card_price is not None
        and listing_price is not None
        and round(float(listing_price), 6) != card_price
    ):
        return STATUS_PRICE_CHANGED
    return current


def _paragraph(text: str) -> dict[str, Any]:
    return {
        "object": "block",
        "type": "paragraph",
        "paragraph": {"rich_text": [{"type": "text", "text": {"content": text}}]},
    }


def dated_notes(
    card: ExistingCard, listing: Mapping[str, Any], status: str, today: date
) -> list[str]:
    """Short dated lines for what changed on the listing since the card was last synced."""
    notes = []
    old_status = comparable(card.properties.get(F_STATUS))
    old_price = comparable(card.properties.get(F_PRICE))
    new_price = listing.get("price")
    when = french_date(today)
    if old_price is not None and new_price is not None and float(new_price) != old_price:
        change = (float(new_price) - old_price) / old_price * 100 if old_price else 0.0
        sign = "+" if change > 0 else ""
        notes.append(
            f"{when} : prix {french_euros(old_price)} → {french_euros(float(new_price))}"
            f" ({sign}{french_number(change, 1)} %)"
        )
    if status == STATUS_WITHDRAWN and old_status != STATUS_WITHDRAWN:
        notes.append(f"{when} : annonce retirée de ParuVendu")
    if status == STATUS_REAPPEARED and old_status == STATUS_WITHDRAWN:
        notes.append(f"{when} : annonce réapparue sur ParuVendu")
    return notes


# --- reading Notion ---------------------------------------------------------------------------


def read_cards(client: NotionApi, data_source_id: str) -> dict[str, list[ExistingCard]]:
    """Every Pipeline card, grouped by ID ParuVendu, oldest first within a group."""
    pages = client.query_data_source(data_source_id, properties=list(PIPELINE_FIELDS))
    grouped: dict[str, list[ExistingCard]] = {}
    for page in pages:
        properties = page.get("properties", {})
        listing_id = comparable(properties.get(F_ID))
        if not listing_id:
            continue  # a card made by hand: not the pipeline's
        cover = page.get("cover") or {}
        grouped.setdefault(listing_id, []).append(
            ExistingCard(
                page_id=page["id"],
                created_time=str(page.get("created_time", "")),
                properties=properties,
                cover_url=(cover.get("external") or {}).get("url"),
            )
        )
    for cards in grouped.values():
        cards.sort(key=lambda card: card.created_time)
    return grouped


def read_quartiers(client: NotionApi, data_source_id: str) -> dict[str, str]:
    """Quartier title -> page id."""
    pages = client.query_data_source(data_source_id, properties=["title"])
    quartiers = {}
    for page in pages:
        for prop in page.get("properties", {}).values():
            if prop.get("type") == "title":
                quartiers[_plain_text(prop.get("title")).strip()] = page["id"]
    return quartiers


# --- one listing ------------------------------------------------------------------------------


def sync_one(
    item: SyncItem,
    cards: Sequence[ExistingCard],
    quartiers: Mapping[str, str],
    client: NotionApi | None,
    *,
    data_source_id: str,
    today: date,
    dry_run: bool,
) -> SyncOutcome:
    """Create or update the card of one listing. Never raises for a Notion or data problem."""
    outcome = SyncOutcome(item.listing_id, FAILED)
    try:
        card = cards[0] if cards else None
        if len(cards) > 1:
            others = ", ".join(c.page_id for c in cards[1:])
            outcome.warnings.append(
                f"{item.listing_id}: {len(cards)} cards share this ID; updating the oldest,"
                f" please check {others}"
            )
        if card is None and _is_withdrawn(item.listing):
            outcome.outcome = SKIPPED_WITHDRAWN
            return outcome

        status = choose_status(card, item.listing)
        built: Card = build_card(item.listing, item.insight, item.events, quartiers, status=status)
        outcome.status = status
        outcome.warnings.extend(built.warnings)

        if card is None:
            outcome.fields = list(built.properties)
            outcome.new_section = True
            if dry_run or client is None:
                outcome.outcome = WOULD_CREATE
                return outcome
            client.create_page(
                data_source_id, built.properties, cover_url=built.cover_url, children=built.section
            )
            outcome.outcome = CREATED
            return outcome

        changes = changed_fields(built.properties, card.properties)
        cover = built.cover_url if built.cover_url and built.cover_url != card.cover_url else None
        outcome.fields = list(changes) + (["cover"] if cover else [])
        outcome.notes = dated_notes(card, item.listing, status, today)
        outcome.new_section = any(name in changes for name in INSIGHT_FIELDS)
        if not outcome.fields and not outcome.notes and not outcome.new_section:
            outcome.outcome = UNCHANGED
            return outcome
        if dry_run or client is None:
            outcome.outcome = WOULD_UPDATE
            return outcome
        blocks = [_paragraph(note) for note in outcome.notes]
        if outcome.new_section:
            blocks.extend(built.section)
        if blocks:
            client.append_blocks(card.page_id, blocks)
        if changes or cover:
            client.update_page(card.page_id, changes, cover_url=cover)
        outcome.outcome = UPDATED
        return outcome
    except (NotionError, ValueError) as error:
        outcome.outcome = FAILED
        outcome.error = str(error)
        logger.warning("Listing %s not synced: %s", item.listing_id, error)
        return outcome


# --- the run ----------------------------------------------------------------------------------


def sync_items(
    items: Sequence[SyncItem],
    client: NotionApi,
    *,
    dry_run: bool = False,
    limit: int | None = None,
    now: datetime | None = None,
    pipeline_id: str = PIPELINE_DATA_SOURCE_ID,
    quartiers_id: str = QUARTIERS_DATA_SOURCE_ID,
) -> SyncResult:
    """Sync these listings. Reading Notion or a schema mismatch raises before any write;
    after that, a problem on one listing is recorded and the run goes on."""
    today = (now or datetime.now(UTC)).astimezone(PARIS).date()
    result = SyncResult(dry_run=dry_run)
    cards_by_id = read_cards(client, pipeline_id)
    result.cards_in_notion = sum(len(cards) for cards in cards_by_id.values())
    quartiers = read_quartiers(client, quartiers_id)
    ordered = sorted(items, key=lambda item: item.listing_id)
    if ordered:
        _check_schema(client, pipeline_id, ordered[0], quartiers)
    for index, item in enumerate(ordered):
        if limit is not None and index >= limit:
            result.outcomes.append(SyncOutcome(item.listing_id, NOT_RUN_LIMIT))
            continue
        outcome = sync_one(
            item,
            cards_by_id.get(item.listing_id, []),
            quartiers,
            client,
            data_source_id=pipeline_id,
            today=today,
            dry_run=dry_run,
        )
        result.outcomes.append(outcome)
        result.warnings.extend(outcome.warnings)
    return result


def _check_schema(
    client: NotionApi, pipeline_id: str, item: SyncItem, quartiers: Mapping[str, str]
) -> None:
    schema = schema_from_data_source(client.retrieve_data_source(pipeline_id))
    sample = build_card(item.listing, item.insight, item.events, quartiers, status=STATUS_NEW)
    problems = schema_problems(sample.properties, schema)
    if problems:
        raise SyncAborted(
            "The Pipeline database does not match the code; nothing was written: "
            + "; ".join(problems)
        )


# --- reading Supabase -------------------------------------------------------------------------


def build_items(
    listings: Iterable[Mapping[str, Any]],
    insights: Iterable[Mapping[str, Any]],
    events: Iterable[Mapping[str, Any]],
) -> list[SyncItem]:
    """Pair each listing with its newest `ok` insight and its price events (pure).

    A listing without an `ok` insight is left out: it gets no card.
    """
    newest: dict[str, dict[str, Any]] = {}
    for insight in insights:
        if insight.get("status") != "ok":
            continue
        key = str(insight["listing_id"])
        held = newest.get(key)
        if held is None or (insight["created_at"], insight["id"]) > (
            held["created_at"],
            held["id"],
        ):
            newest[key] = dict(insight)
    events_by_listing: dict[str, list[dict[str, Any]]] = {}
    for event in events:
        events_by_listing.setdefault(str(event["listing_id"]), []).append(dict(event))
    return [
        SyncItem(
            dict(listing), newest[str(listing["id"])], events_by_listing.get(str(listing["id"]), [])
        )
        for listing in listings
        if str(listing["id"]) in newest
    ]


def load_items(engine: Engine) -> list[SyncItem]:
    """Read the listings that have an `ok` insight, with their insights and events (reads only)."""
    metadata = MetaData()
    listings = Table("listings", metadata, autoload_with=engine)
    insights = Table("listing_insights", metadata, autoload_with=engine)
    events = Table("price_change_events", metadata, autoload_with=engine)
    with engine.connect() as connection:
        insight_rows = (
            connection.execute(select(insights).where(insights.c.status == "ok")).mappings().all()
        )
        ids = sorted({str(row["listing_id"]) for row in insight_rows})
        if not ids:
            return []
        listing_rows = (
            connection.execute(select(listings).where(listings.c.id.in_(ids))).mappings().all()
        )
        event_rows = (
            connection.execute(select(events).where(events.c.listing_id.in_(ids))).mappings().all()
        )
    return build_items(
        [dict(row) for row in listing_rows],
        [dict(row) for row in insight_rows],
        [dict(row) for row in event_rows],
    )


# --- report -----------------------------------------------------------------------------------

_LABELS = {
    CREATED: "created",
    UPDATED: "updated",
    UNCHANGED: "unchanged",
    FAILED: "failed",
    SKIPPED_WITHDRAWN: "skipped, withdrawn before it had a card",
    WOULD_CREATE: "would be created",
    WOULD_UPDATE: "would be updated",
    NOT_RUN_LIMIT: "not run, limit reached",
}


def format_report(result: SyncResult) -> str:
    """The run in plain words: a count per outcome, then one line per listing that needs a look."""
    title = "DRY RUN (nothing written to Notion)" if result.dry_run else "Notion sync"
    lines = [f"{title}: {len(result.outcomes)} listings, {result.cards_in_notion} cards before"]
    for outcome, label in _LABELS.items():
        if count := result.count(outcome):
            lines.append(f"  {label}: {count}")
    for item in result.outcomes:
        detail = _LABELS[item.outcome]
        if item.outcome == FAILED:
            detail = f"failed: {item.error}"
        elif item.outcome in (UPDATED, WOULD_UPDATE):
            parts = [f"fields {', '.join(item.fields)}"] if item.fields else []
            parts += [f"note: {note}" for note in item.notes]
            if item.new_section:
                parts.append("new analysis section")
            detail += " (" + "; ".join(parts) + ")"
        status = f" [{item.status}]" if item.status else ""
        lines.append(f"- {item.listing_id}{status}: {detail}")
    lines.extend(f"warning: {warning}" for warning in result.warnings)
    return "\n".join(lines)

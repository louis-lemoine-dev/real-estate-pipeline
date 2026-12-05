"""Tests for the sync run (roadmap 6.3.1 to 6.3.3) against an in-memory fake Notion.

The fake keeps pages the way Notion returns them (text carries `plain_text`, page ids have
dashes, an update merges only the fields sent), so the comparison runs on the same shapes as
in production. Listing and insight rows have the shape of the real Supabase rows.

What the roadmap asks (6.3.3): a first run creates, an identical second run creates nothing,
a price change updates the same page, and Louis's fields are never in a payload.
"""

from __future__ import annotations

import copy
import itertools
import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    Date,
    DateTime,
    Float,
    Integer,
    MetaData,
    Table,
    Text,
    create_engine,
)

from real_estate_pipeline.notion import sync
from real_estate_pipeline.notion.cards import LOUIS_FIELDS
from real_estate_pipeline.notion.client import NotionError
from real_estate_pipeline.notion.sync import (
    CREATED,
    FAILED,
    NOT_RUN_LIMIT,
    SKIPPED_WITHDRAWN,
    UNCHANGED,
    UPDATED,
    WOULD_CREATE,
    WOULD_UPDATE,
    SyncAborted,
    SyncItem,
    build_items,
    changed_fields,
    comparable,
    format_report,
    load_items,
    sync_items,
)

PIPELINE = "pipeline-ds"
QUARTIERS = "quartiers-ds"
SCHEMA = json.loads(
    (Path(__file__).parent / "fixtures" / "notion_pipeline_schema.json").read_text("utf-8")
)
NOW = datetime(2026, 12, 6, 8, 0, tzinfo=UTC)
PHOTO = "https://img.paruvendu.fr/photo_1?func=crop&w=320"


def make_listing(listing_id="1291849894", **overrides):
    listing = {
        "id": listing_id,
        "url": f"https://www.paruvendu.fr/immobilier/vente/appartement/{listing_id}A1",
        "property_type": "Appartement",
        "rooms": 1,
        "chambres": None,
        "surface_m2": Decimal("35"),
        "terrain_m2": None,
        "dpe": "D",
        "price": 99900,
        "location": "Toulon (83)",
        "has_balcon": False,
        "has_ascenseur": True,
        "has_garage": False,
        "description": "Studio lumineux au centre ville.",
        "photo_urls": [PHOTO],
        "first_seen_at": datetime(2026, 12, 5, 10, 31, tzinfo=UTC),
        "delisted_at": None,
    }
    listing.update(overrides)
    return listing


_ids = itertools.count(1)


def make_insight(listing_id="1291849894", **overrides):
    insight = {
        "id": next(_ids),
        "listing_id": listing_id,
        "status": "ok",
        "model": "claude-sonnet-5-5",
        "created_at": datetime(2026, 12, 5, 16, 57, tzinfo=UTC),
        "verdict": "fair",
        "suggested_action": "ask_questions",
        "action_reason": "Ask for the charges.",
        "strengths": [{"text": "Lift", "source": "listing"}],
        "weaknesses": [{"text": "Near the median", "source": "sales"}],
        "quartier": "Centre-Ville",
        "quartier_quote": "centre ville",
        "price_analysed": 99900,
        "median_price_m2": Decimal("2945.9"),
        "range_low_price_m2": Decimal("2335.4"),
        "range_high_price_m2": Decimal("3618.4"),
        "gap_pct": Decimal("-3.11"),
        "comparable_count": 641,
        "low_sample": False,
        "sales_from": date(2025, 12, 1),
        "sales_to": date(2026, 11, 30),
    }
    insight.update(overrides)
    return insight


def item(listing_id="1291849894", listing=None, insight=None, events=()):
    return SyncItem(
        listing or make_listing(listing_id),
        insight or make_insight(listing_id),
        [dict(event) for event in events],
    )


def as_returned(value: dict[str, Any]) -> dict[str, Any]:
    """A property value as Notion returns it after storing what was sent."""
    kind = next(iter(value))
    stored: Any = copy.deepcopy(value[kind])
    if kind in ("title", "rich_text"):
        stored = [
            {**piece, "plain_text": piece["text"]["content"], "annotations": {"bold": False}}
            for piece in stored
        ]
    if kind == "relation":
        stored = [{"id": entry["id"]} for entry in stored]
    if kind in ("select", "status") and isinstance(stored, dict):
        stored = {**stored, "id": "opt", "color": "default"}
    return {"id": "prop", "type": kind, kind: stored}


class FakeNotion:
    """In-memory Notion for one Pipeline and one Quartiers data source."""

    def __init__(self) -> None:
        self.pages: dict[str, dict[str, Any]] = {}
        self.calls: list[tuple[str, str, Any]] = []
        self.fail: dict[tuple[str, str], NotionError] = {}  # (call, listing id) -> error
        self.quartiers = {"Centre-Ville": "aaaaaaaa-1111-2222-3333-444444444444"}
        self.schema = copy.deepcopy(SCHEMA)
        self._clock = itertools.count(1)

    # --- helpers for the tests
    def add_page(self, listing_id: str, **properties: Any) -> str:
        page_id = f"page-{next(self._clock):04d}-{listing_id}"
        props = {name: as_returned(value) for name, value in properties.items()}
        props.setdefault("ID ParuVendu", as_returned(_rich(listing_id)))
        self.pages[page_id] = {
            "id": page_id,
            "created_time": f"2026-12-05T10:{len(self.pages):02d}:00.000Z",
            "properties": props,
            "cover": None,
            "blocks": [],
        }
        return page_id

    def cards_for(self, listing_id: str) -> list[dict[str, Any]]:
        return [
            page
            for page in self.pages.values()
            if comparable(page["properties"].get("ID ParuVendu")) == listing_id
        ]

    def writes(self) -> list[tuple[str, str, Any]]:
        return [call for call in self.calls if call[0] in ("create", "update", "append")]

    def _maybe_fail(self, call: str, page_or_listing: str) -> None:
        for (name, listing_id), error in self.fail.items():
            if name == call and listing_id in page_or_listing:
                raise error

    # --- the NotionApi calls
    def retrieve_data_source(self, data_source_id: str) -> dict[str, Any]:
        self.calls.append(("retrieve", data_source_id, None))
        properties = {}
        for name, spec in self.schema.items():
            entry: dict[str, Any] = {"type": spec["type"]}
            if "options" in spec:
                entry[spec["type"]] = {"options": [{"name": n} for n in spec["options"]]}
            properties[name] = entry
        return {"object": "data_source", "properties": properties}

    def query_data_source(self, data_source_id, *, properties, filter=None):
        self.calls.append(("query", data_source_id, list(properties)))
        if data_source_id == QUARTIERS:
            return [
                {"id": page_id, "properties": {"Quartier": as_returned(_title(name))}}
                for name, page_id in self.quartiers.items()
            ]
        wanted = set(properties)
        return [
            {
                "id": page["id"],
                "created_time": page["created_time"],
                "cover": copy.deepcopy(page["cover"]),
                "properties": {
                    name: copy.deepcopy(value)
                    for name, value in page["properties"].items()
                    if name in wanted
                },
            }
            for page in self.pages.values()
        ]

    def create_page(self, data_source_id, properties, *, cover_url=None, children=()):
        listing_id = comparable(properties.get("ID ParuVendu")) or ""
        self.calls.append(("create", listing_id, copy.deepcopy(dict(properties))))
        self._maybe_fail("create", listing_id)
        page_id = self.add_page(listing_id, **properties)
        self.pages[page_id]["cover"] = (
            {"type": "external", "external": {"url": cover_url}} if cover_url else None
        )
        self.pages[page_id]["blocks"] = list(children)
        return {"id": page_id}

    def update_page(self, page_id, properties, *, cover_url=None):
        self.calls.append(("update", page_id, copy.deepcopy(dict(properties))))
        self._maybe_fail("update", page_id)
        page = self.pages[page_id]
        for name, value in properties.items():
            page["properties"][name] = as_returned(value)
        if cover_url:
            page["cover"] = {"type": "external", "external": {"url": cover_url}}
        return {"id": page_id}

    def append_blocks(self, block_id, children):
        self.calls.append(("append", block_id, list(children)))
        self._maybe_fail("append", block_id)
        self.pages[block_id]["blocks"].extend(children)
        return len(children)


def _rich(text):
    return {"rich_text": [{"type": "text", "text": {"content": text}}]}


def _title(text):
    return {"title": [{"type": "text", "text": {"content": text}}]}


def run(notion, items, **kwargs):
    return sync_items(
        items, notion, now=NOW, pipeline_id=PIPELINE, quartiers_id=QUARTIERS, **kwargs
    )


def block_texts(page):
    texts = []
    for block in page["blocks"]:
        pieces = block[block["type"]].get("rich_text", [])
        texts.append("".join(piece["text"]["content"] for piece in pieces))
    return texts


def prop(page, name):
    return comparable(page["properties"].get(name))


# --- 6.3.3: repeated runs ---------------------------------------------------------------------


def test_a_first_run_creates_one_card_per_listing_with_its_analysis():
    notion = FakeNotion()
    result = run(notion, [item("1"), item("2")])
    assert [o.outcome for o in result.outcomes] == [CREATED, CREATED]
    assert len(notion.pages) == 2
    (page,) = notion.cards_for("1")
    assert prop(page, "Statut annonce") == "Nouvelle"
    assert prop(page, "Prix affiché") == 99900
    assert prop(page, "Quartier") == ["aaaaaaaa111122223333444444444444"]
    assert page["cover"]["external"]["url"].endswith("w=1000")
    assert any(text.startswith("Insight du") for text in block_texts(page))


def test_an_identical_second_run_writes_nothing():
    notion = FakeNotion()
    items = [item("1"), item("2")]
    run(notion, items)
    writes_after_first = len(notion.writes())
    result = run(notion, items)
    assert [o.outcome for o in result.outcomes] == [UNCHANGED, UNCHANGED]
    assert len(notion.writes()) == writes_after_first
    assert len(notion.pages) == 2


def test_a_price_change_updates_the_same_card_with_a_dated_note():
    notion = FakeNotion()
    run(notion, [item("1")])
    (page,) = notion.cards_for("1")
    blocks_before = len(page["blocks"])
    events = [
        {
            "listing_id": "1",
            "old_price": 99900,
            "new_price": 94900,
            "delta_eur": -5000,
            "delta_pct": Decimal("-5.005"),
            "detected_at": datetime(2026, 12, 6, 6, 0, tzinfo=UTC),
        }
    ]
    result = run(notion, [item("1", listing=make_listing("1", price=94900), events=events)])
    (outcome,) = result.outcomes
    assert outcome.outcome == UPDATED
    assert outcome.status == "Prix modifié"
    assert len(notion.cards_for("1")) == 1
    assert prop(page, "Prix affiché") == 94900
    assert prop(page, "Statut annonce") == "Prix modifié"
    assert prop(page, "Nb baisses") == 1
    assert prop(page, "Prix initial") == 99900
    assert "94 900" in prop(page, "Nom")
    new_blocks = block_texts(page)[blocks_before:]
    assert new_blocks == ["6 déc. 2026 : prix 99 900 € → 94 900 € (-5,0 %)"]
    assert outcome.new_section is False  # the insight itself has not changed yet


def test_a_new_insight_adds_a_section_and_updates_its_fields():
    notion = FakeNotion()
    run(notion, [item("1")])
    (page,) = notion.cards_for("1")
    blocks_before = len(page["blocks"])
    newer = make_insight("1", verdict="attractive", created_at=datetime(2026, 12, 7, 9, tzinfo=UTC))
    result = run(notion, [item("1", insight=newer)])
    (outcome,) = result.outcomes
    assert outcome.outcome == UPDATED and outcome.new_section
    assert prop(page, "Verdict") == "Attractif"
    assert prop(page, "Insight du") == "2026-12-07"
    added = block_texts(page)[blocks_before:]
    assert "Insight du 7 déc. 2026 · claude-sonnet-5-5" in added
    assert len(page["blocks"]) > blocks_before  # added, nothing removed
    # and the run after that is quiet again
    assert run(notion, [item("1", insight=newer)]).outcomes[0].outcome == UNCHANGED


def test_the_section_is_added_before_the_fields_are_updated():
    notion = FakeNotion()
    run(notion, [item("1")])
    newer = make_insight("1", verdict="expensive", created_at=datetime(2026, 12, 7, tzinfo=UTC))
    notion.calls.clear()
    run(notion, [item("1", insight=newer)])
    assert [call[0] for call in notion.writes()] == ["append", "update"]


# --- 6.3.2: only pipeline fields, only what changed -------------------------------------------


def test_louis_s_fields_survive_every_run_and_are_never_sent():
    notion = FakeNotion()
    run(notion, [item("1")])
    (page,) = notion.cards_for("1")
    page["properties"]["Triage"] = as_returned({"status": {"name": "Intéressant"}})
    page["properties"]["Notes"] = as_returned(_rich("Appeler l'agence lundi"))
    events = [
        {
            "listing_id": "1",
            "old_price": 99900,
            "new_price": 89900,
            "delta_eur": -10000,
            "delta_pct": Decimal("-10.01"),
            "detected_at": datetime(2026, 12, 6, tzinfo=UTC),
        }
    ]
    run(notion, [item("1", listing=make_listing("1", price=89900), events=events)])
    run(notion, [item("1", listing=make_listing("1", price=89900, delisted_at=NOW), events=events)])
    assert prop(page, "Triage") == "Intéressant"
    assert prop(page, "Notes") == "Appeler l'agence lundi"
    for name, _target, payload in notion.writes():
        if name in ("create", "update"):
            assert not set(payload) & set(LOUIS_FIELDS)
            assert "Prix au m²" not in payload


def test_an_update_sends_only_the_fields_that_changed():
    notion = FakeNotion()
    run(notion, [item("1")])
    notion.calls.clear()
    run(notion, [item("1", listing=make_listing("1", dpe="C"))])
    ((name, _page, payload),) = notion.writes()
    assert name == "update"
    assert set(payload) == {"DPE"}


def test_a_changed_first_photo_updates_the_cover():
    notion = FakeNotion()
    run(notion, [item("1")])
    other = "https://img.paruvendu.fr/photo_9?func=crop&w=320"
    result = run(notion, [item("1", listing=make_listing("1", photo_urls=[other]))])
    (page,) = notion.cards_for("1")
    assert "cover" in result.outcomes[0].fields
    assert page["cover"]["external"]["url"] == other.replace("w=320", "w=1000")


def test_changed_fields_ignores_the_extra_detail_notion_adds():
    sent = {"Nom": _title("Studio"), "Quartier": {"relation": [{"id": "aaaa-bbbb"}]}}
    held = {name: as_returned(value) for name, value in sent.items()}
    held["Quartier"]["relation"] = [{"id": "AAAABBBB"}]
    assert changed_fields(sent, held) == {}
    assert changed_fields({"Nom": _title("T2")}, held) == {"Nom": _title("T2")}


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ({"number": 3}, 3.0),
        ({"number": None}, None),
        ({"select": None}, None),
        ({"status": {"name": "Nouvelle"}}, "Nouvelle"),
        ({"multi_select": [{"name": "b"}, {"name": "a"}]}, ["a", "b"]),
        ({"date": {"start": "2026-12-05"}}, "2026-12-05"),
        ({"date": None}, None),
        ({"checkbox": False}, False),
        ({"url": ""}, None),
        ({"files": [{"name": "Photo 1", "external": {"url": "u"}}]}, ["u"]),
        ({"rich_text": []}, None),
        ({"multi_select": []}, None),
        ({"relation": []}, None),
        (None, None),
    ],
)
def test_comparable(value, expected):
    assert comparable(value) == expected


def test_an_empty_field_on_the_card_and_an_empty_value_compare_equal():
    assert changed_fields({"Terrain": {"number": None}}, {}) == {}
    assert changed_fields({"Points forts": {"rich_text": []}}, {}) == {}


# --- statuses ---------------------------------------------------------------------------------


def test_withdrawal_and_reappearance():
    notion = FakeNotion()
    run(notion, [item("1")])
    (page,) = notion.cards_for("1")
    gone = make_listing("1", delisted_at=datetime(2026, 12, 6, 5, tzinfo=UTC))
    result = run(notion, [item("1", listing=gone)])
    assert result.outcomes[0].status == "Retirée"
    assert prop(page, "Statut annonce") == "Retirée"
    assert prop(page, "Retirée le") == "2026-12-06"
    assert block_texts(page)[-1] == "6 déc. 2026 : annonce retirée de ParuVendu"
    # a second run while still withdrawn adds no second note
    run(notion, [item("1", listing=gone)])
    assert block_texts(page).count("6 déc. 2026 : annonce retirée de ParuVendu") == 1

    result = run(notion, [item("1")])
    assert result.outcomes[0].status == "Réapparue"
    assert prop(page, "Statut annonce") == "Réapparue"
    assert prop(page, "Retirée le") is None
    assert block_texts(page)[-1] == "6 déc. 2026 : annonce réapparue sur ParuVendu"


def test_a_status_without_news_is_kept():
    notion = FakeNotion()
    run(notion, [item("1")])
    (page,) = notion.cards_for("1")
    page["properties"]["Statut annonce"] = as_returned({"status": {"name": "Prix modifié"}})
    result = run(notion, [item("1")])
    assert result.outcomes[0].outcome == UNCHANGED
    assert prop(page, "Statut annonce") == "Prix modifié"


def test_a_listing_withdrawn_before_it_had_a_card_gets_none():
    notion = FakeNotion()
    gone = make_listing("1", delisted_at=datetime(2026, 12, 6, tzinfo=UTC))
    result = run(notion, [item("1", listing=gone)])
    assert result.outcomes[0].outcome == SKIPPED_WITHDRAWN
    assert notion.pages == {}


# --- 6.3.1: matching by ID ParuVendu ----------------------------------------------------------


def test_cards_are_matched_by_listing_id_not_title_or_link():
    notion = FakeNotion()
    page_id = notion.add_page("1", Nom=_title("Old title"), **{"Lien annonce": {"url": "x"}})
    result = run(notion, [item("1")])
    assert result.outcomes[0].outcome == UPDATED
    assert list(notion.pages) == [page_id]


def test_two_cards_with_one_id_update_the_oldest_and_never_add_a_third():
    notion = FakeNotion()
    newer = notion.add_page("1")  # Notion may list the newer card first
    oldest = notion.add_page("1")
    notion.pages[newer]["created_time"] = "2026-12-05T12:00:00.000Z"
    notion.pages[oldest]["created_time"] = "2026-12-05T09:00:00.000Z"
    result = run(notion, [item("1")])
    assert len(notion.cards_for("1")) == 2
    assert all(call[1] == oldest for call in notion.writes())
    assert any(newer in warning for warning in result.warnings)


def test_a_card_without_an_id_is_left_alone():
    notion = FakeNotion()
    handmade = notion.add_page("")
    notion.pages[handmade]["properties"]["ID ParuVendu"] = as_returned({"rich_text": []})
    run(notion, [item("1")])
    assert all(call[1] != handmade for call in notion.writes())
    assert len(notion.pages) == 2


# --- failures ---------------------------------------------------------------------------------


def test_one_listing_failing_does_not_stop_the_others_and_is_fixed_next_run():
    notion = FakeNotion()
    notion.fail[("create", "2")] = NotionError(
        "Notion POST /pages failed: 503", status=503, code="service_unavailable"
    )
    result = run(notion, [item("1"), item("2"), item("3")])
    assert [o.outcome for o in result.outcomes] == [CREATED, FAILED, CREATED]
    assert "503" in (result.outcomes[1].error or "")
    notion.fail.clear()
    again = run(notion, [item("1"), item("2"), item("3")])
    assert [o.outcome for o in again.outcomes] == [UNCHANGED, CREATED, UNCHANGED]


def test_a_failed_field_update_after_the_section_retries_both_next_run():
    notion = FakeNotion()
    run(notion, [item("1")])
    (page,) = notion.cards_for("1")
    newer = make_insight("1", verdict="expensive", created_at=datetime(2026, 12, 7, tzinfo=UTC))
    notion.fail[("update", "-1")] = NotionError("boom", status=500, code="internal_server_error")
    assert run(notion, [item("1", insight=newer)]).outcomes[0].outcome == FAILED
    notion.fail.clear()
    sections_before = block_texts(page).count("Insight du 7 déc. 2026 · claude-sonnet-5-5")
    assert run(notion, [item("1", insight=newer)]).outcomes[0].outcome == UPDATED
    assert prop(page, "Verdict") == "Cher"
    # the accepted cost of this rare case: the section can appear twice, never zero times
    assert (
        block_texts(page).count("Insight du 7 déc. 2026 · claude-sonnet-5-5") == sections_before + 1
    )


def test_bad_data_for_one_listing_is_a_failure_not_a_crash():
    notion = FakeNotion()
    broken = make_insight("2", verdict="great")
    result = run(notion, [item("1"), item("2", insight=broken)], dry_run=True)
    assert [o.outcome for o in result.outcomes] == [WOULD_CREATE, FAILED]


def test_a_database_that_does_not_match_stops_the_run_before_any_write():
    notion = FakeNotion()
    del notion.schema["Verdict"]
    with pytest.raises(SyncAborted, match="Verdict"):
        run(notion, [item("1")])
    assert notion.writes() == []


def test_notion_unreachable_at_the_start_raises_before_any_write():
    class Down(FakeNotion):
        def query_data_source(self, *args, **kwargs):
            raise NotionError("no answer", status=None, code="network_error")

    notion = Down()
    with pytest.raises(NotionError):
        run(notion, [item("1")])
    assert notion.writes() == []


# --- dry run and limit ------------------------------------------------------------------------


def test_a_dry_run_reads_both_sides_and_writes_nothing():
    notion = FakeNotion()
    run(notion, [item("1")])
    notion.calls.clear()
    result = run(notion, [item("1", listing=make_listing("1", dpe="B")), item("2")], dry_run=True)
    assert [o.outcome for o in result.outcomes] == [WOULD_UPDATE, WOULD_CREATE]
    assert result.outcomes[0].fields == ["DPE"]
    assert notion.writes() == []


def test_limit_handles_only_the_first_listings_in_id_order():
    notion = FakeNotion()
    result = run(notion, [item("3"), item("1"), item("2")], limit=2)
    assert [(o.listing_id, o.outcome) for o in result.outcomes] == [
        ("1", CREATED),
        ("2", CREATED),
        ("3", NOT_RUN_LIMIT),
    ]


def test_no_listing_means_no_write_and_no_schema_call():
    notion = FakeNotion()
    result = run(notion, [])
    assert result.outcomes == []
    assert [call[0] for call in notion.calls] == ["query", "query"]


def test_the_report_names_each_outcome():
    notion = FakeNotion()
    notion.fail[("create", "2")] = NotionError("refused", status=400, code="validation_error")
    report = format_report(run(notion, [item("1"), item("2")]))
    assert "created: 1" in report
    assert "failed: 1" in report
    assert "- 2 [Nouvelle]: failed: refused" in report


# --- reading Supabase -------------------------------------------------------------------------


def test_build_items_pairs_each_listing_with_its_newest_ok_insight():
    old = make_insight("1", verdict="fair", created_at=datetime(2026, 12, 1, tzinfo=UTC))
    new = make_insight("1", verdict="attractive", created_at=datetime(2026, 12, 5, tzinfo=UTC))
    failed = make_insight("1", status="failed", created_at=datetime(2026, 12, 6, tzinfo=UTC))
    only_failed = make_insight("2", status="failed")
    events = [{"listing_id": "1", "old_price": 1, "new_price": 2}]
    items = build_items(
        [make_listing("1"), make_listing("2")], [new, failed, old, only_failed], events
    )
    assert [i.listing_id for i in items] == ["1"]
    assert items[0].insight["verdict"] == "attractive"
    assert items[0].events == events


def test_load_items_reads_the_three_tables():
    engine = create_engine("sqlite://")
    metadata = MetaData()
    listings = Table(
        "listings", metadata,
        Column("id", Text, primary_key=True), Column("price", Integer),
        Column("delisted_at", DateTime), Column("photo_urls", JSON),
    )  # fmt: skip
    insights = Table(
        "listing_insights", metadata,
        Column("id", Integer, primary_key=True), Column("listing_id", Text),
        Column("status", Text), Column("created_at", DateTime), Column("verdict", Text),
        Column("low_sample", Boolean), Column("gap_pct", Float), Column("sales_from", Date),
    )  # fmt: skip
    events = Table(
        "price_change_events", metadata,
        Column("id", Integer, primary_key=True), Column("listing_id", Text),
        Column("old_price", Integer),
    )  # fmt: skip
    metadata.create_all(engine)
    with engine.begin() as connection:
        connection.execute(
            listings.insert(),
            [
                {"id": "1", "price": 99900, "photo_urls": []},
                {"id": "2", "price": 80000, "photo_urls": []},
                {"id": "3", "price": 70000, "photo_urls": []},
            ],
        )
        connection.execute(
            insights.insert(),
            [
                {
                    "listing_id": "1",
                    "status": "ok",
                    "created_at": datetime(2026, 12, 5),
                    "verdict": "fair",
                },
                {
                    "listing_id": "2",
                    "status": "failed",
                    "created_at": datetime(2026, 12, 5),
                    "verdict": None,
                },
            ],
        )
        connection.execute(events.insert(), [{"listing_id": "1", "old_price": 100000}])
    items = load_items(engine)
    assert [i.listing_id for i in items] == ["1"]
    assert items[0].insight["verdict"] == "fair"
    assert items[0].events[0]["old_price"] == 100000


def test_load_items_with_no_insight_returns_nothing():
    engine = create_engine("sqlite://")
    metadata = MetaData()
    Table("listings", metadata, Column("id", Text, primary_key=True))
    Table(
        "listing_insights", metadata,
        Column("id", Integer, primary_key=True), Column("listing_id", Text), Column("status", Text),
    )  # fmt: skip
    Table(
        "price_change_events",
        metadata,
        Column("id", Integer, primary_key=True),
        Column("listing_id", Text),
    )
    metadata.create_all(engine)
    assert load_items(engine) == []


def test_the_real_ids_are_set():
    assert sync.PIPELINE_DATA_SOURCE_ID == "42d50849-ad7e-8154-a173-000b14d593c8"
    assert sync.QUARTIERS_DATA_SOURCE_ID == "27050849-ad7e-801b-83b3-000bf873f3a3"

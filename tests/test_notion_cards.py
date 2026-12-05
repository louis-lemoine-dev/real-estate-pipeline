"""Tests for the card content (roadmap 6.2.2): pure functions, no network, no database.

The listing and insight below have the shape of the real rows read from Supabase on 5 Dec 2026
(numbers as Decimal, timestamps with a time zone, strengths as {"text", "source"} objects).
`tests/fixtures/notion_pipeline_schema.json` is the Pipeline database's real field names, types
and choices, saved from the live database.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from real_estate_pipeline.notion import cards
from real_estate_pipeline.notion.cards import (
    LOUIS_FIELDS,
    PIPELINE_FIELDS,
    build_card,
    card_title,
    french_date,
    french_number,
    insight_section,
    points_text,
    price_history,
    property_type_label,
    schema_from_data_source,
    schema_problems,
    town,
)

SCHEMA = json.loads(
    (Path(__file__).parent / "fixtures" / "notion_pipeline_schema.json").read_text("utf-8")
)
PHOTO = "https://img.paruvendu.fr/media_ext/photo_1_rct?func=crop&w=320&gravity=auto"
PHOTO_2 = "https://img.paruvendu.fr/media_ext/photo_2_rct?func=crop&w=320&gravity=auto"


def make_listing(**overrides):
    listing = {
        "id": "1291849894",
        "url": "https://www.paruvendu.fr/immobilier/vente/appartement/1291849894A1KIVHAP000",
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
        "description": "Studio  lumineux\n au centre ville de Toulon.",
        "photo_urls": [PHOTO, PHOTO_2],
        "first_seen_at": datetime(2026, 12, 5, 10, 31, tzinfo=UTC),
        "delisted_at": None,
    }
    listing.update(overrides)
    return listing


def make_insight(**overrides):
    insight = {
        "status": "ok",
        "model": "claude-sonnet-5-5",
        "created_at": datetime(2026, 12, 5, 16, 57, tzinfo=UTC),
        "verdict": "fair",
        "suggested_action": "ask_questions",
        "action_reason": "Ask for the full rent and lease terms.",
        "strengths": [
            {"text": "Lift in the building", "source": "listing"},
            {"text": "Bright rooms", "source": "photos"},
        ],
        "weaknesses": [{"text": "Price close to the median", "source": "sales"}],
        "quartier": "Centre-Ville",
        "quartier_quote": "toulon centre ville",
        "price_analysed": 99900,
        "median_price_m2": Decimal("2945.94594594595"),
        "range_low_price_m2": Decimal("2335.36585365854"),
        "range_high_price_m2": Decimal("3618.42105263158"),
        "gap_pct": Decimal("-3.11140235910878"),
        "comparable_count": 641,
        "low_sample": False,
        "sales_from": date(2025, 12, 1),
        "sales_to": date(2026, 11, 30),
    }
    insight.update(overrides)
    return insight


QUARTIERS = {"Centre-Ville": "page-centre-ville", "Le Mourillon": "page-mourillon"}


def card(listing=None, insight=None, events=(), quartiers=QUARTIERS, status="Nouvelle"):
    return build_card(
        listing or make_listing(), insight or make_insight(), events, quartiers, status=status
    )


def value(result, field):
    return result.properties[field]


# --- the whole card against the real database ----------------------------------------------------


def test_a_real_looking_card_fits_the_real_database():
    result = card(events=[event(99900, 94900)])
    assert schema_problems(result.properties, SCHEMA) == []


def test_every_pipeline_field_exists_in_the_real_database_with_a_settable_type():
    assert set(PIPELINE_FIELDS) <= set(SCHEMA)
    for name in PIPELINE_FIELDS:
        assert SCHEMA[name]["type"] not in ("button", "formula", "created_time"), name


def test_the_card_has_exactly_the_pipeline_fields_and_never_louis_s():
    result = card()
    assert set(result.properties) == set(PIPELINE_FIELDS)
    assert len(PIPELINE_FIELDS) == len(set(PIPELINE_FIELDS))
    assert not set(result.properties) & set(LOUIS_FIELDS)
    assert "Prix au m²" not in result.properties  # a Notion formula


def test_every_field_of_the_database_is_pipeline_louis_or_formula():
    # "Bien" is Louis's, but the sync's connection cannot see it (Biens is not shared with it),
    # so the saved copy of the database does not list it.
    not_ours = set(SCHEMA) - set(PIPELINE_FIELDS)
    assert not_ours == {
        "Triage",
        "Notes",
        "Démarrer le process",
        "Re-post possible de",
        "Prix au m²",
    }
    assert not_ours <= set(LOUIS_FIELDS) | set(cards.FORMULA_FIELDS)


def test_the_statuses_and_labels_are_the_databases_choices():
    assert set(cards.STATUSES) == set(SCHEMA["Statut annonce"]["options"])
    assert set(cards.VERDICT_LABELS.values()) == set(SCHEMA["Verdict"]["options"])
    assert set(cards.ACTION_LABELS.values()) == set(SCHEMA["Action suggérée"]["options"])
    assert set(cards.DPE_LETTERS) == set(SCHEMA["DPE"]["options"])
    for label in ("Studio", "T2", "T3", "T4+", "Maison"):
        assert label in SCHEMA["Type de bien"]["options"]


def test_schema_problems_catches_each_kind_of_mistake():
    good = card().properties
    assert schema_problems({"Nope": {"number": 1}}, SCHEMA) == [
        "Nope: no such field in the database"
    ]
    wrong_type = schema_problems({"Prix affiché": {"rich_text": []}}, SCHEMA)
    assert "Prix affiché" in wrong_type[0] and "'number'" in wrong_type[0]
    bad_choice = schema_problems({"Verdict": {"select": {"name": "Great"}}}, SCHEMA)
    assert "'Great'" in bad_choice[0]
    bad_multi = schema_problems(
        {"Caractéristiques": {"multi_select": [{"name": "Piscine"}]}}, SCHEMA
    )
    assert "'Piscine'" in bad_multi[0]
    bad_status = schema_problems({"Statut annonce": {"status": {"name": "Vendue"}}}, SCHEMA)
    assert "'Vendue'" in bad_status[0]
    assert schema_problems({"DPE": {"select": None}}, SCHEMA) == []  # clearing is fine
    assert schema_problems(good, SCHEMA) == []


def test_schema_from_data_source_matches_the_saved_copy_in_shape():
    data_source = {
        "properties": {
            "Verdict": {"type": "select", "select": {"options": [{"name": "Cher"}]}},
            "Nom": {"type": "title", "title": {}},
        }
    }
    assert schema_from_data_source(data_source) == {
        "Verdict": {"type": "select", "options": ["Cher"]},
        "Nom": {"type": "title"},
    }


# --- listing fields ------------------------------------------------------------------------------


def test_listing_fields():
    result = card()
    assert value(result, "ID ParuVendu") == {
        "rich_text": [{"type": "text", "text": {"content": "1291849894"}}]
    }
    assert value(result, "Lien annonce") == {"url": make_listing()["url"]}
    assert value(result, "Prix affiché") == {"number": 99900}
    assert value(result, "Surface") == {"number": 35.0}
    assert value(result, "# Pièces") == {"number": 1}
    assert value(result, "# Chambres") == {"number": None}
    assert value(result, "Terrain") == {"number": None}
    assert value(result, "DPE") == {"select": {"name": "D"}}
    assert value(result, "Type de bien") == {"select": {"name": "Studio"}}
    assert value(result, "Caractéristiques") == {"multi_select": [{"name": "Ascenseur"}]}
    assert value(result, "Vue le") == {"date": {"start": "2026-12-05"}}
    assert value(result, "Localisation (Annonce)")["rich_text"][0]["text"]["content"] == (
        "Toulon (83)"
    )


def test_features_follow_the_flags():
    result = card(make_listing(has_balcon=True, has_garage=True, has_ascenseur=True))
    names = [item["name"] for item in value(result, "Caractéristiques")["multi_select"]]
    assert names == ["Balcon", "Ascenseur", "Garage"]
    none = card(make_listing(has_ascenseur=False))
    assert value(none, "Caractéristiques") == {"multi_select": []}


def test_land_and_bedrooms_are_passed_on():
    result = card(make_listing(terrain_m2=Decimal("250.5"), chambres=3))
    assert value(result, "Terrain") == {"number": 250.5}
    assert value(result, "# Chambres") == {"number": 3}


@pytest.mark.parametrize("dpe", [None, "NC", "H", ""])
def test_a_dpe_outside_a_to_g_is_left_empty(dpe):
    assert value(card(make_listing(dpe=dpe)), "DPE") == {"select": None}


@pytest.mark.parametrize(
    ("kind", "rooms", "label"),
    [
        ("Appartement", 1, "Studio"),
        ("Appartement", 2, "T2"),
        ("Appartement", 3, "T3"),
        ("Appartement", 4, "T4+"),
        ("Appartement", 7, "T4+"),
        ("Maison", 5, "Maison"),
        ("Maison", None, "Maison"),
        ("Appartement", None, None),
        ("Appartement", 0, None),
        ("Terrain", None, None),
        ("Parking / Garage", None, None),
    ],
)
def test_property_type_label(kind, rooms, label):
    assert property_type_label({"property_type": kind, "rooms": rooms}) == label


def test_a_missing_value_becomes_an_empty_field_not_a_crash():
    result = card(make_listing(surface_m2=None, rooms=None, location=None, first_seen_at=None))
    assert value(result, "Surface") == {"number": None}
    assert value(result, "# Pièces") == {"number": None}
    assert value(result, "Localisation (Annonce)") == {"rich_text": []}
    assert value(result, "Vue le") == {"date": None}
    assert value(result, "Fourchette basse") == {"number": None}


def test_nan_is_not_sent_to_notion():
    result = card(make_listing(surface_m2=float("nan"), terrain_m2=float("nan")))
    assert value(result, "Surface") == {"number": None}
    assert value(result, "Terrain") == {"number": None}


def test_dates_are_the_paris_day():
    just_after_midnight_in_paris = datetime(2026, 12, 4, 23, 30, tzinfo=UTC)
    result = card(make_listing(first_seen_at=just_after_midnight_in_paris))
    assert value(result, "Vue le") == {"date": {"start": "2026-12-05"}}
    result = card(insight=make_insight(created_at=just_after_midnight_in_paris))
    assert value(result, "Insight du") == {"date": {"start": "2026-12-05"}}


# --- title ---------------------------------------------------------------------------------------


def test_title():
    assert card_title(make_listing()) == "Studio 35 m² · Toulon · 99 900 €"
    assert card_title(make_listing(surface_m2=Decimal("24.5"), price=89000)) == (
        "Studio 24,5 m² · Toulon · 89 000 €"
    )
    assert card_title(make_listing(rooms=3, price=1250000)) == "T3 35 m² · Toulon · 1 250 000 €"


def test_title_leaves_out_what_is_missing():
    assert card_title(make_listing(surface_m2=None, location=None)) == "Studio · 99 900 €"
    assert card_title(make_listing(property_type="Terrain", rooms=None)) == (
        "Terrain 35 m² · Toulon · 99 900 €"
    )


def test_the_title_follows_the_price():
    old = value(card(make_listing(price=99900)), "Nom")["title"][0]["text"]["content"]
    new = value(card(make_listing(price=94900)), "Nom")["title"][0]["text"]["content"]
    assert "99 900" in old and "94 900" in new


@pytest.mark.parametrize(
    ("location", "expected"),
    [
        ("Toulon (83)", "Toulon"),
        ("(10€/m²) Le Revest-les-Eaux (83)", "Le Revest-les-Eaux"),
        ("La Garde", "La Garde"),
        (None, ""),
        (float("nan"), ""),
    ],
)
def test_town(location, expected):
    assert town(location) == expected


# --- price history -------------------------------------------------------------------------------


def event(old, new, days=1):
    return {
        "old_price": old,
        "new_price": new,
        "delta_eur": new - old,
        "delta_pct": Decimal(str(round((new - old) / old * 100, 4))),
        "detected_at": datetime(2026, 12, days, 9, 0, tzinfo=UTC),
    }


def test_without_events_the_initial_price_is_the_current_one():
    assert price_history(make_listing(), []) == (99900, 0, None)
    result = card()
    assert value(result, "Prix initial") == {"number": 99900}
    assert value(result, "Nb baisses") == {"number": 0}
    assert value(result, "Dernière variation") == {"number": None}


def test_history_from_events_is_independent_of_their_order():
    events = [event(95000, 90250, days=3), event(100000, 95000, days=1)]
    initial, drops, last = price_history(make_listing(price=90250), events)
    assert initial == 100000
    assert drops == 2
    assert last == pytest.approx(-0.05)
    assert price_history(make_listing(price=90250), events[::-1]) == (initial, drops, last)


def test_a_rise_is_not_counted_as_a_drop_and_is_the_last_change():
    events = [event(100000, 95000, days=1), event(95000, 97000, days=2)]
    initial, drops, last = price_history(make_listing(price=97000), events)
    assert (initial, drops) == (100000, 1)
    assert last == pytest.approx(0.0211, abs=1e-4)


def test_percentages_are_sent_as_fractions():
    result = card(events=[event(100000, 95000)])
    assert value(result, "Dernière variation") == {"number": -0.05}
    assert value(result, "Écart vs ventes") == {"number": pytest.approx(-0.031114, abs=1e-6)}


# --- insight fields ------------------------------------------------------------------------------


def test_insight_fields():
    result = card()
    assert value(result, "Verdict") == {"select": {"name": "Correct"}}
    assert value(result, "Action suggérée") == {"select": {"name": "Poser des questions"}}
    assert value(result, "Médiane des ventes") == {"number": pytest.approx(2945.9459, abs=1e-3)}
    assert value(result, "Nb ventes comparables") == {"number": 641}
    assert value(result, "Échantillon faible") == {"checkbox": False}
    assert value(result, "Prix analysé") == {"number": 99900}
    assert value(result, "Modèle")["rich_text"][0]["text"]["content"] == "claude-sonnet-5-5"
    assert value(result, "Citation quartier")["rich_text"][0]["text"]["content"] == (
        "toulon centre ville"
    )
    assert value(result, "Raison de l'action")["rich_text"][0]["text"]["content"] == (
        "Ask for the full rent and lease terms."
    )


@pytest.mark.parametrize(
    ("verdict", "label"),
    [
        ("attractive", "Attractif"),
        ("fair", "Correct"),
        ("expensive", "Cher"),
        ("cannot_judge", "Impossible à juger"),
    ],
)
def test_each_verdict_has_its_french_label(verdict, label):
    assert value(card(insight=make_insight(verdict=verdict)), "Verdict") == {
        "select": {"name": label}
    }


@pytest.mark.parametrize(
    ("action", "label"),
    [
        ("visit", "Visiter"),
        ("ask_questions", "Poser des questions"),
        ("watch", "Surveiller"),
        ("skip", "Passer"),
    ],
)
def test_each_action_has_its_french_label(action, label):
    assert value(card(insight=make_insight(suggested_action=action)), "Action suggérée") == {
        "select": {"name": label}
    }


def test_the_range_is_a_total_price_for_this_surface():
    result = card(make_listing(surface_m2=Decimal("40")))
    assert value(result, "Fourchette basse") == {"number": round(2335.36585365854 * 40)}
    assert value(result, "Fourchette haute") == {"number": round(3618.42105263158 * 40)}


def test_a_thin_sample_is_flagged():
    assert value(card(insight=make_insight(low_sample=True)), "Échantillon faible") == {
        "checkbox": True
    }


def test_points_become_lines_with_their_source():
    assert points_text(make_insight()["strengths"]) == (
        "• Lift in the building (annonce)\n• Bright rooms (photos)"
    )
    assert points_text([]) == ""
    assert points_text(None) == ""
    result = card()
    assert value(result, "Points faibles")["rich_text"][0]["text"]["content"] == (
        "• Price close to the median (ventes)"
    )


def test_long_points_are_cut_in_the_field_with_a_warning():
    long_points = [{"text": "x" * 300, "source": "listing"} for _ in range(8)]
    result = card(insight=make_insight(strengths=long_points))
    content = value(result, "Points forts")["rich_text"][0]["text"]["content"]
    assert len(content) <= cards.MAX_PROPERTY_TEXT < cards.MAX_TEXT
    assert content.endswith("…")
    assert any("strengths cut short" in warning for warning in result.warnings)
    # the page keeps all of them
    bullets = [b for b in result.section if b["type"] == "bulleted_list_item"]
    assert len(bullets) >= 8


def test_short_points_give_no_warning():
    assert card().warnings == []


# --- quartier ------------------------------------------------------------------------------------


def test_a_known_quartier_links_to_its_page():
    assert value(card(), "Quartier") == {"relation": [{"id": "page-centre-ville"}]}


def test_unknown_quartier_is_left_empty_without_a_warning():
    result = card(insight=make_insight(quartier="unknown", quartier_quote=""))
    assert value(result, "Quartier") == {"relation": []}
    assert result.warnings == []
    assert value(result, "Citation quartier") == {"rich_text": []}


def test_a_quartier_missing_from_notion_is_left_empty_with_a_warning():
    result = card(insight=make_insight(quartier="Les Lices"))
    assert value(result, "Quartier") == {"relation": []}
    assert result.warnings == ["1291849894: quartier 'Les Lices' is not in the Quartiers database"]


# --- status and withdrawal -----------------------------------------------------------------------


@pytest.mark.parametrize("status", ["Nouvelle", "Prix modifié", "Retirée", "Réapparue"])
def test_the_status_is_the_one_given(status):
    assert value(card(status=status), "Statut annonce") == {"status": {"name": status}}


def test_an_unknown_status_is_refused():
    with pytest.raises(ValueError, match="Statut annonce"):
        card(status="Vendue")


def test_withdrawal_date_is_set_and_cleared():
    gone = card(make_listing(delisted_at=datetime(2026, 12, 9, 6, 0, tzinfo=UTC)), status="Retirée")
    assert value(gone, "Retirée le") == {"date": {"start": "2026-12-09"}}
    assert value(card(), "Retirée le") == {"date": None}  # reappeared: the date is cleared


# --- insight needed ------------------------------------------------------------------------------


def test_a_failed_insight_gets_no_card():
    with pytest.raises(ValueError, match="successful insight"):
        card(insight=make_insight(status="failed"))


@pytest.mark.parametrize("field", ["verdict", "suggested_action"])
def test_an_off_list_answer_is_refused(field):
    with pytest.raises(ValueError, match="unknown verdict"):
        card(insight=make_insight(**{field: "great"}))


# --- photos and cover ----------------------------------------------------------------------------


def test_photos_are_full_size_links_in_order_and_the_first_is_the_cover():
    result = card()
    files = value(result, "Photos")["files"]
    assert [item["name"] for item in files] == ["Photo 1", "Photo 2"]
    assert all(item["type"] == "external" for item in files)
    assert files[0]["external"]["url"] == PHOTO.replace("w=320", "w=1000")
    assert files[1]["external"]["url"] == PHOTO_2.replace("w=320", "w=1000")
    assert result.cover_url == files[0]["external"]["url"]


def test_no_photo_means_no_cover_and_an_empty_field():
    for photos in ([], None):
        result = card(make_listing(photo_urls=photos))
        assert value(result, "Photos") == {"files": []}
        assert result.cover_url is None


# --- page body -----------------------------------------------------------------------------------


def kinds(blocks):
    return [block["type"] for block in blocks]


def text_of(block):
    pieces = block[block["type"]].get("rich_text", [])
    return "".join(piece["text"]["content"] for piece in pieces)


def test_the_section_is_dated_and_complete():
    blocks = insight_section(make_listing(), make_insight())
    assert kinds(blocks) == [
        "divider",
        "heading_2",
        "paragraph",
        "paragraph",
        "paragraph",
        "heading_3",
        "bulleted_list_item",
        "bulleted_list_item",
        "heading_3",
        "bulleted_list_item",
        "paragraph",
        "heading_3",
        "paragraph",
    ]
    assert text_of(blocks[1]) == "Insight du 5 déc. 2026 · claude-sonnet-5-5"
    assert text_of(blocks[2]) == "Verdict : Correct · Action suggérée : Poser des questions"
    assert text_of(blocks[3]) == "Ask for the full rent and lease terms."
    figures = text_of(blocks[4])
    assert "Prix analysé : 99 900 € (2 854 €/m²)" in figures
    assert "Médiane des ventes : 2 946 €/m²" in figures
    assert "Écart : -3,1 %" in figures
    assert "Fourchette (25e à 75e centile) : 81 738 € à 126 645 €" in figures
    assert "641 ventes comparables du 1 déc. 2025 au 30 nov. 2026" in figures
    assert "Échantillon faible" not in figures
    assert text_of(blocks[6]) == "Lift in the building (annonce)"
    assert text_of(blocks[7]) == "Bright rooms (photos)"
    assert text_of(blocks[9]) == "Price close to the median (ventes)"
    assert text_of(blocks[10]) == "Quartier : Centre-Ville — « toulon centre ville »"
    assert text_of(blocks[12]) == "Studio lumineux au centre ville de Toulon."


def test_the_section_warns_about_a_thin_sample_and_omits_unknown_quartier():
    insight = make_insight(low_sample=True, quartier="unknown", quartier_quote="")
    blocks = insight_section(make_listing(description=None), insight)
    assert "Échantillon faible" in text_of(blocks[4])
    assert not any(text_of(b).startswith("Quartier") for b in blocks)
    assert "Description de l'annonce" not in [text_of(b) for b in blocks]


def test_a_long_description_is_split_into_blocks_of_valid_size():
    listing = make_listing(description="mot " * 2500)  # 10 000 characters
    blocks = insight_section(listing, make_insight())
    description = blocks[-1]
    pieces = description["paragraph"]["rich_text"]
    assert len(pieces) == 5
    assert all(len(piece["text"]["content"]) <= cards.MAX_TEXT for piece in pieces)
    assert sum(len(piece["text"]["content"]) for piece in pieces) == len(("mot " * 2500).strip())
    assert len(blocks) <= 100


def test_every_block_is_a_valid_notion_block():
    for block in insight_section(make_listing(), make_insight()):
        assert block["object"] == "block"
        assert block["type"] in block
        for piece in block[block["type"]].get("rich_text", []):
            assert len(piece["text"]["content"]) <= cards.MAX_TEXT


def test_the_card_carries_its_section():
    result = card()
    assert result.section == insight_section(make_listing(), make_insight())


# --- number and date formats ---------------------------------------------------------------------


def test_french_numbers_and_dates():
    assert french_number(1250000) == "1 250 000"
    assert french_number(-3.114, 1) == "-3,1"
    assert french_number(-0.04, 1) == "0,0"
    assert french_number(2.5, 1) == "2,5"
    assert french_date(date(2026, 8, 1)) == "1 août 2026"
    assert french_date(date(2026, 1, 15)) == "15 janv. 2026"


def test_whole_numbers_are_rounded_not_cut():
    result = card(make_listing(price=Decimal("99899.6")), make_insight(comparable_count=640.7))
    assert value(result, "Prix affiché") == {"number": 99900}
    assert value(result, "Nb ventes comparables") == {"number": 641}

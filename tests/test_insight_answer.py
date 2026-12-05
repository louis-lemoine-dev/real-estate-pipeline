"""Tests for reading and checking the model's answer (roadmap 5.3.4).

Contexts come from the real `build_context`, and a checked answer is fed to the
real `store.build_insight_row`, so the two modules are proven to fit together.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from typing import Any

import pytest

from real_estate_pipeline.analysis.market import _sales_frame
from real_estate_pipeline.insights.answer import CANNOT_JUDGE, REQUIRED_FIELDS, check_answer
from real_estate_pipeline.insights.comparables import ComparableContext, build_context
from real_estate_pipeline.insights.generate import InsightResult
from real_estate_pipeline.insights.prompt import OUTPUT_SCHEMA, Quartier
from real_estate_pipeline.insights.store import STATUS_OK, build_insight_row

START, END = date(2025, 1, 1), date(2025, 12, 31)
DESCRIPTION = "Studio lumineux au cœur du  Mourillon, à deux pas des plages. L’immeuble est calme."
QUARTIERS = [
    Quartier("Le Mourillon", ("Mourillon", "Lamalgue")),
    Quartier("Saint-Jean-du-Var", ("Saint Jean du Var",)),
    Quartier("Centre-Ville"),
]
LISTING = {
    "id": "L1",
    "property_type": "Appartement",
    "location": "Toulon (83)",
    "rooms": 1,
    "surface_m2": 25.0,
    "price": 70_000,
}


def context(sale_count: int = 40) -> ComparableContext:
    frame = _sales_frame(
        [
            {"id_mutation": i, "date": date(2025, 5, 1), "price": 75_000 + i, "surface_bati": 25.0}
            for i in range(1, sale_count + 1)
        ]
    )
    return build_context(LISTING, frame, START, END)


def answer(**changes: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "verdict": "fair",
        "strengths": [{"text": "Priced below the median", "source": "sales"}],
        "weaknesses": [{"text": "visible in photos: worn kitchen", "source": "photos"}],
        "suggested_action": "visit",
        "action_reason": "Worth a look at this price.",
        "quartier": "Le Mourillon",
        "quartier_quote": "au cœur du Mourillon",
        "photos_seen": 3,
    }
    return {**base, **changes}


def check(
    text: str | None,
    photos_sent: int = 3,
    sales: int = 40,
    description: str | None = DESCRIPTION,
):
    return check_answer(
        text,
        description=description,
        quartiers=QUARTIERS,
        photos_sent=photos_sent,
        context=context(sales),
    )


def ok(**changes: Any):
    return check(json.dumps(answer(**changes)))


# --- a clean answer ---


def test_clean_answer_passes_unchanged():
    result = ok()
    assert result.error is None
    assert result.corrections == ()
    assert result.answer == answer()


def test_required_fields_follow_the_schema():
    assert tuple(OUTPUT_SCHEMA["required"]) == REQUIRED_FIELDS


def test_checked_answer_is_accepted_by_the_store():
    checked = ok()
    ctx = context()
    result = InsightResult("claude-sonnet-5-5", True, "{}", None, "end_turn", "req", 10, 5)
    row = build_insight_row(
        result,
        ctx,
        "f" * 64,
        effort="medium",
        photos_sent=3,
        created_at=datetime(2026, 12, 5, tzinfo=UTC),
        answer=checked.answer,
    )
    assert row["status"] == STATUS_OK
    assert row["quartier"] == "Le Mourillon"
    assert row["photos_seen"] == 3


# --- refused answers ---


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (None, "the answer is empty"),
        ("  ", "the answer is empty"),
        ("not json", "the answer is not valid JSON"),
        ("[1, 2]", "the answer is not a JSON object"),
    ],
)
def test_unreadable_answers_are_refused(text, message):
    result = check(text)
    assert result.answer is None
    assert result.error is not None
    assert result.error.startswith(message)


def test_missing_fields_are_named():
    data = answer()
    del data["verdict"], data["photos_seen"]
    result = check(json.dumps(data))
    assert result.error == "the answer lacks verdict, photos_seen"


@pytest.mark.parametrize("field", ["verdict", "suggested_action", "action_reason", "quartier"])
def test_a_text_field_of_the_wrong_type_is_refused(field):
    assert ok(**{field: 3}).error == f"{field} is not text"


def test_quote_of_the_wrong_type_is_refused():
    assert ok(quartier_quote=None).error == "quartier_quote is not text"


def test_verdict_and_action_off_the_lists_are_refused():
    assert ok(verdict="great").error is not None
    assert "verdict 'great'" in (ok(verdict="great").error or "")
    assert "suggested_action 'buy'" in (ok(suggested_action="buy").error or "")


@pytest.mark.parametrize("seen", ["3", 2.5, True, None])
def test_photos_seen_must_be_a_whole_number(seen):
    assert ok(photos_seen=seen).error == "photos_seen is not a whole number"


@pytest.mark.parametrize(
    ("points", "message"),
    [
        ("great", "strengths is not a list"),
        (["great"], "a strengths item is not an object"),
        ([{"text": "x", "source": "gut"}], "a strengths item needs a text and a source"),
        ([{"source": "sales"}], "a strengths item needs a text and a source"),
    ],
)
def test_bad_points_are_refused(points, message):
    result = ok(strengths=points)
    assert result.answer is None
    assert (result.error or "").startswith(message)


def test_bad_weaknesses_are_refused_too():
    assert (ok(weaknesses="bad").error or "").startswith("weaknesses is not a list")


# --- corrections: neighbourhood ---


@pytest.mark.parametrize(
    ("written", "official", "quote"),
    [
        ("le mourillon", "Le Mourillon", "au cœur du Mourillon"),
        ("Mourillon", "Le Mourillon", "Mourillon"),
        ("Saint Jean du Var", "Saint-Jean-du-Var", "Studio"),
        ("saint-jéan-du-var", "Saint-Jean-du-Var", "Studio"),
        ("Centre Ville", "Centre-Ville", "Studio"),
    ],
)
def test_spellings_and_aliases_map_to_the_official_name(written, official, quote):
    result = ok(quartier=written, quartier_quote=quote)
    assert result.answer is not None
    assert result.answer["quartier"] == official
    assert result.corrections == (f"quartier: {written!r} written as {official!r}",)


def test_a_name_off_the_list_becomes_unknown():
    result = ok(quartier="Toulon Est", quartier_quote="Studio")
    assert result.answer is not None
    assert (result.answer["quartier"], result.answer["quartier_quote"]) == ("unknown", "")
    assert result.corrections == ("quartier: 'Toulon Est' is not on the list, set to unknown",)


def test_a_quote_missing_from_the_description_makes_it_unknown():
    result = ok(quartier_quote="près du port")
    assert result.answer is not None
    assert result.answer["quartier"] == "unknown"
    assert result.answer["quartier_quote"] == ""
    assert "its quote is not in the description" in result.corrections[0]


def test_a_named_area_without_a_quote_becomes_unknown():
    result = ok(quartier_quote="  ")
    assert result.answer is not None
    assert result.answer["quartier"] == "unknown"


def test_no_description_means_no_quote_can_be_found():
    result = check(json.dumps(answer()), description=None)
    assert result.answer is not None
    assert result.answer["quartier"] == "unknown"


def test_quote_matching_ignores_spacing_capitals_and_apostrophes():
    result = ok(quartier_quote="  AU CŒUR DU MOURILLON ")
    assert result.answer is not None
    assert result.answer["quartier"] == "Le Mourillon"
    assert result.answer["quartier_quote"] == "AU CŒUR DU MOURILLON"
    assert ok(quartier_quote="l'immeuble est calme").answer["quartier"] == "Le Mourillon"  # type: ignore[index]


@pytest.mark.parametrize("written", ["unknown", "Unknown", ""])
def test_unknown_keeps_no_quote(written):
    result = ok(quartier=written, quartier_quote="Mourillon")
    assert result.answer is not None
    assert (result.answer["quartier"], result.answer["quartier_quote"]) == ("unknown", "")
    assert result.corrections == ("quartier_quote: dropped, the neighbourhood is unknown",)


def test_unknown_without_quote_needs_no_correction():
    result = ok(quartier="unknown", quartier_quote="")
    assert result.corrections == ()


# --- corrections: photos and verdict ---


def test_photos_seen_is_replaced_by_the_number_sent():
    result = ok(photos_seen=5)
    assert result.answer is not None
    assert result.answer["photos_seen"] == 3
    assert result.corrections == ("photos_seen: the model said 5, 3 were sent",)


def test_photo_points_are_removed_when_no_photo_was_sent():
    result = check(json.dumps(answer(photos_seen=0)), photos_sent=0)
    assert result.answer is not None
    assert result.answer["weaknesses"] == []
    assert result.answer["strengths"] == answer()["strengths"]
    assert result.corrections == ("weaknesses: removed points from photos, none were sent",)


def test_photo_points_stay_when_photos_were_sent():
    result = ok()
    assert result.answer is not None
    assert result.answer["weaknesses"] == answer()["weaknesses"]


def test_a_verdict_on_a_small_sample_becomes_cannot_judge():
    result = check(json.dumps(answer(verdict="attractive")), sales=5)
    assert result.answer is not None
    assert result.answer["verdict"] == CANNOT_JUDGE
    assert result.corrections == (
        "verdict: 'attractive' on a small sales sample (5 sales) became 'cannot_judge'",
    )


def test_no_sales_at_all_also_forces_cannot_judge():
    result = check(json.dumps(answer()), sales=0)
    assert result.answer is not None
    assert result.answer["verdict"] == CANNOT_JUDGE


def test_cannot_judge_on_a_small_sample_needs_no_correction():
    result = check(json.dumps(answer(verdict=CANNOT_JUDGE)), sales=5)
    assert result.corrections == ()


def test_a_full_sample_keeps_the_verdict():
    assert ok(verdict="attractive").answer["verdict"] == "attractive"  # type: ignore[index]


def test_extra_fields_are_not_kept():
    data = answer()
    data["suggested_price"] = 60_000
    result = check(json.dumps(data))
    assert result.answer is not None
    assert "suggested_price" not in result.answer

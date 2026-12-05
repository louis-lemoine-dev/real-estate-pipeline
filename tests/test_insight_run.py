"""Tests for the end-to-end insight run (roadmap 5.4.4), with a fake client: no network, no cost.

Contexts come from the real `build_context`, fingerprints and rows from the real
`store` functions, answers are checked by the real `check_answer`, and the
model's replies are real `anthropic.types.Message` objects.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from typing import Any

import anthropic
import httpx2
import numpy as np
import pandas as pd
import pytest
from anthropic.types import Message

from real_estate_pipeline.analysis.market import _sales_frame
from real_estate_pipeline.insights import generate, run
from real_estate_pipeline.insights.comparables import build_context
from real_estate_pipeline.insights.generate import DEFAULT_MODEL, MAX_TOKENS, estimate_cost
from real_estate_pipeline.insights.quartiers import TOULON_QUARTIERS
from real_estate_pipeline.insights.run import (
    FAILED,
    NOT_RUN_COST,
    NOT_RUN_LIMIT,
    OK,
    SKIPPED_FAILURES,
    SKIPPED_UNCHANGED,
    WORST_CASE_INPUT_TOKENS,
    WOULD_SEND,
    InsightRunResult,
    format_report,
    photo_links,
    process_matches,
    select_matches,
    worst_case_call_cost,
)
from real_estate_pipeline.insights.store import (
    MAX_FAILED_ATTEMPTS,
    STATUS_FAILED,
    STATUS_OK,
    insight_fingerprint,
)

START, END = date(2025, 1, 1), date(2025, 12, 31)
NOW = datetime(2026, 12, 5, 18, 0, tzinfo=UTC)
PHOTOS = [f"https://img.example/{i}.jpg?w=320" for i in range(3)]
DESCRIPTION = "Studio lumineux au cœur du Mourillon, à deux pas des plages."


def listing(listing_id: str = "L1", **changes: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": listing_id,
        "delisted_at": None,
        "property_type": "Appartement",
        "rooms": 1.0,
        "chambres": 0.0,
        "surface_m2": 25.0,
        "terrain_m2": None,
        "price": 70_000,
        "dpe": "D",
        "has_ascenseur": False,
        "has_balcon": True,
        "has_garage": False,
        "location": "Toulon (83)",
        "amenities": ["Balcon"],
        "description": DESCRIPTION,
        "photo_urls": PHOTOS,
    }
    row.update(changes)
    return row


def frame(*rows: dict[str, Any]) -> pd.DataFrame:
    return pd.DataFrame(list(rows))


def sales(count: int = 40) -> pd.DataFrame:
    return _sales_frame(
        [
            {"id_mutation": i, "date": date(2025, 5, 1), "price": 80_000 + i, "surface_bati": 25.0}
            for i in range(1, count + 1)
        ]
    )


def contexts_for(matches: pd.DataFrame, sale_count: int = 40):
    return [
        build_context(row, sales(sale_count), START, END)
        for row in matches.to_dict(orient="records")
    ]


def good_answer(**changes: Any) -> str:
    answer: dict[str, Any] = {
        "verdict": "attractive",
        "strengths": [{"text": "Below the median", "source": "sales"}],
        "weaknesses": [{"text": "visible in photos: small kitchen", "source": "photos"}],
        "suggested_action": "visit",
        "action_reason": "Cheap for the area.",
        "quartier": "Le Mourillon",
        "quartier_quote": "au cœur du Mourillon",
        "photos_seen": 3,
    }
    answer.update(changes)
    return json.dumps(answer)


def message(text: str | None = None, input_tokens: int = 9000, output_tokens: int = 600):
    body = good_answer() if text is None else text
    return Message.model_validate(
        {
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "model": DEFAULT_MODEL,
            "content": [{"type": "text", "text": body}],
            "stop_reason": "end_turn",
            "stop_details": None,
            "stop_sequence": None,
            "usage": {"input_tokens": input_tokens, "output_tokens": output_tokens},
        }
    )


def api_error(status: int = 429, text: str = "rate limited") -> anthropic.APIStatusError:
    response = httpx2.Response(
        status,
        request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages"),
        json={"type": "error", "error": {"type": "x", "message": text}},
    )
    return anthropic.RateLimitError(text, response=response, body=None)


class FakeMessages:
    """Hands back one prepared outcome per call, in order."""

    def __init__(self, outcomes: list[Any]) -> None:
        self.outcomes = list(outcomes)
        self.calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


class FakeClient:
    def __init__(self, *outcomes: Any) -> None:
        self.messages = FakeMessages(list(outcomes))


def process(
    matches: pd.DataFrame,
    client: FakeClient | None,
    history: dict[str, list[dict[str, Any]]] | None = None,
    sale_count: int = 40,
    **kwargs: Any,
):
    saved: list[dict[str, Any]] = []
    outcomes = process_matches(
        matches,
        contexts_for(matches, sale_count),
        history or {},
        client=client,  # type: ignore[arg-type]
        save=saved.append,
        clock=lambda: NOW,
        **kwargs,
    )
    return outcomes, saved


def fingerprint_of(row: dict[str, Any]) -> str:
    context = build_context(row, sales(), START, END)
    return insight_fingerprint(row, context, row["photo_urls"])


# --- the default model ---


def test_sonnet_is_the_default_model_at_medium_effort():
    assert generate.DEFAULT_MODEL == "claude-sonnet-5-5"
    assert generate.DEFAULT_EFFORT == "medium"
    assert generate.generate_insight.__defaults__ == (
        "claude-sonnet-5-5",
        "medium",
        MAX_TOKENS,
    )


def test_the_default_model_has_a_known_price():
    assert estimate_cost(DEFAULT_MODEL, 1_000_000, 0) is not None


# --- the neighbourhood list ---


def test_quartiers_mirror_the_22_notion_areas():
    names = [q.name for q in TOULON_QUARTIERS]
    assert len(names) == 22
    assert len(set(names)) == 22
    for added in ("Valbourdin", "Vert Coteau", "La Rode", "Pré Sandin", "La Barentine"):
        assert added in names
    mourillon = next(q for q in TOULON_QUARTIERS if q.name == "Le Mourillon")
    assert "Lamalgue" in mourillon.aliases


# --- choosing the listings ---


def test_select_matches_screens_every_live_listing_and_skips_gone_ones():
    stored = frame(
        listing("match"),
        listing("too_dear", price=90_000),  # 3,600 EUR/m2
        listing("no_surface", surface_m2=None),
        listing("gone", delisted_at=pd.Timestamp("2026-12-01", tz="UTC")),
    )
    screened, matches = select_matches(stored)
    assert list(screened["id"]) == ["match", "too_dear", "no_surface"]
    assert list(matches["id"]) == ["match"]
    assert list(screened["criteria_status"]) == ["match", "no_match", "review"]


def test_photo_links_accepts_none_nan_and_arrays():
    assert photo_links({"photo_urls": None}) == []
    assert photo_links({"photo_urls": float("nan")}) == []
    assert photo_links({}) == []
    assert photo_links({"photo_urls": np.array(["https://a", None, "https://b"])}) == [
        "https://a",
        "https://b",
    ]


# --- a listing never analysed ---


def test_new_listing_is_analysed_checked_and_saved():
    client = FakeClient(message())
    outcomes, saved = process(frame(listing()), client)
    (outcome,) = outcomes
    (row,) = saved
    assert outcome.outcome == OK
    assert (outcome.verdict, outcome.suggested_action, outcome.quartier) == (
        "attractive",
        "visit",
        "Le Mourillon",
    )
    assert row["status"] == STATUS_OK
    assert row["listing_id"] == "L1"
    assert row["model"] == "claude-sonnet-5-5"
    assert row["effort"] == "medium"
    assert row["fingerprint"] == fingerprint_of(listing())
    assert row["photos_sent"] == 3
    assert row["created_at"] == NOW
    assert row["cost_usd"] == pytest.approx(estimate_cost(DEFAULT_MODEL, 9000, 600))
    assert outcome.cost_usd == pytest.approx(row["cost_usd"])


def test_request_carries_the_photos_model_and_effort():
    client = FakeClient(message())
    process(frame(listing()), client)
    (call,) = client.messages.calls
    assert call["model"] == "claude-sonnet-5-5"
    assert call["output_config"]["effort"] == "medium"
    content = call["messages"][0]["content"]
    images = [block for block in content if block["type"] == "image"]
    assert [block["source"]["url"] for block in images] == [
        url.replace("w=320", "w=1000") for url in PHOTOS
    ]
    assert DESCRIPTION in content[0]["text"]
    assert "Valbourdin" in content[0]["text"]


def test_listing_without_photos_sends_none_and_says_so():
    client = FakeClient(message(good_answer(photos_seen=0, weaknesses=[])))
    outcomes, saved = process(frame(listing(photo_urls=None)), client)
    assert saved[0]["photos_sent"] == 0
    assert outcomes[0].corrections == ()


def test_corrections_from_the_check_are_reported():
    client = FakeClient(message(good_answer(photos_seen=5)))
    outcomes, saved = process(frame(listing()), client)
    assert saved[0]["photos_seen"] == 3
    assert any("photos_seen" in note for note in outcomes[0].corrections)


def test_small_sample_verdict_becomes_cannot_judge():
    client = FakeClient(message())
    outcomes, _ = process(frame(listing()), client, sale_count=5)
    assert outcomes[0].verdict == "cannot_judge"


# --- skipping ---


def test_unchanged_listing_is_skipped_without_a_call():
    row = listing()
    history = {"L1": [{"status": STATUS_OK, "fingerprint": fingerprint_of(row)}]}
    client = FakeClient()
    outcomes, saved = process(frame(row), client, history)
    assert [o.outcome for o in outcomes] == [SKIPPED_UNCHANGED]
    assert client.messages.calls == [] and saved == []


@pytest.mark.parametrize(
    "change",
    [
        {"price": 68_000},
        {"description": DESCRIPTION + " Cave."},
        {"photo_urls": PHOTOS[:2]},
        {"dpe": "C"},
    ],
)
def test_any_change_since_the_last_insight_means_a_new_call(change):
    old = listing()
    history = {"L1": [{"status": STATUS_OK, "fingerprint": fingerprint_of(old)}]}
    client = FakeClient(message(good_answer(photos_seen=len(listing(**change)["photo_urls"]))))
    outcomes, saved = process(frame(listing(**change)), client, history)
    assert [o.outcome for o in outcomes] == [OK]
    assert len(saved) == 1


def test_too_many_failures_on_the_same_facts_is_skipped():
    row = listing()
    failed = {"status": STATUS_FAILED, "fingerprint": fingerprint_of(row)}
    client = FakeClient()
    outcomes, _ = process(frame(row), client, {"L1": [failed] * MAX_FAILED_ATTEMPTS})
    assert [o.outcome for o in outcomes] == [SKIPPED_FAILURES]
    assert client.messages.calls == []


def test_skip_reason_is_failures_when_an_older_insight_had_these_facts():
    row = listing()
    same = fingerprint_of(row)
    history = {
        "L1": [
            {"status": STATUS_OK, "fingerprint": same},
            {"status": STATUS_OK, "fingerprint": "an-older-price"},
            *[{"status": STATUS_FAILED, "fingerprint": same}] * MAX_FAILED_ATTEMPTS,
        ]
    }
    outcomes, _ = process(frame(row), FakeClient(), history)
    assert [o.outcome for o in outcomes] == [SKIPPED_FAILURES]


def test_fewer_failures_than_the_maximum_are_tried_again():
    row = listing()
    failed = {"status": STATUS_FAILED, "fingerprint": fingerprint_of(row)}
    client = FakeClient(message())
    outcomes, _ = process(frame(row), client, {"L1": [failed] * (MAX_FAILED_ATTEMPTS - 1)})
    assert [o.outcome for o in outcomes] == [OK]


# --- failures never stop the run ---


def test_api_error_is_saved_as_failed_and_the_run_goes_on():
    client = FakeClient(api_error(), message())
    outcomes, saved = process(frame(listing("L1"), listing("L2")), client)
    assert [o.outcome for o in outcomes] == [FAILED, OK]
    assert saved[0]["status"] == STATUS_FAILED
    assert "429" in saved[0]["error"]
    assert outcomes[0].error == saved[0]["error"]
    assert outcomes[0].cost_usd == 0.0


def test_unreadable_answer_is_saved_as_failed_with_the_raw_text():
    client = FakeClient(message("not json at all"))
    outcomes, saved = process(frame(listing()), client)
    assert outcomes[0].outcome == FAILED
    assert saved[0]["status"] == STATUS_FAILED
    assert "not valid JSON" in saved[0]["error"]
    assert saved[0]["raw_answer"] == "not json at all"
    assert outcomes[0].cost_usd > 0  # the call was still paid for


def test_a_save_error_stops_the_run():
    client = FakeClient(message(), message())

    def broken_save(row: dict[str, Any]) -> None:
        raise RuntimeError("database down")

    with pytest.raises(RuntimeError, match="database down"):
        process_matches(
            frame(listing("L1"), listing("L2")),
            contexts_for(frame(listing("L1"), listing("L2"))),
            {},
            client=client,  # type: ignore[arg-type]
            save=broken_save,
        )
    assert len(client.messages.calls) == 1


# --- dry run, limit, spending cap ---


def test_dry_run_never_calls_nor_saves_and_needs_no_client():
    outcomes, saved = process(frame(listing("L1"), listing("L2")), None, dry_run=True)
    assert [o.outcome for o in outcomes] == [WOULD_SEND, WOULD_SEND]
    assert saved == []


def test_a_real_run_without_a_client_is_refused():
    with pytest.raises(ValueError, match="needs a client"):
        process(frame(listing()), None)


def test_limit_counts_only_listings_sent():
    unchanged = listing("L1")
    history = {"L1": [{"status": STATUS_OK, "fingerprint": fingerprint_of(unchanged)}]}
    client = FakeClient(message())
    outcomes, saved = process(
        frame(unchanged, listing("L2"), listing("L3")), client, history, limit=1
    )
    assert [o.outcome for o in outcomes] == [SKIPPED_UNCHANGED, OK, NOT_RUN_LIMIT]
    assert len(saved) == 1


def test_limit_applies_to_a_dry_run_too():
    outcomes, _ = process(frame(listing("L1"), listing("L2")), None, dry_run=True, limit=1)
    assert [o.outcome for o in outcomes] == [WOULD_SEND, NOT_RUN_LIMIT]


def test_worst_case_is_the_input_bound_plus_every_output_token():
    assert worst_case_call_cost(DEFAULT_MODEL) == pytest.approx(
        estimate_cost(DEFAULT_MODEL, WORST_CASE_INPUT_TOKENS, MAX_TOKENS)
    )


def test_worst_case_for_sonnet_is_eleven_cents():
    # 15,000 tokens in at $2/M plus 8,000 out at $10/M: well above the ~2.4 cents
    # measured in 5.3.1 (about 8,900 in, 640 out), so the cap is never too loose.
    assert WORST_CASE_INPUT_TOKENS >= 2 * 8_900 * 0.8
    assert worst_case_call_cost("claude-sonnet-5-5") == pytest.approx(0.11)


def test_effort_given_to_the_run_reaches_the_request_and_the_row():
    client = FakeClient(message())
    _, saved = process(frame(listing()), client, effort="high")
    assert client.messages.calls[0]["output_config"]["effort"] == "high"
    assert saved[0]["effort"] == "high"


def test_cap_below_one_worst_case_call_sends_nothing():
    cap = worst_case_call_cost(DEFAULT_MODEL) * 0.99
    client = FakeClient()
    outcomes, _ = process(frame(listing()), client, cost_limit=cap)
    assert [o.outcome for o in outcomes] == [NOT_RUN_COST]
    assert client.messages.calls == []


def test_cap_exactly_one_worst_case_call_sends_one():
    cap = worst_case_call_cost(DEFAULT_MODEL)
    client = FakeClient(message())
    outcomes, _ = process(frame(listing()), client, cost_limit=cap)
    assert [o.outcome for o in outcomes] == [OK]


def test_cap_counts_what_was_already_spent():
    worst = worst_case_call_cost(DEFAULT_MODEL)
    first = estimate_cost(DEFAULT_MODEL, 9000, 600)
    assert first is not None
    cap = worst + first / 2  # room for the first call, not for the second
    client = FakeClient(message(), message())
    outcomes, _ = process(frame(listing("L1"), listing("L2")), client, cost_limit=cap)
    assert [o.outcome for o in outcomes] == [OK, NOT_RUN_COST]
    assert len(client.messages.calls) == 1


def test_cap_applies_to_a_dry_run_too():
    cap = worst_case_call_cost(DEFAULT_MODEL) * 0.99
    outcomes, _ = process(frame(listing()), None, dry_run=True, cost_limit=cap)
    assert [o.outcome for o in outcomes] == [NOT_RUN_COST]


def test_unknown_model_price_is_refused_before_any_call():
    client = FakeClient(message())
    with pytest.raises(ValueError, match="No price is known"):
        process(frame(listing()), client, model="claude-unknown")
    assert client.messages.calls == []


# --- the Supabase wiring, with the database parts replaced ---


def test_run_insights_wires_reads_and_saves(monkeypatch):
    stored = frame(listing("L1"), listing("L2", price=95_000), listing("L3"))
    l3 = listing("L3")
    saved: list[dict[str, Any]] = []
    monkeypatch.setattr(run, "load_stored_listings", lambda engine: stored)
    monkeypatch.setattr(run, "comparable_contexts", lambda engine, m: contexts_for(m))
    monkeypatch.setattr(
        run,
        "fetch_insight_history",
        lambda engine, ids: {"L3": [{"status": STATUS_OK, "fingerprint": fingerprint_of(l3)}]},
    )
    monkeypatch.setattr(run, "save_insight", lambda engine, row: saved.append(row))
    result = run.run_insights(object(), FakeClient(message()))  # type: ignore[arg-type]
    assert result.live_count == 3
    assert result.screened == {"match": 2, "review": 0, "no_match": 1}
    assert [(o.listing_id, o.outcome) for o in result.outcomes] == [
        ("L1", OK),
        ("L3", SKIPPED_UNCHANGED),
    ]
    assert [row["listing_id"] for row in saved] == ["L1"]
    assert result.cost_usd == pytest.approx(saved[0]["cost_usd"])


def test_run_insights_with_no_match_reads_no_sales(monkeypatch):
    monkeypatch.setattr(run, "load_stored_listings", lambda engine: frame(listing(price=99_000)))

    def no_call(*args: Any) -> Any:
        raise AssertionError("should not be called")

    monkeypatch.setattr(run, "comparable_contexts", no_call)
    monkeypatch.setattr(run, "fetch_insight_history", no_call)
    result = run.run_insights(object(), None, dry_run=True)  # type: ignore[arg-type]
    assert result.outcomes == []
    assert result.screened["no_match"] == 1


# --- the report ---


def test_report_names_counts_cost_and_each_listing():
    result = InsightRunResult(model=DEFAULT_MODEL, effort="medium", dry_run=False)
    result.live_count = 780
    result.screened = {"match": 2, "review": 1, "no_match": 777}
    result.outcomes = [
        run.ListingOutcome(
            "L1",
            OK,
            price=70_000,
            gap_pct=-12.4,
            verdict="attractive",
            suggested_action="visit",
            quartier="Le Mourillon",
            cost_usd=0.024,
            corrections=("photos_seen: the model said 5, 3 were sent",),
        ),
        run.ListingOutcome("L2", FAILED, error="API error 429: rate limited", cost_usd=0.0),
    ]
    report = format_report(result)
    assert "Live listings: 780; match 2, review 1, no match 777" in report
    assert "analysed: 1" in report and "failed: 1" in report
    assert "Estimated cost: 0.0240 USD" in report
    assert "- L1 70,000 EUR, -12% vs median: attractive, visit, quartier Le Mourillon" in report
    assert "corrected: photos_seen" in report
    assert "- L2: failed: API error 429: rate limited" in report


def test_dry_run_report_says_nothing_was_written():
    result = InsightRunResult(model=DEFAULT_MODEL, effort="medium", dry_run=True)
    result.outcomes = [run.ListingOutcome("L1", WOULD_SEND, price=70_000)]
    report = format_report(result)
    assert report.startswith("DRY RUN (no call, nothing written)")
    assert "would be analysed: 1" in report

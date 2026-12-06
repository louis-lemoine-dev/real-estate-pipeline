"""Tests for src/real_estate_pipeline/insights/store.py (roadmap 5.4.1 and 5.4.2)."""

from __future__ import annotations

import dataclasses
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import numpy as np
import pandas as pd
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
    String,
    Table,
    create_engine,
)
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from real_estate_pipeline.analysis.market import ComparableStats
from real_estate_pipeline.insights.comparables import ComparableContext, ComparableSale
from real_estate_pipeline.insights.generate import InsightResult
from real_estate_pipeline.insights.store import (
    FINGERPRINT_FIELDS,
    INSIGHT_COLUMNS,
    MAX_FAILED_ATTEMPTS,
    PROMPT_VERSION,
    STATUS_FAILED,
    STATUS_OK,
    build_insight_row,
    fetch_insight_history,
    insight_fingerprint,
    needs_insight,
    save_insight,
    tidy_description,
)

NOW = datetime(2026, 12, 5, 16, 0, 0)
PHOTOS = ["https://img.example/a.jpg?w=320", "https://img.example/b.jpg?w=320"]


def _listing(**changes: Any) -> dict[str, Any]:
    listing = {
        "id": "L1",
        "property_type": "Appartement",
        "rooms": 1,
        "chambres": 0,
        "surface_m2": 24.0,
        "terrain_m2": None,
        "price": 72000,
        "dpe": "D",
        "has_ascenseur": False,
        "has_balcon": True,
        "has_garage": False,
        "location": "Toulon (83000)",
        "amenities": ["Balcon"],
        "description": "Studio lumineux\nproche du port.",
    }
    listing.update(changes)
    return listing


def _stats(**changes: Any) -> ComparableStats:
    stats = ComparableStats(
        commune_code="83137",
        segment="Appartement",
        window_start=date(2025, 1, 1),
        window_end=date(2025, 12, 31),
        sale_count=120,
        median_price_per_m2=3200.0,
        q25_price_per_m2=2800.0,
        q75_price_per_m2=3600.0,
        low_sample=False,
    )
    return dataclasses.replace(stats, **changes)


def _context(listing_id: str = "L1", price: float = 72000.0, **stats: Any) -> ComparableContext:
    return ComparableContext(
        listing_id=listing_id,
        listing_surface_m2=24.0,
        listing_price=price,
        listing_price_per_m2=price / 24.0,
        surface_min_m2=14.0,
        surface_max_m2=34.0,
        stats=_stats(**stats),
        gap_pct=-6.25,
        examples=(ComparableSale("1", date(2025, 6, 1), 25.0, 80000.0, 3200.0),),
    )


def _fingerprint(listing: dict[str, Any] | None = None, **kwargs: Any) -> str:
    return insight_fingerprint(
        listing if listing is not None else _listing(),
        kwargs.get("context", _context()),
        kwargs.get("photos", PHOTOS),
    )


ANSWER: dict[str, Any] = {
    "verdict": "attractive",
    "strengths": [{"text": "below the median", "source": "sales"}],
    "weaknesses": [{"text": "visible in photos: dated kitchen", "source": "photos"}],
    "suggested_action": "visit",
    "action_reason": "Cheap for its size.",
    "quartier": "Le Mourillon",
    "quartier_quote": "proche du port",
    "photos_seen": 2,
}


def _result(ok: bool = True, **changes: Any) -> InsightResult:
    result = InsightResult(
        model="claude-sonnet-5-5",
        ok=ok,
        text='{"verdict": "attractive"}' if ok else None,
        error=None if ok else "API error 529: overloaded",
        stop_reason="end_turn" if ok else None,
        request_id="req_1",
        input_tokens=3000,
        output_tokens=500,
    )
    return dataclasses.replace(result, **changes)


# --- the fingerprint ---


def test_fingerprint_is_the_same_whatever_form_the_facts_come_in() -> None:
    reference = _fingerprint()
    same_facts = _listing(
        rooms=np.int64(1),
        surface_m2=Decimal("24.00"),
        price=72000.0,
        has_balcon=np.bool_(True),
        terrain_m2=float("nan"),
        amenities=np.array(["Balcon"]),
        description="  Studio   lumineux proche\n\ndu port.  ",
    )
    assert _fingerprint(same_facts) == reference


def test_missing_values_all_hash_alike() -> None:
    assert _fingerprint(_listing(terrain_m2=pd.NA)) == _fingerprint()


CHANGED_VALUES: dict[str, Any] = {
    "property_type": "Maison",
    "rooms": 2,
    "chambres": 1,
    "surface_m2": 25.0,
    "terrain_m2": 100.0,
    "price": 71000,
    "dpe": "E",
    "has_ascenseur": True,
    "has_balcon": False,
    "has_garage": True,
    "location": "Toulon (83100)",
    "amenities": ["Balcon", "Cave"],
}


def test_every_fingerprint_field_has_a_changed_value() -> None:
    assert set(CHANGED_VALUES) == set(FINGERPRINT_FIELDS)


@pytest.mark.parametrize("field", FINGERPRINT_FIELDS)
def test_any_change_to_a_listing_field_changes_the_fingerprint(field: str) -> None:
    assert _fingerprint(_listing(**{field: CHANGED_VALUES[field]})) != _fingerprint()


def test_a_changed_description_changes_the_fingerprint() -> None:
    assert _fingerprint(_listing(description="Studio sombre.")) != _fingerprint()


def test_an_added_photo_or_a_new_order_changes_the_fingerprint() -> None:
    reference = _fingerprint()
    assert _fingerprint(photos=[*PHOTOS, "https://img.example/c.jpg?w=320"]) != reference
    assert _fingerprint(photos=list(reversed(PHOTOS))) != reference
    assert _fingerprint(photos=None) != reference


@pytest.mark.parametrize(
    "stats",
    [
        {"median_price_per_m2": 3300.0},
        {"sale_count": 25, "low_sample": True},
        {"window_start": date(2026, 1, 1), "window_end": date(2026, 12, 31)},
    ],
)
def test_new_sales_figures_change_the_fingerprint(stats: dict[str, Any]) -> None:
    assert _fingerprint(context=_context(**stats)) != _fingerprint()


def test_fields_the_model_never_sees_do_not_change_the_fingerprint() -> None:
    unseen = _listing(id="L2", url="https://x/2", first_seen_at=NOW, has_asterisk=True)
    assert _fingerprint(unseen) == _fingerprint()


def test_tidy_description() -> None:
    assert tidy_description(" a\n\n b\tc ") == "a b c"
    assert tidy_description(None) == ""


def test_prompt_version_is_a_short_stable_hash() -> None:
    assert len(PROMPT_VERSION) == 12
    int(PROMPT_VERSION, 16)  # hexadecimal


# --- whether to regenerate ---


def _row(status: str, fingerprint: str) -> dict[str, str]:
    return {"status": status, "fingerprint": fingerprint}


def test_a_listing_never_analysed_needs_an_insight() -> None:
    assert needs_insight([], "A") is True


def test_an_unchanged_listing_is_skipped() -> None:
    assert needs_insight([_row(STATUS_OK, "A")], "A") is False


def test_a_changed_listing_needs_a_new_insight() -> None:
    assert needs_insight([_row(STATUS_OK, "A")], "B") is True


def test_only_the_latest_successful_insight_counts() -> None:
    history = [_row(STATUS_OK, "A"), _row(STATUS_OK, "B")]
    assert needs_insight(history, "A") is True
    assert needs_insight(history, "B") is False


def test_a_failure_after_a_current_insight_does_not_trigger_a_new_call() -> None:
    assert needs_insight([_row(STATUS_OK, "A"), _row(STATUS_FAILED, "A")], "A") is False


def test_failures_are_retried_up_to_the_limit() -> None:
    below = [_row(STATUS_OK, "A")] + [_row(STATUS_FAILED, "B")] * (MAX_FAILED_ATTEMPTS - 1)
    at_limit = [_row(STATUS_OK, "A")] + [_row(STATUS_FAILED, "B")] * MAX_FAILED_ATTEMPTS
    assert needs_insight(below, "B") is True
    assert needs_insight(at_limit, "B") is False


def test_the_limit_applies_to_a_listing_never_analysed() -> None:
    assert needs_insight([_row(STATUS_FAILED, "A")] * MAX_FAILED_ATTEMPTS, "A") is False


def test_failures_on_other_facts_do_not_count() -> None:
    history = [_row(STATUS_FAILED, "A")] * MAX_FAILED_ATTEMPTS
    assert needs_insight(history, "B") is True


def test_failures_before_the_latest_insight_do_not_count() -> None:
    history = [_row(STATUS_FAILED, "A")] * MAX_FAILED_ATTEMPTS + [_row(STATUS_OK, "B")]
    assert needs_insight(history, "A") is True


# --- the row to store ---


def _ok_row(**kwargs: Any) -> dict[str, Any]:
    return build_insight_row(
        kwargs.pop("result", _result()),
        kwargs.pop("context", _context()),
        "fp",
        effort="medium",
        photos_sent=2,
        created_at=NOW,
        answer=kwargs.pop("answer", ANSWER),
        **kwargs,
    )


def test_a_row_has_exactly_the_table_columns() -> None:
    assert tuple(_ok_row()) == INSIGHT_COLUMNS


def test_an_ok_row_holds_the_answer_the_figures_and_the_audit() -> None:
    row = _ok_row()
    assert row["status"] == STATUS_OK
    assert row["error"] is None
    assert row["listing_id"] == "L1"
    assert row["created_at"] == NOW
    assert row["fingerprint"] == "fp"
    assert row["model"] == "claude-sonnet-5-5"
    assert row["effort"] == "medium"
    assert row["prompt_version"] == PROMPT_VERSION
    assert row["request_id"] == "req_1"
    assert row["stop_reason"] == "end_turn"
    assert row["input_tokens"] == 3000
    assert row["output_tokens"] == 500
    assert row["cost_usd"] == pytest.approx((3000 * 2.0 + 500 * 10.0) / 1_000_000)
    assert row["price_analysed"] == 72000
    assert row["surface_m2"] == 24.0
    assert row["comparable_count"] == 120
    assert row["median_price_m2"] == 3200.0
    assert row["range_low_price_m2"] == 2800.0
    assert row["range_high_price_m2"] == 3600.0
    assert row["gap_pct"] == -6.25
    assert row["low_sample"] is False
    assert row["sales_from"] == date(2025, 1, 1)
    assert row["sales_to"] == date(2025, 12, 31)
    assert row["verdict"] == "attractive"
    assert row["suggested_action"] == "visit"
    assert row["action_reason"] == "Cheap for its size."
    assert row["strengths"] == [{"text": "below the median", "source": "sales"}]
    assert row["weaknesses"] == [{"text": "visible in photos: dated kitchen", "source": "photos"}]
    assert row["quartier"] == "Le Mourillon"
    assert row["quartier_quote"] == "proche du port"
    assert row["photos_sent"] == 2
    assert row["photos_seen"] == 2
    assert row["raw_answer"] == '{"verdict": "attractive"}'


def test_the_price_analysed_is_rounded_to_whole_euros() -> None:
    assert _ok_row(context=_context(price=71999.6))["price_analysed"] == 72000


def test_a_failed_call_is_stored_as_failed_with_its_reason() -> None:
    row = _ok_row(result=_result(ok=False), answer=None)
    assert row["status"] == STATUS_FAILED
    assert row["error"] == "API error 529: overloaded"
    assert row["verdict"] is None
    assert row["input_tokens"] == 3000
    assert row["comparable_count"] == 120


def test_a_failed_call_ignores_any_answer() -> None:
    row = _ok_row(result=_result(ok=False), answer_error="not read")
    assert row["status"] == STATUS_FAILED
    assert row["verdict"] is None
    assert row["error"] == "API error 529: overloaded"  # the call's reason comes first


def test_an_unreadable_answer_is_stored_as_failed() -> None:
    row = _ok_row(answer=None, answer_error="quote not in the description")
    assert row["status"] == STATUS_FAILED
    assert row["error"] == "quote not in the description"
    assert row["raw_answer"] == '{"verdict": "attractive"}'
    assert _ok_row(answer=None)["error"] == "the answer could not be read"


@pytest.mark.parametrize(
    "change",
    [
        {"verdict": "great"},
        {"suggested_action": "buy"},
        {"strengths": [{"text": "x", "source": "rumour"}]},
        {"weaknesses": "none"},
    ],
)
def test_an_answer_off_its_lists_is_refused(change: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        _ok_row(answer={**ANSWER, **change})


def test_no_comparable_sale_leaves_the_figures_empty() -> None:
    context = _context(
        sale_count=0,
        median_price_per_m2=None,
        q25_price_per_m2=None,
        q75_price_per_m2=None,
        low_sample=True,
    )
    row = _ok_row(context=dataclasses.replace(context, gap_pct=None))
    assert row["comparable_count"] == 0
    assert row["median_price_m2"] is None
    assert row["range_low_price_m2"] is None
    assert row["gap_pct"] is None
    assert row["low_sample"] is True


# --- the database (in-memory SQLite, a hand-built mirror of migration 0006) ---


@pytest.fixture
def engine() -> Engine:
    """listing_insights as in 0006. Stand-ins: Integer for the bigint key, Float
    for numeric, JSON for jsonb. SQLite does not enforce the foreign key or the
    CHECK constraints: those are covered by the real-system check."""
    engine = create_engine("sqlite://")
    Table(
        "listing_insights",
        MetaData(),
        Column("id", Integer, primary_key=True, autoincrement=True),
        Column("listing_id", String, nullable=False),
        Column("created_at", DateTime, nullable=False),
        Column("status", String, nullable=False),
        Column("error", String),
        Column("fingerprint", String, nullable=False),
        Column("model", String, nullable=False),
        Column("effort", String, nullable=False),
        Column("prompt_version", String, nullable=False),
        Column("request_id", String),
        Column("stop_reason", String),
        Column("input_tokens", Integer, nullable=False),
        Column("output_tokens", Integer, nullable=False),
        Column("cost_usd", Float),
        Column("price_analysed", Integer, nullable=False),
        Column("surface_m2", Float, nullable=False),
        Column("comparable_count", Integer, nullable=False),
        Column("median_price_m2", Float),
        Column("range_low_price_m2", Float),
        Column("range_high_price_m2", Float),
        Column("gap_pct", Float),
        Column("low_sample", Boolean, nullable=False),
        Column("sales_from", Date, nullable=False),
        Column("sales_to", Date, nullable=False),
        Column("verdict", String),
        Column("suggested_action", String),
        Column("action_reason", String),
        Column("strengths", JSON),
        Column("weaknesses", JSON),
        Column("quartier", String),
        Column("quartier_quote", String),
        Column("photos_sent", Integer, nullable=False),
        Column("photos_seen", Integer),
        Column("raw_answer", String),
    ).create(engine)
    return engine


def _all_rows(engine: Engine) -> list[dict[str, Any]]:
    table = Table("listing_insights", MetaData(), autoload_with=engine)
    with engine.connect() as connection:
        return [dict(row) for row in connection.execute(table.select()).mappings()]


def test_a_saved_row_reads_back_unchanged(engine: Engine) -> None:
    row = _ok_row()
    save_insight(engine, row)
    [stored] = _all_rows(engine)
    assert stored["id"] == 1
    assert {column: stored[column] for column in INSIGHT_COLUMNS} == row


def test_a_failed_row_is_saved_too(engine: Engine) -> None:
    save_insight(engine, _ok_row(result=_result(ok=False), answer=None))
    [stored] = _all_rows(engine)
    assert stored["status"] == STATUS_FAILED
    assert stored["strengths"] is None


def test_saving_refuses_a_column_that_is_not_in_the_table(engine: Engine) -> None:
    with pytest.raises(ValueError, match="price_suggested"):
        save_insight(engine, {**_ok_row(), "price_suggested": 1})
    assert _all_rows(engine) == []


def test_saving_a_row_without_a_required_value_fails_at_once(engine: Engine) -> None:
    with pytest.raises(IntegrityError):
        save_insight(engine, {**_ok_row(), "fingerprint": None})


def test_history_is_grouped_by_listing_and_oldest_first(engine: Engine) -> None:
    later = datetime(2026, 12, 6, 9, 0, 0)
    save_insight(engine, {**_ok_row(), "created_at": later, "fingerprint": "B"})
    save_insight(engine, {**_ok_row(), "fingerprint": "A"})
    save_insight(engine, {**_ok_row(context=_context("L2")), "fingerprint": "C"})

    history = fetch_insight_history(engine, ["L1", "L2", "L3"])

    assert [row["fingerprint"] for row in history["L1"]] == ["A", "B"]
    assert [row["fingerprint"] for row in history["L2"]] == ["C"]
    assert history["L3"] == []
    assert set(history["L1"][0]) == {"id", "listing_id", "created_at", "status", "fingerprint"}


def test_no_listing_means_no_query(engine: Engine) -> None:
    assert fetch_insight_history(engine, []) == {}


def test_a_stored_insight_stops_the_next_run_from_paying_again(engine: Engine) -> None:
    fingerprint = _fingerprint()
    save_insight(engine, {**_ok_row(), "fingerprint": fingerprint})
    history = fetch_insight_history(engine, ["L1"])["L1"]
    assert needs_insight(history, fingerprint) is False
    assert needs_insight(history, _fingerprint(_listing(price=69000))) is True

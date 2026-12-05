"""Storing insights and deciding when to make a new one (roadmap 5.4.1 and 5.4.2).

Every insight attempt becomes one row of `listing_insights` (migration 0006),
never updated or deleted. The newest row with status "ok" is the listing's
current insight, the rest is its history. A failed attempt is stored too,
because it still cost tokens and its reason is worth reading.

**When to regenerate (Louis, 5 Dec 2026): whenever anything about the listing
changes.** Each row carries a `fingerprint`, a hash of what the model was told
about the listing: its details, its description with the spacing tidied, its
photo links and the comparable sales block. If the current insight has the same
fingerprint there is nothing new to say, so no call is made. Anything else
(price, surface, description, photos, a new year of sales) means a new call.

What is deliberately left out of the fingerprint: the model, the effort, the
prompt wording and the neighbourhood list. Changing those is a decision made on
purpose, so it never re-runs (and re-pays for) every listing by itself. The
prompt version is still stored on each row, so old and new insights can be told
apart.

A listing whose attempts keep failing on the same unchanged facts is tried at
most MAX_FAILED_ATTEMPTS times, so a listing the model always refuses cannot
keep costing money. Any change to the listing gives it fresh attempts.

Checking the model's answer (allowed neighbourhood, quote really in the
description) is task 5.3.4: `build_insight_row` takes the answer once it is
checked and only refuses an answer whose verdict or action is off the list.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime
from decimal import Decimal
from typing import Any

import pandas as pd
from sqlalchemy import MetaData, Table, select
from sqlalchemy.engine import Connection, Engine

from real_estate_pipeline.common.db import run_in_transaction
from real_estate_pipeline.insights.comparables import ComparableContext, format_context
from real_estate_pipeline.insights.generate import Effort, InsightResult, estimate_cost
from real_estate_pipeline.insights.prompt import (
    ACTIONS,
    OUTPUT_SCHEMA,
    SOURCES,
    SYSTEM_PROMPT,
    VERDICTS,
)

logger = logging.getLogger(__name__)

TABLE_NAME = "listing_insights"
STATUS_OK = "ok"
STATUS_FAILED = "failed"
MAX_FAILED_ATTEMPTS = 3

# The listing's own facts that the model reads (prompt.format_listing), plus
# price and surface, which reach it through the sales block. The description
# and the photo links are added separately, tidied.
FINGERPRINT_FIELDS = (
    "property_type",
    "rooms",
    "chambres",
    "surface_m2",
    "terrain_m2",
    "price",
    "dpe",
    "has_ascenseur",
    "has_balcon",
    "has_garage",
    "location",
    "amenities",
)

# Every column the code writes: an allow-list, so nothing else reaches the table.
INSIGHT_COLUMNS = (
    "listing_id",
    "created_at",
    "status",
    "error",
    "fingerprint",
    "model",
    "effort",
    "prompt_version",
    "request_id",
    "stop_reason",
    "input_tokens",
    "output_tokens",
    "cost_usd",
    "price_analysed",
    "surface_m2",
    "comparable_count",
    "median_price_m2",
    "range_low_price_m2",
    "range_high_price_m2",
    "gap_pct",
    "low_sample",
    "sales_from",
    "sales_to",
    "verdict",
    "suggested_action",
    "action_reason",
    "strengths",
    "weaknesses",
    "quartier",
    "quartier_quote",
    "photos_sent",
    "photos_seen",
    "raw_answer",
)


def _short_hash(text: str, length: int = 16) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:length]


# Changes on its own whenever the instructions or the answer shape change, so
# nobody has to remember to bump a number.
PROMPT_VERSION = _short_hash(SYSTEM_PROMPT + json.dumps(OUTPUT_SCHEMA, sort_keys=True), 12)


def _plain(value: Any) -> Any:
    """One value in a form that hashes the same from pandas, the database or a dict.

    Numbers become floats (24, 24.0, Decimal("24.00") and numpy's 24.0 are the
    same surface), a missing value or NaN becomes None, a list or array becomes
    a list of strings.
    """
    if value is None or value is pd.NA:
        return None
    if isinstance(value, str):
        return value
    if hasattr(value, "tolist") and not isinstance(value, (int, float)):
        value = value.tolist()  # numpy scalars and arrays
    if isinstance(value, (list, tuple)):
        return [str(item) for item in value]
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float, Decimal)):
        number = float(value)
        return None if math.isnan(number) else number
    return str(value)


def tidy_description(description: Any) -> str:
    """The description with runs of spaces and line breaks made single spaces."""
    if not isinstance(description, str):
        return ""
    return " ".join(description.split())


def insight_fingerprint(
    listing: Mapping[str, Any],
    context: ComparableContext,
    photo_urls: Iterable[str] | None = None,
) -> str:
    """A hash of everything the model is told about this listing.

    Same facts, same fingerprint, whatever form they arrive in. Photo links
    count in their order (the first is the main photo). The sales part is the
    exact block the model reads, so a new year of sales changes it.
    """
    facts = {field: _plain(listing.get(field)) for field in FINGERPRINT_FIELDS}
    facts["description"] = tidy_description(listing.get("description"))
    facts["photo_urls"] = [url for url in (photo_urls or ()) if isinstance(url, str)]
    facts["sales"] = format_context(context)
    return _short_hash(json.dumps(facts, sort_keys=True, ensure_ascii=False), 64)


def needs_insight(history: Sequence[Mapping[str, Any]], fingerprint: str) -> bool:
    """Whether a listing with this fingerprint should be sent to the model.

    `history` is the listing's stored rows, oldest first, each with at least
    `status` and `fingerprint`. No: the latest successful insight has this
    fingerprint, or MAX_FAILED_ATTEMPTS attempts on it have failed since then.
    Yes otherwise, including a listing never analysed.
    """
    last_ok = None
    for index, row in enumerate(history):
        if row["status"] == STATUS_OK:
            last_ok = index
    if last_ok is not None and history[last_ok]["fingerprint"] == fingerprint:
        return False
    since = history[last_ok + 1 :] if last_ok is not None else history
    failures = sum(
        1 for row in since if row["status"] == STATUS_FAILED and row["fingerprint"] == fingerprint
    )
    return failures < MAX_FAILED_ATTEMPTS


def _points(value: Any, name: str) -> list[dict[str, str]]:
    if not isinstance(value, list):
        raise ValueError(f"{name} must be a list")
    points = []
    for item in value:
        if not isinstance(item, Mapping) or item.get("source") not in SOURCES:
            raise ValueError(f"each {name} item needs a text and a source in {SOURCES}")
        points.append({"text": str(item.get("text", "")), "source": str(item["source"])})
    return points


def _judgement(answer: Mapping[str, Any]) -> dict[str, Any]:
    verdict = answer.get("verdict")
    action = answer.get("suggested_action")
    if verdict not in VERDICTS:
        raise ValueError(f"verdict {verdict!r} is not one of {VERDICTS}")
    if action not in ACTIONS:
        raise ValueError(f"suggested_action {action!r} is not one of {ACTIONS}")
    return {
        "verdict": verdict,
        "suggested_action": action,
        "action_reason": str(answer.get("action_reason", "")),
        "strengths": _points(answer.get("strengths"), "strengths"),
        "weaknesses": _points(answer.get("weaknesses"), "weaknesses"),
        "quartier": str(answer.get("quartier", "")),
        "quartier_quote": str(answer.get("quartier_quote", "")),
        "photos_seen": int(answer.get("photos_seen", 0)),
    }


def build_insight_row(
    result: InsightResult,
    context: ComparableContext,
    fingerprint: str,
    *,
    effort: Effort,
    photos_sent: int,
    created_at: datetime,
    answer: Mapping[str, Any] | None = None,
    answer_error: str | None = None,
) -> dict[str, Any]:
    """The row to store for one attempt (pure, no database).

    `answer` is the model's answer once read and checked (task 5.3.4). The row
    is "ok" only when the call succeeded and a checked answer is given;
    otherwise it is "failed" with the call's error, `answer_error`, or a
    generic reason. The figures always come from `context`, never the model.

    Raises:
        ValueError: the answer's verdict, action or points are off their lists.
    """
    stats = context.stats
    row: dict[str, Any] = {column: None for column in INSIGHT_COLUMNS}
    row.update(
        {
            "listing_id": context.listing_id,
            "created_at": created_at,
            "fingerprint": fingerprint,
            "model": result.model,
            "effort": effort,
            "prompt_version": PROMPT_VERSION,
            "request_id": result.request_id,
            "stop_reason": result.stop_reason,
            "input_tokens": result.input_tokens,
            "output_tokens": result.output_tokens,
            "cost_usd": estimate_cost(result.model, result.input_tokens, result.output_tokens),
            "price_analysed": round(context.listing_price),
            "surface_m2": context.listing_surface_m2,
            "comparable_count": stats.sale_count,
            "median_price_m2": stats.median_price_per_m2,
            "range_low_price_m2": stats.q25_price_per_m2,
            "range_high_price_m2": stats.q75_price_per_m2,
            "gap_pct": context.gap_pct,
            "low_sample": bool(stats.low_sample),
            "sales_from": stats.window_start,
            "sales_to": stats.window_end,
            "photos_sent": photos_sent,
            "raw_answer": result.text,
        }
    )
    if result.ok and answer is not None:
        row.update(_judgement(answer))
        row["status"] = STATUS_OK
    else:
        row["status"] = STATUS_FAILED
        row["error"] = result.error or answer_error or "the answer could not be read"
    return row


def fetch_insight_history(
    engine: Engine, listing_ids: Iterable[str]
) -> dict[str, list[dict[str, Any]]]:
    """The stored attempts of these listings, oldest first (reads only).

    Only what `needs_insight` uses: id, listing_id, created_at, status and
    fingerprint. A listing never analysed gets an empty list.
    """
    ids = sorted({str(listing_id) for listing_id in listing_ids})
    history: dict[str, list[dict[str, Any]]] = {listing_id: [] for listing_id in ids}
    if not ids:
        return history
    table = Table(TABLE_NAME, MetaData(), autoload_with=engine)
    query = (
        select(
            table.c.id, table.c.listing_id, table.c.created_at, table.c.status, table.c.fingerprint
        )
        .where(table.c.listing_id.in_(ids))
        .order_by(table.c.created_at, table.c.id)
    )
    with engine.connect() as connection:
        for row in connection.execute(query).mappings():
            history[row["listing_id"]].append(dict(row))
    return history


def save_insight(engine: Engine, row: Mapping[str, Any]) -> None:
    """Insert one attempt's row, in its own transaction.

    Only the INSIGHT_COLUMNS are written. Retries a dropped connection (see
    common.db.run_in_transaction); an integrity error, such as an unknown
    listing, is logged and raised at once.
    """
    unknown = set(row) - set(INSIGHT_COLUMNS)
    if unknown:
        raise ValueError(f"Not columns of {TABLE_NAME}: {sorted(unknown)}")
    record = {column: row.get(column) for column in INSIGHT_COLUMNS}
    table = Table(TABLE_NAME, MetaData(), autoload_with=engine)

    def _insert(connection: Connection) -> None:
        connection.execute(table.insert(), [record])

    try:
        run_in_transaction(engine, _insert)
    except Exception:
        logger.error("Could not store the insight of listing %s", record["listing_id"])
        raise

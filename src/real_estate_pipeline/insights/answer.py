"""Reading and checking the model's answer (roadmap task 5.3.4).

`check_answer` takes the raw text the model returned (generate.InsightResult)
and gives back either a checked answer, ready for `store.build_insight_row`, or
the reason it cannot be used. Pure code: no model call, no database.

What is refused (the attempt is stored as failed, raw answer kept):
- text that is not a JSON object, a missing field or a field of the wrong type;
- a verdict or action outside the fixed lists, or a point without a valid source.

What is corrected, and reported in `corrections` (Louis approved, 5 Dec 2026):
- a neighbourhood not on the Quartiers list becomes "unknown" (never free text);
  small spelling differences and the listed aliases map to the official name;
- a quote that is not in the description, word for word (ignoring spacing,
  capitals and the kind of apostrophe), makes the neighbourhood "unknown":
  we cannot vouch for it;
- "photos_seen" is replaced by the number of photos really sent (Haiku claimed
  more than it was sent in the 5.3.1 comparison);
- a point drawn from photos when no photo was sent is removed;
- a verdict other than "cannot_judge" on a small or empty sales sample becomes
  "cannot_judge", as the prompt requires (`low_sample` is also set when there
  is no sale at all).
"""

from __future__ import annotations

import json
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from real_estate_pipeline.insights.comparables import ComparableContext
from real_estate_pipeline.insights.prompt import (
    ACTIONS,
    OUTPUT_SCHEMA,
    SOURCES,
    UNKNOWN_QUARTIER,
    VERDICTS,
    Quartier,
)

CANNOT_JUDGE = "cannot_judge"
REQUIRED_FIELDS: tuple[str, ...] = tuple(OUTPUT_SCHEMA["required"])
_TEXT_FIELDS = ("verdict", "suggested_action", "action_reason", "quartier", "quartier_quote")
_APOSTROPHES = str.maketrans({"’": "'", "‘": "'", "`": "'", "´": "'"})


@dataclass(frozen=True)
class CheckedAnswer:
    """A usable answer and the corrections made to it, or why there is none."""

    answer: dict[str, Any] | None
    error: str | None
    corrections: tuple[str, ...] = ()


def _refused(error: str) -> CheckedAnswer:
    return CheckedAnswer(None, error)


def _plain_text(text: str) -> str:
    """Lower case, one kind of apostrophe, single spaces: for finding a quote."""
    return " ".join(text.translate(_APOSTROPHES).casefold().split())


def _name_key(name: str) -> str:
    """A spelling-tolerant key for a neighbourhood name: no accents, hyphens or case."""
    decomposed = unicodedata.normalize("NFKD", name.translate(_APOSTROPHES))
    letters = "".join(c for c in decomposed if not unicodedata.combining(c))
    return " ".join(letters.replace("-", " ").casefold().split())


def _quartier_lookup(quartiers: Sequence[Quartier]) -> dict[str, str]:
    lookup: dict[str, str] = {}
    for quartier in quartiers:
        for spelling in (quartier.name, *quartier.aliases):
            if spelling:
                lookup.setdefault(_name_key(spelling), quartier.name)
    return lookup


def _points(value: Any, name: str) -> list[dict[str, str]] | str:
    """The points as plain dicts, or the reason they are unusable."""
    if not isinstance(value, list):
        return f"{name} is not a list"
    points: list[dict[str, str]] = []
    for item in value:
        if not isinstance(item, Mapping):
            return f"a {name} item is not an object"
        text, source = item.get("text"), item.get("source")
        if not isinstance(text, str) or source not in SOURCES:
            return f"a {name} item needs a text and a source in {SOURCES}"
        points.append({"text": text, "source": source})
    return points


def check_answer(
    text: str | None,
    *,
    description: str | None,
    quartiers: Sequence[Quartier],
    photos_sent: int,
    context: ComparableContext,
) -> CheckedAnswer:
    """Read the model's raw answer and check it against what the code knows."""
    if not text or not text.strip():
        return _refused("the answer is empty")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as error:
        return _refused(f"the answer is not valid JSON ({error.msg})")
    if not isinstance(data, dict):
        return _refused("the answer is not a JSON object")
    missing = [field for field in REQUIRED_FIELDS if field not in data]
    if missing:
        return _refused(f"the answer lacks {', '.join(missing)}")
    for field in _TEXT_FIELDS:
        if not isinstance(data[field], str):
            return _refused(f"{field} is not text")
    if data["verdict"] not in VERDICTS:
        return _refused(f"verdict {data['verdict']!r} is not one of {VERDICTS}")
    if data["suggested_action"] not in ACTIONS:
        return _refused(f"suggested_action {data['suggested_action']!r} is not one of {ACTIONS}")
    seen = data["photos_seen"]
    if isinstance(seen, bool) or not isinstance(seen, int):
        return _refused("photos_seen is not a whole number")

    corrections: list[str] = []
    answer: dict[str, Any] = {
        "verdict": data["verdict"],
        "suggested_action": data["suggested_action"],
        "action_reason": data["action_reason"],
    }
    for name in ("strengths", "weaknesses"):
        points = _points(data[name], name)
        if isinstance(points, str):
            return _refused(points)
        if photos_sent == 0:
            kept = [point for point in points if point["source"] != "photos"]
            if len(kept) != len(points):
                corrections.append(f"{name}: removed points from photos, none were sent")
            points = kept
        answer[name] = points

    quartier, quote = _check_quartier(
        data["quartier"], data["quartier_quote"], description, quartiers, corrections
    )
    answer["quartier"], answer["quartier_quote"] = quartier, quote

    if seen != photos_sent:
        corrections.append(f"photos_seen: the model said {seen}, {photos_sent} were sent")
    answer["photos_seen"] = photos_sent

    stats = context.stats
    if stats.low_sample and answer["verdict"] != CANNOT_JUDGE:
        corrections.append(
            f"verdict: {answer['verdict']!r} on a small sales sample "
            f"({stats.sale_count} sales) became {CANNOT_JUDGE!r}"
        )
        answer["verdict"] = CANNOT_JUDGE
    return CheckedAnswer(answer, None, tuple(corrections))


def _check_quartier(
    quartier: str,
    quote: str,
    description: str | None,
    quartiers: Sequence[Quartier],
    corrections: list[str],
) -> tuple[str, str]:
    """The neighbourhood and quote to keep: an official name with a real quote, or unknown."""
    key = _name_key(quartier)
    if key == _name_key(UNKNOWN_QUARTIER) or not key:
        if quote.strip():
            corrections.append("quartier_quote: dropped, the neighbourhood is unknown")
        return UNKNOWN_QUARTIER, ""
    official = _quartier_lookup(quartiers).get(key)
    if official is None:
        corrections.append(f"quartier: {quartier!r} is not on the list, set to unknown")
        return UNKNOWN_QUARTIER, ""
    plain_quote = _plain_text(quote)
    if not plain_quote or plain_quote not in _plain_text(description or ""):
        corrections.append(
            f"quartier: {official!r} set to unknown, its quote is not in the description"
        )
        return UNKNOWN_QUARTIER, ""
    if official != quartier:
        corrections.append(f"quartier: {quartier!r} written as {official!r}")
    return official, quote.strip()

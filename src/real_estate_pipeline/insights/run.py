"""The end-to-end insight run (roadmap task 5.4.4).

Joins the Phase 5 pieces, for every live listing that matches the criteria:

1. screen the live listings (`filter.screen_listings`, 5.1);
2. build each match's comparable sales (`comparables`, 5.2);
3. skip it when nothing about it changed since its last good insight, or when
   it already failed MAX_FAILED_ATTEMPTS times on the same facts
   (`store.needs_insight`, 5.4.2);
4. otherwise build the prompt with photos (5.3.2), ask the model (5.3.3,
   Sonnet 5.5 at medium effort by default), check the answer (5.3.4) and save
   the attempt, ok or failed (5.4.1).

**Every live listing is screened, not only the ones the last scrape marked
"new" or "modified".** The scrape's "modified" means a price change only, while
a new insight is wanted whenever anything changes. The
fingerprint in step 3 sees every change, and costs nothing for a listing that
has not changed.

**Spending is capped.** Before each call the run checks that the money already
spent plus the worst case for one more call (WORST_CASE_INPUT_TOKENS in, the
full MAX_TOKENS out) stays within `cost_limit`; otherwise it stops and the
remaining listings are reported as not run.

A failed call or an unreadable answer never stops the run: it is saved as a
failed attempt with its reason. A database error while saving does stop it,
because every later call would be paid for and lost.

`process_matches` holds the loop and takes the client and the save step as
parameters, so it is tested with fakes; `run_insights` wires it to Supabase.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import anthropic
import pandas as pd
from sqlalchemy.engine import Engine

from real_estate_pipeline.insights.answer import check_answer
from real_estate_pipeline.insights.comparables import ComparableContext, comparable_contexts
from real_estate_pipeline.insights.filter import (
    MATCH,
    NO_MATCH,
    REVIEW,
    listings_for_insight,
    screen_listings,
)
from real_estate_pipeline.insights.generate import (
    DEFAULT_EFFORT,
    DEFAULT_MODEL,
    MAX_TOKENS,
    Effort,
    estimate_cost,
    generate_insight,
)
from real_estate_pipeline.insights.prompt import Quartier, build_prompt
from real_estate_pipeline.insights.quartiers import TOULON_QUARTIERS
from real_estate_pipeline.insights.store import (
    STATUS_OK,
    build_insight_row,
    fetch_insight_history,
    insight_fingerprint,
    needs_insight,
    save_insight,
)
from real_estate_pipeline.paruvendu.runner import load_stored_listings

logger = logging.getLogger(__name__)

DEFAULT_COST_LIMIT_USD = 1.00
# A generous bound on one request's input. The 5.3.1 comparison measured about
# 8,900 tokens for a studio with six photos, but the first real run (5 Dec 2026)
# saw up to 14,474 for a long description: hence 25,000.
WORST_CASE_INPUT_TOKENS = 25_000

# What happened to each matching listing.
SKIPPED_UNCHANGED = "skipped_unchanged"  # its current insight already covers these facts
SKIPPED_FAILURES = "skipped_failures"  # too many failed attempts on these facts
WOULD_SEND = "would_send"  # dry run: it would have been sent
NOT_RUN_LIMIT = "not_run_limit"  # the --limit was reached
NOT_RUN_COST = "not_run_cost"  # the spending cap was reached
OK = "ok"
FAILED = "failed"


@dataclass(frozen=True)
class ListingOutcome:
    """The result for one matching listing."""

    listing_id: str
    outcome: str
    price: float | None = None
    gap_pct: float | None = None
    verdict: str | None = None
    suggested_action: str | None = None
    quartier: str | None = None
    cost_usd: float = 0.0
    error: str | None = None
    corrections: tuple[str, ...] = ()


@dataclass
class InsightRunResult:
    """What a run did, for the report."""

    model: str
    effort: str
    dry_run: bool
    live_count: int = 0
    screened: dict[str, int] = field(default_factory=dict)
    outcomes: list[ListingOutcome] = field(default_factory=list)

    @property
    def cost_usd(self) -> float:
        """Estimated dollars spent on model calls in this run."""
        return sum(item.cost_usd for item in self.outcomes)

    def count(self, outcome: str) -> int:
        """How many listings ended with `outcome` (one of the outcome constants)."""
        return sum(1 for item in self.outcomes if item.outcome == outcome)


def worst_case_call_cost(model: str) -> float:
    """The most one call can cost, by the bounds above.

    Raises:
        ValueError: the model's price is unknown, so spending cannot be capped.
    """
    cost = estimate_cost(model, WORST_CASE_INPUT_TOKENS, MAX_TOKENS)
    if cost is None:
        raise ValueError(f"No price is known for {model!r}: add it to PRICES_PER_MILLION")
    return cost


def photo_links(listing: Mapping[str, Any]) -> list[str]:
    """The listing's stored photo links, as a plain list (None, NaN or an array allowed)."""
    value = listing.get("photo_urls")
    if value is None or isinstance(value, (str, float)):
        return []
    return [url for url in list(value) if isinstance(url, str)]


def select_matches(stored: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The live listings screened against the criteria, and the matches among them.

    Every live listing is screened as if new (see the module docstring); the
    listings already marked as gone are left out.
    """
    live = stored.loc[stored["delisted_at"].isna()].copy()
    live["diff_status"] = "new"
    screened = screen_listings(live)
    return screened, listings_for_insight(screened)


def process_matches(
    matches: pd.DataFrame,
    contexts: Sequence[ComparableContext],
    history: Mapping[str, Sequence[Mapping[str, Any]]],
    *,
    client: anthropic.Anthropic | None,
    save: Callable[[dict[str, Any]], None],
    quartiers: Sequence[Quartier] = TOULON_QUARTIERS,
    model: str = DEFAULT_MODEL,
    effort: Effort = DEFAULT_EFFORT,
    dry_run: bool = False,
    limit: int | None = None,
    cost_limit: float = DEFAULT_COST_LIMIT_USD,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> list[ListingOutcome]:
    """Decide, call, check and save for each match, in order (see the module docstring).

    `contexts` lines up with the rows of `matches`. `history` maps a listing id
    to its stored attempts, oldest first. `client` may be None only in a dry
    run, which never calls the model nor saves. `limit` caps the number of
    listings sent to the model (or, in a dry run, that would be sent).
    """
    if not dry_run and client is None:
        raise ValueError("A real run needs a client")
    worst_case = worst_case_call_cost(model)
    outcomes: list[ListingOutcome] = []
    sent = 0
    spent = 0.0
    rows = matches.to_dict(orient="records")
    for listing, context in zip(rows, contexts, strict=True):
        listing_id = str(listing["id"])
        photos = photo_links(listing)
        fingerprint = insight_fingerprint(listing, context, photos)
        base = {
            "listing_id": listing_id,
            "price": context.listing_price,
            "gap_pct": context.gap_pct,
        }
        attempts = history.get(listing_id, [])
        if not needs_insight(attempts, fingerprint):
            ok_rows = [row for row in attempts if row["status"] == STATUS_OK]
            unchanged = bool(ok_rows) and ok_rows[-1]["fingerprint"] == fingerprint
            outcomes.append(
                ListingOutcome(**base, outcome=SKIPPED_UNCHANGED if unchanged else SKIPPED_FAILURES)
            )
            continue
        if limit is not None and sent >= limit:
            outcomes.append(ListingOutcome(**base, outcome=NOT_RUN_LIMIT))
            continue
        if spent + worst_case > cost_limit:
            outcomes.append(ListingOutcome(**base, outcome=NOT_RUN_COST))
            continue
        sent += 1
        if dry_run:
            outcomes.append(ListingOutcome(**base, outcome=WOULD_SEND))
            continue

        assert client is not None  # checked above
        prompt = build_prompt(listing, context, quartiers, photos)
        result = generate_insight(client, prompt, model, effort)
        checked = None
        if result.ok:
            checked = check_answer(
                result.text,
                description=listing.get("description"),
                quartiers=quartiers,
                photos_sent=prompt.photos_sent,
                context=context,
            )
        row = build_insight_row(
            result,
            context,
            fingerprint,
            effort=effort,
            photos_sent=prompt.photos_sent,
            created_at=clock(),
            answer=checked.answer if checked else None,
            answer_error=checked.error if checked else None,
        )
        cost = row["cost_usd"] or 0.0
        spent += cost
        save(row)
        outcome = ListingOutcome(
            **base,
            outcome=OK if row["status"] == STATUS_OK else FAILED,
            verdict=row["verdict"],
            suggested_action=row["suggested_action"],
            quartier=row["quartier"],
            cost_usd=cost,
            error=row["error"],
            corrections=checked.corrections if checked else (),
        )
        logger.info("Listing %s: %s (%.4f USD)", listing_id, outcome.outcome, cost)
        outcomes.append(outcome)
    return outcomes


def run_insights(
    engine: Engine,
    client: anthropic.Anthropic | None,
    *,
    model: str = DEFAULT_MODEL,
    effort: Effort = DEFAULT_EFFORT,
    dry_run: bool = False,
    limit: int | None = None,
    cost_limit: float = DEFAULT_COST_LIMIT_USD,
) -> InsightRunResult:
    """Run the insights on Supabase: reads listings, sales and past attempts, saves new ones.

    A dry run only reads. Raises whatever the database raises (see the module
    docstring for why a save error stops the run).
    """
    worst_case_call_cost(model)  # an unknown price stops the run before any read
    result = InsightRunResult(model=model, effort=effort, dry_run=dry_run)
    stored = load_stored_listings(engine)
    screened, matches = select_matches(stored)
    result.live_count = len(screened)
    result.screened = {
        status: int((screened["criteria_status"] == status).sum())
        for status in (MATCH, REVIEW, NO_MATCH)
    }
    if matches.empty:
        return result
    contexts = comparable_contexts(engine, matches)
    history = fetch_insight_history(engine, matches["id"])
    result.outcomes = process_matches(
        matches,
        contexts,
        history,
        client=client,
        save=lambda row: save_insight(engine, row),
        model=model,
        effort=effort,
        dry_run=dry_run,
        limit=limit,
        cost_limit=cost_limit,
    )
    return result


_LABELS = {
    OK: "analysed",
    FAILED: "failed",
    WOULD_SEND: "would be analysed",
    SKIPPED_UNCHANGED: "skipped, unchanged",
    SKIPPED_FAILURES: "skipped, too many failures",
    NOT_RUN_LIMIT: "not run, limit reached",
    NOT_RUN_COST: "not run, spending cap reached",
}


def format_report(result: InsightRunResult) -> str:
    """A short plain-text report of the run."""
    title = "DRY RUN (no call, nothing written)" if result.dry_run else "Insight run"
    lines = [
        f"{title}: model {result.model}, effort {result.effort}",
        f"Live listings: {result.live_count}; match {result.screened.get(MATCH, 0)}, "
        f"review {result.screened.get(REVIEW, 0)}, no match {result.screened.get(NO_MATCH, 0)}",
    ]
    for outcome, label in _LABELS.items():
        count = result.count(outcome)
        if count:
            lines.append(f"  {label}: {count}")
    lines.append(f"Estimated cost: {result.cost_usd:.4f} USD")
    for item in result.outcomes:
        gap = "" if item.gap_pct is None else f", {item.gap_pct:+.0f}% vs median"
        price = "" if item.price is None else f" {item.price:,.0f} EUR{gap}"
        detail = _LABELS[item.outcome]
        if item.outcome == OK:
            detail = f"{item.verdict}, {item.suggested_action}, quartier {item.quartier}"
        elif item.outcome == FAILED:
            detail = f"failed: {item.error}"
        lines.append(f"- {item.listing_id}{price}: {detail}")
        lines.extend(f"    corrected: {note}" for note in item.corrections)
    return "\n".join(lines)

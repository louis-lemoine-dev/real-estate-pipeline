"""The scheduled DVF refresh (roadmap 7.3): check each commune's count, load only what changed.

The DVF+ API serves a new release weeks or months after DGFiP publishes it, so the refresh
does not trust the calendar. Each run asks the API how many mutations every commune has
(one request per commune) and compares that with the count recorded after the commune's
last successful load, in the `dvf_commune_counts` table:

- count went up, or no count recorded yet: the commune is reloaded with the usual loader
  (dvf/runner.py, upsert by id_mutation, nothing deleted), then its new count is recorded;
- count unchanged: nothing to do;
- count went down: the commune is NOT loaded and the run fails, so Louis sees it. A drop
  can mean a broken API answer, or that old mutations left the source (our copies stay);
  either way a person should look first. `load_all` overrides this.

A commune whose count cannot be read is not loaded either, and also fails the run.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import Column, DateTime, Integer, MetaData, String, Table, select
from sqlalchemy.engine import Connection, Engine

from real_estate_pipeline.common.db import run_in_transaction
from real_estate_pipeline.dvf.client import RATE_LIMIT_SECONDS, fetch_mutation_count
from real_estate_pipeline.dvf.runner import (
    MAX_ERROR_CHARS,
    CommuneResult,
    format_report,
    has_failures,
    load_communes,
    validate_commune_codes,
)

logger = logging.getLogger(__name__)

# Mirrors db/migrations/0007_create_dvf_commune_counts.sql. Only these three columns are
# ever read or written.
_metadata = MetaData()
COUNTS_TABLE = Table(
    "dvf_commune_counts",
    _metadata,
    Column("commune_code", String, primary_key=True),
    Column("mutation_count", Integer, nullable=False),
    Column("loaded_at", DateTime(timezone=True), nullable=False),
)


# After this many unreadable counts in a row the API is taken to be down and the run stops
# asking (see read_counts).
MAX_CONSECUTIVE_FAILURES = 3


@dataclass(frozen=True)
class CountDrop:
    code: str
    recorded: int
    reported: int


@dataclass(frozen=True)
class RefreshPlan:
    """What a refresh should do, decided from the counts alone (no database, no API)."""

    to_load: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    dropped: list[CountDrop] = field(default_factory=list)
    unreadable: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class RefreshReport:
    plan: RefreshPlan
    reported_counts: dict[str, int]
    loaded: list[CommuneResult] = field(default_factory=list)
    recorded: list[str] = field(default_factory=list)
    check_only: bool = False


def plan_refresh(
    reported: dict[str, int],
    recorded: dict[str, int],
    unreadable: dict[str, str] | None = None,
    load_all: bool = False,
) -> RefreshPlan:
    """Sort the communes into load / unchanged / dropped, in the order of `reported`.

    `reported` holds the counts the API gave this run, `recorded` the counts stored after
    each commune's last load, `unreadable` the communes whose count could not be read (with
    the reason). With `load_all`, every commune with a readable count is loaded.
    """
    unreadable = dict(unreadable or {})
    to_load: list[str] = []
    unchanged: list[str] = []
    dropped: list[CountDrop] = []
    for code, count in reported.items():
        previous = recorded.get(code)
        if load_all or previous is None or count > previous:
            to_load.append(code)
        elif count == previous:
            unchanged.append(code)
        else:
            dropped.append(CountDrop(code=code, recorded=previous, reported=count))
    return RefreshPlan(to_load=to_load, unchanged=unchanged, dropped=dropped, unreadable=unreadable)


def read_counts(
    codes: Sequence[str],
    fetch_count: Callable[[str], int] = fetch_mutation_count,
    pause_seconds: float = RATE_LIMIT_SECONDS,
    max_consecutive_failures: int = MAX_CONSECUTIVE_FAILURES,
) -> tuple[dict[str, int], dict[str, str]]:
    """Ask the API for each commune's count. A failure is recorded, not raised.

    After `max_consecutive_failures` failures in a row the API is taken to be down: the
    communes not asked yet are recorded as unreadable too, without a request. (A failed
    commune costs about six minutes of retries, so twelve of them would cost over an hour.)
    """
    reported: dict[str, int] = {}
    unreadable: dict[str, str] = {}
    failures_in_a_row = 0
    for index, code in enumerate(codes):
        if failures_in_a_row >= max_consecutive_failures:
            unreadable[code] = (
                f"not asked: the API failed {failures_in_a_row} times in a row and is "
                "taken to be down"
            )
            continue
        try:
            reported[code] = fetch_count(code)
            failures_in_a_row = 0
            logger.info("Commune %s: the API reports %d mutations", code, reported[code])
        except Exception as error:
            failures_in_a_row += 1
            logger.exception("Commune %s: count could not be read", code)
            text = f"{type(error).__name__}: {error}"
            unreadable[code] = text[:MAX_ERROR_CHARS]
        if index < len(codes) - 1:
            time.sleep(pause_seconds)
    return reported, unreadable


def read_recorded_counts(engine: Engine) -> dict[str, int]:
    """The count recorded after each commune's last successful load."""

    def _read(connection: Connection) -> dict[str, int]:
        rows = connection.execute(
            select(COUNTS_TABLE.c.commune_code, COUNTS_TABLE.c.mutation_count)
        )
        return {str(code): int(count) for code, count in rows}

    return run_in_transaction(engine, _read)


def record_count(engine: Engine, code: str, count: int, now: datetime | None = None) -> None:
    """Store a commune's count after a successful load (update the row, or insert it)."""
    if count < 0:
        raise ValueError(f"Commune {code}: a mutation count cannot be negative ({count})")
    loaded_at = now or datetime.now(UTC)

    def _write(connection: Connection) -> None:
        values = {"mutation_count": count, "loaded_at": loaded_at}
        updated = connection.execute(
            COUNTS_TABLE.update().where(COUNTS_TABLE.c.commune_code == code).values(**values)
        )
        if updated.rowcount == 0:
            connection.execute(COUNTS_TABLE.insert().values(commune_code=code, **values))

    run_in_transaction(engine, _write)


def refresh(
    engine: Engine,
    codes: Sequence[str],
    check_only: bool = False,
    load_all: bool = False,
    fetch_count: Callable[[str], int] = fetch_mutation_count,
    load: Callable[[list[str], Engine], list[CommuneResult]] = load_communes,
    pause_seconds: float = RATE_LIMIT_SECONDS,
) -> RefreshReport:
    """Check the counts, then (unless `check_only`) load the communes that changed.

    A commune's new count is recorded only when its load succeeded, so a failed load is
    simply tried again next run. `check_only` reads the database and the API and writes
    nothing.
    """
    to_check = validate_commune_codes(codes)
    recorded = read_recorded_counts(engine)
    reported, unreadable = read_counts(to_check, fetch_count, pause_seconds)
    plan = plan_refresh(reported, recorded, unreadable, load_all=load_all)

    if check_only or not plan.to_load:
        return RefreshReport(plan=plan, reported_counts=reported, check_only=check_only)

    results = load(plan.to_load, engine)
    recorded_now: list[str] = []
    for result in results:
        if result.status == "loaded":
            record_count(engine, result.code, reported[result.code])
            recorded_now.append(result.code)
    return RefreshReport(plan=plan, reported_counts=reported, loaded=results, recorded=recorded_now)


def refresh_failed(report: RefreshReport) -> bool:
    """A run fails if a count was unreadable, a count went down, or a load failed."""
    return bool(report.plan.unreadable or report.plan.dropped or has_failures(report.loaded))


def format_refresh_report(report: RefreshReport) -> str:
    plan = report.plan
    lines: list[str] = []
    verb = "Would load" if report.check_only else "To load"
    lines.append(f"{verb}: {', '.join(plan.to_load) or 'none'} | unchanged: {len(plan.unchanged)}")
    for code in plan.to_load:
        lines.append(f"{code}  count now {report.reported_counts[code]}")
    for drop in plan.dropped:
        lines.append(
            f"{drop.code}  COUNT WENT DOWN from {drop.recorded} to {drop.reported}: not loaded. "
            "Check the API, then reload it by hand with --all if the drop is real."
        )
    for code, error in plan.unreadable.items():
        lines.append(f"{code}  COUNT UNREADABLE  {error}")
    if report.loaded:
        lines.append("")
        lines.append(format_report(report.loaded))
        lines.append(f"Counts recorded for: {', '.join(report.recorded) or 'none'}")
    elif plan.to_load and report.check_only:
        lines.append("Check only: nothing was loaded or recorded.")
    elif not plan.to_load and not plan.dropped and not plan.unreadable:
        lines.append("Nothing new in the DVF API: no load needed.")
    elif not plan.to_load:
        lines.append("Nothing was loaded: see the problems above.")
    return "\n".join(lines)

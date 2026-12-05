"""The daily run: every stage of the ParuVendu pipeline in one command (roadmap 7.1.1-7.1.2, 7.2).

The order is fixed:

    preflight (database answers; API key present on a real run)
    -> 1. scrape ParuVendu and bring the database up to date (Phase 3)
    -> 2. make the AI insights of the matching listings (Phase 5)
    -> 3. sync the listings that have an insight into the Notion Pipeline (Phase 6)

This module only sequences the stages and decides what a failure means. The
real work stays in `paruvendu.runner.run_scrape`, `insights.run.run_insights` and
`notion.sync.sync_items`, which are used unchanged.

**What stops the run and what does not (7.1.2):**

- A failed preflight stops everything before any stage starts: a database that
  does not answer (wrong DATABASE_URL, Supabase project paused) or a missing
  ANTHROPIC_API_KEY. Nothing is read from the site and nothing is written.
- A failed scrape stops the run: insights are not made from stale data. The
  scrape writes nothing until the whole site has been read and checked, and
  each listing update is saved in the same transaction as its price-change
  event, so a failure never leaves one without the other.
- The insight stage is marked failed when it raises (a database error while
  saving) or when every listing sent to the model failed: that pattern means a
  bad key or an API outage, not a bad listing, and must not look like a quiet
  day. Some failures among successes are only a warning: those listings are
  retried by the next run (up to 3 attempts on unchanged facts). Reaching the
  spending cap is a warning too.
- A failed insight stage does not stop the Notion sync: the sync reads the
  insights already stored, so it is still useful, and an insight that was paid
  for is never lost because the sync failed (the next run sends it again).
- The Notion sync is marked failed when it raises (Notion unreachable, a missing
  NOTION_API_KEY, a Pipeline field that no longer matches the code: nothing is
  written then) or when every listing it tried failed. Some failed listings
  among successes are only a warning: the next run compares again and fixes them.

The run as a whole fails (exit code 1 in `scripts/run_daily.py`) when the
preflight or any stage failed. Warnings are printed but do not fail the run.
Ctrl-C is not caught: it stops the run at once.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

import anthropic
from sqlalchemy import text
from sqlalchemy.engine import Engine

from real_estate_pipeline.insights import run as insight_run
from real_estate_pipeline.insights.generate import DEFAULT_EFFORT, DEFAULT_MODEL, make_client
from real_estate_pipeline.notion import sync as notion_sync
from real_estate_pipeline.notion.client import NotionClient
from real_estate_pipeline.paruvendu import runner as scrape_runner

logger = logging.getLogger(__name__)

# Stage outcomes.
STAGE_OK = "ok"
STAGE_WARNING = "ok, with warnings"
STAGE_FAILED = "failed"
STAGE_NOT_RUN = "not run"  # an earlier stage that stops the run failed
STAGE_NOT_BUILT = "not built yet"  # an empty slot for a stage not built yet
_NO_TIMING = (STAGE_NOT_RUN, STAGE_NOT_BUILT)  # stages that never started

SCRAPE_STAGE = "Scrape ParuVendu"
INSIGHT_STAGE = "AI insights"
SYNC_STAGE = "Notion sync"


@dataclass(frozen=True)
class StageReport:
    """What a stage returns when it did not raise.

    `error` set means the stage ran to its end but its result is a failure (for
    example every model call failed). `warnings` are worth reading but do not
    fail the run.
    """

    text: str
    warnings: tuple[str, ...] = ()
    error: str | None = None


@dataclass(frozen=True)
class Stage:
    """One step of the run. `run` is None for a slot that is not built yet."""

    name: str
    run: Callable[[], StageReport] | None
    stops_run_on_failure: bool


@dataclass(frozen=True)
class StageOutcome:
    name: str
    status: str
    report: str = ""
    warnings: tuple[str, ...] = ()
    error: str = ""
    seconds: float = 0.0


@dataclass
class DailyRunResult:
    dry_run: bool
    started_at: datetime
    preflight_error: str = ""
    stages: list[StageOutcome] = field(default_factory=list)

    @property
    def failed(self) -> bool:
        return bool(self.preflight_error) or any(s.status == STAGE_FAILED for s in self.stages)


def run_stages(
    stages: Sequence[Stage], clock: Callable[[], float] = time.monotonic
) -> list[StageOutcome]:
    """Run the stages in order and record each outcome.

    A stage that raises, or returns a report with `error`, is failed. After a
    failed stage whose `stops_run_on_failure` is True, every later stage is
    "not run". Only `Exception` is caught, so Ctrl-C still stops the run.
    """
    outcomes: list[StageOutcome] = []
    stopped_by = ""
    for stage in stages:
        if stopped_by:
            outcomes.append(StageOutcome(stage.name, STAGE_NOT_RUN, error=f"{stopped_by} failed"))
            continue
        if stage.run is None:
            logger.info("Stage %r: not built yet, skipped", stage.name)
            outcomes.append(StageOutcome(stage.name, STAGE_NOT_BUILT))
            continue

        logger.info("Stage %r: starting", stage.name)
        start = clock()
        try:
            report = stage.run()
        except Exception as error:
            logger.exception("Stage %r failed", stage.name)
            outcome = StageOutcome(
                stage.name,
                STAGE_FAILED,
                error=f"{type(error).__name__}: {error}",
                seconds=clock() - start,
            )
        else:
            if report.error:
                logger.error("Stage %r failed: %s", stage.name, report.error)
                status = STAGE_FAILED
            elif report.warnings:
                status = STAGE_WARNING
            else:
                status = STAGE_OK
            outcome = StageOutcome(
                stage.name,
                status,
                report=report.text,
                warnings=report.warnings,
                error=report.error or "",
                seconds=clock() - start,
            )
        logger.info("Stage %r: %s in %.1f s", stage.name, outcome.status, outcome.seconds)
        outcomes.append(outcome)
        if outcome.status == STAGE_FAILED and stage.stops_run_on_failure:
            stopped_by = stage.name
    return outcomes


def judge_insight_run(result: insight_run.InsightRunResult) -> StageReport:
    """Turn an insight run into a stage report, applying the rules in the module docstring."""
    ok = result.count(insight_run.OK)
    failed = result.count(insight_run.FAILED)
    warnings: list[str] = []
    error = None
    if failed and not ok:
        error = (
            f"all {failed} listing(s) sent to the model failed: "
            "check the API key, the spending limit and the Anthropic status page"
        )
    elif failed:
        warnings.append(f"{failed} listing(s) failed; the next run retries them")
    not_run = result.count(insight_run.NOT_RUN_COST)
    if not_run:
        warnings.append(f"spending cap reached: {not_run} listing(s) left for the next run")
    return StageReport(insight_run.format_report(result), tuple(warnings), error)


# Outcomes of a listing the sync handled successfully (dry-run outcomes included).
_SYNC_SUCCESSES = (
    notion_sync.CREATED,
    notion_sync.UPDATED,
    notion_sync.UNCHANGED,
    notion_sync.SKIPPED_WITHDRAWN,
    notion_sync.WOULD_CREATE,
    notion_sync.WOULD_UPDATE,
)


def judge_sync_run(result: notion_sync.SyncResult) -> StageReport:
    """Turn a Notion sync run into a stage report, applying the rules in the module docstring."""
    failed = result.count(notion_sync.FAILED)
    succeeded = sum(result.count(outcome) for outcome in _SYNC_SUCCESSES)
    warnings = list(result.warnings)
    error = None
    if failed and not succeeded:
        error = (
            f"all {failed} listing(s) failed in Notion: check the Notion status page "
            "and that the Pipeline database is still shared with the connection"
        )
    elif failed:
        warnings.append(f"{failed} listing(s) failed in Notion; the next run fixes them")
    return StageReport(notion_sync.format_report(result), tuple(warnings), error)


# Shown first when the database check fails. After a long pause of the daily run the
# usual cause is the free Supabase plan pausing the project (7.2.3); the raw error
# alone does not say so.
DATABASE_DOWN_HINT = (
    "The database did not answer. If the Supabase project is paused (the free plan "
    "pauses it after about a week without use), restore it in the Supabase dashboard, "
    "then start the run again (Run workflow on GitHub)."
)


def check_database(engine: Engine) -> None:
    """Raise if the database does not answer (wrong URL, project paused, network down)."""
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))


def daily_stages(
    engine: Engine,
    client: anthropic.Anthropic | None,
    *,
    dry_run: bool,
    cost_limit: float,
) -> list[Stage]:
    """The real stages, wired to Supabase, ParuVendu, the Anthropic API and Notion."""

    def scrape() -> StageReport:
        result = scrape_runner.run_scrape(engine, scrape_runner.DEFAULT_BASE_URL, dry_run=dry_run)
        return StageReport(scrape_runner.format_report(result))

    def insights() -> StageReport:
        result = insight_run.run_insights(
            engine,
            client,
            model=DEFAULT_MODEL,
            effort=DEFAULT_EFFORT,
            dry_run=dry_run,
            cost_limit=cost_limit,
        )
        return judge_insight_run(result)

    def sync() -> StageReport:
        items = notion_sync.load_items(engine)
        result = notion_sync.sync_items(items, NotionClient.from_env(), dry_run=dry_run)
        return judge_sync_run(result)

    return [
        Stage(SCRAPE_STAGE, scrape, stops_run_on_failure=True),
        Stage(INSIGHT_STAGE, insights, stops_run_on_failure=False),
        Stage(SYNC_STAGE, sync, stops_run_on_failure=False),
    ]


def run_daily(
    engine: Engine,
    *,
    dry_run: bool = False,
    cost_limit: float = insight_run.DEFAULT_COST_LIMIT_USD,
    make_anthropic_client: Callable[[], anthropic.Anthropic] = make_client,
    build_stages: Callable[..., list[Stage]] = daily_stages,
    now: datetime | None = None,
) -> DailyRunResult:
    """Check the database and the key, then run every stage. Never raises for a stage failure.

    `make_anthropic_client` and `build_stages` can be replaced so tests touch no
    real system.
    """
    result = DailyRunResult(dry_run=dry_run, started_at=now or datetime.now(UTC))
    try:
        check_database(engine)
    except Exception as error:
        logger.exception("Preflight failed: the database did not answer")
        result.preflight_error = f"{DATABASE_DOWN_HINT} Error: {type(error).__name__}: {error}"
        return result
    try:
        client = None if dry_run else make_anthropic_client()
    except Exception as error:
        logger.exception("Preflight failed")
        result.preflight_error = f"{type(error).__name__}: {error}"
        return result
    stages = build_stages(engine, client, dry_run=dry_run, cost_limit=cost_limit)
    result.stages = run_stages(stages)
    return result


def _duration(seconds: float) -> str:
    minutes, rest = divmod(round(seconds), 60)
    return f"{minutes}m {rest:02d}s" if minutes else f"{rest}s"


def format_daily_report(result: DailyRunResult) -> str:
    """The whole run in plain words, ending with OK or FAILED."""
    mode = "DRY RUN, nothing written" if result.dry_run else "REAL RUN"
    lines = [f"Daily run ({mode}), started {result.started_at:%Y-%m-%d %H:%M} UTC"]
    if result.preflight_error:
        lines.append(f"Preflight FAILED, no stage was run: {result.preflight_error}")
    for number, stage in enumerate(result.stages, start=1):
        timing = f" ({_duration(stage.seconds)})" if stage.status not in _NO_TIMING else ""
        lines.append("")
        lines.append(f"{number}. {stage.name}: {stage.status}{timing}")
        if stage.status in (STAGE_FAILED, STAGE_NOT_RUN):
            lines.append(f"   reason: {stage.error}")
        lines.extend(f"   warning: {warning}" for warning in stage.warnings)
        lines.extend(f"   {line}" for line in stage.report.splitlines())
    if result.dry_run and result.stages:
        lines.append("")
        lines.append(
            "Note: in a dry run the insight stage sees the database as it was before "
            "the scrape, because the dry scrape writes nothing."
        )
    lines.append("")
    failed = [s.name for s in result.stages if s.status == STAGE_FAILED]
    if result.preflight_error:
        failed.insert(0, "preflight")
    lines.append(f"RESULT: FAILED ({', '.join(failed)})" if failed else "RESULT: OK")
    return "\n".join(lines)

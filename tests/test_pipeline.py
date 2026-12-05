"""Tests for the daily run (roadmap 7.1.1-7.1.2, 7.2): order, what stops the run, the report.

Stages are fakes, so no test touches ParuVendu, Supabase, the Anthropic API or Notion.
The database check runs against in-memory SQLite (and a path that cannot open).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

from real_estate_pipeline import pipeline
from real_estate_pipeline.insights import run as insight_run
from real_estate_pipeline.insights.run import InsightRunResult, ListingOutcome
from real_estate_pipeline.notion import sync as notion_sync
from real_estate_pipeline.notion.sync import SyncItem, SyncOutcome, SyncResult
from real_estate_pipeline.paruvendu.runner import DEFAULT_BASE_URL, ScrapeRunResult
from real_estate_pipeline.pipeline import (
    DATABASE_DOWN_HINT,
    INSIGHT_STAGE,
    SCRAPE_STAGE,
    STAGE_FAILED,
    STAGE_NOT_BUILT,
    STAGE_NOT_RUN,
    STAGE_OK,
    STAGE_WARNING,
    SYNC_STAGE,
    DailyRunResult,
    Stage,
    StageOutcome,
    StageReport,
    daily_stages,
    format_daily_report,
    judge_insight_run,
    judge_sync_run,
    run_daily,
    run_stages,
)

NOW = datetime(2026, 12, 5, 18, 30, tzinfo=UTC)


def ok_stage(name: str, calls: list[str], *, stops: bool = False, text: str = "") -> Stage:
    def run() -> StageReport:
        calls.append(name)
        return StageReport(text or f"{name} done")

    return Stage(name, run, stops_run_on_failure=stops)


def raising_stage(name: str, calls: list[str], *, stops: bool) -> Stage:
    def run() -> StageReport:
        calls.append(name)
        raise RuntimeError(f"{name} broke")

    return Stage(name, run, stops_run_on_failure=stops)


def ticking_clock(step: float = 2.0) -> Callable[[], float]:
    ticks = iter(range(0, 1000))
    return lambda: next(ticks) * step


def sqlite_engine() -> Engine:
    return create_engine("sqlite://")


def broken_engine() -> Engine:
    return create_engine("sqlite:////no/such/folder/for/this/test.db")


def any_client() -> Any:
    return object()


def insight_result(*outcomes: str) -> InsightRunResult:
    result = InsightRunResult(model="m", effort="medium", dry_run=False, live_count=10)
    result.outcomes = [ListingOutcome(f"id{i}", outcome) for i, outcome in enumerate(outcomes)]
    return result


# --- run_stages: order and what stops the run ---


def test_stages_run_in_order_and_all_ok() -> None:
    calls: list[str] = []
    outcomes = run_stages([ok_stage("a", calls), ok_stage("b", calls), ok_stage("c", calls)])
    assert calls == ["a", "b", "c"]
    assert [o.status for o in outcomes] == [STAGE_OK, STAGE_OK, STAGE_OK]
    assert outcomes[1].report == "b done"


def test_a_failed_stage_that_stops_the_run_skips_every_later_stage() -> None:
    calls: list[str] = []
    outcomes = run_stages(
        [
            raising_stage("scrape", calls, stops=True),
            ok_stage("insights", calls),
            ok_stage("sync", calls),
        ]
    )
    assert calls == ["scrape"]
    assert [o.status for o in outcomes] == [STAGE_FAILED, STAGE_NOT_RUN, STAGE_NOT_RUN]
    assert outcomes[0].error == "RuntimeError: scrape broke"
    assert outcomes[1].error == "scrape failed"


def test_a_failed_stage_that_does_not_stop_the_run_lets_later_stages_run() -> None:
    calls: list[str] = []
    outcomes = run_stages(
        [ok_stage("scrape", calls), raising_stage("insights", calls, stops=False)]
        + [ok_stage("sync", calls)]
    )
    assert calls == ["scrape", "insights", "sync"]
    assert [o.status for o in outcomes] == [STAGE_OK, STAGE_FAILED, STAGE_OK]


def test_a_report_with_an_error_is_a_failure_and_can_stop_the_run() -> None:
    calls: list[str] = []
    failing = Stage("a", lambda: StageReport("text", error="all calls failed"), True)
    outcomes = run_stages([failing, ok_stage("b", calls)])
    assert outcomes[0].status == STAGE_FAILED
    assert outcomes[0].error == "all calls failed"
    assert outcomes[0].report == "text"
    assert outcomes[1].status == STAGE_NOT_RUN
    assert calls == []


def test_warnings_make_the_stage_ok_with_warnings() -> None:
    outcomes = run_stages([Stage("a", lambda: StageReport("t", warnings=("careful",)), False)])
    assert outcomes[0].status == STAGE_WARNING
    assert outcomes[0].warnings == ("careful",)


def test_a_slot_not_built_is_skipped_without_failing() -> None:
    calls: list[str] = []
    outcomes = run_stages([Stage("sync", None, True), ok_stage("after", calls)])
    assert outcomes[0].status == STAGE_NOT_BUILT
    assert calls == ["after"]


def test_a_slot_not_built_after_a_stopping_failure_is_reported_not_run() -> None:
    calls: list[str] = []
    outcomes = run_stages([raising_stage("scrape", calls, stops=True), Stage("sync", None, False)])
    assert outcomes[1].status == STAGE_NOT_RUN


def test_each_stage_is_timed() -> None:
    calls: list[str] = []
    outcomes = run_stages(
        [ok_stage("a", calls), raising_stage("b", calls, stops=False)], clock=ticking_clock(3.0)
    )
    assert [o.seconds for o in outcomes] == [3.0, 3.0]


def test_ctrl_c_is_not_caught() -> None:
    def interrupted() -> StageReport:
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        run_stages([Stage("a", interrupted, False)])


# --- judge_insight_run: when the insight stage counts as failed ---


def test_insights_all_ok_or_skipped_is_ok() -> None:
    report = judge_insight_run(insight_result(insight_run.OK, insight_run.SKIPPED_UNCHANGED))
    assert report.error is None
    assert report.warnings == ()
    assert "Insight run" in report.text


def test_insights_with_nothing_to_send_is_ok() -> None:
    report = judge_insight_run(insight_result())
    assert report.error is None
    assert report.warnings == ()


def test_insights_where_every_sent_listing_failed_is_a_failure() -> None:
    report = judge_insight_run(
        insight_result(insight_run.FAILED, insight_run.FAILED, insight_run.SKIPPED_UNCHANGED)
    )
    assert report.error is not None
    assert "all 2 listing(s)" in report.error
    assert "API key" in report.error


def test_one_failure_alone_is_a_failure() -> None:
    assert judge_insight_run(insight_result(insight_run.FAILED)).error is not None


def test_some_failures_among_successes_are_a_warning() -> None:
    report = judge_insight_run(
        insight_result(insight_run.OK, insight_run.FAILED, insight_run.FAILED)
    )
    assert report.error is None
    assert report.warnings == ("2 listing(s) failed; the next run retries them",)


def test_reaching_the_spending_cap_is_a_warning() -> None:
    report = judge_insight_run(
        insight_result(insight_run.OK, insight_run.NOT_RUN_COST, insight_run.NOT_RUN_COST)
    )
    assert report.error is None
    assert report.warnings == ("spending cap reached: 2 listing(s) left for the next run",)


def test_dry_run_would_send_is_ok() -> None:
    report = judge_insight_run(insight_result(insight_run.WOULD_SEND, insight_run.WOULD_SEND))
    assert report.error is None
    assert report.warnings == ()


def sync_result(
    *outcomes: str, dry_run: bool = False, warnings: tuple[str, ...] = ()
) -> SyncResult:
    return SyncResult(
        dry_run=dry_run,
        outcomes=[
            SyncOutcome(
                str(index), outcome, error="boom" if outcome == notion_sync.FAILED else None
            )
            for index, outcome in enumerate(outcomes)
        ],
        cards_in_notion=13,
        warnings=list(warnings),
    )


# --- judge_sync_run: what a Notion sync result means for the run ---


@pytest.mark.parametrize(
    "outcomes",
    [
        (notion_sync.CREATED,),
        (notion_sync.UPDATED,),
        (notion_sync.UNCHANGED,),
        (notion_sync.SKIPPED_WITHDRAWN,),
        (notion_sync.WOULD_CREATE,),
        (notion_sync.WOULD_UPDATE,),
        (),
    ],
)
def test_sync_without_failure_is_ok(outcomes: tuple[str, ...]) -> None:
    report = judge_sync_run(sync_result(*outcomes))
    assert report.error is None
    assert report.warnings == ()


def test_sync_where_every_listing_failed_is_a_failure() -> None:
    report = judge_sync_run(sync_result(notion_sync.FAILED, notion_sync.FAILED))
    assert report.error is not None
    assert "all 2 listing(s) failed in Notion" in report.error
    assert report.warnings == ()


@pytest.mark.parametrize(
    "success",
    [
        notion_sync.CREATED,
        notion_sync.UPDATED,
        notion_sync.UNCHANGED,
        notion_sync.SKIPPED_WITHDRAWN,
        notion_sync.WOULD_CREATE,
        notion_sync.WOULD_UPDATE,
    ],
)
def test_sync_with_some_failures_is_a_warning(success: str) -> None:
    """Each handled listing counts as a success, so one failure next to it is only a warning."""
    report = judge_sync_run(sync_result(success, notion_sync.FAILED))
    assert report.error is None
    assert report.warnings == ("1 listing(s) failed in Notion; the next run fixes them",)


def test_sync_not_run_by_limit_alone_is_not_a_success() -> None:
    report = judge_sync_run(sync_result(notion_sync.NOT_RUN_LIMIT, notion_sync.FAILED))
    assert report.error is not None


def test_sync_warnings_are_passed_on_and_report_is_the_sync_report() -> None:
    result = sync_result(notion_sync.UNCHANGED, warnings=("two cards share id 1",))
    report = judge_sync_run(result)
    assert report.warnings == ("two cards share id 1",)
    assert report.text == notion_sync.format_report(result)


# --- daily_stages: the wiring to the real runners ---


def fake_scrape_result(dry_run: bool) -> ScrapeRunResult:
    return ScrapeRunResult(
        dry_run=dry_run, scraped=780, new=2, unchanged=770, modified=8, gone=0, site_total=781
    )


@pytest.mark.parametrize("dry_run", [True, False])
def test_daily_stages_wire_the_real_runners(monkeypatch: pytest.MonkeyPatch, dry_run: bool) -> None:
    seen: dict[str, Any] = {}
    engine = sqlite_engine()
    client: Any = object()
    notion_client: Any = object()
    items = [SyncItem({"id": "1"}, {"id": 1})]

    def fake_run_scrape(eng: Engine, url: str, dry_run: bool = False) -> ScrapeRunResult:
        seen["scrape"] = (eng, url, dry_run)
        return fake_scrape_result(dry_run)

    def fake_run_insights(eng: Engine, cl: Any, **kwargs: Any) -> InsightRunResult:
        seen["insights"] = (eng, cl, kwargs)
        return insight_result(insight_run.OK)

    def fake_load_items(eng: Engine) -> list[SyncItem]:
        seen["load"] = eng
        return items

    def fake_sync_items(its: Any, cl: Any, **kwargs: Any) -> SyncResult:
        seen["sync"] = (its, cl, kwargs)
        return sync_result(notion_sync.UNCHANGED, dry_run=dry_run)

    monkeypatch.setattr(pipeline.scrape_runner, "run_scrape", fake_run_scrape)
    monkeypatch.setattr(pipeline.insight_run, "run_insights", fake_run_insights)
    monkeypatch.setattr(pipeline.notion_sync, "load_items", fake_load_items)
    monkeypatch.setattr(pipeline.notion_sync, "sync_items", fake_sync_items)
    monkeypatch.setattr(pipeline.NotionClient, "from_env", classmethod(lambda cls: notion_client))

    stages = daily_stages(engine, client, dry_run=dry_run, cost_limit=0.5)
    assert [s.name for s in stages] == [SCRAPE_STAGE, INSIGHT_STAGE, SYNC_STAGE]
    assert [s.stops_run_on_failure for s in stages] == [True, False, False]

    outcomes = run_stages(stages)
    assert seen["scrape"] == (engine, DEFAULT_BASE_URL, dry_run)
    eng, cl, kwargs = seen["insights"]
    assert eng is engine and cl is client
    assert kwargs["dry_run"] is dry_run
    assert kwargs["cost_limit"] == 0.5
    assert kwargs["model"] == pipeline.DEFAULT_MODEL
    assert kwargs["effort"] == pipeline.DEFAULT_EFFORT
    assert seen["load"] is engine
    its, cl, kwargs = seen["sync"]
    assert its is items and cl is notion_client
    assert kwargs == {"dry_run": dry_run}
    assert "Listings found on the site: 780 of the 781" in outcomes[0].report
    assert "unchanged: 1" in outcomes[2].report
    assert [o.status for o in outcomes] == [STAGE_OK, STAGE_OK, STAGE_OK]


def test_missing_notion_key_fails_only_the_sync_stage(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NOTION_API_KEY", raising=False)
    monkeypatch.setattr("real_estate_pipeline.notion.client.load_dotenv", lambda: None)
    monkeypatch.setattr(
        pipeline.scrape_runner, "run_scrape", lambda *a, **k: fake_scrape_result(False)
    )
    monkeypatch.setattr(
        pipeline.insight_run, "run_insights", lambda *a, **k: insight_result(insight_run.OK)
    )
    monkeypatch.setattr(pipeline.notion_sync, "load_items", lambda eng: [])
    outcomes = run_stages(daily_stages(sqlite_engine(), None, dry_run=False, cost_limit=1.0))
    assert [o.status for o in outcomes] == [STAGE_OK, STAGE_OK, STAGE_FAILED]
    assert "NOTION_API_KEY is not set" in outcomes[2].error


def test_daily_stages_judge_the_sync_run(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        pipeline.scrape_runner, "run_scrape", lambda *a, **k: fake_scrape_result(False)
    )
    monkeypatch.setattr(
        pipeline.insight_run, "run_insights", lambda *a, **k: insight_result(insight_run.OK)
    )
    monkeypatch.setattr(pipeline.notion_sync, "load_items", lambda eng: [])
    monkeypatch.setattr(pipeline.NotionClient, "from_env", classmethod(lambda cls: object()))
    monkeypatch.setattr(
        pipeline.notion_sync, "sync_items", lambda *a, **k: sync_result(notion_sync.FAILED)
    )
    outcomes = run_stages(daily_stages(sqlite_engine(), None, dry_run=False, cost_limit=1.0))
    assert outcomes[2].status == STAGE_FAILED


def test_daily_stages_judge_the_insight_run(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        pipeline.scrape_runner, "run_scrape", lambda *a, **k: fake_scrape_result(False)
    )
    monkeypatch.setattr(
        pipeline.insight_run, "run_insights", lambda *a, **k: insight_result(insight_run.FAILED)
    )
    outcomes = run_stages(daily_stages(sqlite_engine(), None, dry_run=False, cost_limit=1.0))
    assert outcomes[1].status == STAGE_FAILED


# --- run_daily: preflight, then the stages ---


class StageRecorder:
    """A `build_stages` stand-in that records what it was given."""

    def __init__(self, stages: list[Stage]) -> None:
        self.stages = stages
        self.calls: list[tuple[Any, Any, dict[str, Any]]] = []

    def __call__(self, engine: Engine, client: Any, **kwargs: Any) -> list[Stage]:
        self.calls.append((engine, client, kwargs))
        return self.stages


def test_run_daily_real_run_makes_a_client_and_runs_the_stages() -> None:
    calls: list[str] = []
    client: Any = object()
    recorder = StageRecorder([ok_stage("a", calls), ok_stage("b", calls)])
    engine = sqlite_engine()
    result = run_daily(
        engine,
        cost_limit=0.25,
        make_anthropic_client=lambda: client,
        build_stages=recorder,
        now=NOW,
    )
    assert recorder.calls == [(engine, client, {"dry_run": False, "cost_limit": 0.25})]
    assert calls == ["a", "b"]
    assert not result.failed
    assert result.started_at == NOW


def test_run_daily_dry_run_needs_no_api_key() -> None:
    def no_key() -> Any:
        raise ValueError("ANTHROPIC_API_KEY is not set (put it in .env)")

    recorder = StageRecorder([])
    result = run_daily(
        sqlite_engine(), dry_run=True, make_anthropic_client=no_key, build_stages=recorder
    )
    assert not result.failed
    assert recorder.calls[0][1] is None
    assert recorder.calls[0][2]["dry_run"] is True


def test_run_daily_missing_key_on_a_real_run_stops_before_any_stage() -> None:
    def no_key() -> Any:
        raise ValueError("ANTHROPIC_API_KEY is not set (put it in .env)")

    recorder = StageRecorder([])
    result = run_daily(sqlite_engine(), make_anthropic_client=no_key, build_stages=recorder)
    assert result.failed
    assert result.preflight_error == "ValueError: ANTHROPIC_API_KEY is not set (put it in .env)"
    assert recorder.calls == []
    assert result.stages == []


def test_run_daily_database_that_does_not_answer_stops_before_any_stage() -> None:
    made_client: list[bool] = []

    def make_client() -> Any:
        made_client.append(True)
        return object()

    recorder = StageRecorder([])
    result = run_daily(broken_engine(), make_anthropic_client=make_client, build_stages=recorder)
    assert result.failed
    assert result.preflight_error.startswith(DATABASE_DOWN_HINT + " Error: OperationalError")
    assert recorder.calls == []
    assert made_client == []


def test_database_hint_tells_what_to_do_when_supabase_is_paused() -> None:
    assert "paused" in DATABASE_DOWN_HINT
    assert "restore it in the Supabase dashboard" in DATABASE_DOWN_HINT
    assert "Run workflow" in DATABASE_DOWN_HINT


def test_run_daily_missing_key_does_not_get_the_database_hint() -> None:
    def no_key() -> Any:
        raise ValueError("ANTHROPIC_API_KEY is not set (put it in .env)")

    result = run_daily(
        sqlite_engine(), make_anthropic_client=no_key, build_stages=StageRecorder([])
    )
    assert "Supabase" not in result.preflight_error


def test_report_of_a_paused_database_shows_the_hint() -> None:
    result = run_daily(broken_engine(), build_stages=StageRecorder([]), now=NOW)
    report = format_daily_report(result)
    assert f"Preflight FAILED, no stage was run: {DATABASE_DOWN_HINT}" in report
    assert report.endswith("RESULT: FAILED (preflight)")


def test_run_daily_fails_when_a_stage_fails() -> None:
    calls: list[str] = []
    recorder = StageRecorder([ok_stage("a", calls), raising_stage("b", calls, stops=False)])
    result = run_daily(sqlite_engine(), make_anthropic_client=any_client, build_stages=recorder)
    assert result.failed


def test_warnings_and_empty_slots_do_not_fail_the_run() -> None:
    result = DailyRunResult(
        dry_run=False,
        started_at=NOW,
        stages=[
            StageOutcome("a", STAGE_WARNING, warnings=("w",)),
            StageOutcome("b", STAGE_NOT_BUILT),
        ],
    )
    assert not result.failed


def test_a_stage_not_run_alone_does_not_fail_the_run() -> None:
    # Only a failed stage (or preflight) fails the run; "not run" follows from it.
    result = DailyRunResult(False, NOW, stages=[StageOutcome("a", STAGE_NOT_RUN)])
    assert not result.failed


# --- format_daily_report ---


def test_report_of_a_good_run() -> None:
    result = DailyRunResult(
        dry_run=False,
        started_at=NOW,
        stages=[
            StageOutcome(SCRAPE_STAGE, STAGE_OK, report="line one\nline two", seconds=125.4),
            StageOutcome(INSIGHT_STAGE, STAGE_WARNING, report="ins", warnings=("w1",), seconds=9),
            StageOutcome(SYNC_STAGE, STAGE_NOT_BUILT),
        ],
    )
    assert format_daily_report(result) == "\n".join(
        [
            "Daily run (REAL RUN), started 2026-12-05 18:30 UTC",
            "",
            "1. Scrape ParuVendu: ok (2m 05s)",
            "   line one",
            "   line two",
            "",
            "2. AI insights: ok, with warnings (9s)",
            "   warning: w1",
            "   ins",
            "",
            "3. Notion sync: not built yet",
            "",
            "RESULT: OK",
        ]
    )


def test_report_of_a_failed_scrape() -> None:
    result = DailyRunResult(
        dry_run=True,
        started_at=NOW,
        stages=[
            StageOutcome(SCRAPE_STAGE, STAGE_FAILED, error="ScrapeAnomalyError: low", seconds=3),
            StageOutcome(INSIGHT_STAGE, STAGE_NOT_RUN, error="Scrape ParuVendu failed"),
        ],
    )
    report = format_daily_report(result)
    assert report.startswith("Daily run (DRY RUN, nothing written), started 2026-12-05 18:30")
    assert "1. Scrape ParuVendu: failed (3s)\n   reason: ScrapeAnomalyError: low" in report
    assert "2. AI insights: not run\n   reason: Scrape ParuVendu failed" in report
    assert "dry run the insight stage sees the database as it was before" in report
    assert report.endswith("RESULT: FAILED (Scrape ParuVendu)")


def test_report_of_a_failed_preflight() -> None:
    result = DailyRunResult(False, NOW, preflight_error="OperationalError: no route")
    report = format_daily_report(result)
    assert "Preflight FAILED, no stage was run: OperationalError: no route" in report
    assert "dry run" not in report
    assert report.endswith("RESULT: FAILED (preflight)")

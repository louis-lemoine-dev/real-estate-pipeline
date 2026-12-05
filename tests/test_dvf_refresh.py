"""Tests for src/real_estate_pipeline/dvf/refresh.py, the monthly DVF refresh (roadmap 7.3).

The API is replaced by a fake count function and, except in the end-to-end test, the loader
by a fake that records which communes it was asked to load. The counts table is a real
in-memory SQLite table shaped like migration 0007.
"""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path
from unittest.mock import call, patch

import pytest
from sqlalchemy import (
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
    select,
)
from sqlalchemy.engine import Engine

from real_estate_pipeline.dvf.load import LoadSummary
from real_estate_pipeline.dvf.models import Transaction
from real_estate_pipeline.dvf.orchestrator import DEFAULT_COMMUNE_CODES
from real_estate_pipeline.dvf.refresh import (
    CountDrop,
    RefreshPlan,
    RefreshReport,
    format_refresh_report,
    plan_refresh,
    read_counts,
    read_recorded_counts,
    record_count,
    refresh,
    refresh_failed,
)
from real_estate_pipeline.dvf.runner import CommuneResult, load_communes

REVEST, PRADET, CARQUEIRANNE = "83103", "83098", "83034"
MIGRATION = (
    Path(__file__).parent.parent / "db" / "migrations" / "0007_create_dvf_commune_counts.sql"
)
NOW = datetime(2026, 12, 5, 21, 0, tzinfo=UTC)


@pytest.fixture
def engine() -> Engine:
    engine = create_engine("sqlite:///:memory:")
    metadata = MetaData()
    Table(
        "dvf_commune_counts",
        metadata,
        Column("commune_code", String, primary_key=True),
        Column("mutation_count", Integer, nullable=False),
        Column("loaded_at", DateTime(timezone=True), nullable=False),
    )
    Table(
        "transactions",
        metadata,
        Column("id_mutation", Integer, primary_key=True, autoincrement=False),
        Column("date", Date, nullable=False),
        Column("year", Integer, nullable=False),
        Column("price", Float, nullable=True),
        Column("is_vefa", Boolean, nullable=False),
        Column("nature_mutation_code", Integer, nullable=False),
        Column("nature_mutation_label", String, nullable=False),
        Column("property_type_code", String, nullable=False),
        Column("property_type_label", String, nullable=False),
        Column("surface_bati", Float, nullable=False),
        Column("surface_terrain", Float, nullable=False),
        Column("rooms", Integer, nullable=True),
        Column("commune_code", String, nullable=False),
    )
    metadata.create_all(engine)
    return engine


def _rows(engine: Engine) -> dict[str, tuple[int, datetime]]:
    table = Table("dvf_commune_counts", MetaData(), autoload_with=engine)
    with engine.connect() as connection:
        return {
            code: (count, loaded_at) for code, count, loaded_at in connection.execute(select(table))
        }


def _counts(**by_code: int):
    """A fake API count function; a value of -1 makes that commune's request fail."""

    def fetch_count(code: str) -> int:
        value = by_code[code]
        if value == -1:
            raise RuntimeError("502 Server Error: Proxy Error")
        return value

    return fetch_count


class FakeLoad:
    """Stands in for load_communes: records the communes asked for, fails the ones listed."""

    def __init__(self, failing: tuple[str, ...] = ()):
        self.calls: list[list[str]] = []
        self.failing = failing

    def __call__(self, codes: list[str], engine: Engine) -> list[CommuneResult]:
        self.calls.append(list(codes))
        results = []
        for code in codes:
            if code in self.failing:
                results.append(CommuneResult(code=code, status="failed", error="boom"))
            else:
                summary = LoadSummary(inserted=1, updated=0, unchanged=0)
                results.append(
                    CommuneResult(code=code, status="loaded", fetched=1, summary=summary)
                )
        return results


def _refresh(engine: Engine, codes, fetch_count, load, **options) -> RefreshReport:
    return refresh(engine, codes, fetch_count=fetch_count, load=load, pause_seconds=0, **options)


# --- plan_refresh: the decision, from the counts alone ---------------------------------------


def test_a_count_that_went_up_is_loaded():
    plan = plan_refresh({REVEST: 780}, {REVEST: 773})
    assert plan.to_load == [REVEST]
    assert plan.unchanged == [] and plan.dropped == []


def test_an_unchanged_count_is_left_alone():
    plan = plan_refresh({REVEST: 773}, {REVEST: 773})
    assert plan.to_load == [] and plan.unchanged == [REVEST]


def test_a_count_that_went_down_is_not_loaded():
    plan = plan_refresh({REVEST: 700}, {REVEST: 773})
    assert plan.to_load == []
    assert plan.dropped == [CountDrop(code=REVEST, recorded=773, reported=700)]


def test_a_commune_with_no_recorded_count_is_loaded():
    plan = plan_refresh({REVEST: 773}, {})
    assert plan.to_load == [REVEST]


def test_load_all_loads_every_readable_commune_even_unchanged_or_dropped():
    plan = plan_refresh({REVEST: 773, PRADET: 10}, {REVEST: 773, PRADET: 3080}, load_all=True)
    assert plan.to_load == [REVEST, PRADET]
    assert plan.unchanged == [] and plan.dropped == []


def test_the_plan_keeps_the_order_of_the_communes():
    plan = plan_refresh({CARQUEIRANNE: 2, REVEST: 2, PRADET: 2}, {})
    assert plan.to_load == [CARQUEIRANNE, REVEST, PRADET]


def test_unreadable_communes_are_carried_and_never_loaded():
    plan = plan_refresh({REVEST: 780}, {REVEST: 773, PRADET: 1}, {PRADET: "boom"}, load_all=True)
    assert plan.to_load == [REVEST]
    assert plan.unreadable == {PRADET: "boom"}


# --- read_counts: one request per commune, a failure does not stop the others ----------------


def test_counts_are_read_for_each_commune_and_a_failure_is_recorded():
    reported, unreadable = read_counts(
        [REVEST, PRADET, CARQUEIRANNE], _counts(**{REVEST: 773, PRADET: -1, CARQUEIRANNE: 5}), 0
    )
    assert reported == {REVEST: 773, CARQUEIRANNE: 5}
    assert list(unreadable) == [PRADET]
    assert "502 Server Error: Proxy Error" in unreadable[PRADET]


def test_the_run_stops_asking_after_three_failures_in_a_row():
    asked: list[str] = []

    def fetch_count(code: str) -> int:
        asked.append(code)
        raise RuntimeError("504")

    codes = list(DEFAULT_COMMUNE_CODES)
    reported, unreadable = read_counts(codes, fetch_count, 0)

    assert asked == codes[:3]
    assert reported == {}
    assert list(unreadable) == codes
    assert "taken to be down" in unreadable[codes[5]]
    assert "504" in unreadable[codes[0]]


def test_a_success_resets_the_failure_streak():
    asked: list[str] = []
    results = {"a": -1, "b": -1, "c": 5, "d": -1, "e": -1, "f": 6}

    def fetch_count(code: str) -> int:
        asked.append(code)
        if results[code] == -1:
            raise RuntimeError("504")
        return results[code]

    reported, unreadable = read_counts(list(results), fetch_count, 0)

    assert asked == list(results)
    assert reported == {"c": 5, "f": 6}
    assert list(unreadable) == ["a", "b", "d", "e"]


def test_the_failure_limit_can_be_set():
    asked: list[str] = []

    def fetch_count(code: str) -> int:
        asked.append(code)
        raise RuntimeError("504")

    read_counts([REVEST, PRADET, CARQUEIRANNE], fetch_count, 0, max_consecutive_failures=1)
    assert asked == [REVEST]


def test_the_pause_happens_between_communes_only():
    fetch_count = _counts(**{REVEST: 1, PRADET: 2})
    with patch("real_estate_pipeline.dvf.refresh.time.sleep") as sleep:
        read_counts([REVEST, PRADET], fetch_count, pause_seconds=7)
    assert sleep.call_args_list == [call(7)]


def test_a_long_error_is_cut():
    def fetch_count(code: str) -> int:
        raise RuntimeError("x" * 5000)

    _, unreadable = read_counts([REVEST], fetch_count, 0)
    assert len(unreadable[REVEST]) <= 500


# --- the counts table -------------------------------------------------------------------------


def test_recording_a_new_commune_inserts_its_row(engine: Engine):
    record_count(engine, REVEST, 773, now=NOW)
    assert read_recorded_counts(engine) == {REVEST: 773}


def test_recording_again_updates_the_row_and_its_date(engine: Engine):
    record_count(engine, REVEST, 773, now=datetime(2026, 11, 4, tzinfo=UTC))
    record_count(engine, REVEST, 790, now=NOW)

    rows = _rows(engine)
    assert list(rows) == [REVEST]
    count, loaded_at = rows[REVEST]
    assert count == 790
    assert loaded_at.replace(tzinfo=UTC) == NOW


def test_recording_one_commune_leaves_the_others_alone(engine: Engine):
    record_count(engine, REVEST, 773, now=NOW)
    record_count(engine, PRADET, 3080, now=NOW)
    record_count(engine, REVEST, 800, now=NOW)
    assert read_recorded_counts(engine) == {REVEST: 800, PRADET: 3080}


def test_a_negative_count_is_refused(engine: Engine):
    with pytest.raises(ValueError, match="negative"):
        record_count(engine, REVEST, -1)
    assert read_recorded_counts(engine) == {}


# --- refresh: the whole run -------------------------------------------------------------------


def test_only_communes_whose_count_went_up_are_loaded_and_recorded(engine: Engine):
    record_count(engine, REVEST, 773, now=NOW)
    record_count(engine, PRADET, 3080, now=NOW)
    load = FakeLoad()

    report = _refresh(engine, [REVEST, PRADET], _counts(**{REVEST: 790, PRADET: 3080}), load)

    assert load.calls == [[REVEST]]
    assert report.recorded == [REVEST]
    assert read_recorded_counts(engine) == {REVEST: 790, PRADET: 3080}
    assert not refresh_failed(report)


def test_nothing_changed_means_no_load_and_no_write(engine: Engine):
    record_count(engine, REVEST, 773, now=NOW)
    load = FakeLoad()

    report = _refresh(engine, [REVEST], _counts(**{REVEST: 773}), load)

    assert load.calls == []
    assert _rows(engine)[REVEST][0] == 773
    assert _rows(engine)[REVEST][1].replace(tzinfo=UTC) == NOW
    assert not refresh_failed(report)


def test_check_only_loads_nothing_and_writes_nothing(engine: Engine):
    record_count(engine, REVEST, 773, now=NOW)
    load = FakeLoad()

    report = _refresh(engine, [REVEST], _counts(**{REVEST: 790}), load, check_only=True)

    assert load.calls == []
    assert report.plan.to_load == [REVEST]
    assert read_recorded_counts(engine) == {REVEST: 773}
    assert report.check_only


def test_a_failed_load_keeps_the_old_count_so_the_next_run_retries(engine: Engine):
    record_count(engine, REVEST, 773, now=NOW)
    record_count(engine, PRADET, 3080, now=NOW)
    load = FakeLoad(failing=(REVEST,))

    report = _refresh(engine, [REVEST, PRADET], _counts(**{REVEST: 790, PRADET: 3090}), load)

    assert read_recorded_counts(engine) == {REVEST: 773, PRADET: 3090}
    assert report.recorded == [PRADET]
    assert refresh_failed(report)


def test_a_skipped_commune_is_not_recorded(engine: Engine):
    def load(codes: list[str], engine: Engine) -> list[CommuneResult]:
        return [CommuneResult(code=code, status="skipped") for code in codes]

    report = _refresh(engine, [REVEST], _counts(**{REVEST: 790}), load)
    assert report.recorded == []
    assert read_recorded_counts(engine) == {}


def test_a_dropped_count_is_not_loaded_and_fails_the_run(engine: Engine):
    record_count(engine, REVEST, 773, now=NOW)
    record_count(engine, PRADET, 3080, now=NOW)
    load = FakeLoad()

    report = _refresh(engine, [REVEST, PRADET], _counts(**{REVEST: 700, PRADET: 3090}), load)

    assert load.calls == [[PRADET]]
    assert read_recorded_counts(engine) == {REVEST: 773, PRADET: 3090}
    assert refresh_failed(report)


def test_load_all_reloads_a_dropped_commune_and_records_its_new_count(engine: Engine):
    record_count(engine, REVEST, 773, now=NOW)
    load = FakeLoad()

    report = _refresh(engine, [REVEST], _counts(**{REVEST: 700}), load, load_all=True)

    assert load.calls == [[REVEST]]
    assert read_recorded_counts(engine) == {REVEST: 700}
    assert not refresh_failed(report)


def test_an_unreadable_count_is_not_loaded_and_fails_the_run(engine: Engine):
    load = FakeLoad()

    report = _refresh(engine, [REVEST, PRADET], _counts(**{REVEST: -1, PRADET: 5}), load)

    assert load.calls == [[PRADET]]
    assert refresh_failed(report)


def test_an_unknown_commune_is_refused_before_any_request(engine: Engine):
    def fetch_count(code: str) -> int:
        raise AssertionError("no request should be made")

    with pytest.raises(ValueError, match="unknown commune"):
        _refresh(engine, ["99999"], fetch_count, FakeLoad())


def test_end_to_end_with_the_real_loader(engine: Engine):
    """The real runner loads the changed commune into `transactions`; then its count is kept."""
    base = Transaction(
        id_mutation=1,
        date=date(2019, 3, 14),
        year=2019,
        price=150000.0,
        is_vefa=False,
        nature_mutation_code=1,
        nature_mutation_label="Vente",
        property_type_code="1",
        property_type_label="UN APPARTEMENT",
        surface_bati=40.0,
        surface_terrain=0.0,
        rooms=2,
        commune_code=REVEST,
    )
    # A late-arriving older sale (2019) counts like a recent one: the whole commune is reloaded.
    fetched = [base, replace(base, id_mutation=2, date=date(2016, 6, 1), year=2016)]

    def real_load(codes: list[str], engine: Engine) -> list[CommuneResult]:
        return load_communes(codes, engine, fetch=lambda _codes: fetched, pause_seconds=0)

    record_count(engine, REVEST, 1, now=NOW)
    report = _refresh(engine, [REVEST], _counts(**{REVEST: 2}), real_load)

    table = Table("transactions", MetaData(), autoload_with=engine)
    with engine.connect() as connection:
        stored = sorted(connection.execute(select(table.c.id_mutation)).scalars())
    assert stored == [1, 2]
    assert read_recorded_counts(engine) == {REVEST: 2}
    assert not refresh_failed(report)


# --- refresh_failed and the report ------------------------------------------------------------


def test_refresh_failed_is_false_for_a_clean_plan():
    assert not refresh_failed(
        RefreshReport(plan=RefreshPlan(unchanged=[REVEST]), reported_counts={})
    )


@pytest.mark.parametrize(
    "plan",
    [
        RefreshPlan(dropped=[CountDrop(REVEST, 773, 700)]),
        RefreshPlan(unreadable={REVEST: "boom"}),
    ],
)
def test_refresh_failed_for_each_problem_in_the_plan(plan: RefreshPlan):
    assert refresh_failed(RefreshReport(plan=plan, reported_counts={}))


def test_the_report_names_what_would_load_in_check_only():
    report = RefreshReport(
        plan=RefreshPlan(to_load=[REVEST], unchanged=[PRADET]),
        reported_counts={REVEST: 790},
        check_only=True,
    )
    text = format_refresh_report(report)
    assert f"Would load: {REVEST} | unchanged: 1" in text
    assert f"{REVEST}  count now 790" in text
    assert "nothing was loaded or recorded" in text


def test_the_report_says_when_nothing_is_new():
    report = RefreshReport(plan=RefreshPlan(unchanged=[REVEST]), reported_counts={REVEST: 773})
    assert "Nothing new in the DVF API" in format_refresh_report(report)


def test_the_report_never_says_nothing_is_new_when_counts_could_not_be_read():
    report = RefreshReport(plan=RefreshPlan(unreadable={REVEST: "boom"}), reported_counts={})
    text = format_refresh_report(report)
    assert "Nothing new" not in text
    assert "Nothing was loaded" in text


def test_the_report_flags_drops_and_unreadable_counts():
    report = RefreshReport(
        plan=RefreshPlan(dropped=[CountDrop(REVEST, 773, 700)], unreadable={PRADET: "boom"}),
        reported_counts={REVEST: 700},
    )
    text = format_refresh_report(report)
    assert f"{REVEST}  COUNT WENT DOWN from 773 to 700" in text
    assert f"{PRADET}  COUNT UNREADABLE  boom" in text


def test_the_report_includes_the_load_report_and_what_was_recorded():
    summary = LoadSummary(inserted=17, updated=0, unchanged=773)
    report = RefreshReport(
        plan=RefreshPlan(to_load=[REVEST]),
        reported_counts={REVEST: 790},
        loaded=[CommuneResult(code=REVEST, status="loaded", fetched=790, summary=summary)],
        recorded=[REVEST],
    )
    text = format_refresh_report(report)
    assert "17 inserted" in text
    assert f"Counts recorded for: {REVEST}" in text


# --- migration 0007's starting counts ---------------------------------------------------------


def test_the_migration_seeds_every_commune_with_the_november_counts():
    seeded = {
        code: int(count)
        for code, count in re.findall(r"\('(\d{5})', (\d+),", MIGRATION.read_text())
    }
    assert sorted(seeded) == sorted(DEFAULT_COMMUNE_CODES)
    assert sum(seeded.values()) == 125_569
    assert seeded["83137"] == 47_296  # Toulon


def test_the_migration_has_no_semicolon_inside_a_comment():
    """apply_migration.py splits on every `;`, so one inside a comment breaks the file."""
    for line in MIGRATION.read_text().splitlines():
        if line.lstrip().startswith("--"):
            assert ";" not in line.rstrip()[:-1], line

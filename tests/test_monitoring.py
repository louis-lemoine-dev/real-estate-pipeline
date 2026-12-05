"""Tests for the run summary and the missed-run watchdog (roadmap 7.4). No network."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import requests

from real_estate_pipeline.monitoring import (
    github_summary,
    ping_watchdog,
    write_github_summary,
)
from real_estate_pipeline.pipeline import (
    STAGE_FAILED,
    STAGE_NOT_RUN,
    STAGE_OK,
    STAGE_WARNING,
    DailyRunResult,
    StageOutcome,
)

NOW = datetime(2026, 12, 6, 5, 17, tzinfo=UTC)
URL = "https://hc-ping.example/secret-uuid"


def good_run(dry_run: bool = False) -> DailyRunResult:
    return DailyRunResult(
        dry_run=dry_run,
        started_at=NOW,
        stages=[StageOutcome("Scrape ParuVendu", STAGE_OK, report="784 listings")],
    )


def failed_run() -> DailyRunResult:
    return DailyRunResult(
        dry_run=False,
        started_at=NOW,
        stages=[
            StageOutcome("Scrape ParuVendu", STAGE_FAILED, error="Timeout: site down"),
            StageOutcome("AI insights", STAGE_NOT_RUN, error="Scrape ParuVendu failed"),
            StageOutcome("Notion sync", STAGE_WARNING, warnings=("2 failed",)),
        ],
    )


class FakePost:
    def __init__(self, failures: int = 0, status_error: bool = False) -> None:
        self.calls: list[dict[str, Any]] = []
        self.failures = failures
        self.status_error = status_error

    def __call__(self, url: str, **kwargs: Any) -> requests.Response:
        self.calls.append({"url": url, **kwargs})
        if len(self.calls) <= self.failures:
            raise requests.ConnectionError(f"cannot reach {url}")
        response = requests.Response()
        response.status_code = 500 if self.status_error else 200
        return response


def test_summary_of_a_good_run() -> None:
    text = github_summary(good_run())
    assert "## Daily run: OK (real run)" in text
    assert "- **Scrape ParuVendu**: ok" in text
    assert "RESULT: OK" in text


def test_summary_puts_the_failure_and_its_reason_in_the_headline_and_list() -> None:
    text = github_summary(failed_run())
    assert "## Daily run: FAILED (real run)" in text
    assert "- **Scrape ParuVendu**: FAILED, Timeout: site down" in text
    assert "- **AI insights**: not run, Scrape ParuVendu failed" in text
    assert "  - warning: 2 failed" in text


def test_summary_of_a_failed_preflight() -> None:
    result = DailyRunResult(dry_run=False, started_at=NOW, preflight_error="OperationalError: x")
    text = github_summary(result)
    assert "## Daily run: FAILED" in text
    assert "**Preflight failed**, no stage ran: `OperationalError: x`" in text


def test_summary_is_appended_to_the_file_and_skipped_without_one(tmp_path: Path) -> None:
    target = tmp_path / "summary.md"
    target.write_text("earlier step\n")
    write_github_summary(good_run(), str(target))
    assert target.read_text().startswith("earlier step\n## Daily run: OK")
    write_github_summary(good_run(), None)  # no file: nothing happens, no error


def test_summary_write_failure_does_not_raise(tmp_path: Path) -> None:
    write_github_summary(good_run(), str(tmp_path))  # a folder cannot be opened as a file


def test_watchdog_success_pings_the_plain_address_with_the_report() -> None:
    post = FakePost()
    assert ping_watchdog(URL, good_run(), post=post) is True
    assert post.calls[0]["url"] == URL
    assert b"RESULT: OK" in post.calls[0]["data"]
    assert post.calls[0]["timeout"] > 0


def test_watchdog_failure_pings_the_fail_address() -> None:
    post = FakePost()
    ping_watchdog(URL + "/", failed_run(), post=post)
    assert post.calls[0]["url"] == URL + "/fail"
    assert b"RESULT: FAILED" in post.calls[0]["data"]


def test_watchdog_does_nothing_without_an_address_or_in_a_dry_run() -> None:
    post = FakePost()
    assert ping_watchdog(None, good_run(), post=post) is False
    assert ping_watchdog("", good_run(), post=post) is False
    assert ping_watchdog(URL, good_run(dry_run=True), post=post) is False
    assert post.calls == []


def test_watchdog_retries_then_succeeds() -> None:
    post = FakePost(failures=2)
    assert ping_watchdog(URL, good_run(), post=post) is True
    assert len(post.calls) == 3


def test_watchdog_gives_up_quietly_and_never_prints_the_address(
    caplog: pytest.LogCaptureFixture,
) -> None:
    post = FakePost(failures=99)
    with caplog.at_level("WARNING"):
        assert ping_watchdog(URL, good_run(), post=post) is False
    assert len(post.calls) == 3
    assert "secret-uuid" not in caplog.text
    assert "ConnectionError" in caplog.text


def test_watchdog_bad_status_counts_as_failed_without_leaking(
    caplog: pytest.LogCaptureFixture,
) -> None:
    post = FakePost(status_error=True)
    with caplog.at_level("WARNING"):
        assert ping_watchdog(URL, good_run(), post=post) is False
    assert "secret-uuid" not in caplog.text

"""Making a daily run visible from outside (roadmap 7.4).

Two things, both optional and both safe to fail:

- `github_summary`: the run as Markdown for the run's summary page on GitHub
  (the file named by `GITHUB_STEP_SUMMARY`), failures first.
- `ping_watchdog`: a check-in with a missed-run watchdog (healthchecks.io style).
  The watchdog emails the owner when no check-in arrives in time, which covers a run
  that never started (schedule disabled, GitHub outage), the one case GitHub's own
  failure email cannot cover.

The logs of this public repo are public, so nothing here prints the watchdog
address (it is a secret) or an exception text from the HTTP library, which can
contain the address. A failed check-in never changes the run's result.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

import requests

from real_estate_pipeline.pipeline import (
    STAGE_FAILED,
    STAGE_NOT_BUILT,
    STAGE_NOT_RUN,
    DailyRunResult,
    format_daily_report,
)

logger = logging.getLogger(__name__)

WATCHDOG_TIMEOUT_SECONDS = 10
_ATTEMPTS = 3
_MAX_MESSAGE_CHARS = 5000  # the watchdog keeps only a short note


def github_summary(result: DailyRunResult) -> str:
    """The run as Markdown: a headline, one line per stage, then the full report."""
    mode = "dry run" if result.dry_run else "real run"
    headline = "FAILED" if result.failed else "OK"
    lines = [f"## Daily run: {headline} ({mode})", ""]
    if result.preflight_error:
        lines.append(f"- **Preflight failed**, no stage ran: `{result.preflight_error}`")
    for stage in result.stages:
        mark = {STAGE_FAILED: "FAILED", STAGE_NOT_RUN: "not run", STAGE_NOT_BUILT: "empty"}
        label = mark.get(stage.status, stage.status)
        line = f"- **{stage.name}**: {label}"
        if stage.status in (STAGE_FAILED, STAGE_NOT_RUN):
            line += f", {stage.error}"
        lines.append(line)
        lines.extend(f"  - warning: {warning}" for warning in stage.warnings)
    lines += ["", "<details><summary>Full report</summary>", "", "```text"]
    lines += [format_daily_report(result), "```", "", "</details>", ""]
    return "\n".join(lines)


def write_github_summary(result: DailyRunResult, path: str | None) -> None:
    """Append the summary to the file GitHub gives the step; do nothing without one."""
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(github_summary(result))
    except OSError as error:
        logger.warning("Could not write the run summary (%s)", type(error).__name__)


def ping_watchdog(
    url: str | None,
    result: DailyRunResult,
    *,
    post: Callable[..., requests.Response] = requests.post,
) -> bool:
    """Check in with the watchdog: success on an OK run, `/fail` on a failed one.

    Returns True when the watchdog answered. Does nothing (False) without an
    address, and in a dry run, which is not the scheduled job the watchdog watches.
    Never raises and never prints the address.
    """
    if not url or result.dry_run:
        return False
    target = url.rstrip("/") + ("/fail" if result.failed else "")
    note = format_daily_report(result)[-_MAX_MESSAGE_CHARS:]
    for attempt in range(1, _ATTEMPTS + 1):
        try:
            response = post(target, data=note.encode(), timeout=WATCHDOG_TIMEOUT_SECONDS)
            response.raise_for_status()
            return True
        except requests.RequestException as error:
            # The message of a requests error contains the address: print the type only.
            logger.warning(
                "Watchdog check-in failed, attempt %d (%s)", attempt, type(error).__name__
            )
    return False

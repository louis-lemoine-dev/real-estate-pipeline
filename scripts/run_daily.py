"""
The daily run: scrape ParuVendu, make the AI insights, sync Notion, in one command (7.1, 7.2).

Usage:
    poetry run python scripts/run_daily.py --dry-run   # read only: no write, no AI call
    poetry run python scripts/run_daily.py             # real run

A real run writes to the database, calls the Anthropic API (a few cents for
the listings that changed; capped by --max-cost) and creates or updates cards in
the Notion Pipeline. A dry run reads ParuVendu, the database and Notion, and
writes nothing. On GitHub it runs every morning (.github/workflows/daily-run.yml).

First the run checks that the database answers and, for a real run, that the
Anthropic key is set; if not, nothing runs. The sync needs NOTION_API_KEY.
A failed scrape stops the run; a failed insight stage does not stop the later
stages. On GitHub the report is also written to the run's summary page, and a real
scheduled run checks in with the missed-run watchdog (HEALTHCHECK_URL, optional; 7.4).
The exit code is 1 if any check
or stage failed, so a scheduled run cannot fail silently. Re-running is safe.
"""

import argparse
import logging
import os
import sys

from real_estate_pipeline.common.db import get_engine
from real_estate_pipeline.insights.run import DEFAULT_COST_LIMIT_USD
from real_estate_pipeline.monitoring import ping_watchdog, write_github_summary
from real_estate_pipeline.pipeline import format_daily_report, run_daily


def main(arguments: list[str]) -> int:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    # The HTTP client logs every request URL at INFO: keep the output readable.
    for name in ("httpx", "httpx2"):
        logging.getLogger(name).setLevel(logging.WARNING)

    parser = argparse.ArgumentParser(description="Run the whole daily pipeline.")
    parser.add_argument(
        "--dry-run", action="store_true", help="read only: nothing written, no API call"
    )
    parser.add_argument(
        "--max-cost",
        type=float,
        default=DEFAULT_COST_LIMIT_USD,
        help=f"AI spending cap in US dollars for this run (default {DEFAULT_COST_LIMIT_USD:.2f})",
    )
    args = parser.parse_args(arguments)
    if args.max_cost <= 0:
        parser.error("--max-cost must be more than 0")

    try:
        engine = get_engine()
    except KeyError as error:
        print(f"FAILED: {error} is not set (put it in .env)")
        return 1
    try:
        result = run_daily(engine, dry_run=args.dry_run, cost_limit=args.max_cost)
    finally:
        engine.dispose()

    print()
    print(format_daily_report(result))
    write_github_summary(result, os.environ.get("GITHUB_STEP_SUMMARY"))
    ping_watchdog(os.environ.get("HEALTHCHECK_URL"), result)
    return 1 if result.failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

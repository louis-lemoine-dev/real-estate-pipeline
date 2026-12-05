"""
The daily run: scrape ParuVendu, then make the AI insights, in one command (roadmap 7.1).

Usage:
    poetry run python scripts/run_daily.py --dry-run   # read only: no write, no API call
    poetry run python scripts/run_daily.py             # real run

A real run writes to the database and calls the Anthropic API (a few cents for
the listings that changed; capped by --max-cost). The Notion sync is an empty
slot until it is built (6.3).

First the run checks that the database answers and, for a real run, that the
API key is set; if not, nothing runs. A failed scrape stops the run; a failed
insight stage does not stop the later stages. The exit code is 1 if any check
or stage failed, so a scheduled run cannot fail silently. Re-running is safe.
"""

import argparse
import logging
import sys

from real_estate_pipeline.common.db import get_engine
from real_estate_pipeline.insights.run import DEFAULT_COST_LIMIT_USD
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
    return 1 if result.failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

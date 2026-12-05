"""
Make the AI insight of every live listing that matches the criteria (roadmap 5.4.4).

Usage:
    poetry run python scripts/run_insights.py --dry-run     # look, no call, write nothing
    poetry run python scripts/run_insights.py --limit 1     # real run, one listing
    poetry run python scripts/run_insights.py               # real run, every listing due

A real run calls the Anthropic API (it costs money: about 2.4 cents a studio
with Sonnet 5.5) and writes one row per attempt to `listing_insights`. A listing
whose facts have not changed since its last good insight is skipped for free.
The run stops before any call that could take the spending past --max-cost.

A dry run reads the database and reports which listings would be sent; it needs
no API key. If anything fails, the exit code is 1 and the message says what
happened. Re-running is safe: finished listings are skipped.
"""

import argparse
import logging
import sys

from real_estate_pipeline.common.db import get_engine
from real_estate_pipeline.insights.generate import DEFAULT_EFFORT, DEFAULT_MODEL, make_client
from real_estate_pipeline.insights.run import DEFAULT_COST_LIMIT_USD, format_report, run_insights


def main(arguments: list[str]) -> int:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    # The HTTP client logs every request URL at INFO: keep the output readable.
    for name in ("httpx", "httpx2"):
        logging.getLogger(name).setLevel(logging.WARNING)

    parser = argparse.ArgumentParser(description="Make AI insights for matching listings.")
    parser.add_argument(
        "--dry-run", action="store_true", help="read only: no API call, nothing written"
    )
    parser.add_argument(
        "--limit", type=int, default=None, help="send at most this many listings to the model"
    )
    parser.add_argument(
        "--max-cost",
        type=float,
        default=DEFAULT_COST_LIMIT_USD,
        help=f"spending cap in US dollars for this run (default {DEFAULT_COST_LIMIT_USD:.2f})",
    )
    args = parser.parse_args(arguments)
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be 1 or more")

    engine = get_engine()
    try:
        client = None if args.dry_run else make_client()
        result = run_insights(
            engine,
            client,
            model=DEFAULT_MODEL,
            effort=DEFAULT_EFFORT,
            dry_run=args.dry_run,
            limit=args.limit,
            cost_limit=args.max_cost,
        )
    except Exception as error:
        logging.getLogger(__name__).exception("Run failed")
        print()
        print(f"FAILED: {type(error).__name__}: {error}")
        print("Re-running is safe: listings already analysed are skipped.")
        return 1
    finally:
        engine.dispose()

    print()
    print(format_report(result))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

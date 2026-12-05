"""
Scrape the ParuVendu listings (Toulon) and store them in the Supabase database.

Usage:
    poetry run python scripts/scrape_paruvendu.py --dry-run   # look, write nothing
    poetry run python scripts/scrape_paruvendu.py             # real run

The whole search is read, price band by price band (about 60 requests, one
every 1.5 seconds, so about 2 minutes). If the scrape finds less than 85% of
the listings the site says it has, nothing is written.

A dry run reads the site and the database but writes nothing, and reports what
a real run would do. A real run writes to the database. Re-running is safe:
listings already stored come back as "unchanged". If anything fails, the exit
code is 1 and the message says what happened.
"""

import argparse
import logging
import sys

from real_estate_pipeline.common.db import get_engine
from real_estate_pipeline.paruvendu.runner import DEFAULT_BASE_URL, format_report, run_scrape


def main(arguments: list[str]) -> int:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )

    parser = argparse.ArgumentParser(description="Scrape ParuVendu listings into Supabase.")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="read the site and the database, write nothing, and report",
    )
    parser.add_argument("--url", default=DEFAULT_BASE_URL, help="search URL (default: Toulon)")
    args = parser.parse_args(arguments)

    try:
        result = run_scrape(get_engine(), args.url, dry_run=args.dry_run)
    except Exception as error:
        logging.getLogger(__name__).exception("Run failed")
        print()
        print(f"FAILED: {type(error).__name__}: {error}")
        print("Re-running is safe: listings already stored come back as unchanged.")
        return 1

    print()
    print(format_report(result))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

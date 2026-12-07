"""
Sync the listings that have an AI insight into the Notion Pipeline database (roadmap 6.3).

Usage:
    poetry run python scripts/sync_notion.py --dry-run     # read both sides, write nothing
    poetry run python scripts/sync_notion.py --limit 1     # real run, first listing only
    poetry run python scripts/sync_notion.py               # real run, every listing

A real run creates or updates cards in the owner's Notion (never their Triage, Notes or Biens
link). It reads Supabase only. Running it twice in a row changes nothing the second time.

Needs NOTION_API_KEY in .env, and the Pipeline and Quartiers databases shared with the
"Real Estate Pipeline" connection. If the run cannot start (Notion unreachable, a field
renamed), nothing is written and the exit code is 1. A listing that fails is reported and
retried by the next run; the exit code is then 2.
"""

import argparse
import logging
import sys

from real_estate_pipeline.common.db import get_engine
from real_estate_pipeline.notion.client import NotionClient, NotionError
from real_estate_pipeline.notion.sync import (
    FAILED,
    SyncAborted,
    format_report,
    load_items,
    sync_items,
)


def main(arguments: list[str]) -> int:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    parser = argparse.ArgumentParser(description="Sync insight listings into Notion.")
    parser.add_argument(
        "--dry-run", action="store_true", help="read both sides, write nothing to Notion"
    )
    parser.add_argument("--limit", type=int, default=None, help="sync at most this many listings")
    args = parser.parse_args(arguments)
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be 1 or more")

    try:
        items = load_items(get_engine())
        result = sync_items(items, NotionClient.from_env(), dry_run=args.dry_run, limit=args.limit)
    except (NotionError, SyncAborted, ValueError) as error:
        print(f"Sync not run: {error}", file=sys.stderr)
        return 1
    print(format_report(result))
    return 2 if result.count(FAILED) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

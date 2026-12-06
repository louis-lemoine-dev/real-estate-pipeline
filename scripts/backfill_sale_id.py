"""
Fill transactions.sale_id for the rows loaded from the API, using Cerema's file.

Usage:
    poetry run python scripts/backfill_sale_id.py PATH            # report only, writes nothing
    poetry run python scripts/backfill_sale_id.py PATH --apply    # write (needs Louis's go)
    ... --apply --delete-unmatched   # also delete stored rows with no twin in the file

Run after migration 0008, before 0009. Pairs each stored row with the file sale that has
exactly the same content, and lists the stored rows that have no twin.
"""

import argparse
import sys
from pathlib import Path

from real_estate_pipeline.common.db import get_engine
from real_estate_pipeline.dvf.backfill import apply_backfill, plan_backfill, read_stored
from real_estate_pipeline.dvf.cerema_file import read_transactions
from real_estate_pipeline.dvf.orchestrator import DEFAULT_COMMUNE_CODES


def main(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Backfill transactions.sale_id")
    parser.add_argument("path", type=Path)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--delete-unmatched", action="store_true")
    args = parser.parse_args(arguments)

    by_commune = read_transactions(args.path, DEFAULT_COMMUNE_CODES)
    file_sales = [sale for sales in by_commune.values() for sale in sales]
    engine = get_engine()
    with engine.connect() as connection:
        stored = read_stored(connection)
    plan = plan_backfill(stored, file_sales)

    print(f"Stored rows without sale_id: {len(stored)}")
    print(f"Matched to a file sale:      {len(plan.matches)}")
    print(f"No twin in the file:         {len(plan.unmatched)}")
    for row in plan.unmatched:
        print("  unmatched:", row)
    if not args.apply:
        print("Report only: nothing written.")
        return 0
    print(f"Updated {apply_backfill(engine, plan, args.delete_unmatched)} rows.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

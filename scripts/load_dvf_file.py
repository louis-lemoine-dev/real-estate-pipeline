"""
Load DVF+ sales from Cerema's regional CSV (or its .zip) into the Supabase database.

Usage:
    poetry run python scripts/load_dvf_file.py PATH --dry-run   # read the file, write nothing
    poetry run python scripts/load_dvf_file.py PATH             # load all twelve communes
    poetry run python scripts/load_dvf_file.py PATH 83103 83098 # only these communes

PATH is DVF_PLUS_<year>_<n>_CSV_R093_ED<..>.zip or the .csv inside it (region 93, PACA),
downloaded from Cerema's open-data page. Safe to re-run: rows already stored and unchanged are
left alone, and nothing is ever deleted. The exit code is 1 if any commune failed.
"""

import argparse
import logging
import sys
from pathlib import Path

from real_estate_pipeline.common.db import get_engine
from real_estate_pipeline.dvf.cerema_file import read_transactions
from real_estate_pipeline.dvf.orchestrator import DEFAULT_COMMUNE_CODES
from real_estate_pipeline.dvf.runner import (
    format_report,
    has_failures,
    load_communes,
    validate_commune_codes,
)


def main(arguments: list[str]) -> int:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    parser = argparse.ArgumentParser(description="Load DVF+ sales from a Cerema CSV")
    parser.add_argument("path", type=Path)
    parser.add_argument("codes", nargs="*")
    parser.add_argument("--dry-run", action="store_true", help="read the file, write nothing")
    args = parser.parse_args(arguments)

    try:
        codes = validate_commune_codes(args.codes or DEFAULT_COMMUNE_CODES)
    except ValueError as error:
        print(error)
        return 1

    sales = read_transactions(args.path, codes)
    print("Sales read from the file:")
    for code in codes:
        print(f"  {code}: {len(sales[code]):>6}")
    print(f"  total: {sum(len(sales[c]) for c in codes)}")
    if args.dry_run:
        print("Dry run: nothing written.")
        return 0

    results = load_communes(codes, get_engine(), fetch=lambda one: sales[one[0]], pause_seconds=0)
    print()
    print(format_report(results))
    return 1 if has_failures(results) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

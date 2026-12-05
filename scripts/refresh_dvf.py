"""
The scheduled DVF refresh (roadmap 7.3): reload only the communes whose data changed.

Usage:
    poetry run python scripts/refresh_dvf.py --check-only   # read only: compare the counts
    poetry run python scripts/refresh_dvf.py                # check, then load what changed
    poetry run python scripts/refresh_dvf.py --all          # reload all twelve communes

For each commune the run asks the DVF+ API how many mutations it has (one request,
about 15 minutes for all twelve because the API is slow to wake up) and compares it
with the count recorded after the commune's last load (table dvf_commune_counts).
Communes whose count went up are reloaded (upsert by sale id, nothing deleted; about
75 minutes if all twelve changed) and their new count is recorded.

The exit code is 1 if a count could not be read, a count went down (that commune is
not loaded: check by hand first, then use --all), or a load failed. Re-running is safe.
On GitHub it runs once a month (.github/workflows/dvf-refresh.yml).
"""

import argparse
import logging
import sys

from real_estate_pipeline.common.db import get_engine
from real_estate_pipeline.dvf.orchestrator import DEFAULT_COMMUNE_CODES
from real_estate_pipeline.dvf.refresh import format_refresh_report, refresh, refresh_failed


def main(arguments: list[str]) -> int:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    parser = argparse.ArgumentParser(description="Reload the DVF communes whose data changed.")
    parser.add_argument(
        "--check-only", action="store_true", help="read only: compare the counts, load nothing"
    )
    parser.add_argument(
        "--all", action="store_true", help="reload every commune, even if its count is unchanged"
    )
    args = parser.parse_args(arguments)
    if args.check_only and args.all:
        parser.error("--check-only and --all cannot be used together")

    report = refresh(
        get_engine(), DEFAULT_COMMUNE_CODES, check_only=args.check_only, load_all=args.all
    )
    print()
    print(format_refresh_report(report))
    return 1 if refresh_failed(report) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

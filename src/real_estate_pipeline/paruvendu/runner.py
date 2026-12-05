"""One run of the ParuVendu pipeline: scrape, compare with the database, write.

This chains the pieces that already exist and were tested one by one:

    scrape (every listing, band by band) -> coverage check -> clean -> read the
    stored listings -> sanity check -> classify
    (new / unchanged / modified / gone) -> price deltas -> insert the new ->
    update the re-seen -> mark the confirmed-gone

A run is all-or-nothing up to the moment of the first write: the site is
scraped completely and checked before anything is written, so a failed page
or a collapsed scrape never reaches the delisting logic. The three writes
each have their own transaction. A failure between them is safe to follow
with a re-run: listings already inserted then come back as "unchanged".

With dry_run=True the run reads the site and the database but writes nothing,
and reports what it WOULD do.

Scheduling (a daily run) is not here: that belongs to Phase 7.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import pandas as pd
from sqlalchemy import MetaData, Table, select
from sqlalchemy.engine import Connection, Engine

from real_estate_pipeline.common.db import run_in_transaction
from real_estate_pipeline.paruvendu.cleaning import clean_listings
from real_estate_pipeline.paruvendu.delist import _prepare_delisted_ids, mark_delisted_listings
from real_estate_pipeline.paruvendu.diff import (
    ScrapeAnomalyError,
    check_run_sanity,
    classify_listings,
)
from real_estate_pipeline.paruvendu.insert import insert_new_listings
from real_estate_pipeline.paruvendu.orchestrator import FullScrape, scrape_all_listings
from real_estate_pipeline.paruvendu.price_events import compute_price_deltas
from real_estate_pipeline.paruvendu.update import update_listings

logger = logging.getLogger(__name__)

# The only search URL the project has: Toulon. It is read band by band (see
# paruvendu/orchestrator.py).
DEFAULT_BASE_URL = "https://www.paruvendu.fr/immobilier/vente/toulon/"

# A scrape must find at least this share of the listings the site says it has,
# or nothing is written. Listings with no price cannot be reached by price
# bands (about 20 of 781 on 5 Dec 2026), so 100% is never expected.
MIN_COVERAGE = 0.85


@dataclass(frozen=True)
class ScrapeRunResult:
    """What one run found and did. In a dry run the "written" numbers are 0."""

    dry_run: bool
    scraped: int  # listings found on the site
    new: int
    unchanged: int
    modified: int  # price changed
    gone: int  # confirmed gone this run and not yet marked
    site_total: int = 0  # what the site says the search holds
    requests: int = 0  # pages requested from the site
    inserted: int = 0
    updated: int = 0
    price_events_logged: int = 0
    reinstated: int = 0  # marked gone before, seen again now
    marked_gone: int = 0


def _count(mask: Any) -> int:
    """How many rows of a True/False series are True (typed loosely: pandas-stubs
    cannot tell that comparing a column gives a Series)."""
    return int(mask.to_numpy().sum())


def check_coverage(found: int, site_total: int, min_coverage: float = MIN_COVERAGE) -> None:
    """Raise ScrapeAnomalyError if the scrape found less than `min_coverage` of
    the listings the site says it has: some bands were missed, so absent
    listings must not be taken for gone."""
    if found < min_coverage * site_total:
        raise ScrapeAnomalyError(
            f"The scrape found {found} listings but the site says {site_total} "
            f"(less than {min_coverage:.0%}). Nothing was written."
        )


def load_stored_listings(engine: Engine) -> pd.DataFrame:
    """Every stored listing, INCLUDING the ones already marked as gone.

    The marked ones must be there: otherwise a listing that comes back would
    look new and its insert would fail on the existing id. Read with a
    SQLAlchemy select, never raw SQL with a literal % through pandas under
    psycopg. An empty table gives an empty frame that still has the columns.
    """
    table = Table("listings", MetaData(), autoload_with=engine)

    def _read(connection: Connection) -> list[dict]:
        return [dict(row) for row in connection.execute(select(table)).mappings()]

    rows = run_in_transaction(engine, _read)
    return pd.DataFrame(rows, columns=[column.name for column in table.columns])


def run_scrape(
    engine: Engine,
    base_url: str,
    dry_run: bool = False,
    scrape: Callable[[str], FullScrape] = scrape_all_listings,
    now: pd.Timestamp | None = None,
) -> ScrapeRunResult:
    """Scrape the site and bring the database up to date (or report, if dry_run).

    `scrape` can be replaced so tests never touch the real site. `now` is one
    shared timestamp for every step of the run.

    Raises, before anything is written:
        ScrapeAnomalyError: the scrape found nothing at all, found less than
            MIN_COVERAGE of what the site says it has, or found less than half
            of the listings currently stored as live (a broken scrape would
            otherwise look like a mass removal).
        Anything the scrape itself raises (a failed page, robots.txt refusal,
            the request cap).
    """
    if now is None:
        now = pd.Timestamp.now(tz="UTC")

    full = scrape(base_url)
    listings = full.listings
    if not listings:
        raise ScrapeAnomalyError(
            "The scrape found no listings at all (blocked page, changed layout "
            "or wrong URL?). Nothing was written."
        )
    check_coverage(len(listings), full.site_total)

    cleaned = clean_listings(listings)
    existing = load_stored_listings(engine)

    # Expected count: the listings currently stored as live. With none stored
    # (the very first run) the check is skipped by design.
    live_count = _count(existing["delisted_at"].isna())
    check_run_sanity(cleaned, expected_count=live_count)

    classified = compute_price_deltas(classify_listings(cleaned, existing, now=now))
    status = classified["diff_status"]
    new = _count(status == "new")
    unchanged = _count(status == "unchanged")
    modified = _count(status == "modified")
    gone = len(_prepare_delisted_ids(classified))

    marked_ids = existing.loc[existing["delisted_at"].notna(), "id"].tolist()
    seen_again = classified["diff_status"].isin(["unchanged", "modified"])
    would_reinstate = _count(seen_again & classified["id"].isin(marked_ids))

    logger.info(
        "Compared with the database: %d new, %d unchanged, %d price changed, %d gone",
        new,
        unchanged,
        modified,
        gone,
    )

    if dry_run:
        return ScrapeRunResult(
            dry_run=True,
            scraped=len(cleaned),
            new=new,
            unchanged=unchanged,
            modified=modified,
            gone=gone,
            site_total=full.site_total,
            requests=full.requests,
            reinstated=would_reinstate,
        )

    inserted = insert_new_listings(classified, engine, now=now)
    summary = update_listings(classified, engine, now=now)
    marked_gone = mark_delisted_listings(classified, engine, now=now)
    return ScrapeRunResult(
        dry_run=False,
        scraped=len(cleaned),
        new=new,
        unchanged=unchanged,
        modified=modified,
        gone=gone,
        site_total=full.site_total,
        requests=full.requests,
        inserted=inserted,
        updated=summary.listings_updated,
        price_events_logged=summary.price_events_logged,
        reinstated=summary.listings_reinstated,
        marked_gone=marked_gone,
    )


def _share(part: int, whole: int) -> str:
    """A whole percentage, or "n/a" when there is nothing to divide by."""
    return f"{part / whole:.0%}" if whole else "n/a"


def format_report(result: ScrapeRunResult) -> str:
    """The run in plain words, ending with what was (or would be) written."""
    lines = [
        "DRY RUN: nothing was written to the database."
        if result.dry_run
        else "REAL RUN: changes were written to the database.",
        f"Listings found on the site: {result.scraped} of the {result.site_total} it says "
        f"it has ({_share(result.scraped, result.site_total)}), in {result.requests} requests",
        f"Compared with the database: {result.new} new | {result.unchanged} unchanged | "
        f"{result.modified} price changed | {result.gone} confirmed gone",
    ]
    if result.dry_run:
        lines.append(
            f"Would write: {result.new} inserted, {result.unchanged + result.modified} updated "
            f"({result.modified} price changes logged, {result.reinstated} coming back), "
            f"{result.gone} marked as gone"
        )
    else:
        lines.append(
            f"Written: {result.inserted} inserted, {result.updated} updated "
            f"({result.price_events_logged} price changes logged, {result.reinstated} came back), "
            f"{result.marked_gone} marked as gone"
        )
    return "\n".join(lines)

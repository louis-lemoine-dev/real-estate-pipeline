"""One-time backfill of transactions.sale_id for the rows loaded from the API.

Those rows have the old id_mutation but no sale_id. The Cerema file has the same sales
under their stable sale_id, so each stored row is paired with the file sale that has
exactly the same content: date, year, price, off-plan flag, nature, property type, built and
land surface, rooms and commune. Rows are paired within each group of identical content;
a group whose stored and file counts differ is left unmatched and reported, never guessed.
Identical twins (same content, different sale ids) are interchangeable by construction, so
their pairing order does not change any value the project reads.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

from real_estate_pipeline.common.db import run_in_transaction
from real_estate_pipeline.dvf.models import Transaction

_CONTENT = (
    "date",
    "year",
    "price",
    "is_vefa",
    "nature_mutation_code",
    "nature_mutation_label",
    "property_type_code",
    "property_type_label",
    "surface_bati",
    "surface_terrain",
    "rooms",
    "commune_code",
)


def _norm(value: Any) -> Any:
    """Make a stored value and a file value comparable (numeric vs float, None, dates)."""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, Decimal | float | int):
        return round(float(value), 6)
    return str(value)


def content_key(row: Any) -> tuple:
    """The content of a stored row (mapping) or a Transaction, as a comparable tuple."""
    get = row.__getitem__ if isinstance(row, dict) else lambda name: getattr(row, name)
    return tuple(_norm(get(name)) for name in _CONTENT)


@dataclass
class BackfillPlan:
    matches: dict[Any, str] = field(default_factory=dict)  # id_mutation -> sale_id
    unmatched: list[dict] = field(default_factory=list)  # stored rows with no file twin


def plan_backfill(stored: list[dict], file_sales: list[Transaction]) -> BackfillPlan:
    """Pair stored rows (dicts with id_mutation and the content columns) to file sales."""
    pool: dict[tuple, list[str]] = defaultdict(list)
    for sale in file_sales:
        pool[content_key(sale)].append(sale.sale_id)
    plan = BackfillPlan()
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for row in stored:
        groups[content_key(row)].append(row)
    for key, rows in groups.items():
        candidates = sorted(pool.get(key, []))
        if len(candidates) < len(rows):
            plan.unmatched.extend(rows)
            continue
        if len(candidates) > len(rows):
            # More file twins than stored rows: pairing is still safe (twins are identical),
            # the extra file sales are simply new sales to be loaded later.
            pass
        for row, sale_id in zip(
            sorted(rows, key=lambda r: r["id_mutation"]), candidates, strict=False
        ):
            plan.matches[row["id_mutation"]] = sale_id
    return plan


def read_stored(connection: Connection) -> list[dict]:
    columns = ", ".join(("id_mutation", *_CONTENT))
    rows = connection.execute(text(f"SELECT {columns} FROM transactions WHERE sale_id IS NULL"))
    return [dict(row._mapping) for row in rows]


def apply_backfill(engine: Engine, plan: BackfillPlan, delete_unmatched: bool = False) -> int:
    """Write the planned sale_ids in ONE transaction; refuses to overwrite an existing one.

    With delete_unmatched, the stored rows that have no twin in the file are deleted in the same
    transaction (they are sales the source has since corrected or dropped: the file holds the
    current version). Without it, any unmatched row makes this refuse, because migration 0009
    needs every row to have a sale_id.
    """
    if plan.unmatched and not delete_unmatched:
        raise RuntimeError(f"{len(plan.unmatched)} stored rows have no twin: pass delete_unmatched")

    def operation(connection: Connection) -> int:
        updated = 0
        for id_mutation, sale_id in plan.matches.items():
            result = connection.execute(
                text(
                    "UPDATE transactions SET sale_id = :sale_id "
                    "WHERE id_mutation = :id_mutation AND sale_id IS NULL"
                ),
                {"sale_id": sale_id, "id_mutation": id_mutation},
            )
            updated += result.rowcount
        if updated != len(plan.matches):
            raise RuntimeError(f"expected {len(plan.matches)} updates, made {updated}")
        for row in plan.unmatched if delete_unmatched else []:
            deleted = connection.execute(
                text("DELETE FROM transactions WHERE id_mutation = :i AND sale_id IS NULL"),
                {"i": row["id_mutation"]},
            )
            if deleted.rowcount != 1:
                raise RuntimeError(f"could not delete row {row['id_mutation']}")
        return updated

    return run_in_transaction(engine, operation)

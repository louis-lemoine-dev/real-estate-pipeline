"""
Reader for Cerema's DVF+ open-data CSV (one file per region, e.g. R93 for PACA).

The file holds the same fields as the DVF+ API, under the same names, but as text: `|`
separated, no quoting, one row per sale, `l_codinsee` as a plain comma list. This module
turns each row into the raw dict shape the API returns, so the existing parser
(`parse_transaction`) is reused unchanged, and keeps only the sales of the twelve communes.
A sale is kept when ANY commune in `l_codinsee` is one of ours (the API returned such sales
too, e.g. a sale spanning a neighbouring commune and Toulon), and is filed once, under the first
of our communes it lists. Its stored `commune_code` stays the first commune listed.
"""

import csv
import io
import zipfile
from collections.abc import Iterable, Iterator
from pathlib import Path

from real_estate_pipeline.dvf.models import Transaction
from real_estate_pipeline.dvf.parser import parse_transaction

DELIMITER = "|"

# The count columns the parser reads to work out a room count.
_COUNT_FIELDS = [
    "nblocmut",
    *(f"nbapt{n}pp" for n in range(1, 6)),
    *(f"nbmai{n}pp" for n in range(1, 6)),
]
_TEXT_FIELDS = [
    "idmutinvar",
    "datemut",
    "libnatmut",
    "codtypbien",
    "libtypbien",
    "sbati",
    "sterr",
]
REQUIRED_COLUMNS = [
    *_TEXT_FIELDS,
    "anneemut",
    "valeurfonc",
    "vefa",
    "idnatmut",
    "l_codinsee",
    *_COUNT_FIELDS,
]


def _open_text(path: Path) -> Iterator[io.TextIOBase]:
    """Yield the CSV as text, reading straight from a .zip if that is what we were given."""
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as archive:
            names = [n for n in archive.namelist() if n.lower().endswith(".csv")]
            if len(names) != 1:
                raise ValueError(f"expected exactly one .csv in {path.name}, found {names}")
            with archive.open(names[0]) as binary:
                yield io.TextIOWrapper(binary, encoding="utf-8", newline="")
    else:
        with path.open(encoding="utf-8", newline="") as handle:
            yield handle


def _wanted_commune(value: str, wanted: set[str]) -> str | None:
    """The first listed commune that is one of ours, or None if the sale touches none of them."""
    for code in value.strip("{}[]").split(","):
        if code.strip() in wanted:
            return code.strip()
    return None


def _count(value: str) -> int:
    return int(value) if value.strip() else 0


def row_to_raw(row: dict[str, str]) -> dict:
    """Convert one CSV row (all text) to the dict shape the DVF+ API returns."""
    raw: dict = {name: row[name] for name in _TEXT_FIELDS}
    raw["anneemut"] = int(row["anneemut"])
    raw["valeurfonc"] = row["valeurfonc"].strip() or None
    vefa = row["vefa"].strip().lower()
    if vefa not in ("true", "false"):
        raise ValueError(f"unexpected vefa value {row['vefa']!r}")
    raw["vefa"] = vefa == "true"
    raw["idnatmut"] = int(row["idnatmut"])
    raw["l_codinsee"] = [c.strip() for c in row["l_codinsee"].strip("{}[]").split(",")]
    for name in _COUNT_FIELDS:
        raw[name] = _count(row[name])
    return raw


def read_transactions(path: Path, commune_codes: Iterable[str]) -> dict[str, list[Transaction]]:
    """Read the file once and return the sales that touch each wanted commune, filed once each.

    Raises ValueError if the header lacks a column the parser needs, or if the same sale
    number appears twice (the sale number is the primary key).
    """
    wanted = set(commune_codes)
    found: dict[str, list[Transaction]] = {code: [] for code in wanted}
    seen: set[str] = set()
    for text in _open_text(path):
        reader = csv.DictReader(text, delimiter=DELIMITER, quoting=csv.QUOTE_NONE)
        missing = [c for c in REQUIRED_COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"{path.name} lacks expected columns: {missing}")
        for row in reader:
            code = _wanted_commune(row["l_codinsee"], wanted)
            if code is None:
                continue
            transaction = parse_transaction(row_to_raw(row))
            if transaction.sale_id in seen:
                raise ValueError(f"sale {transaction.sale_id} appears twice in {path.name}")
            seen.add(transaction.sale_id)
            found[code].append(transaction)
    return found

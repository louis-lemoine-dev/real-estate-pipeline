"""The Cerema CSV reader, on a small hand-made file in the real layout (synthetic rows)."""

import zipfile
from pathlib import Path

import pytest

from real_estate_pipeline.dvf.cerema_file import read_transactions, row_to_raw

FIXTURE = Path(__file__).parent / "fixtures" / "cerema_sample.csv"


def test_keeps_only_wanted_communes_by_first_listed_commune():
    sales = read_transactions(FIXTURE, ["83137", "83103"])
    assert [t.sale_id[0] for t in sales["83137"]] == ["a", "b"]
    # 'e' lists 83103 first so it belongs to 83103, 'd' (13055 only) is dropped, and 'f'
    # (13055 then 83103) is kept under 83103 but keeps 13055 as its commune_code
    assert sorted(t.sale_id[0] for t in sales["83103"]) == ["c", "e", "f"]


def test_values_are_converted_like_the_api():
    sales = read_transactions(FIXTURE, ["83137", "83103"])
    a, b = sales["83137"]
    assert a.price == 95000.0 and a.is_vefa is False and a.rooms == 1
    assert a.sale_id == "a" * 32 and a.year == 2026 and a.nature_mutation_code == 1
    assert b.price is None and b.is_vefa is True
    c = next(t for t in sales["83103"] if t.sale_id[0] == "c")
    assert c.rooms == 3 and c.surface_bati == 62.0


def test_reads_from_a_zip(tmp_path):
    archive = tmp_path / "x.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.write(FIXTURE, "DVF_PLUS.csv")
    assert len(read_transactions(archive, ["83137"])["83137"]) == 3


def test_missing_column_is_refused(tmp_path):
    bad = tmp_path / "bad.csv"
    bad.write_text("idmutinvar|datemut\nabc|2026-01-01\n")
    with pytest.raises(ValueError, match="lacks expected columns"):
        read_transactions(bad, ["83137"])


def test_duplicate_sale_is_refused(tmp_path):
    lines = FIXTURE.read_text().splitlines()
    dup = tmp_path / "dup.csv"
    dup.write_text("\n".join([*lines, lines[1]]) + "\n")
    with pytest.raises(ValueError, match="appears twice"):
        read_transactions(dup, ["83137"])


def test_unexpected_vefa_value_is_refused():
    row = {
        "idmutinvar": "x",
        "datemut": "2026-01-01",
        "libnatmut": "Vente",
        "codtypbien": "121",
        "libtypbien": "A",
        "sbati": "1",
        "sterr": "0",
        "anneemut": "2026",
        "valeurfonc": "1",
        "vefa": "maybe",
        "idnatmut": "1",
        "l_codinsee": "83137",
        **{f"nbapt{n}pp": "0" for n in range(1, 6)},
        **{f"nbmai{n}pp": "0" for n in range(1, 6)},
        "nblocmut": "1",
    }
    with pytest.raises(ValueError, match="vefa"):
        row_to_raw(row)


def test_sale_touching_one_of_ours_is_kept_with_its_first_commune_code():
    sales = read_transactions(FIXTURE, ["83103"])["83103"]
    f = next(t for t in sales if t.sale_id[0] == "f")
    assert f.commune_code == "13055"
    assert all(t.sale_id[0] != "d" for t in sales)

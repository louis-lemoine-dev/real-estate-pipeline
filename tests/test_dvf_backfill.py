"""Backfill pairing and writing, on in-memory SQLite."""

from datetime import date
from typing import Any

import pytest
from sqlalchemy import (
    Boolean,
    Column,
    Date,
    Float,
    Integer,
    MetaData,
    String,
    Table,
    create_engine,
    text,
)

from real_estate_pipeline.dvf.backfill import apply_backfill, plan_backfill, read_stored
from real_estate_pipeline.dvf.models import Transaction


def _sale(sale_id, **changes):
    base: dict[str, Any] = dict(
        sale_id=sale_id,
        date=date(2020, 1, 2),
        year=2020,
        price=100000.0,
        is_vefa=False,
        nature_mutation_code=1,
        nature_mutation_label="Vente",
        property_type_code="121",
        property_type_label="UN APPARTEMENT",
        surface_bati=30.0,
        surface_terrain=0.0,
        rooms=1,
        commune_code="83137",
    )
    base.update(changes)
    return Transaction(**base)


def _stored(id_mutation, **changes):
    row = {k: v for k, v in _sale("x").__dict__.items() if k != "sale_id"}
    row.update(changes)
    return {"id_mutation": id_mutation, **row}


def test_pairs_by_content():
    plan = plan_backfill([_stored(1), _stored(2, price=5.0)], [_sale("b", price=5.0), _sale("a")])
    assert plan.matches == {1: "a", 2: "b"} and plan.unmatched == []


@pytest.mark.parametrize(
    "change",
    [
        {"price": 100001.0},
        {"year": 2021},
        {"is_vefa": True},
        {"surface_bati": 31.0},
        {"surface_terrain": 1.0},
        {"rooms": 2},
        {"commune_code": "83103"},
        {"date": date(2020, 1, 3)},
        {"property_type_code": "111"},
        {"nature_mutation_code": 2},
        {"nature_mutation_label": "Autre"},
        {"property_type_label": "UNE MAISON"},
    ],
)
def test_any_content_difference_leaves_the_row_unmatched(change):
    plan = plan_backfill([_stored(1)], [_sale("a", **change)])
    assert plan.matches == {} and len(plan.unmatched) == 1


def test_null_price_and_rooms_match():
    plan = plan_backfill([_stored(1, price=None, rooms=None)], [_sale("a", price=None, rooms=None)])
    assert plan.matches == {1: "a"}


def test_twins_get_distinct_ids_and_short_groups_stay_unmatched():
    plan = plan_backfill([_stored(1), _stored(2)], [_sale("a"), _sale("b")])
    assert sorted(plan.matches.values()) == ["a", "b"]
    short = plan_backfill([_stored(1), _stored(2)], [_sale("a")])
    assert short.matches == {} and len(short.unmatched) == 2


def _engine():
    engine = create_engine("sqlite://")
    meta = MetaData()
    Table(
        "transactions",
        meta,
        Column("id_mutation", Integer, primary_key=True),
        Column("sale_id", String),
        Column("date", Date),
        Column("year", Integer),
        Column("price", Float),
        Column("is_vefa", Boolean),
        Column("nature_mutation_code", Integer),
        Column("nature_mutation_label", String),
        Column("property_type_code", String),
        Column("property_type_label", String),
        Column("surface_bati", Float),
        Column("surface_terrain", Float),
        Column("rooms", Integer),
        Column("commune_code", String),
    )
    meta.create_all(engine)
    return engine


def test_read_and_apply_round_trip():
    engine = _engine()
    with engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO transactions (id_mutation, date, year, price, is_vefa, "
                "nature_mutation_code, nature_mutation_label, property_type_code, "
                "property_type_label, surface_bati, surface_terrain, rooms, commune_code) "
                "VALUES (7, '2020-01-02', 2020, 100000, 0, 1, 'Vente', '121', "
                "'UN APPARTEMENT', 30, 0, 1, '83137')"
            )
        )
    with engine.connect() as c:
        stored = read_stored(c)
    plan = plan_backfill(stored, [_sale("a")])
    assert plan.matches == {7: "a"}
    assert apply_backfill(engine, plan) == 1
    with engine.connect() as c:
        assert c.execute(text("SELECT sale_id FROM transactions")).scalar() == "a"
        assert read_stored(c) == []


def test_apply_refuses_to_overwrite():
    engine = _engine()
    with engine.begin() as c:
        c.execute(text("INSERT INTO transactions (id_mutation, sale_id) VALUES (7, 'old')"))
    plan = plan_backfill([], [])
    plan.matches[7] = "new"
    with pytest.raises(RuntimeError):
        apply_backfill(engine, plan)
    with engine.connect() as c:
        assert c.execute(text("SELECT sale_id FROM transactions")).scalar() == "old"


def test_unmatched_rows_block_apply_unless_deleting_them():
    engine = _engine()
    with engine.begin() as c:
        c.execute(text("INSERT INTO transactions (id_mutation, price) VALUES (7, 1), (8, 2)"))
    plan = plan_backfill(read_stored(engine.connect()), [])
    assert len(plan.unmatched) == 2
    with pytest.raises(RuntimeError, match="no twin"):
        apply_backfill(engine, plan)
    apply_backfill(engine, plan, delete_unmatched=True)
    with engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM transactions")).scalar() == 0

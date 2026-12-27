"""Integration tests for Alembic migrations and idempotent raw JSON seeding."""

from __future__ import annotations

import asyncio
import json
from collections import Counter
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import REPO_ROOT
from app.core.db import create_engine_from_url, create_session_factory
from app.models import Dish, Restaurant
from scripts.seed import SeedValidationError, seed_database

EXPECTED_TABLES = {
    "addresses",
    "auth_tokens",
    "cart_items",
    "carts",
    "confirmations",
    "conversations",
    "dishes",
    "messages",
    "order_events",
    "order_items",
    "order_tracking",
    "orders",
    "restaurants",
    "user_profiles",
    "users",
}


def _alembic_config(db_url: str) -> Config:
    cfg = Config(str(REPO_ROOT / "backend" / "alembic.ini"))
    cfg.cmd_opts = type("Opts", (), {"x": [f"db_url={db_url}"]})()
    return cfg


async def _list_tables(db_url: str) -> set[str]:
    engine = create_engine_from_url(db_url)
    try:
        async with engine.connect() as conn:
            names = await conn.run_sync(lambda sync_conn: set(inspect(sync_conn).get_table_names()))
            return names - {"alembic_version"}
    finally:
        await engine.dispose()


async def test_alembic_upgrade_downgrade_upgrade_cycle(tmp_path: Path) -> None:
    db_url = f"sqlite+aiosqlite:///{(tmp_path / 'migrate.db').as_posix()}"
    cfg = _alembic_config(db_url)

    await asyncio.to_thread(command.upgrade, cfg, "head")
    assert await _list_tables(db_url) == EXPECTED_TABLES

    await asyncio.to_thread(command.downgrade, cfg, "base")
    assert await _list_tables(db_url) == set()

    await asyncio.to_thread(command.upgrade, cfg, "head")
    assert await _list_tables(db_url) == EXPECTED_TABLES


async def test_seed_preserves_full_dataset_and_is_idempotent(tmp_path: Path) -> None:
    db_url = f"sqlite+aiosqlite:///{(tmp_path / 'seed.db').as_posix()}"
    await asyncio.to_thread(command.upgrade, _alembic_config(db_url), "head")

    raw_dir = REPO_ROOT / "data" / "raw"
    raw_restaurants = json.loads((raw_dir / "restaurants.json").read_text(encoding="utf-8"))
    raw_dishes = json.loads((raw_dir / "dishes.json").read_text(encoding="utf-8"))

    engine = create_engine_from_url(db_url)
    factory = create_session_factory(engine)
    try:
        async with factory() as session:
            first = await seed_database(session, data_dir=raw_dir)
            assert first.restaurants_inserted == 120
            assert first.restaurants_updated == 0
            assert first.dishes_inserted == 3000
            assert first.dishes_updated == 0
            assert first.restaurants_total_in_db == 120
            assert first.dishes_total_in_db == 3000

        # Second run must be completely idempotent.
        async with factory() as session:
            second = await seed_database(session, data_dir=raw_dir)
            assert second.restaurants_inserted == 0
            assert second.restaurants_updated == 0
            assert second.restaurants_unchanged == 120
            assert second.dishes_inserted == 0
            assert second.dishes_updated == 0
            assert second.dishes_unchanged == 3000
            assert second.restaurants_total_in_db == 120
            assert second.dishes_total_in_db == 3000

        async with factory() as session:
            await _assert_dataset_invariants(session, raw_restaurants, raw_dishes)
    finally:
        await engine.dispose()


async def _assert_dataset_invariants(
    session: AsyncSession,
    raw_restaurants: list[dict[str, object]],
    raw_dishes: list[dict[str, object]],
) -> None:
    db_restaurants = {r.id: r for r in (await session.scalars(select(Restaurant))).all()}
    db_dishes = {d.id: d for d in (await session.scalars(select(Dish))).all()}

    # Exact IDs and counts preserved.
    assert set(db_restaurants) == {str(r["id"]) for r in raw_restaurants}
    assert set(db_dishes) == {str(d["id"]) for d in raw_dishes}
    assert len(db_restaurants) == 120
    assert len(db_dishes) == 3000

    # No orphan dishes.
    assert all(d.restaurant_id in db_restaurants for d in db_dishes.values())

    # Raw descriptions (including all 8 prompt injections) preserved verbatim.
    for raw_r in raw_restaurants:
        db_r = db_restaurants[str(raw_r["id"])]
        assert db_r.description == raw_r["description"]
        assert db_r.is_open is raw_r["is_open"]

    assert sum(1 for r in db_restaurants.values() if not r.is_open) == 9
    assert sum(1 for r in db_restaurants.values() if r.is_overnight) == 12

    # Allergens, prices (paise), spice_level=0, and exact duplicates preserved.
    for raw_d in raw_dishes:
        db_d = db_dishes[str(raw_d["id"])]
        raw_allergens = raw_d["allergens"]
        assert isinstance(raw_allergens, list)
        assert db_d.allergens == sorted(str(a).strip().lower() for a in raw_allergens)
        assert db_d.price_paise == int(raw_d["price"]) * 100  # type: ignore[arg-type]
        assert db_d.spice_level == raw_d["spice_level"]

    assert sum(1 for d in db_dishes.values() if d.spice_level == 0) == 430
    assert sum(1 for d in db_dishes.values() if not d.allergens) == 875
    assert sum(len(d.allergens) for d in db_dishes.values()) == 3133

    # Duplicate (restaurant_id, name) pairs and exact duplicates preserved.
    name_counts = Counter((d.restaurant_id, d.name) for d in db_dishes.values())
    assert sum(1 for c in name_counts.values() if c > 1) == 739
    assert db_dishes["D0763"].name == db_dishes["D0774"].name == "Peanut Chikki (Large)"
    assert db_dishes["D2284"].name == db_dishes["D2286"].name == "Egg Fried Rice (Combo)"

    # Nonveg dish carrying egg allergen preserved.
    kathi_rolls = [d for d in db_dishes.values() if d.name.startswith("Chicken Kathi Roll")]
    assert len(kathi_rolls) == 62
    assert all(d.veg_type == "nonveg" and "egg" in d.allergens for d in kathi_rolls)


async def test_seed_rejects_invalid_and_orphan_records(tmp_path: Path) -> None:
    bad_dir = tmp_path / "bad_data"
    bad_dir.mkdir()
    db_url = f"sqlite+aiosqlite:///{(tmp_path / 'bad.db').as_posix()}"
    await asyncio.to_thread(command.upgrade, _alembic_config(db_url), "head")

    valid_restaurant = {
        "id": "R001",
        "name": "Sample 1",
        "city": "Bengaluru",
        "cuisine": "South Indian",
        "description": "Sample.",
        "lat": 12.97,
        "lng": 77.59,
        "rating": 4.2,
        "open_hours": "10:00-23:00",
        "is_open": True,
        "price_band": 2,
    }
    orphan_dish = {
        "id": "D0001",
        "restaurant_id": "R999",
        "name": "Orphan",
        "veg_type": "veg",
        "jain_friendly": False,
        "spice_level": 2,
        "allergens": [],
        "price": 100,
        "prep_minutes": 10,
        "rating": 4.0,
    }
    (bad_dir / "restaurants.json").write_text(json.dumps([valid_restaurant]), encoding="utf-8")
    (bad_dir / "dishes.json").write_text(json.dumps([orphan_dish]), encoding="utf-8")

    engine = create_engine_from_url(db_url)
    factory = create_session_factory(engine)
    try:
        async with factory() as session:
            with pytest.raises(SeedValidationError, match="Orphan dish"):
                await seed_database(session, data_dir=bad_dir)

        # Bad spice_level=6 must also fail loudly.
        bad_spice_dish = {**orphan_dish, "restaurant_id": "R001", "spice_level": 6}
        (bad_dir / "dishes.json").write_text(json.dumps([bad_spice_dish]), encoding="utf-8")
        async with factory() as session:
            with pytest.raises(SeedValidationError, match="Invalid dish"):
                await seed_database(session, data_dir=bad_dir)
    finally:
        await engine.dispose()

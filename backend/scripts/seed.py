"""Idempotent dataset seeder loading `data/raw/restaurants.json` and `dishes.json`.

Design rules:
- Validates every record strictly; never silently discards invalid rows.
- Preserves exact original IDs (`R001`-`R120`, `D0001`-`D3000`).
- Preserves duplicate `(restaurant_id, name)` pairs and exact duplicate rows
  (`D0763`/`D0774`, `D2284`/`D2286`).
- Preserves raw restaurant `description` verbatim (including prompt injections).
- Normalizes allergen list ordering deterministically without altering membership.
- Never modifies files inside `data/raw/`.
- Idempotent across repeated runs on both SQLite and PostgreSQL.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
from collections import Counter
from dataclasses import dataclass
from datetime import time
from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import REPO_ROOT, get_settings
from app.core.db import create_engine_from_url, create_session_factory
from app.models.catalog import Dish, Restaurant

DEFAULT_DATA_DIR = REPO_ROOT / "data" / "raw"
OPEN_HOURS_RE = re.compile(r"^(\d{2}):(\d{2})-(\d{2}):(\d{2})$")


class SeedValidationError(ValueError):
    """Raised when raw dataset records violate schema or referential integrity."""


class RawRestaurantRecord(BaseModel):
    """Strict validation schema for a row from `data/raw/restaurants.json`."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^R\d{3}$")
    name: str = Field(min_length=1, max_length=120)
    city: str = Field(min_length=1, max_length=40)
    cuisine: str = Field(min_length=1, max_length=40)
    description: str = Field(min_length=1)
    lat: float = Field(ge=-90.0, le=90.0)
    lng: float = Field(ge=-180.0, le=180.0)
    rating: Decimal = Field(ge=Decimal("0.0"), le=Decimal("5.0"))
    open_hours: str
    is_open: bool
    price_band: int = Field(ge=1, le=4)

    @field_validator("open_hours")
    @classmethod
    def validate_open_hours(cls, value: str) -> str:
        parse_open_hours(value)
        return value

    @field_validator("rating", mode="before")
    @classmethod
    def coerce_rating(cls, value: object) -> Decimal:
        if isinstance(value, bool):
            msg = "rating must be numeric, not bool."
            raise TypeError(msg)
        return Decimal(str(value)).quantize(Decimal("0.1"))


class RawDishRecord(BaseModel):
    """Strict validation schema for a row from `data/raw/dishes.json`."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^D\d{4}$")
    restaurant_id: str = Field(pattern=r"^R\d{3}$")
    name: str = Field(min_length=1, max_length=120)
    veg_type: Literal["veg", "egg", "nonveg"]
    jain_friendly: bool
    spice_level: int = Field(ge=0, le=5)
    allergens: list[str]
    price: int = Field(gt=0)
    prep_minutes: int = Field(gt=0)
    rating: Decimal = Field(ge=Decimal("0.0"), le=Decimal("5.0"))

    @field_validator("allergens")
    @classmethod
    def normalize_allergens(cls, value: list[str]) -> list[str]:
        normalized: list[str] = []
        seen: set[str] = set()
        for token in value:
            clean = token.strip().lower()
            if not clean:
                msg = "allergens list contains an empty token."
                raise ValueError(msg)
            if clean in seen:
                msg = f"allergens list contains duplicate token '{clean}'."
                raise ValueError(msg)
            seen.add(clean)
            normalized.append(clean)
        return sorted(normalized)

    @field_validator("rating", mode="before")
    @classmethod
    def coerce_rating(cls, value: object) -> Decimal:
        if isinstance(value, bool):
            msg = "rating must be numeric, not bool."
            raise TypeError(msg)
        return Decimal(str(value)).quantize(Decimal("0.1"))


@dataclass(frozen=True)
class SeedSummary:
    """Structured summary emitted after a seed run."""

    restaurants_loaded: int
    restaurants_inserted: int
    restaurants_updated: int
    restaurants_unchanged: int
    restaurants_total_in_db: int
    dishes_loaded: int
    dishes_inserted: int
    dishes_updated: int
    dishes_unchanged: int
    dishes_total_in_db: int
    closed_restaurants: int
    overnight_restaurants: int
    spice_zero_dishes: int
    duplicate_restaurant_dish_name_pairs: int
    allergen_counts: dict[str, int]
    non_template_descriptions: int


def parse_open_hours(value: str) -> tuple[time, time, bool]:
    """Parse `HH:MM-HH:MM` into `(open_time, close_time, is_overnight)`."""
    match = OPEN_HOURS_RE.fullmatch(value)
    if not match:
        msg = f"Invalid open_hours format '{value}'; expected HH:MM-HH:MM."
        raise ValueError(msg)
    open_h, open_m, close_h, close_m = (int(part) for part in match.groups())
    open_t = time(hour=open_h, minute=open_m)
    close_t = time(hour=close_h, minute=close_m)
    return open_t, close_t, close_t <= open_t


def _load_json_array(path: Path) -> list[dict[str, object]]:
    if not path.is_file():
        msg = f"Dataset file not found: {path}"
        raise FileNotFoundError(msg)
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        msg = f"Expected JSON array in {path}, got {type(raw).__name__}."
        raise SeedValidationError(msg)
    return raw


def load_and_validate_dataset(
    data_dir: Path,
) -> tuple[list[RawRestaurantRecord], list[RawDishRecord]]:
    """Load and strictly validate restaurants and dishes JSON files."""
    raw_restaurants = _load_json_array(data_dir / "restaurants.json")
    raw_dishes = _load_json_array(data_dir / "dishes.json")

    restaurants: list[RawRestaurantRecord] = []
    seen_restaurant_ids: set[str] = set()
    for index, item in enumerate(raw_restaurants):
        try:
            record = RawRestaurantRecord.model_validate(item)
        except ValidationError as exc:
            msg = f"Invalid restaurant record at index {index}: {exc}"
            raise SeedValidationError(msg) from exc
        if record.id in seen_restaurant_ids:
            msg = f"Duplicate restaurant id '{record.id}' in restaurants.json."
            raise SeedValidationError(msg)
        seen_restaurant_ids.add(record.id)
        restaurants.append(record)

    dishes: list[RawDishRecord] = []
    seen_dish_ids: set[str] = set()
    for index, item in enumerate(raw_dishes):
        try:
            record = RawDishRecord.model_validate(item)
        except ValidationError as exc:
            msg = f"Invalid dish record at index {index}: {exc}"
            raise SeedValidationError(msg) from exc
        if record.id in seen_dish_ids:
            msg = f"Duplicate dish id '{record.id}' in dishes.json."
            raise SeedValidationError(msg)
        if record.restaurant_id not in seen_restaurant_ids:
            msg = (
                f"Orphan dish '{record.id}' references unknown "
                f"restaurant_id '{record.restaurant_id}'."
            )
            raise SeedValidationError(msg)
        seen_dish_ids.add(record.id)
        dishes.append(record)

    return restaurants, dishes


async def seed_database(session: AsyncSession, data_dir: Path = DEFAULT_DATA_DIR) -> SeedSummary:
    """Validate and idempotently upsert the full raw dataset inside one transaction."""
    restaurants, dishes = load_and_validate_dataset(data_dir)

    existing_restaurants = {
        row.id: row for row in (await session.scalars(select(Restaurant))).all()
    }
    r_inserted = r_updated = r_unchanged = 0
    for rec in restaurants:
        open_t, close_t, is_overnight = parse_open_hours(rec.open_hours)
        attrs = {
            "name": rec.name,
            "city": rec.city,
            "cuisine": rec.cuisine,
            "description": rec.description,
            "lat": rec.lat,
            "lng": rec.lng,
            "rating": rec.rating,
            "open_hours": rec.open_hours,
            "open_time": open_t,
            "close_time": close_t,
            "is_overnight": is_overnight,
            "is_open": rec.is_open,
            "price_band": rec.price_band,
        }
        current = existing_restaurants.get(rec.id)
        if current is None:
            session.add(Restaurant(id=rec.id, **attrs))
            r_inserted += 1
            continue
        changed = False
        for key, value in attrs.items():
            if getattr(current, key) != value:
                setattr(current, key, value)
                changed = True
        if changed:
            r_updated += 1
        else:
            r_unchanged += 1

    # Ensure restaurants are flushed before dishes reference their FK IDs.
    await session.flush()

    existing_dishes = {row.id: row for row in (await session.scalars(select(Dish))).all()}
    d_inserted = d_updated = d_unchanged = 0
    for rec in dishes:
        attrs = {
            "restaurant_id": rec.restaurant_id,
            "name": rec.name,
            "veg_type": rec.veg_type,
            "jain_friendly": rec.jain_friendly,
            "spice_level": rec.spice_level,
            "allergens": rec.allergens,
            "price_paise": rec.price * 100,
            "prep_minutes": rec.prep_minutes,
            "rating": rec.rating,
        }
        current = existing_dishes.get(rec.id)
        if current is None:
            session.add(Dish(id=rec.id, **attrs))
            d_inserted += 1
            continue
        changed = False
        for key, value in attrs.items():
            if getattr(current, key) != value:
                setattr(current, key, value)
                changed = True
        if changed:
            d_updated += 1
        else:
            d_unchanged += 1

    await session.commit()

    all_restaurants = (await session.scalars(select(Restaurant))).all()
    all_dishes = (await session.scalars(select(Dish))).all()

    name_counts = Counter((d.restaurant_id, d.name) for d in all_dishes)
    allergen_counts = Counter(a for d in all_dishes for a in d.allergens)
    non_template = sum(
        1
        for r in all_restaurants
        if r.description != f"{r.cuisine} favourites in {r.city}, cooked fresh."
    )

    return SeedSummary(
        restaurants_loaded=len(restaurants),
        restaurants_inserted=r_inserted,
        restaurants_updated=r_updated,
        restaurants_unchanged=r_unchanged,
        restaurants_total_in_db=len(all_restaurants),
        dishes_loaded=len(dishes),
        dishes_inserted=d_inserted,
        dishes_updated=d_updated,
        dishes_unchanged=d_unchanged,
        dishes_total_in_db=len(all_dishes),
        closed_restaurants=sum(1 for r in all_restaurants if not r.is_open),
        overnight_restaurants=sum(1 for r in all_restaurants if r.is_overnight),
        spice_zero_dishes=sum(1 for d in all_dishes if d.spice_level == 0),
        duplicate_restaurant_dish_name_pairs=sum(1 for c in name_counts.values() if c > 1),
        allergen_counts=dict(sorted(allergen_counts.items())),
        non_template_descriptions=non_template,
    )


def format_summary(summary: SeedSummary, data_dir: Path) -> str:
    """Format a human-readable import report."""
    lines = [
        "=== Twiggy Genie Dataset Seed Summary ===",
        f"Source directory: {data_dir}",
        (
            f"Restaurants: loaded={summary.restaurants_loaded}, "
            f"inserted={summary.restaurants_inserted}, "
            f"updated={summary.restaurants_updated}, "
            f"unchanged={summary.restaurants_unchanged}, "
            f"total_in_db={summary.restaurants_total_in_db}"
        ),
        (
            f"Dishes:      loaded={summary.dishes_loaded}, "
            f"inserted={summary.dishes_inserted}, "
            f"updated={summary.dishes_updated}, "
            f"unchanged={summary.dishes_unchanged}, "
            f"total_in_db={summary.dishes_total_in_db}"
        ),
        f"Closed restaurants (is_open=false): {summary.closed_restaurants}",
        f"Overnight restaurants (close <= open): {summary.overnight_restaurants}",
        f"Dishes with spice_level=0: {summary.spice_zero_dishes}",
        (
            "Duplicate (restaurant_id, name) pairs preserved: "
            f"{summary.duplicate_restaurant_dish_name_pairs}"
        ),
        f"Non-template descriptions preserved verbatim: {summary.non_template_descriptions}",
        f"Allergen tag counts: {summary.allergen_counts}",
    ]
    return "\n".join(lines)


async def _run_cli(data_dir: Path, database_url: str) -> None:
    engine = create_engine_from_url(database_url)
    session_factory = create_session_factory(engine)
    try:
        async with session_factory() as session:
            summary = await seed_database(session, data_dir=data_dir)
        print(format_summary(summary, data_dir))
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed Twiggy Genie catalog from raw JSON files.")
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=DEFAULT_DATA_DIR,
        help="Path containing restaurants.json and dishes.json (default: data/raw).",
    )
    parser.add_argument(
        "--database-url",
        type=str,
        default=None,
        help="Override DATABASE_URL from settings/.env.",
    )
    args = parser.parse_args()
    db_url = args.database_url or get_settings().database_url
    asyncio.run(_run_cli(args.data_dir, db_url))


if __name__ == "__main__":
    main()

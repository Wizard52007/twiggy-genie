"""Integration tests for async DB connectivity, models, relationships, and constraints."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, time, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError, StatementError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import REPO_ROOT
from app.core.db import create_engine_from_url, create_session_factory
from app.core.types import utc_now
from app.models import (
    Address,
    AuthToken,
    Cart,
    CartItem,
    Confirmation,
    Dish,
    Order,
    OrderEvent,
    OrderItem,
    Restaurant,
    User,
    UserProfile,
)


def _alembic_config(db_url: str) -> Config:
    cfg = Config(str(REPO_ROOT / "backend" / "alembic.ini"))
    cfg.cmd_opts = type("Opts", (), {"x": [f"db_url={db_url}"]})()
    return cfg


@pytest.fixture
async def temp_engine(tmp_path: Path) -> AsyncIterator[AsyncEngine]:
    """Create an isolated file-backed SQLite DB migrated with Alembic."""
    db_path = tmp_path / "models_test.db"
    db_url = f"sqlite+aiosqlite:///{db_path.as_posix()}"
    await asyncio.to_thread(command.upgrade, _alembic_config(db_url), "head")

    engine = create_engine_from_url(db_url)
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest.fixture
async def db_session(temp_engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    factory = create_session_factory(temp_engine)
    async with factory() as session:
        yield session


async def test_connectivity_wal_and_foreign_keys_enabled(db_session: AsyncSession) -> None:
    ping = await db_session.scalar(text("SELECT 1"))
    fk_mode = await db_session.scalar(text("PRAGMA foreign_keys"))
    journal_mode = await db_session.scalar(text("PRAGMA journal_mode"))

    assert ping == 1
    assert fk_mode == 1
    assert str(journal_mode).lower() == "wal"


async def test_all_models_relationships_and_utc_timestamps(db_session: AsyncSession) -> None:
    ist = timezone(timedelta(hours=5, minutes=30))
    now_ist = datetime(2026, 12, 24, 12, 30, tzinfo=ist)

    restaurant = Restaurant(
        id="R901",
        name="Test Kitchen",
        city="Bengaluru",
        cuisine="South Indian",
        description="Test description",
        lat=12.97,
        lng=77.59,
        rating=Decimal("4.5"),
        open_hours="10:00-23:00",
        open_time=time(10, 0),
        close_time=time(23, 0),
        is_overnight=False,
        is_open=True,
        price_band=2,
        created_at=now_ist,
    )
    dish_a = Dish(
        id="D9001",
        restaurant_id="R901",
        name="Idli Sambar",
        veg_type="veg",
        jain_friendly=True,
        spice_level=0,
        allergens=[],
        price_paise=12000,
        prep_minutes=10,
        rating=Decimal("4.2"),
    )
    # Duplicate (restaurant_id, name) must be allowed.
    dish_b = Dish(
        id="D9002",
        restaurant_id="R901",
        name="Idli Sambar",
        veg_type="veg",
        jain_friendly=True,
        spice_level=1,
        allergens=["dairy"],
        price_paise=14000,
        prep_minutes=12,
        rating=Decimal("4.4"),
    )
    user = User(
        email="alice@example.com",
        display_name="Alice",
        is_eval_user=False,
    )
    profile = UserProfile(
        user=user,
        diet="eggetarian",
        allergens=["peanut"],
        city="Bengaluru",
        budget_paise=50000,
    )
    address = Address(
        user=user,
        label="Home",
        city="Bengaluru",
        line1="12 MG Road",
        lat=12.975,
        lng=77.605,
        is_default=True,
    )
    token = AuthToken(
        user=user,
        token_hash="a" * 64,
        label="test",
        expires_at=utc_now() + timedelta(hours=24),
    )
    cart = Cart(user=user, restaurant=restaurant, version=1)
    cart_item = CartItem(cart=cart, dish=dish_a, quantity=2)

    confirmation = Confirmation(
        user=user,
        cart_version=1,
        restaurant=restaurant,
        address=address,
        delivery_address_snapshot={"label": "Home", "city": "Bengaluru"},
        items_snapshot=[{"dish_id": "D9001", "quantity": 2}],
        subtotal_paise=24000,
        gst_paise=1200,
        delivery_fee_paise=2000,
        total_paise=27200,
        pricing_config_snapshot={"delivery_fee_inr": 20, "gst_rate": "0.05"},
        eta_minutes=18,
        distance_km=Decimal("2.10"),
        requires_high_value_confirm=False,
        confirmation_token_hash="b" * 64,
        expires_at=utc_now() + timedelta(minutes=10),
    )
    order = Order(
        id="ORD-TEST-0001",
        user=user,
        restaurant=restaurant,
        confirmation=confirmation,
        idempotency_key=None,
        status="PLACED",
        delivery_address_snapshot={"label": "Home", "city": "Bengaluru"},
        subtotal_paise=24000,
        gst_paise=1200,
        delivery_fee_paise=2000,
        total_paise=27200,
        eta_minutes=18,
        estimated_delivery_at=utc_now() + timedelta(minutes=18),
    )
    order_item = OrderItem(
        order=order,
        dish=dish_a,
        dish_name_snapshot="Idli Sambar",
        veg_type_snapshot="veg",
        jain_friendly_snapshot=True,
        allergens_snapshot=[],
        unit_price_paise=12000,
        quantity=2,
        line_total_paise=24000,
    )
    order_event = OrderEvent(
        order=order,
        from_status=None,
        to_status="PLACED",
        actor="user",
        note="Initial placement",
    )

    db_session.add_all(
        [
            restaurant,
            dish_a,
            dish_b,
            user,
            profile,
            address,
            token,
            cart,
            cart_item,
            confirmation,
            order,
            order_item,
            order_event,
        ]
    )
    await db_session.commit()
    db_session.expire_all()

    loaded_restaurant = await db_session.scalar(
        select(Restaurant).options(selectinload(Restaurant.dishes)).where(Restaurant.id == "R901")
    )
    assert loaded_restaurant is not None
    assert len(loaded_restaurant.dishes) == 2
    assert loaded_restaurant.created_at.tzinfo == UTC
    assert loaded_restaurant.created_at == datetime(2026, 12, 24, 7, 0, tzinfo=UTC)

    loaded_user = await db_session.scalar(
        select(User)
        .options(
            selectinload(User.profile),
            selectinload(User.addresses),
            selectinload(User.auth_tokens),
            selectinload(User.cart).selectinload(Cart.items).selectinload(CartItem.dish),
            selectinload(User.orders).selectinload(Order.items),
            selectinload(User.orders).selectinload(Order.events),
            selectinload(User.confirmations).selectinload(Confirmation.order),
        )
        .where(User.email == "alice@example.com")
    )
    assert loaded_user is not None
    assert loaded_user.profile is not None and loaded_user.profile.diet == "eggetarian"
    assert len(loaded_user.addresses) == 1
    assert len(loaded_user.auth_tokens) == 1
    assert loaded_user.cart is not None and loaded_user.cart.items[0].dish.id == "D9001"
    assert len(loaded_user.orders) == 1
    assert loaded_user.orders[0].status == "PLACED"
    assert loaded_user.orders[0].items[0].line_total_paise == 24000
    assert loaded_user.orders[0].events[0].to_status == "PLACED"
    assert loaded_user.confirmations[0].order is not None
    assert loaded_user.confirmations[0].order.id == "ORD-TEST-0001"


async def test_naive_datetime_is_rejected(db_session: AsyncSession) -> None:
    db_session.add(
        User(
            email="naive@example.com",
            display_name="Naive",
            created_at=datetime(2026, 12, 24, 10, 0),  # intentionally naive
        )
    )
    with pytest.raises(StatementError, match="timezone-aware"):
        await db_session.commit()
    await db_session.rollback()


async def test_foreign_key_and_check_constraints(db_session: AsyncSession) -> None:
    # 1. Orphan dish referencing non-existent restaurant must fail.
    db_session.add(
        Dish(
            id="D9999",
            restaurant_id="R999",
            name="Orphan Dish",
            veg_type="veg",
            jain_friendly=False,
            spice_level=2,
            allergens=[],
            price_paise=10000,
            prep_minutes=15,
            rating=Decimal("4.0"),
        )
    )
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()

    # Seed valid restaurant + dish, then verify ON DELETE RESTRICT.
    db_session.add(
        Restaurant(
            id="R902",
            name="FK Kitchen",
            city="Pune",
            cuisine="Healthy",
            description="Healthy test",
            lat=18.52,
            lng=73.85,
            rating=Decimal("4.1"),
            open_hours="10:00-23:00",
            open_time=time(10, 0),
            close_time=time(23, 0),
            is_overnight=False,
            is_open=True,
            price_band=4,  # schema allows 1..4
        )
    )
    await db_session.flush()
    db_session.add(
        Dish(
            id="D9003",
            restaurant_id="R902",
            name="Millet Bowl",
            veg_type="veg",
            jain_friendly=True,
            spice_level=0,
            allergens=[],
            price_paise=25000,
            prep_minutes=15,
            rating=Decimal("4.3"),
        )
    )
    await db_session.commit()

    with pytest.raises(IntegrityError):
        await db_session.execute(delete(Restaurant).where(Restaurant.id == "R902"))
        await db_session.commit()
    await db_session.rollback()

    # 2. Invalid spice_level (6) rejected.
    db_session.add(
        Dish(
            id="D9004",
            restaurant_id="R902",
            name="Too Spicy",
            veg_type="veg",
            jain_friendly=False,
            spice_level=6,
            allergens=[],
            price_paise=10000,
            prep_minutes=10,
            rating=Decimal("3.5"),
        )
    )
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()

    # 3. Invalid price_band (5) rejected.
    db_session.add(
        Restaurant(
            id="R903",
            name="Bad Band",
            city="Pune",
            cuisine="Healthy",
            description="Invalid band",
            lat=18.52,
            lng=73.85,
            rating=Decimal("4.0"),
            open_hours="10:00-23:00",
            open_time=time(10, 0),
            close_time=time(23, 0),
            is_overnight=False,
            is_open=True,
            price_band=5,
        )
    )
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()

    # 4. Invalid diet ('vegan') rejected.
    user_id = uuid4()
    db_session.add(User(id=user_id, display_name="Bad Diet"))
    await db_session.commit()
    db_session.add(UserProfile(user_id=user_id, diet="vegan", allergens=[], city="Pune"))
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()

    # 5. Invalid order status ('CONFIRMED') rejected (valid states start at PLACED).
    confirmation_id = uuid4()
    confirmation = Confirmation(
        id=confirmation_id,
        user_id=user_id,
        cart_version=1,
        restaurant_id="R902",
        delivery_address_snapshot={"city": "Pune"},
        items_snapshot=[{"dish_id": "D9003", "quantity": 1}],
        subtotal_paise=25000,
        gst_paise=1250,
        delivery_fee_paise=2000,
        total_paise=28250,
        pricing_config_snapshot={"delivery_fee_inr": 20, "gst_rate": "0.05"},
        eta_minutes=20,
        distance_km=Decimal("1.50"),
        requires_high_value_confirm=False,
        confirmation_token_hash="c" * 64,
        expires_at=utc_now() + timedelta(minutes=10),
    )
    db_session.add(confirmation)
    await db_session.commit()
    db_session.add(
        Order(
            id="ORD-BAD-STATUS",
            user_id=user_id,
            restaurant_id="R902",
            confirmation_id=confirmation_id,
            status="CONFIRMED",
            delivery_address_snapshot={"city": "Pune"},
            subtotal_paise=25000,
            gst_paise=1250,
            delivery_fee_paise=2000,
            total_paise=28250,
            eta_minutes=20,
            estimated_delivery_at=utc_now() + timedelta(minutes=20),
        )
    )
    with pytest.raises(IntegrityError, match="ck_orders_status_enum"):
        await db_session.commit()
    await db_session.rollback()

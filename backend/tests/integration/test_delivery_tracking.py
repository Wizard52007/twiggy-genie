"""Integration tests for simulated live delivery tracking, routing, and user isolation."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy import inspect

from app.core.config import REPO_ROOT, Settings
from app.core.db import create_engine_from_url, create_session_factory
from app.main import create_app
from app.services.order_simulator import tick_once
from app.services.routing import (
    build_fallback_route,
    fetch_osrm_route,
    interpolate_along_route,
)
from scripts.seed import seed_database

IST = timezone(timedelta(hours=5, minutes=30))


class MutableClock:
    def __init__(self, initial: datetime) -> None:
        self.current = initial.astimezone(UTC)

    def __call__(self) -> datetime:
        return self.current

    def advance(self, **kwargs: float) -> None:
        self.current = self.current + timedelta(**kwargs)


def _alembic_config(db_url: str) -> Config:
    cfg = Config(str(REPO_ROOT / "backend" / "alembic.ini"))
    cfg.cmd_opts = type("Opts", (), {"x": [f"db_url={db_url}"]})()
    return cfg


@pytest.fixture(scope="module")
def seeded_db_path(tmp_path_factory: pytest.TempPathFactory) -> Path:
    db_path = tmp_path_factory.mktemp("tracking") / "twiggy_tracking_test.db"
    db_url = f"sqlite+aiosqlite:///{db_path.as_posix()}"
    command.upgrade(_alembic_config(db_url), "head")

    async def _seed() -> None:
        engine = create_engine_from_url(db_url)
        factory = create_session_factory(engine)
        try:
            async with factory() as session:
                await seed_database(session, data_dir=REPO_ROOT / "data" / "raw")
        finally:
            await engine.dispose()

    asyncio.run(_seed())
    return db_path


@pytest.fixture
def clock() -> MutableClock:
    return MutableClock(datetime(2026, 12, 27, 14, 0, tzinfo=IST))


@pytest.fixture
def api_settings(seeded_db_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        database_url=f"sqlite+aiosqlite:///{seeded_db_path.as_posix()}",
        enforce_open_hours=False,
        enforce_city_match=True,
        order_simulator_enabled=False,
        order_stage_interval_seconds=20.0,
        osrm_enabled=False,
        delivery_fee_inr=20,
        gst_rate=Decimal("0.05"),
    )


@pytest.fixture
async def client(
    api_settings: Settings,
    clock: MutableClock,
) -> AsyncIterator[tuple[Any, AsyncClient]]:
    app = create_app(settings=api_settings, clock=clock)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as ac:
        yield app, ac
    await app.state.db.dispose()


async def _eval_token(client: AsyncClient, city: str = "Bengaluru") -> str:
    resp = await client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": city},
    )
    assert resp.status_code == 201, resp.text
    return str(resp.json()["token"])


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _place_sample_order(client: AsyncClient, token: str) -> dict[str, Any]:
    addr_resp = await client.post(
        "/api/addresses",
        headers=_auth(token),
        json={
            "label": "Home",
            "city": "Bengaluru",
            "line1": "Indiranagar 100 Feet Road",
            "lat": 12.9784,
            "lng": 77.6408,
            "is_default": True,
        },
    )
    assert addr_resp.status_code == 201, addr_resp.text

    cart_resp = await client.post(
        "/api/cart/items",
        headers=_auth(token),
        json={"dish_id": "D0009", "quantity": 1},
    )
    assert cart_resp.status_code == 201, cart_resp.text

    preview_resp = await client.post("/api/orders/preview", headers=_auth(token), json={})
    assert preview_resp.status_code == 201, preview_resp.text
    pv = preview_resp.json()

    order_resp = await client.post(
        "/api/orders",
        headers=_auth(token),
        json={
            "confirmation_id": pv["confirmation_id"],
            "confirmation_token": pv["confirmation_token"],
        },
    )
    assert order_resp.status_code == 201, order_resp.text
    return dict(order_resp.json())


async def test_tracking_migration_0003_upgrade_downgrade_upgrade(tmp_path: Path) -> None:
    db_url = f"sqlite+aiosqlite:///{(tmp_path / 'mig_0003.db').as_posix()}"
    cfg = _alembic_config(db_url)

    async def _tables() -> set[str]:
        engine = create_engine_from_url(db_url)
        try:
            async with engine.connect() as conn:
                return await conn.run_sync(lambda sc: set(inspect(sc).get_table_names()))
        finally:
            await engine.dispose()

    await asyncio.to_thread(command.upgrade, cfg, "head")
    assert "order_tracking" in await _tables()

    await asyncio.to_thread(command.downgrade, cfg, "0002_conversations_and_messages")
    after_down = await _tables()
    assert "order_tracking" not in after_down
    assert {"orders", "conversations", "messages"}.issubset(after_down)

    await asyncio.to_thread(command.upgrade, cfg, "head")
    assert "order_tracking" in await _tables()


async def test_osrm_route_parsing_and_graceful_fallback() -> None:
    settings = Settings(
        _env_file=None,
        osrm_enabled=True,
        osrm_base_url="https://osrm.test",
        osrm_timeout_seconds=2.0,
    )

    def ok_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "code": "Ok",
                "routes": [
                    {
                        "distance": 4250.5,
                        "geometry": {
                            "type": "LineString",
                            "coordinates": [
                                [77.5946, 12.9716],
                                [77.6150, 12.9750],
                                [77.6408, 12.9784],
                            ],
                        },
                    }
                ],
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(ok_handler)) as mock_http:
        route = await fetch_osrm_route(
            restaurant_lat=12.9716,
            restaurant_lng=77.5946,
            destination_lat=12.9784,
            destination_lng=77.6408,
            settings=settings,
            http_client=mock_http,
        )
    assert route.source == "osrm"
    assert route.distance_km == Decimal("4.25")
    assert len(route.points) == 3
    assert route.points[0] == [12.9716, 77.5946]
    assert route.points[-1] == [12.9784, 77.6408]

    def fail_handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("OSRM timeout")

    async with httpx.AsyncClient(transport=httpx.MockTransport(fail_handler)) as fail_http:
        fallback = await fetch_osrm_route(
            restaurant_lat=12.9716,
            restaurant_lng=77.5946,
            destination_lat=12.9784,
            destination_lng=77.6408,
            settings=settings,
            http_client=fail_http,
        )
    assert fallback.source == "fallback"
    assert len(fallback.points) >= 10
    assert fallback.points[0] == [12.9716, 77.5946]
    assert fallback.points[-1] == [12.9784, 77.6408]


def test_route_interpolation_anchors_endpoints_and_midpoint() -> None:
    route = build_fallback_route(12.9716, 77.5946, 12.9784, 77.6408)
    start_lat, start_lng, _ = interpolate_along_route(route.points, 0.0)
    mid_lat, mid_lng, _ = interpolate_along_route(route.points, 0.5)
    end_lat, end_lng, _ = interpolate_along_route(route.points, 1.0)
    assert (start_lat, start_lng) == (12.9716, 77.5946)
    assert (end_lat, end_lng) == (12.9784, 77.6408)
    assert 12.97 <= mid_lat <= 12.99
    assert 77.59 <= mid_lng <= 77.65


async def test_tracking_auth_isolation_and_lifecycle_rider_sync(
    client: tuple[Any, AsyncClient],
    clock: MutableClock,
    api_settings: Settings,
) -> None:
    app, ac = client
    owner_tok = await _eval_token(ac)
    other_tok = await _eval_token(ac)
    order = await _place_sample_order(ac, owner_tok)
    order_id = order["id"]

    # 1. Unauthenticated -> 401; cross-user -> 404.
    assert (await ac.get(f"/api/orders/{order_id}/tracking")).status_code == 401
    assert (
        await ac.get(f"/api/orders/{order_id}/tracking", headers=_auth(other_tok))
    ).status_code == 404

    # 2. PLACED: rider waits at restaurant (progress == 0.0).
    t0 = await ac.get(f"/api/orders/{order_id}/tracking", headers=_auth(owner_tok))
    assert t0.status_code == 200, t0.text
    d0 = t0.json()
    assert d0["order_id"] == order_id
    assert d0["is_simulated"] is True
    assert d0["tracking_label"] == "Simulated live tracking"
    assert d0["status"] == "PLACED"
    assert d0["progress"] == 0.0
    assert d0["rider"]["lat"] == d0["restaurant"]["lat"]
    assert d0["rider"]["lng"] == d0["restaurant"]["lng"]
    assert d0["route"]["source"] == "fallback"
    assert len(d0["route"]["points"]) >= 2
    assert "confirmation_token" not in t0.text
    assert "token" not in t0.text.lower().replace("confirmation_token", "")

    # 3. Advance PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY.
    sf = app.state.db.session_factory
    for expected in ("ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY"):
        clock.advance(seconds=api_settings.order_stage_interval_seconds)
        advanced = await tick_once(
            sf,
            stage_interval_seconds=api_settings.order_stage_interval_seconds,
            now_utc=clock(),
        )
        assert (order_id, expected) in advanced

    # Midway through OUT_FOR_DELIVERY -> rider advances smoothly along route!
    clock.advance(seconds=api_settings.order_stage_interval_seconds / 2)
    await tick_once(
        sf,
        stage_interval_seconds=api_settings.order_stage_interval_seconds,
        now_utc=clock(),
    )
    t_mid = (await ac.get(f"/api/orders/{order_id}/tracking", headers=_auth(owner_tok))).json()
    assert t_mid["status"] == "OUT_FOR_DELIVERY"
    assert 0.4 <= t_mid["progress"] <= 0.6
    assert (t_mid["rider"]["lat"], t_mid["rider"]["lng"]) != (
        t_mid["restaurant"]["lat"],
        t_mid["restaurant"]["lng"],
    )
    assert t_mid["eta_minutes"] < order["eta_minutes"]

    # 4. Complete delivery -> rider snaps to destination, progress == 1.0, ETA == 0.
    clock.advance(seconds=api_settings.order_stage_interval_seconds)
    advanced_final = await tick_once(
        sf,
        stage_interval_seconds=api_settings.order_stage_interval_seconds,
        now_utc=clock(),
    )
    assert (order_id, "DELIVERED") in advanced_final
    t_done = (await ac.get(f"/api/orders/{order_id}/tracking", headers=_auth(owner_tok))).json()
    assert t_done["status"] == "DELIVERED"
    assert t_done["progress"] == 1.0
    assert t_done["eta_minutes"] == 0
    assert t_done["rider"]["lat"] == t_done["destination"]["lat"]
    assert t_done["rider"]["lng"] == t_done["destination"]["lng"]

    # Extra ticks after DELIVERED must keep coordinates fixed.
    clock.advance(seconds=60)
    await tick_once(
        sf,
        stage_interval_seconds=api_settings.order_stage_interval_seconds,
        now_utc=clock(),
    )
    t_after = (await ac.get(f"/api/orders/{order_id}/tracking", headers=_auth(owner_tok))).json()
    assert t_after["progress"] == 1.0
    assert t_after["rider"] == t_done["rider"]


async def test_cancelled_order_freezes_rider_and_stops_movement(
    client: tuple[Any, AsyncClient],
    clock: MutableClock,
    api_settings: Settings,
) -> None:
    app, ac = client
    tok = await _eval_token(ac)
    order = await _place_sample_order(ac, tok)
    order_id = order["id"]

    cancel_resp = await ac.post(
        f"/api/orders/{order_id}/cancel",
        headers=_auth(tok),
        json={"reason": "Changed my mind"},
    )
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["status"] == "CANCELLED"

    # Advancing time and ticking simulator must never move a cancelled order.
    clock.advance(seconds=120)
    await tick_once(
        app.state.db.session_factory,
        stage_interval_seconds=api_settings.order_stage_interval_seconds,
        now_utc=clock(),
    )
    t_cancel = (await ac.get(f"/api/orders/{order_id}/tracking", headers=_auth(tok))).json()
    assert t_cancel["status"] == "CANCELLED"
    assert t_cancel["progress"] == 0.0
    assert t_cancel["eta_minutes"] == 0
    assert t_cancel["rider"]["lat"] == t_cancel["restaurant"]["lat"]

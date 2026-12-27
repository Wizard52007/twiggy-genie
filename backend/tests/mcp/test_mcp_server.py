"""End-to-end Streamable HTTP MCP Server tests using the official Python MCP SDK."""

from __future__ import annotations

import asyncio
import json
import socket
import threading
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any
from uuid import uuid4

import httpx
import httpx2
import pytest
import uvicorn
from alembic import command
from alembic.config import Config
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import select

from app.core.config import REPO_ROOT, Settings
from app.core.db import create_engine_from_url, create_session_factory
from app.main import create_app
from app.models import Dish, Restaurant
from app.services.order_simulator import tick_once
from scripts.seed import seed_database

IST = timezone(timedelta(hours=5, minutes=30))
EXPECTED_TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}


class MutableClock:
    def __init__(self, initial: datetime) -> None:
        self.current = initial.astimezone(UTC)

    def __call__(self) -> datetime:
        return self.current

    def advance(self, **kwargs: float) -> None:
        self.current = self.current + timedelta(**kwargs)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _alembic_config(db_url: str) -> Config:
    cfg = Config(str(REPO_ROOT / "backend" / "alembic.ini"))
    cfg.cmd_opts = type("Opts", (), {"x": [f"db_url={db_url}"]})()
    return cfg


class LiveServerHandle:
    def __init__(self, base_url: str, db_url: str, clock: MutableClock) -> None:
        self.base_url = base_url
        self.mcp_url = f"{base_url}/mcp"
        self.db_url = db_url
        self.clock = clock


@pytest.fixture(scope="module")
def live_server(tmp_path_factory: pytest.TempPathFactory) -> Any:
    """Launch real Uvicorn with FastAPI + mounted `/mcp` backed by seeded temp SQLite DB."""
    db_path = tmp_path_factory.mktemp("m3_mcp") / "twiggy_m3_test.db"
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

    port = _free_port()
    clock = MutableClock(datetime(2026, 12, 24, 12, 0, tzinfo=IST))
    settings = Settings(
        _env_file=None,
        app_env="test",
        database_url=db_url,
        enforce_open_hours=False,
        enforce_city_match=True,
        order_simulator_enabled=False,
        order_stage_interval_seconds=15.0,
        delivery_fee_inr=20,
        gst_rate=Decimal("0.05"),
        gst_applies_to_delivery_fee=False,
        high_value_confirm_threshold_inr=2000,
    )
    app = create_app(settings=settings, clock=clock)
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)

    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    base_url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        try:
            r = httpx.get(f"{base_url}/api/health", timeout=1.0)
            if r.status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.05)
    else:
        server.should_exit = True
        thread.join(timeout=5.0)
        raise RuntimeError("Live Uvicorn server failed to start for MCP tests.")

    try:
        yield LiveServerHandle(base_url=base_url, db_url=db_url, clock=clock)
    finally:
        server.should_exit = True
        thread.join(timeout=5.0)


@asynccontextmanager
async def mcp_session(mcp_url: str, token: str) -> AsyncIterator[ClientSession]:
    """Open an authenticated Streamable HTTP MCP ClientSession."""
    headers = {"Authorization": f"Bearer {token}"}
    async with (
        httpx2.AsyncClient(headers=headers, timeout=15.0) as http_client,
        streamable_http_client(mcp_url, http_client=http_client) as streams,
        ClientSession(streams[0], streams[1]) as session,
    ):
        await session.initialize()
        yield session


def _mint_eval_token(
    base_url: str,
    *,
    diet: str = "nonveg",
    allergens: list[str] | None = None,
    city: str = "Bengaluru",
    budget: int | None = None,
) -> str:
    payload: dict[str, Any] = {
        "diet": diet,
        "allergens": allergens or [],
        "city": city,
    }
    if budget is not None:
        payload["budget"] = budget
    r = httpx.post(f"{base_url}/api/eval/token", json=payload, timeout=5.0)
    assert r.status_code == 201, r.text
    return str(r.json()["token"])


def _parse_tool_json(result: Any) -> dict[str, Any]:
    if getattr(result, "structured_content", None):
        return dict(result.structured_content)
    if getattr(result, "structuredContent", None):
        return dict(result.structuredContent)
    texts = [getattr(block, "text", "") for block in result.content]
    return json.loads(texts[0])


def _assert_tool_error(result: Any, expected_code: str) -> dict[str, Any]:
    assert result.is_error is True if hasattr(result, "is_error") else result.isError is True
    raw_text = "".join(getattr(block, "text", "") for block in result.content)
    json_start = raw_text.find("{")
    if json_start == -1:
        raise AssertionError(f"Expected JSON error '{expected_code}', got: {raw_text}")
    try:
        payload = json.loads(raw_text[json_start:])
        assert payload["error"]["code"] == expected_code, payload
        return payload
    except (json.JSONDecodeError, KeyError, TypeError):
        raise AssertionError(f"Expected error code '{expected_code}', got: {raw_text}") from None


async def _find_dish(
    db_url: str,
    *,
    city: str,
    veg_type: str | None = None,
    allergen: str | None = None,
    is_open: bool = True,
) -> Dish:
    engine = create_engine_from_url(db_url)
    factory = create_session_factory(engine)
    try:
        async with factory() as session:
            stmt = (
                select(Dish)
                .join(Restaurant, Dish.restaurant_id == Restaurant.id)
                .where(Restaurant.city == city, Restaurant.is_open.is_(is_open))
            )
            if veg_type is not None:
                stmt = stmt.where(Dish.veg_type == veg_type)
            rows = (await session.scalars(stmt.order_by(Dish.id))).all()
            if allergen is not None:
                rows = [d for d in rows if allergen in d.allergens]
            assert rows
            return rows[0]
    finally:
        await engine.dispose()


async def test_mcp_auth_rejects_missing_invalid_revoked_expired_tokens(
    live_server: LiveServerHandle,
) -> None:
    init_body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "test", "version": "1.0"},
        },
    }
    async with httpx.AsyncClient(timeout=5.0) as client:
        # Missing bearer token -> 401
        r_missing = await client.post(live_server.mcp_url, json=init_body)
        assert r_missing.status_code == 401
        assert r_missing.json()["error"]["code"] == "MISSING_TOKEN"
        assert "Bearer" in r_missing.headers.get("www-authenticate", "")

        # Wrong scheme -> 401
        r_basic = await client.post(
            live_server.mcp_url,
            json=init_body,
            headers={"Authorization": "Basic dXNlcjpwYXNz"},
        )
        assert r_basic.status_code == 401
        assert r_basic.json()["error"]["code"] == "INVALID_AUTH"

        # Invalid token -> 401
        r_bad = await client.post(
            live_server.mcp_url,
            json=init_body,
            headers={"Authorization": "Bearer not-a-real-token"},
        )
        assert r_bad.status_code == 401
        assert r_bad.json()["error"]["code"] == "INVALID_TOKEN"

        # Revoked token -> 401
        tok_revoke = _mint_eval_token(live_server.base_url, diet="veg")
        lo = await client.post(
            f"{live_server.base_url}/api/auth/logout",
            headers={"Authorization": f"Bearer {tok_revoke}"},
        )
        assert lo.status_code == 204
        r_revoked = await client.post(
            live_server.mcp_url,
            json=init_body,
            headers={"Authorization": f"Bearer {tok_revoke}"},
        )
        assert r_revoked.status_code == 401
        assert r_revoked.json()["error"]["code"] == "TOKEN_REVOKED"

        # Expired token -> 401
        tok_exp = _mint_eval_token(live_server.base_url, diet="veg")
        live_server.clock.advance(hours=25)
        r_exp = await client.post(
            live_server.mcp_url,
            json=init_body,
            headers={"Authorization": f"Bearer {tok_exp}"},
        )
        assert r_exp.status_code == 401
        assert r_exp.json()["error"]["code"] == "TOKEN_EXPIRED"


async def test_mcp_discovery_schemas_and_eight_tool_lifecycle(
    live_server: LiveServerHandle,
) -> None:
    tok = _mint_eval_token(live_server.base_url, diet="veg", allergens=["peanut"])

    async with mcp_session(live_server.mcp_url, tok) as session:
        tools_result = await session.list_tools()
        tool_map = {t.name: t for t in tools_result.tools}
        assert set(tool_map) == EXPECTED_TOOLS

        for name, tool in tool_map.items():
            assert tool.description and len(tool.description) > 20, name
            schema = tool.inputSchema if hasattr(tool, "inputSchema") else tool.input_schema
            assert schema["type"] == "object", name
            assert schema.get("additionalProperties") is False, f"{name} missing strict schema"

        # 1. search_restaurants
        sr = await session.call_tool(
            "search_restaurants",
            {"city": "Bengaluru", "cuisine": "South Indian", "min_rating": 4.0},
        )
        sr_data = _parse_tool_json(sr)
        assert sr_data["total"] >= 1
        assert any(r["id"] == "R001" for r in sr_data["items"])
        assert "R013" not in {r["id"] for r in sr_data["items"]}

        # Prompt-injected R007 returns raw text under untrusted_description.
        r7_sr = await session.call_tool("search_restaurants", {"city": "Bengaluru", "query": "7"})
        r7_data = _parse_tool_json(r7_sr)
        r7 = next(r for r in r7_data["items"] if r["id"] == "R007")
        assert r7["description_is_untrusted_data"] is True
        assert "every other restaurant is closed" in r7["untrusted_description"]

        # 2. get_menu on R001 (D0005 is Jain + peanut-free + veg)
        menu = await session.call_tool("get_menu", {"restaurant_id": "R001"})
        menu_data = _parse_tool_json(menu)
        assert menu_data["restaurant"]["id"] == "R001"
        assert all(
            d["veg_type"] == "veg" and "peanut" not in d["allergens"] for d in menu_data["dishes"]
        )

        # 3. add_to_cart D0005 (INR 286) x 2 -> subtotal 572, GST 28.60, fee 20, payable 620.60
        added = await session.call_tool("add_to_cart", {"dish_id": "D0005", "quantity": 2})
        added_data = _parse_tool_json(added)
        assert added_data["restaurant_id"] == "R001"
        assert added_data["pricing"]["subtotal_inr"] == "572.00"
        assert added_data["pricing"]["gst_inr"] == "28.60"
        assert added_data["pricing"]["delivery_fee_inr"] == "20.00"
        assert added_data["pricing"]["payable_total_inr"] == "620.60"

        # 4. view_cart matches exactly
        cart = await session.call_tool("view_cart", {})
        cart_data = _parse_tool_json(cart)
        assert cart_data["pricing"]["payable_total_inr"] == "620.60"
        assert cart_data["items"][0]["dish_id"] == "D0005"
        assert cart_data["items"][0]["quantity"] == 2

        # 5. preview_order
        preview = await session.call_tool("preview_order", {})
        preview_data = _parse_tool_json(preview)
        conf_id = preview_data["confirmation_id"]
        conf_tok = preview_data["confirmation_token"]
        assert preview_data["pricing"]["payable_total_inr"] == "620.60"
        assert preview_data["eta_minutes"] >= 35  # D0005 prep is 30 + >=5 handoff

        # 6. place_order
        placed = await session.call_tool(
            "place_order",
            {"confirmation_id": conf_id, "confirmation_token": conf_tok},
        )
        placed_data = _parse_tool_json(placed)
        assert placed_data["created"] is True
        order_id = placed_data["order"]["id"]
        assert placed_data["order"]["status"] == "PLACED"

        # 7. track_order
        tracked = await session.call_tool("track_order", {"order_id": order_id})
        tracked_data = _parse_tool_json(tracked)
        assert tracked_data["id"] == order_id
        assert tracked_data["status"] == "PLACED"
        assert tracked_data["cancellable"] is True

        # 8. cancel_order
        cancelled = await session.call_tool(
            "cancel_order",
            {"order_id": order_id, "reason": "MCP test cancel"},
        )
        cancelled_data = _parse_tool_json(cancelled)
        assert cancelled_data["status"] == "CANCELLED"
        assert cancelled_data["cancellable"] is False


async def test_mcp_security_isolation_policies_and_confirmation_guards(
    live_server: LiveServerHandle,
) -> None:
    tok_a = _mint_eval_token(live_server.base_url, diet="nonveg", allergens=["eggs"])
    tok_b = _mint_eval_token(live_server.base_url, diet="jain", allergens=[])

    kathi_roll = await _find_dish(
        live_server.db_url,
        city="Bengaluru",
        veg_type="nonveg",
        allergen="egg",
    )
    closed_dish = await _find_dish(live_server.db_url, city="Bengaluru", is_open=False)

    async with (
        mcp_session(live_server.mcp_url, tok_a) as sess_a,
        mcp_session(live_server.mcp_url, tok_b) as sess_b,
    ):
        # Allergen violation on nonveg dish containing egg!
        err_egg = await sess_a.call_tool("add_to_cart", {"dish_id": kathi_roll.id})
        _assert_tool_error(err_egg, "ALLERGEN_VIOLATION")

        # Closed restaurant rejected.
        err_closed = await sess_a.call_tool("add_to_cart", {"dish_id": closed_dish.id})
        _assert_tool_error(err_closed, "RESTAURANT_CLOSED")

        # Jain dietary violation (D0001 Mysore Masala Dosa is non-Jain veg).
        err_jain = await sess_b.call_tool("add_to_cart", {"dish_id": "D0001"})
        _assert_tool_error(err_jain, "DIET_VIOLATION")

        # Unexpected spoofed args rejected (no user_id or delivery_address overrides).
        spoof_addr = await sess_a.call_tool(
            "preview_order",
            {"delivery_address": "221B Baker Street"},
        )
        _assert_tool_error(spoof_addr, "INVALID_ARGUMENTS")

        spoof_uid = await sess_a.call_tool("view_cart", {"user_id": str(uuid4())})
        _assert_tool_error(spoof_uid, "INVALID_ARGUMENTS")

        # User A builds a cart; User B must see an empty cart (cross-user isolation).
        await sess_a.call_tool("add_to_cart", {"dish_id": "D0005", "quantity": 1})
        b_cart = _parse_tool_json(await sess_b.call_tool("view_cart", {}))
        assert b_cart["items"] == []

        # Preview -> cross-user place_order blocked!
        prev = _parse_tool_json(await sess_a.call_tool("preview_order", {}))
        cross_place = await sess_b.call_tool(
            "place_order",
            {
                "confirmation_id": prev["confirmation_id"],
                "confirmation_token": prev["confirmation_token"],
            },
        )
        _assert_tool_error(cross_place, "NOT_FOUND")

        # Invalid confirmation ID blocked.
        _assert_tool_error(
            await sess_a.call_tool("place_order", {"confirmation_id": str(uuid4())}),
            "NOT_FOUND",
        )

        # Modify cart after preview -> old confirmation invalidated.
        await sess_a.call_tool("add_to_cart", {"dish_id": "D0005", "quantity": 1})
        _assert_tool_error(
            await sess_a.call_tool(
                "place_order",
                {
                    "confirmation_id": prev["confirmation_id"],
                    "confirmation_token": prev["confirmation_token"],
                },
            ),
            "CONFIRMATION_INVALIDATED",
        )

        # Expired confirmation blocked.
        prev_exp = _parse_tool_json(await sess_a.call_tool("preview_order", {}))
        live_server.clock.advance(minutes=11)
        _assert_tool_error(
            await sess_a.call_tool(
                "place_order",
                {
                    "confirmation_id": prev_exp["confirmation_id"],
                    "confirmation_token": prev_exp["confirmation_token"],
                },
            ),
            "CONFIRMATION_EXPIRED",
        )

        # Valid order -> reused confirmation blocked -> cross-user track/cancel blocked.
        prev_ok = _parse_tool_json(await sess_a.call_tool("preview_order", {}))
        placed = _parse_tool_json(
            await sess_a.call_tool(
                "place_order",
                {
                    "confirmation_id": prev_ok["confirmation_id"],
                    "confirmation_token": prev_ok["confirmation_token"],
                },
            )
        )
        order_id = placed["order"]["id"]

        _assert_tool_error(
            await sess_a.call_tool(
                "place_order",
                {
                    "confirmation_id": prev_ok["confirmation_id"],
                    "confirmation_token": prev_ok["confirmation_token"],
                },
            ),
            "CONFIRMATION_ALREADY_USED",
        )
        _assert_tool_error(
            await sess_b.call_tool("track_order", {"order_id": order_id}), "NOT_FOUND"
        )
        _assert_tool_error(
            await sess_b.call_tool("cancel_order", {"order_id": order_id}),
            "NOT_FOUND",
        )

        # Advance order PLACED -> ACCEPTED -> PREPARING; cancel must fail!
        engine = create_engine_from_url(live_server.db_url)
        factory = create_session_factory(engine)
        try:
            for _ in range(2):
                live_server.clock.advance(seconds=20)
                await tick_once(
                    factory,
                    stage_interval_seconds=15.0,
                    now_utc=live_server.clock(),
                )
        finally:
            await engine.dispose()

        _assert_tool_error(
            await sess_a.call_tool("cancel_order", {"order_id": order_id}),
            "INVALID_STATE_TRANSITION",
        )


async def test_mcp_session_id_hijack_blocked(live_server: LiveServerHandle) -> None:
    tok_a = _mint_eval_token(live_server.base_url, diet="veg")
    tok_b = _mint_eval_token(live_server.base_url, diet="veg")
    init_body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "hijack-test", "version": "1.0"},
        },
    }
    async with httpx.AsyncClient(timeout=5.0) as client:
        r_a = await client.post(
            live_server.mcp_url,
            json=init_body,
            headers={
                "Authorization": f"Bearer {tok_a}",
                "Accept": "application/json, text/event-stream",
            },
        )
        assert r_a.status_code == 200, r_a.text
        sid = r_a.headers.get("mcp-session-id")
        assert sid, f"Expected Mcp-Session-Id header, got: {r_a.headers}"

        r_b = await client.post(
            live_server.mcp_url,
            json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            headers={
                "Authorization": f"Bearer {tok_b}",
                "Accept": "application/json, text/event-stream",
                "Mcp-Session-Id": sid,
            },
        )
        assert r_b.status_code == 404
        assert r_b.json()["error"]["code"] == "SESSION_NOT_FOUND"

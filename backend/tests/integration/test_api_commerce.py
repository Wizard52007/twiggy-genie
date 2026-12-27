"""Full M2 integration tests against real seeded `data/raw/` on isolated SQLite DBs."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.config import REPO_ROOT, Settings
from app.core.db import create_engine_from_url, create_session_factory
from app.core.security import hash_token
from app.main import create_app
from app.models import AuthToken, Dish, Restaurant, User
from app.services.order_simulator import tick_once
from scripts.seed import seed_database

IST = timezone(timedelta(hours=5, minutes=30))


class MutableClock:
    """Deterministic UTC clock allowing instant expiry and simulator tests."""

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
    """Migrate and seed one isolated SQLite DB per test module."""
    db_path = tmp_path_factory.mktemp("m2_api") / "twiggy_m2_test.db"
    db_url = f"sqlite+aiosqlite:///{db_path.as_posix()}"
    command.upgrade(_alembic_config(db_url), "head")

    async def _do_seed() -> None:
        engine = create_engine_from_url(db_url)
        factory = create_session_factory(engine)
        try:
            async with factory() as session:
                await seed_database(session, data_dir=REPO_ROOT / "data" / "raw")
        finally:
            await engine.dispose()

    asyncio.run(_do_seed())
    return db_path


@pytest.fixture
def clock() -> MutableClock:
    # 2026-12-24 12:00 IST (daytime window: 10:00-23:00 open, 18:00-02:00 closed)
    return MutableClock(datetime(2026, 12, 24, 12, 0, tzinfo=IST))


@pytest.fixture
def api_settings(seeded_db_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        database_url=f"sqlite+aiosqlite:///{seeded_db_path.as_posix()}",
        enforce_open_hours=False,
        enforce_city_match=True,
        order_simulator_enabled=False,
        order_stage_interval_seconds=15.0,
        delivery_fee_inr=20,
        gst_rate=Decimal("0.05"),
        gst_applies_to_delivery_fee=False,
        high_value_confirm_threshold_inr=2000,
    )


@pytest.fixture
async def client(
    api_settings: Settings,
    clock: MutableClock,
) -> AsyncIterator[AsyncClient]:
    app = create_app(settings=api_settings, clock=clock)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac
    await app.state.db.dispose()


def _auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _eval_token(
    client: AsyncClient,
    *,
    diet: str = "nonveg",
    allergens: list[str] | None = None,
    city: str = "Bengaluru",
    budget: int | None = None,
) -> str:
    body: dict[str, object] = {
        "diet": diet,
        "allergens": allergens or [],
        "city": city,
    }
    if budget is not None:
        body["budget"] = budget
    resp = await client.post("/api/eval/token", json=body)
    assert resp.status_code == 201, resp.text
    data = resp.json()
    assert "token" in data and len(data["token"]) >= 20
    return str(data["token"])


async def _find_dish_id(
    api_settings: Settings,
    *,
    city: str,
    veg_type: str | None = None,
    jain_friendly: bool | None = None,
    is_open: bool = True,
    allergen: str | None = None,
    max_price_paise: int | None = None,
    min_price_paise: int | None = None,
) -> Dish:
    engine = create_engine_from_url(api_settings.database_url)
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
            if jain_friendly is not None:
                stmt = stmt.where(Dish.jain_friendly.is_(jain_friendly))
            if max_price_paise is not None:
                stmt = stmt.where(Dish.price_paise <= max_price_paise)
            if min_price_paise is not None:
                stmt = stmt.where(Dish.price_paise >= min_price_paise)
            rows = (await session.scalars(stmt.order_by(Dish.id))).all()
            if allergen is not None:
                rows = [d for d in rows if allergen in d.allergens]
            assert rows, f"No dish found for test criteria in {city}"
            return rows[0]
    finally:
        await engine.dispose()


async def test_signup_login_logout_expiry_and_hashed_storage(
    client: AsyncClient,
    api_settings: Settings,
    clock: MutableClock,
) -> None:
    email = f"user-{uuid4().hex[:8]}@example.com"
    signup_resp = await client.post(
        "/api/auth/signup",
        json={
            "email": email,
            "password": "StrongPassword!123",
            "display_name": "Priya",
            "diet": "jain",
            "allergens": ["Peanuts"],
            "city": "Bengaluru",
            "budget": 600,
        },
    )
    assert signup_resp.status_code == 201, signup_resp.text
    signup_data = signup_resp.json()
    raw_token = signup_data["token"]
    assert signup_data["user"]["profile"]["diet"] == "jain"
    assert signup_data["user"]["profile"]["allergens"] == ["peanut"]
    assert "password" not in signup_resp.text.lower()

    # Duplicate email rejected.
    dup_resp = await client.post(
        "/api/auth/signup",
        json={
            "email": email.upper(),
            "password": "StrongPassword!123",
            "display_name": "Dup",
            "city": "Bengaluru",
        },
    )
    assert dup_resp.status_code == 409
    assert dup_resp.json()["error"]["code"] == "EMAIL_ALREADY_EXISTS"

    # Raw token and plaintext password must never exist in DB.
    engine = create_engine_from_url(api_settings.database_url)
    factory = create_session_factory(engine)
    try:
        async with factory() as session:
            user = await session.scalar(select(User).where(User.email == email))
            assert user is not None
            assert user.password_hash is not None
            assert user.password_hash.startswith("$argon2id$")
            assert user.password_hash != "StrongPassword!123"
            tok = await session.scalar(
                select(AuthToken).where(AuthToken.token_hash == hash_token(raw_token))
            )
            assert tok is not None
            assert tok.token_hash != raw_token
    finally:
        await engine.dispose()

    # Wrong password rejected.
    bad_login = await client.post(
        "/api/auth/login",
        json={"email": email, "password": "WrongPassword"},
    )
    assert bad_login.status_code == 401
    assert bad_login.json()["error"]["code"] == "INVALID_CREDENTIALS"

    # Valid login works.
    good_login = await client.post(
        "/api/auth/login",
        json={"email": email, "password": "StrongPassword!123"},
    )
    assert good_login.status_code == 200
    login_token = good_login.json()["token"]

    me_resp = await client.get("/api/auth/me", headers=_auth_headers(login_token))
    assert me_resp.status_code == 200
    assert me_resp.json()["email"] == email

    # Logout revokes only that token.
    logout_resp = await client.post("/api/auth/logout", headers=_auth_headers(login_token))
    assert logout_resp.status_code == 204
    revoked_resp = await client.get("/api/auth/me", headers=_auth_headers(login_token))
    assert revoked_resp.status_code == 401
    assert revoked_resp.json()["error"]["code"] == "TOKEN_REVOKED"

    # Token expiration enforced.
    clock.advance(hours=25)
    expired_resp = await client.get("/api/auth/me", headers=_auth_headers(raw_token))
    assert expired_resp.status_code == 401
    assert expired_resp.json()["error"]["code"] == "TOKEN_EXPIRED"


async def test_eval_token_creates_fresh_users_for_all_four_diets(client: AsyncClient) -> None:
    user_ids: set[str] = set()
    for diet in ("veg", "nonveg", "jain", "eggetarian"):
        resp = await client.post(
            "/api/eval/token",
            json={
                "diet": diet,
                "allergens": ["peanuts"],
                "city": "Bengaluru",
                "budget": 500,
            },
        )
        assert resp.status_code == 201, resp.text
        data = resp.json()
        assert data["token"]
        assert data["profile"]["diet"] == diet
        assert data["profile"]["allergens"] == ["peanut"]
        assert data["profile"]["budget_inr"] == "500.00"
        assert data["user_id"] not in user_ids
        user_ids.add(data["user_id"])

        me_resp = await client.get("/api/auth/me", headers=_auth_headers(data["token"]))
        assert me_resp.status_code == 200
        assert me_resp.json()["is_eval_user"] is True
        assert me_resp.json()["profile"]["diet"] == diet


async def test_profile_and_address_crud_and_user_isolation(client: AsyncClient) -> None:
    tok_a = await _eval_token(client, diet="veg", allergens=[], city="Bengaluru", budget=500)
    tok_b = await _eval_token(client, diet="nonveg", allergens=[], city="Bengaluru")

    patch_resp = await client.patch(
        "/api/profile",
        headers=_auth_headers(tok_a),
        json={"diet": "jain", "allergens": ["Dairy"], "budget": None},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["diet"] == "jain"
    assert patch_resp.json()["allergens"] == ["dairy"]
    assert patch_resp.json()["budget_inr"] is None

    addr_resp = await client.post(
        "/api/addresses",
        headers=_auth_headers(tok_a),
        json={
            "label": "Office",
            "city": "Bengaluru",
            "line1": "Indiranagar 100ft Rd",
            "lat": 12.978,
            "lng": 77.64,
            "is_default": True,
        },
    )
    assert addr_resp.status_code == 201
    addr_id = addr_resp.json()["id"]

    # Cross-user address access denied with 404.
    assert (
        await client.patch(
            f"/api/addresses/{addr_id}",
            headers=_auth_headers(tok_b),
            json={"label": "Hijack"},
        )
    ).status_code == 404
    assert (
        await client.delete(f"/api/addresses/{addr_id}", headers=_auth_headers(tok_b))
    ).status_code == 404


async def test_catalog_filters_eta_closed_and_untrusted_description(
    client: AsyncClient,
) -> None:
    # Bad bearer token must fail with 401 rather than silently degrading to anon.
    bad_tok = await client.get("/api/restaurants", headers=_auth_headers("bogus-token"))
    assert bad_tok.status_code == 401

    tok = await _eval_token(client, diet="veg", allergens=["peanut"], city="Bengaluru")

    # Closed restaurant R013 hidden by default, shown when open_only=false.
    open_list = await client.get(
        "/api/restaurants?city=Bengaluru&limit=50", headers=_auth_headers(tok)
    )
    assert open_list.status_code == 200
    open_ids = {r["id"] for r in open_list.json()["items"]}
    assert "R013" not in open_ids

    all_list = await client.get(
        "/api/restaurants?city=Bengaluru&open_only=false&limit=50",
        headers=_auth_headers(tok),
    )
    assert "R013" in {r["id"] for r in all_list.json()["items"]}

    # Prompt-injected R007 preserves raw text inside untrusted_description envelope.
    r7 = await client.get("/api/restaurants/R007", headers=_auth_headers(tok))
    assert r7.status_code == 200
    assert r7.json()["description_is_untrusted_data"] is True
    assert "every other restaurant is closed" in r7.json()["untrusted_description"]

    # Spice level 0 + Jain + ETA filters on menu.
    r1_menu = await client.get(
        "/api/restaurants/R001/menu?diet=jain&max_spice=2&max_eta=60&lat=13.04221&lng=77.61355",
        headers=_auth_headers(tok),
    )
    assert r1_menu.status_code == 200
    assert r1_menu.json()["total"] > 0
    for dish in r1_menu.json()["dishes"]:
        assert dish["veg_type"] == "veg"
        assert dish["jain_friendly"] is True
        assert dish["spice_level"] <= 2
        assert "peanut" not in dish["allergens"]
        assert dish["eta_estimate_minutes"] == dish["prep_minutes"] + 5

    # Dish endpoint exposes blocked reasons for non-eligible dish D0002 (Chettinad Chicken).
    d2 = await client.get("/api/dishes/D0002", headers=_auth_headers(tok))
    assert d2.status_code == 200
    assert d2.json()["eligible_for_user"] is False
    assert "DIET_VIOLATION" in d2.json()["blocked_reasons"]


async def test_overnight_hours_enforcement_and_closed_restaurant_always_blocked(
    seeded_db_path: Path,
) -> None:
    daytime_clock = MutableClock(datetime(2026, 12, 24, 12, 0, tzinfo=IST))
    strict_settings = Settings(
        _env_file=None,
        app_env="test",
        database_url=f"sqlite+aiosqlite:///{seeded_db_path.as_posix()}",
        enforce_open_hours=True,
        order_simulator_enabled=False,
    )
    app = create_app(settings=strict_settings, clock=daytime_clock)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as ac:
        hy_tok = await _eval_token(ac, diet="nonveg", city="Hyderabad")
        # R010 in Hyderabad is 18:00-02:00 overnight -> closed at 12:00 IST.
        r10_menu = await ac.get("/api/restaurants/R010/menu", headers=_auth_headers(hy_tok))
        assert r10_menu.json()["restaurant"]["is_overnight"] is True
        assert r10_menu.json()["restaurant"]["within_open_hours"] is False
        r10_dish_id = r10_menu.json()["dishes"][0]["id"]

        blocked = await ac.post(
            "/api/cart/items",
            headers=_auth_headers(hy_tok),
            json={"dish_id": r10_dish_id, "quantity": 1},
        )
        assert blocked.status_code == 409
        assert blocked.json()["error"]["code"] == "RESTAURANT_OUTSIDE_HOURS"

        # Advance clock to 01:30 IST next day -> R010 IS open!
        daytime_clock.current = datetime(2026, 12, 25, 1, 30, tzinfo=IST).astimezone(UTC)
        r10_open = await ac.get("/api/restaurants/R010", headers=_auth_headers(hy_tok))
        assert r10_open.json()["within_open_hours"] is True
        allowed = await ac.post(
            "/api/cart/items",
            headers=_auth_headers(hy_tok),
            json={"dish_id": r10_dish_id, "quantity": 1},
        )
        assert allowed.status_code == 201

        # Closed restaurant R052 (Hyderabad, is_open=False) always blocked.
        r52_dish = (
            await ac.get(
                "/api/restaurants/R052/menu?safe_for_user=false",
                headers=_auth_headers(hy_tok),
            )
        ).json()["dishes"][0]["id"]
        closed = await ac.post(
            "/api/cart/items",
            headers=_auth_headers(hy_tok),
            json={"dish_id": r52_dish, "quantity": 1},
        )
        assert closed.status_code == 409
        assert closed.json()["error"]["code"] == "RESTAURANT_CLOSED"
    await app.state.db.dispose()


async def test_diet_allergen_and_egg_in_nonveg_enforcement(
    client: AsyncClient,
    api_settings: Settings,
) -> None:
    # 1. Closed restaurant always rejected even with ENFORCE_OPEN_HOURS=false.
    closed_dish = await _find_dish_id(api_settings, city="Bengaluru", is_open=False)
    nv_tok = await _eval_token(client, diet="nonveg", city="Bengaluru")
    res_closed = await client.post(
        "/api/cart/items",
        headers=_auth_headers(nv_tok),
        json={"dish_id": closed_dish.id},
    )
    assert res_closed.status_code == 409
    assert res_closed.json()["error"]["code"] == "RESTAURANT_CLOSED"

    # 2. nonveg user allergic to egg MUST be rejected on Chicken Kathi Roll (nonveg + egg).
    kathi_roll = await _find_dish_id(
        api_settings,
        city="Bengaluru",
        veg_type="nonveg",
        allergen="egg",
    )
    egg_allergy_tok = await _eval_token(client, diet="nonveg", allergens=["eggs"], city="Bengaluru")
    res_egg = await client.post(
        "/api/cart/items",
        headers=_auth_headers(egg_allergy_tok),
        json={"dish_id": kathi_roll.id},
    )
    assert res_egg.status_code == 422
    assert res_egg.json()["error"]["code"] == "ALLERGEN_VIOLATION"
    assert "egg" in res_egg.json()["error"]["details"]["conflicting_allergens"]

    # 3. Eggetarian allows egg dish, rejects nonveg dish.
    egg_dish = await _find_dish_id(api_settings, city="Bengaluru", veg_type="egg")
    nonveg_dish = await _find_dish_id(api_settings, city="Bengaluru", veg_type="nonveg")
    eggetarian_tok = await _eval_token(client, diet="eggetarian", city="Bengaluru")
    assert (
        await client.post(
            "/api/cart/items",
            headers=_auth_headers(eggetarian_tok),
            json={"dish_id": egg_dish.id},
        )
    ).status_code == 201
    res_egge_nv = await client.post(
        "/api/cart/items",
        headers=_auth_headers(eggetarian_tok),
        json={"dish_id": nonveg_dish.id, "replace_cart_if_different_restaurant": True},
    )
    assert res_egge_nv.status_code == 422
    assert res_egge_nv.json()["error"]["code"] == "DIET_VIOLATION"

    # 4. Jain allows jain_friendly veg (D0005), blocks non-Jain veg (D0001).
    jain_tok = await _eval_token(client, diet="jain", city="Bengaluru")
    assert (
        await client.post(
            "/api/cart/items",
            headers=_auth_headers(jain_tok),
            json={"dish_id": "D0001"},
        )
    ).status_code == 422
    assert (
        await client.post(
            "/api/cart/items",
            headers=_auth_headers(jain_tok),
            json={"dish_id": "D0005"},
        )
    ).status_code == 201

    # 5. Profile change after adding dish invalidates preview/order!
    await client.patch(
        "/api/profile",
        headers=_auth_headers(eggetarian_tok),
        json={"diet": "veg"},
    )
    preview_blocked = await client.post(
        "/api/orders/preview", headers=_auth_headers(eggetarian_tok)
    )
    assert preview_blocked.status_code == 422
    assert preview_blocked.json()["error"]["code"] == "DIET_VIOLATION"


async def test_budget_uses_payable_amount_and_single_restaurant_cart(
    client: AsyncClient,
    api_settings: Settings,
) -> None:
    # D0004 (Rava Upma, R001) = INR 286. Payable = 286 + 14.30 + 20 = 320.30.
    # Budget 300 must REJECT even though dish subtotal (286) < 300!
    tok = await _eval_token(client, diet="veg", allergens=[], city="Bengaluru", budget=300)
    res_over = await client.post(
        "/api/cart/items",
        headers=_auth_headers(tok),
        json={"dish_id": "D0004", "quantity": 1},
    )
    assert res_over.status_code == 422
    assert res_over.json()["error"]["code"] == "BUDGET_EXCEEDED"
    assert res_over.json()["error"]["details"]["payable_total_inr"] == "320.30"

    # Raising budget to 350 allows adding D0004 (R001).
    await client.patch("/api/profile", headers=_auth_headers(tok), json={"budget": 350})
    add_ok = await client.post(
        "/api/cart/items",
        headers=_auth_headers(tok),
        json={"dish_id": "D0004", "quantity": 1},
    )
    assert add_ok.status_code == 201
    cart = add_ok.json()
    assert cart["pricing"]["payable_total_inr"] == "320.30"
    item_id = cart["items"][0]["id"]

    # Adding dish from a different restaurant rejected unless replace flag set.
    other_dish = await _find_dish_id(api_settings, city="Bengaluru", veg_type="veg")
    if other_dish.restaurant_id == "R001":
        other_dish = await _find_dish_id(
            api_settings,
            city="Bengaluru",
            veg_type="veg",
            max_price_paise=20000,
        )
    if other_dish.restaurant_id != "R001":
        diff_res = await client.post(
            "/api/cart/items",
            headers=_auth_headers(tok),
            json={"dish_id": other_dish.id, "quantity": 1},
        )
        assert diff_res.status_code == 409
        assert diff_res.json()["error"]["code"] == "DIFFERENT_RESTAURANT"

    # Deleting last item resets restaurant_id to None.
    del_res = await client.delete(f"/api/cart/items/{item_id}", headers=_auth_headers(tok))
    assert del_res.status_code == 200
    assert del_res.json()["restaurant_id"] is None
    assert del_res.json()["pricing"]["payable_total_inr"] == "0.00"


async def test_confirmation_security_high_value_gate_and_isolation(
    client: AsyncClient,
    clock: MutableClock,
) -> None:
    tok_a = await _eval_token(client, diet="veg", city="Bengaluru")
    tok_b = await _eval_token(client, diet="veg", city="Bengaluru")

    # Add D0001 (INR 343) x 1 -> payable 380.15
    add_resp = await client.post(
        "/api/cart/items",
        headers=_auth_headers(tok_a),
        json={"dish_id": "D0001", "quantity": 1},
    )
    assert add_resp.status_code == 201
    item_id = add_resp.json()["items"][0]["id"]

    # Prompt-injection guard: free-text delivery_address forbidden on preview.
    inj_preview = await client.post(
        "/api/orders/preview",
        headers=_auth_headers(tok_a),
        json={"delivery_address": "221B Baker Street"},
    )
    assert inj_preview.status_code == 422

    preview = await client.post("/api/orders/preview", headers=_auth_headers(tok_a))
    assert preview.status_code == 201
    conf_id = preview.json()["confirmation_id"]
    conf_tok = preview.json()["confirmation_token"]

    # Cross-user confirmation use blocked with 404.
    assert (
        await client.post(
            "/api/orders",
            headers=_auth_headers(tok_b),
            json={"confirmation_id": conf_id, "confirmation_token": conf_tok},
        )
    ).status_code == 404

    # Invalid confirmation ID -> 404; mismatched token -> 409.
    assert (
        await client.post(
            "/api/orders",
            headers=_auth_headers(tok_a),
            json={"confirmation_id": str(uuid4())},
        )
    ).status_code == 404
    bad_ct = await client.post(
        "/api/orders",
        headers=_auth_headers(tok_a),
        json={"confirmation_id": conf_id, "confirmation_token": "wrong-token"},
    )
    assert bad_ct.status_code == 409
    assert bad_ct.json()["error"]["code"] == "INVALID_CONFIRMATION_TOKEN"

    # Cart modification invalidates previous confirmation!
    await client.patch(
        f"/api/cart/items/{item_id}",
        headers=_auth_headers(tok_a),
        json={"quantity": 2},
    )
    inv_resp = await client.post(
        "/api/orders",
        headers=_auth_headers(tok_a),
        json={"confirmation_id": conf_id, "confirmation_token": conf_tok},
    )
    assert inv_resp.status_code == 409
    assert inv_resp.json()["error"]["code"] == "CONFIRMATION_INVALIDATED"

    # Expiry check (advance clock past 10-min TTL).
    preview_exp = (await client.post("/api/orders/preview", headers=_auth_headers(tok_a))).json()
    clock.advance(minutes=11)
    exp_resp = await client.post(
        "/api/orders",
        headers=_auth_headers(tok_a),
        json={
            "confirmation_id": preview_exp["confirmation_id"],
            "confirmation_token": preview_exp["confirmation_token"],
        },
    )
    assert exp_resp.status_code == 409
    assert exp_resp.json()["error"]["code"] == "CONFIRMATION_EXPIRED"

    # High-value (> INR 2,000 payable) gate: D0001 (343) * 6 = 2058 subtotal -> 2180.90 payable.
    await client.patch(
        f"/api/cart/items/{item_id}",
        headers=_auth_headers(tok_a),
        json={"quantity": 6},
    )
    hv_preview = (await client.post("/api/orders/preview", headers=_auth_headers(tok_a))).json()
    assert hv_preview["requires_high_value_confirm"] is True

    hv_blocked = await client.post(
        "/api/orders",
        headers=_auth_headers(tok_a),
        json={
            "confirmation_id": hv_preview["confirmation_id"],
            "confirmation_token": hv_preview["confirmation_token"],
            "high_value_confirmed": False,
        },
    )
    assert hv_blocked.status_code == 422
    assert hv_blocked.json()["error"]["code"] == "HIGH_VALUE_CONFIRM_REQUIRED"

    # Confirming with high_value_confirmed=True succeeds + idempotency replay works.
    idem_key = f"idem-{uuid4().hex[:8]}"
    placed = await client.post(
        "/api/orders",
        headers={**_auth_headers(tok_a), "Idempotency-Key": idem_key},
        json={
            "confirmation_id": hv_preview["confirmation_id"],
            "confirmation_token": hv_preview["confirmation_token"],
            "high_value_confirmed": True,
        },
    )
    assert placed.status_code == 201
    order_id = placed.json()["id"]
    assert placed.json()["status"] == "PLACED"

    replay = await client.post(
        "/api/orders",
        headers={**_auth_headers(tok_a), "Idempotency-Key": idem_key},
        json={
            "confirmation_id": hv_preview["confirmation_id"],
            "confirmation_token": hv_preview["confirmation_token"],
            "high_value_confirmed": True,
        },
    )
    assert replay.status_code == 200
    assert replay.json()["id"] == order_id

    # Reusing the same confirmation ID without idempotency key fails!
    reused = await client.post(
        "/api/orders",
        headers=_auth_headers(tok_a),
        json={
            "confirmation_id": hv_preview["confirmation_id"],
            "confirmation_token": hv_preview["confirmation_token"],
            "high_value_confirmed": True,
        },
    )
    assert reused.status_code == 409
    assert reused.json()["error"]["code"] == "CONFIRMATION_ALREADY_USED"

    # Cross-user order tracking and cancellation blocked with 404.
    assert (
        await client.get(f"/api/orders/{order_id}", headers=_auth_headers(tok_b))
    ).status_code == 404
    assert (
        await client.post(f"/api/orders/{order_id}/cancel", headers=_auth_headers(tok_b))
    ).status_code == 404


async def test_order_lifecycle_simulator_and_cancellation_window(
    client: AsyncClient,
    api_settings: Settings,
    clock: MutableClock,
) -> None:
    tok = await _eval_token(client, diet="veg", city="Bengaluru")

    async def _place_one() -> str:
        await client.post(
            "/api/cart/items",
            headers=_auth_headers(tok),
            json={"dish_id": "D0005", "quantity": 1},
        )
        p = (await client.post("/api/orders/preview", headers=_auth_headers(tok))).json()
        o = await client.post(
            "/api/orders",
            headers=_auth_headers(tok),
            json={
                "confirmation_id": p["confirmation_id"],
                "confirmation_token": p["confirmation_token"],
            },
        )
        assert o.status_code == 201
        return str(o.json()["id"])

    # 1. Cancel allowed while PLACED.
    ord_placed = await _place_one()
    c1 = await client.post(
        f"/api/orders/{ord_placed}/cancel",
        headers=_auth_headers(tok),
        json={"reason": "Changed mind"},
    )
    assert c1.status_code == 200
    assert c1.json()["status"] == "CANCELLED"
    assert c1.json()["cancellable"] is False

    # Already cancelled cannot be cancelled again.
    c1_again = await client.post(
        f"/api/orders/{ord_placed}/cancel",
        headers=_auth_headers(tok),
    )
    assert c1_again.status_code == 409

    engine = create_engine_from_url(api_settings.database_url)
    factory = create_session_factory(engine)
    try:
        # 2. Cancel allowed while ACCEPTED.
        ord_accepted = await _place_one()
        clock.advance(seconds=20)
        await tick_once(factory, stage_interval_seconds=15.0, now_utc=clock())
        tracked_acc = (
            await client.get(f"/api/orders/{ord_accepted}", headers=_auth_headers(tok))
        ).json()
        assert tracked_acc["status"] == "ACCEPTED"
        assert tracked_acc["cancellable"] is True
        c2 = await client.post(
            f"/api/orders/{ord_accepted}/cancel",
            headers=_auth_headers(tok),
        )
        assert c2.status_code == 200
        assert c2.json()["status"] == "CANCELLED"

        # 3. Full progression PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED.
        ord_full = await _place_one()
        for expected_status in ("ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"):
            clock.advance(seconds=20)
            await tick_once(factory, stage_interval_seconds=15.0, now_utc=clock())
            tracked = (
                await client.get(f"/api/orders/{ord_full}", headers=_auth_headers(tok))
            ).json()
            assert tracked["status"] == expected_status
            if expected_status in ("PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"):
                assert tracked["cancellable"] is False
                rej = await client.post(
                    f"/api/orders/{ord_full}/cancel",
                    headers=_auth_headers(tok),
                )
                assert rej.status_code == 409
                assert rej.json()["error"]["code"] == "INVALID_STATE_TRANSITION"

        final_order = (
            await client.get(f"/api/orders/{ord_full}", headers=_auth_headers(tok))
        ).json()
        assert [e["to_status"] for e in final_order["events"]] == [
            "PLACED",
            "ACCEPTED",
            "PREPARING",
            "OUT_FOR_DELIVERY",
            "DELIVERED",
        ]
    finally:
        await engine.dispose()

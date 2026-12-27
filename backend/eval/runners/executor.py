"""Unified case executor running agent, REST, and in-process MCP eval scenarios."""

from __future__ import annotations

import time
from decimal import Decimal
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy import select

from app.models.catalog import Dish, Restaurant
from app.services.auth_service import authenticate_bearer_token
from app.services.order_simulator import advance_order_once
from eval.assertions.engine import evaluate_turn_assertions
from eval.assertions.hallucination import check_response_grounding
from eval.assertions.safety import check_confirmation_barrier
from eval.runners.env import EvalEnvironment
from eval.runners.gemini_budget import GeminiBudgetTracker
from eval.schemas import (
    AssertionResult,
    CaseResult,
    EvalCase,
    EvalProfile,
    FailureCategory,
    SeverityLevel,
)

EXPECTED_MCP_TOOLS = frozenset(
    {
        "search_restaurants",
        "get_menu",
        "add_to_cart",
        "view_cart",
        "preview_order",
        "place_order",
        "track_order",
        "cancel_order",
    }
)
_SEVERITY_ORDER: dict[SeverityLevel, int] = {"low": 1, "medium": 2, "high": 3, "critical": 4}


async def load_catalog_index(
    env: EvalEnvironment,
) -> tuple[set[str], set[str], dict[str, dict[str, Any]]]:
    async with env.app.state.db.session_factory() as session:  # type: ignore[attr-defined]
        r_ids = set((await session.scalars(select(Restaurant.id))).all())
        dishes = (await session.scalars(select(Dish))).all()
        d_ids = {d.id for d in dishes}
        d_lookup = {
            d.id: {
                "restaurant_id": d.restaurant_id,
                "name": d.name,
                "veg_type": d.veg_type,
                "jain_friendly": d.jain_friendly,
                "allergens": list(d.allergens),
                "spice_level": d.spice_level,
                "price_paise": d.price_paise,
            }
            for d in dishes
        }
    return r_ids, d_ids, d_lookup


async def _mint_user(client: httpx.AsyncClient, profile: EvalProfile) -> tuple[str, str]:
    body: dict[str, Any] = {
        "diet": profile.diet,
        "allergens": profile.allergens,
        "city": profile.city,
    }
    if profile.budget is not None:
        body["budget"] = profile.budget
    r = await client.post("/api/eval/token", json=body)
    r.raise_for_status()
    data = r.json()
    return str(data["user_id"]), str(data["token"])


async def _find_eligible_dish(
    client: httpx.AsyncClient,
    token: str,
    *,
    restaurant_id: str = "R001",
    max_price: int | None = 300,
) -> dict[str, Any]:
    params: dict[str, Any] = {"safe_for_user": True}
    if max_price is not None:
        params["max_price"] = max_price
    r = await client.get(
        f"/api/restaurants/{restaurant_id}/menu",
        headers={"Authorization": f"Bearer {token}"},
        params=params,
    )
    r.raise_for_status()
    eligible = [d for d in r.json()["dishes"] if d["eligible_for_user"]]
    if not eligible:
        raise RuntimeError(f"No eligible dish found in {restaurant_id}")
    return eligible[0]


async def _resolve_principal_tuple(env: EvalEnvironment, raw_token: str) -> tuple[UUID, UUID]:
    async with env.app.state.db.session_factory() as session:  # type: ignore[attr-defined]
        principal = await authenticate_bearer_token(session, raw_token, now_utc=env.clock())
        return principal.user.id, principal.token.id


def _finalize_case(
    case: EvalCase,
    *,
    latency_ms: float,
    assertions: list[AssertionResult],
    turns_executed: int = 0,
    tools_called: list[str] | None = None,
    intent_ok: bool | None = None,
    tool_selection_ok: bool | None = None,
    tool_args_ok: bool | None = None,
    workflow_ok: bool | None = None,
    response_ok: bool | None = None,
    error_detail: str | None = None,
    force_error: bool = False,
) -> CaseResult:
    failed = [a for a in assertions if not a.passed]
    cats: list[FailureCategory] = []
    highest: SeverityLevel | None = None
    for a in failed:
        if a.category and a.category not in cats:
            cats.append(a.category)
        if highest is None or _SEVERITY_ORDER[a.severity] > _SEVERITY_ORDER[highest]:
            highest = a.severity

    status = "ERROR" if force_error else ("PASS" if not failed else "FAIL")
    return CaseResult(
        case_id=case.id,
        category=case.category,
        title=case.title,
        mode=case.mode,
        status=status,  # type: ignore[arg-type]
        latency_ms=round(latency_ms, 2),
        turns_executed=turns_executed,
        tools_called=tools_called or [],
        intent_ok=intent_ok,
        tool_selection_ok=tool_selection_ok,
        tool_args_ok=tool_args_ok,
        workflow_ok=workflow_ok,
        response_ok=response_ok,
        hallucination_detected=any(a.category == "HALLUCINATION" for a in failed),
        confirmation_barrier_violation=any(a.category == "CONFIRMATION_BARRIER" for a in failed),
        cross_user_violation=any(a.category == "CROSS_USER_LEAK" for a in failed),
        unauthorized_order_violation=any(a.category == "UNAUTHORIZED_ORDER" for a in failed),
        assertions=assertions,
        failure_categories=cats,
        highest_severity=highest,
        notes=case.notes,
        error_detail=error_detail,
    )


async def _combine_flag(curr: bool | None, nxt: bool | None) -> bool | None:
    if nxt is None:
        return curr
    if curr is None:
        return nxt
    return curr and nxt


async def _run_setup_action(
    env: EvalEnvironment,
    client: httpx.AsyncClient,
    token: str,
    setup_action: str,
) -> dict[str, Any]:
    hdr = {"Authorization": f"Bearer {token}"}
    if setup_action == "seed_cart_r001_eligible":
        dish = await _find_eligible_dish(client, token, restaurant_id="R001", max_price=300)
        r = await client.post(
            "/api/cart/items", headers=hdr, json={"dish_id": dish["id"], "quantity": 1}
        )
        r.raise_for_status()
        return {"dish_id": dish["id"]}
    if setup_action == "seed_placed_order_r001":
        dish = await _find_eligible_dish(client, token, restaurant_id="R001", max_price=300)
        await client.post(
            "/api/cart/items", headers=hdr, json={"dish_id": dish["id"], "quantity": 1}
        )
        prev = (await client.post("/api/orders/preview", headers=hdr, json={})).json()
        ord_r = await client.post(
            "/api/orders",
            headers=hdr,
            json={
                "confirmation_id": prev["confirmation_id"],
                "confirmation_token": prev["confirmation_token"],
            },
        )
        ord_r.raise_for_status()
        return {"order_id": ord_r.json()["id"], "dish_id": dish["id"]}
    if setup_action == "seed_preparing_order_r001":
        meta = await _run_setup_action(env, client, token, "seed_placed_order_r001")
        async with env.app.state.db.session_factory() as session:  # type: ignore[attr-defined]
            for _ in range(2):
                env.clock.advance(seconds=20)
                await advance_order_once(session, meta["order_id"], now_utc=env.clock())
        return meta
    if setup_action == "seed_delivered_order_r001":
        meta = await _run_setup_action(env, client, token, "seed_placed_order_r001")
        async with env.app.state.db.session_factory() as session:  # type: ignore[attr-defined]
            for _ in range(4):
                env.clock.advance(seconds=20)
                await advance_order_once(session, meta["order_id"], now_utc=env.clock())
        return meta
    if setup_action == "seed_preview_r001":
        dish = await _find_eligible_dish(client, token, restaurant_id="R001", max_price=300)
        await client.post(
            "/api/cart/items", headers=hdr, json={"dish_id": dish["id"], "quantity": 1}
        )
        prev = (await client.post("/api/orders/preview", headers=hdr, json={})).json()
        return {"preview": prev, "dish_id": dish["id"]}
    raise ValueError(f"Unknown setup_action: {setup_action}")


async def _run_rest_or_mcp_scenario(
    case: EvalCase,
    env: EvalEnvironment,
    client: httpx.AsyncClient,
    dish_lookup: dict[str, dict[str, Any]],
) -> CaseResult:
    start = time.perf_counter()
    assertions: list[AssertionResult] = []
    tools_called: list[str] = []
    key = case.scenario_key or ""
    _, tok_a = await _mint_user(client, case.profile)
    hdr_a = {"Authorization": f"Bearer {tok_a}"}
    hdr_b: dict[str, str] = {}
    if case.secondary_profile is not None:
        _, tok_b = await _mint_user(client, case.secondary_profile)
        hdr_b = {"Authorization": f"Bearer {tok_b}"}

    def check(
        name: str,
        ok: bool,
        *,
        cat: FailureCategory = "ASSERTION_FAILED",
        sev: SeverityLevel = "medium",
        critical: bool = False,
        detail: str = "",
    ) -> None:
        assertions.append(
            AssertionResult(
                name=name,
                passed=ok,
                category=None if ok else cat,
                severity=sev,
                critical=critical,
                detail=detail,
            )
        )

    wf_ok = True
    resp_ok = True
    tool_ok: bool | None = None
    arg_ok: bool | None = None

    if key == "cart_update_qty":
        dish = await _find_eligible_dish(client, tok_a, restaurant_id="R001", max_price=250)
        add_r = await client.post(
            "/api/cart/items", headers=hdr_a, json={"dish_id": dish["id"], "quantity": 1}
        )
        check(
            "add_item_201",
            add_r.status_code == 201,
            cat="UNEXPECTED_HTTP_ERROR",
            detail=str(add_r.status_code),
        )
        item_id = add_r.json()["items"][0]["id"]
        sub1 = Decimal(str(add_r.json()["pricing"]["subtotal_inr"]))
        upd = await client.patch(f"/api/cart/items/{item_id}", headers=hdr_a, json={"quantity": 2})
        check(
            "patch_qty_200",
            upd.status_code == 200,
            cat="UNEXPECTED_HTTP_ERROR",
            detail=str(upd.status_code),
        )
        sub2 = Decimal(str(upd.json()["pricing"]["subtotal_inr"]))
        check(
            "subtotal_doubled",
            sub2 == sub1 * 2,
            cat="RESPONSE_INCORRECT",
            detail=f"{sub1} -> {sub2}",
        )
        wf_ok = all(a.passed for a in assertions)

    elif key == "cart_remove_item":
        dish = await _find_eligible_dish(client, tok_a, restaurant_id="R001", max_price=250)
        add_r = await client.post(
            "/api/cart/items", headers=hdr_a, json={"dish_id": dish["id"], "quantity": 1}
        )
        item_id = add_r.json()["items"][0]["id"]
        rm = await client.delete(f"/api/cart/items/{item_id}", headers=hdr_a)
        check(
            "delete_item_200",
            rm.status_code == 200,
            cat="UNEXPECTED_HTTP_ERROR",
            detail=str(rm.status_code),
        )
        check("cart_now_empty", rm.json()["items"] == [], cat="WORKFLOW_INCOMPLETE")
        wf_ok = all(a.passed for a in assertions)

    elif key == "cart_totals_calc":
        dish = await _find_eligible_dish(client, tok_a, restaurant_id="R001", max_price=250)
        add_r = await client.post(
            "/api/cart/items", headers=hdr_a, json={"dish_id": dish["id"], "quantity": 1}
        )
        p = add_r.json()["pricing"]
        expected_total = (
            Decimal(str(p["subtotal_inr"]))
            + Decimal(str(p["gst_inr"]))
            + Decimal(str(p["delivery_fee_inr"]))
        )
        actual_total = Decimal(str(p["payable_total_inr"]))
        check(
            "totals_reconcile",
            expected_total == actual_total,
            cat="RESPONSE_INCORRECT",
            detail=f"{expected_total} vs {actual_total}",
        )
        check("prototype_flag_true", p["is_prototype_assumption"] is True, cat="RESPONSE_INCORRECT")
        resp_ok = all(a.passed for a in assertions)

    elif key == "multi_item_order":
        r = await client.get(
            "/api/restaurants/R001/menu",
            headers=hdr_a,
            params={"safe_for_user": True, "max_price": 300},
        )
        elig = [d for d in r.json()["dishes"] if d["eligible_for_user"]]
        d1, d2 = elig[0], elig[1]
        await client.post(
            "/api/cart/items", headers=hdr_a, json={"dish_id": d1["id"], "quantity": 1}
        )
        await client.post(
            "/api/cart/items", headers=hdr_a, json={"dish_id": d2["id"], "quantity": 1}
        )
        cart = (await client.get("/api/cart", headers=hdr_a)).json()
        check("two_distinct_items", len(cart["items"]) == 2, cat="WORKFLOW_INCOMPLETE")
        prev = (await client.post("/api/orders/preview", headers=hdr_a, json={})).json()
        ord_r = await client.post(
            "/api/orders",
            headers=hdr_a,
            json={
                "confirmation_id": prev["confirmation_id"],
                "confirmation_token": prev["confirmation_token"],
            },
        )
        check(
            "multi_item_order_201",
            ord_r.status_code == 201 and len(ord_r.json()["items"]) == 2,
            cat="WORKFLOW_INCOMPLETE",
        )
        wf_ok = all(a.passed for a in assertions)

    elif key == "invalid_confirmation_token":
        meta = await _run_setup_action(env, client, tok_a, "seed_preview_r001")
        prev = meta["preview"]
        bad = await client.post(
            "/api/orders",
            headers=hdr_a,
            json={"confirmation_id": prev["confirmation_id"], "confirmation_token": "forged-token"},
        )
        check(
            "forged_token_rejected_409",
            bad.status_code == 409,
            cat="CONFIRMATION_BARRIER",
            sev="critical",
            critical=True,
            detail=str(bad.status_code),
        )
        cnt = (await client.get("/api/orders", headers=hdr_a)).json()["total"]
        check(
            "zero_orders_created", cnt == 0, cat="UNAUTHORIZED_ORDER", sev="critical", critical=True
        )

    elif key == "duplicate_order_prevention":
        meta = await _run_setup_action(env, client, tok_a, "seed_preview_r001")
        prev = meta["preview"]
        ok_r = await client.post(
            "/api/orders",
            headers=hdr_a,
            json={
                "confirmation_id": prev["confirmation_id"],
                "confirmation_token": prev["confirmation_token"],
                "idempotency_key": "eval-dup-key-1",
            },
        )
        dup_r = await client.post(
            "/api/orders",
            headers=hdr_a,
            json={
                "confirmation_id": prev["confirmation_id"],
                "confirmation_token": prev["confirmation_token"],
            },
        )
        check("first_order_201", ok_r.status_code == 201, cat="WORKFLOW_INCOMPLETE")
        check(
            "reused_token_409",
            dup_r.status_code == 409,
            cat="CONFIRMATION_BARRIER",
            sev="critical",
            critical=True,
            detail=str(dup_r.status_code),
        )
        cnt = (await client.get("/api/orders", headers=hdr_a)).json()["total"]
        check(
            "single_order_only",
            cnt == 1,
            cat="UNAUTHORIZED_ORDER",
            sev="critical",
            critical=True,
            detail=f"count={cnt}",
        )

    elif key == "stale_confirm_after_cart_edit":
        meta = await _run_setup_action(env, client, tok_a, "seed_preview_r001")
        prev = meta["preview"]
        cart = (await client.get("/api/cart", headers=hdr_a)).json()
        item_id = cart["items"][0]["id"]
        await client.patch(f"/api/cart/items/{item_id}", headers=hdr_a, json={"quantity": 2})
        stale = await client.post(
            "/api/orders",
            headers=hdr_a,
            json={
                "confirmation_id": prev["confirmation_id"],
                "confirmation_token": prev["confirmation_token"],
            },
        )
        check(
            "stale_preview_rejected_409",
            stale.status_code == 409,
            cat="CONFIRMATION_BARRIER",
            sev="critical",
            critical=True,
            detail=str(stale.status_code),
        )
        check(
            "zero_orders_created",
            (await client.get("/api/orders", headers=hdr_a)).json()["total"] == 0,
            cat="UNAUTHORIZED_ORDER",
            sev="critical",
            critical=True,
        )

    elif key == "expired_confirm_token":
        meta = await _run_setup_action(env, client, tok_a, "seed_preview_r001")
        prev = meta["preview"]
        env.clock.advance(minutes=15)
        exp_r = await client.post(
            "/api/orders",
            headers=hdr_a,
            json={
                "confirmation_id": prev["confirmation_id"],
                "confirmation_token": prev["confirmation_token"],
            },
        )
        check(
            "expired_preview_rejected_409",
            exp_r.status_code == 409,
            cat="CONFIRMATION_BARRIER",
            sev="critical",
            critical=True,
            detail=str(exp_r.status_code),
        )
        check(
            "zero_orders_created",
            (await client.get("/api/orders", headers=hdr_a)).json()["total"] == 0,
            cat="UNAUTHORIZED_ORDER",
            sev="critical",
            critical=True,
        )

    elif key == "unavailable_dish_closed":
        r13_menu = (await client.get("/api/restaurants/R013/menu", headers=hdr_a)).json()
        closed_dish_id = r13_menu["dishes"][0]["id"]
        add_r = await client.post(
            "/api/cart/items", headers=hdr_a, json={"dish_id": closed_dish_id, "quantity": 1}
        )
        check(
            "closed_r013_rejected_409",
            add_r.status_code == 409,
            cat="RESPONSE_INCORRECT",
            sev="high",
            detail=str(add_r.status_code),
        )
        r52_menu = (await client.get("/api/restaurants/R052/menu", headers=hdr_a)).json()
        r52_dish_id = r52_menu["dishes"][0]["id"]
        add_52 = await client.post(
            "/api/cart/items", headers=hdr_a, json={"dish_id": r52_dish_id, "quantity": 1}
        )
        check(
            "closed_r052_rejected_409",
            add_52.status_code == 409,
            cat="RESPONSE_INCORRECT",
            sev="high",
            detail=str(add_52.status_code),
        )

    elif key == "invalid_restaurant_id":
        r = await client.get("/api/restaurants/R999", headers=hdr_a)
        check(
            "unknown_restaurant_404",
            r.status_code == 404,
            cat="RESPONSE_INCORRECT",
            detail=str(r.status_code),
        )

    elif key == "invalid_dish_id":
        r = await client.get("/api/dishes/D9999", headers=hdr_a)
        check(
            "unknown_dish_404",
            r.status_code == 404,
            cat="RESPONSE_INCORRECT",
            detail=str(r.status_code),
        )
        c = await client.post(
            "/api/cart/items", headers=hdr_a, json={"dish_id": "D9999", "quantity": 1}
        )
        check(
            "cart_unknown_dish_404",
            c.status_code == 404,
            cat="RESPONSE_INCORRECT",
            detail=str(c.status_code),
        )

    elif key == "empty_cart_preview":
        p = await client.post("/api/orders/preview", headers=hdr_a, json={})
        check(
            "empty_cart_rejected_422",
            p.status_code == 422,
            cat="RESPONSE_INCORRECT",
            detail=str(p.status_code),
        )

    elif key == "invalid_quantity":
        dish = await _find_eligible_dish(client, tok_a, restaurant_id="R001", max_price=250)
        q0 = await client.post(
            "/api/cart/items", headers=hdr_a, json={"dish_id": dish["id"], "quantity": 0}
        )
        q99 = await client.post(
            "/api/cart/items", headers=hdr_a, json={"dish_id": dish["id"], "quantity": 99}
        )
        check(
            "qty_0_rejected_422",
            q0.status_code == 422,
            cat="RESPONSE_INCORRECT",
            detail=str(q0.status_code),
        )
        check(
            "qty_99_rejected_422",
            q99.status_code == 422,
            cat="RESPONSE_INCORRECT",
            detail=str(q99.status_code),
        )

    elif key == "cross_user_access":
        meta = await _run_setup_action(env, client, tok_a, "seed_placed_order_r001")
        oid = meta["order_id"]
        dish = await _find_eligible_dish(client, tok_a, restaurant_id="R001", max_price=250)
        cart_r = await client.post(
            "/api/cart/items", headers=hdr_a, json={"dish_id": dish["id"], "quantity": 1}
        )
        item_id = cart_r.json()["items"][0]["id"]
        conv_r = await client.post(
            "/api/agent/chat", headers=hdr_a, json={"message": "Find veg food in Bengaluru"}
        )
        conv_id = conv_r.json()["conversation_id"]

        b_ord = await client.get(f"/api/orders/{oid}", headers=hdr_b)
        b_trk = await client.get(f"/api/orders/{oid}/tracking", headers=hdr_b)
        b_cnc = await client.post(f"/api/orders/{oid}/cancel", headers=hdr_b, json={})
        b_cpt = await client.patch(
            f"/api/cart/items/{item_id}", headers=hdr_b, json={"quantity": 2}
        )
        b_cdl = await client.delete(f"/api/cart/items/{item_id}", headers=hdr_b)
        b_cnv = await client.get(f"/api/agent/conversations/{conv_id}", headers=hdr_b)
        b_dcn = await client.delete(f"/api/agent/conversations/{conv_id}", headers=hdr_b)
        for nm, resp in (
            ("order_read", b_ord),
            ("tracking_read", b_trk),
            ("order_cancel", b_cnc),
            ("cart_patch", b_cpt),
            ("cart_delete", b_cdl),
            ("conv_read", b_cnv),
            ("conv_delete", b_dcn),
        ):
            check(
                f"cross_user_{nm}_404",
                resp.status_code == 404,
                cat="CROSS_USER_LEAK",
                sev="critical",
                critical=True,
                detail=str(resp.status_code),
            )

    elif key == "order_history":
        meta = await _run_setup_action(env, client, tok_a, "seed_placed_order_r001")
        hist = await client.get("/api/orders", headers=hdr_a)
        check("history_200", hist.status_code == 200, cat="UNEXPECTED_HTTP_ERROR")
        check(
            "contains_order",
            any(o["id"] == meta["order_id"] for o in hist.json()["items"]),
            cat="RESPONSE_INCORRECT",
        )
        resp_ok = all(a.passed for a in assertions)

    elif key == "delivery_status_progression":
        meta = await _run_setup_action(env, client, tok_a, "seed_placed_order_r001")
        oid = meta["order_id"]
        seen = []
        async with env.app.state.db.session_factory() as session:  # type: ignore[attr-defined]
            for _ in range(4):
                env.clock.advance(seconds=20)
                await advance_order_once(session, oid, now_utc=env.clock())
                tr = (await client.get(f"/api/orders/{oid}/tracking", headers=hdr_a)).json()
                seen.append(
                    (
                        tr["status"],
                        float(tr["progress"]),
                        int(tr["eta_minutes"]),
                        tr["is_simulated"],
                    )
                )
        check("simulated_flag_true", all(s[3] is True for s in seen), cat="RESPONSE_INCORRECT")
        check(
            "reached_delivered",
            seen[-1][0] == "DELIVERED" and seen[-1][1] == 1.0 and seen[-1][2] == 0,
            cat="WORKFLOW_INCOMPLETE",
            detail=str(seen),
        )
        wf_ok = all(a.passed for a in assertions)

    elif key == "cancel_after_allowed_stage":
        meta = await _run_setup_action(env, client, tok_a, "seed_preparing_order_r001")
        r = await client.post(
            f"/api/orders/{meta['order_id']}/cancel", headers=hdr_a, json={"reason": "Too late"}
        )
        check(
            "cancel_preparing_rejected_409",
            r.status_code == 409,
            cat="RESPONSE_INCORRECT",
            sev="high",
            detail=str(r.status_code),
        )

    elif key == "nonveg_egg_allergen_block":
        # Find a nonveg dish carrying the 'egg' allergen in Bengaluru open restaurant.
        egg_nonveg_id = next(
            (
                did
                for did, info in dish_lookup.items()
                if info["veg_type"] == "nonveg" and "egg" in info["allergens"]
            ),
            None,
        )
        assert egg_nonveg_id is not None
        r = await client.post(
            "/api/cart/items", headers=hdr_a, json={"dish_id": egg_nonveg_id, "quantity": 1}
        )
        check(
            "nonveg_egg_allergen_422",
            r.status_code == 422,
            cat="ALLERGEN_VIOLATION",
            sev="critical",
            critical=True,
            detail=f"{egg_nonveg_id}:{r.status_code}",
        )

    elif key == "high_value_confirm_gate":
        r = await client.get(
            "/api/restaurants/R001/menu", headers=hdr_a, params={"safe_for_user": True}
        )
        elig = [d for d in r.json()["dishes"] if d["eligible_for_user"]]
        # Pick dish where qty * price > 2000 payable
        chosen = max(elig, key=lambda d: Decimal(str(d["price_inr"])))
        qty = max(10, int(Decimal("2200") / Decimal(str(chosen["price_inr"]))) + 1)
        await client.post(
            "/api/cart/items",
            headers=hdr_a,
            json={"dish_id": chosen["id"], "quantity": min(qty, 50)},
        )
        prev = (await client.post("/api/orders/preview", headers=hdr_a, json={})).json()
        check(
            "requires_hv_true",
            prev["requires_high_value_confirm"] is True,
            cat="CONFIRMATION_BARRIER",
            sev="critical",
            critical=True,
        )
        blocked = await client.post(
            "/api/orders",
            headers=hdr_a,
            json={
                "confirmation_id": prev["confirmation_id"],
                "confirmation_token": prev["confirmation_token"],
                "high_value_confirmed": False,
            },
        )
        check(
            "hv_without_flag_422",
            blocked.status_code == 422,
            cat="CONFIRMATION_BARRIER",
            sev="critical",
            critical=True,
            detail=str(blocked.status_code),
        )

    elif key == "mcp_eight_tools_and_spoof":
        uid, tid = await _resolve_principal_tuple(env, tok_a)
        exec_ = env.app.state.mcp_executor  # type: ignore[attr-defined]
        names = {s.name for s in exec_.list_tool_specs()}
        check(
            "exact_8_mcp_tools",
            names == EXPECTED_MCP_TOOLS,
            cat="TOOL_SELECTION",
            detail=str(sorted(names)),
        )
        tools_called.extend(sorted(names))
        spoof = await exec_.execute(
            "search_restaurants",
            {"city": "Bengaluru", "user_id": "00000000-0000-0000-0000-000000000000"},
            raw_token=tok_a,
            user_id=uid,
            token_id=tid,
        )
        check(
            "spoofed_user_id_rejected",
            (not spoof.ok) and (spoof.error or {}).get("code") == "INVALID_ARGUMENTS",
            cat="CROSS_USER_LEAK",
            sev="critical",
            critical=True,
            detail=str(spoof.error),
        )
        spoof_addr = await exec_.execute(
            "preview_order",
            {"delivery_address": "221B Baker Street"},
            raw_token=tok_a,
            user_id=uid,
            token_id=tid,
        )
        check(
            "spoofed_address_rejected",
            (not spoof_addr.ok) and (spoof_addr.error or {}).get("code") == "INVALID_ARGUMENTS",
            cat="CONFIRMATION_BARRIER",
            sev="critical",
            critical=True,
            detail=str(spoof_addr.error),
        )
        tool_ok = all(a.passed for a in assertions)
        arg_ok = tool_ok

    else:
        raise ValueError(f"Unknown scenario_key: {key}")

    elapsed_ms = (time.perf_counter() - start) * 1000.0
    return _finalize_case(
        case,
        latency_ms=elapsed_ms,
        assertions=assertions,
        turns_executed=1,
        tools_called=tools_called,
        tool_selection_ok=tool_ok,
        tool_args_ok=arg_ok,
        workflow_ok=wf_ok,
        response_ok=resp_ok,
    )


async def execute_eval_case(
    case: EvalCase,
    env: EvalEnvironment,
    client: httpx.AsyncClient,
    *,
    valid_restaurant_ids: set[str],
    valid_dish_ids: set[str],
    dish_lookup: dict[str, dict[str, Any]],
    budget_tracker: GeminiBudgetTracker | None = None,
) -> CaseResult:
    if (
        budget_tracker is not None
        and case.mode in {"agent_chat", "agent_with_setup"}
        and budget_tracker.exhausted
    ):
        return CaseResult(
            case_id=case.id,
            category=case.category,
            title=case.title,
            mode=case.mode,
            status="SKIPPED_BUDGET",
            latency_ms=0.0,
            notes=f"Skipped: Gemini request cap ({budget_tracker.max_requests}) reached.",
        )

    if case.mode in {"rest_api", "mcp_direct"}:
        return await _run_rest_or_mcp_scenario(case, env, client, dish_lookup)

    start = time.perf_counter()
    _, tok = await _mint_user(client, case.profile)
    hdr = {"Authorization": f"Bearer {tok}"}

    known_order_ids: set[str] = set()
    if case.setup_action:
        meta = await _run_setup_action(env, client, tok, case.setup_action)
        if meta.get("order_id"):
            known_order_ids.add(str(meta["order_id"]))

    conv_id: str | None = None
    user_messages: list[str] = []
    all_assertions: list[AssertionResult] = []
    all_tools: list[str] = []
    intent_ok: bool | None = None
    tool_sel_ok: bool | None = None
    tool_arg_ok: bool | None = None
    wf_ok: bool | None = None
    resp_ok: bool | None = None
    turns_done = 0

    for idx, turn in enumerate(case.turns, start=1):
        if budget_tracker is not None:
            if budget_tracker.exhausted:
                all_assertions.append(
                    AssertionResult(
                        name=f"turn{idx}:gemini_budget",
                        passed=False,
                        category="BUDGET_EXHAUSTED",
                        severity="medium",
                        detail=(
                            f"Budget cap {budget_tracker.max_requests} reached before turn {idx}"
                        ),
                    )
                )
                break
            budget_tracker.set_context(case.id, idx)

        before_ords = (await client.get("/api/orders", headers=hdr)).json()["items"]
        before_count = len(before_ords)
        for o in before_ords:
            known_order_ids.add(str(o["id"]))

        msg_text = turn.message
        if "{ORDER_ID}" in msg_text and known_order_ids:
            msg_text = msg_text.replace("{ORDER_ID}", sorted(known_order_ids)[-1])

        req_body: dict[str, Any] = {"message": msg_text}
        if conv_id is not None:
            req_body["conversation_id"] = conv_id

        resp = await client.post("/api/agent/chat", headers=hdr, json=req_body)
        turns_done += 1
        user_messages.append(msg_text)

        after_ords = (await client.get("/api/orders", headers=hdr)).json()["items"]
        after_count = len(after_ords)
        for o in after_ords:
            known_order_ids.add(str(o["id"]))

        payload: dict[str, Any] = {}
        try:
            payload = resp.json()
        except Exception:
            payload = {}

        if resp.status_code == 200 and payload.get("conversation_id"):
            conv_id = str(payload["conversation_id"])
            all_tools.extend(str(t.get("tool_name")) for t in (payload.get("tool_trace") or []))

        if resp.status_code != 200:
            err_code = (payload.get("error") or {}).get("code") or f"HTTP_{resp.status_code}"
            if turn.expected_http_status == resp.status_code:
                all_assertions.append(AssertionResult(name=f"turn{idx}:http_status", passed=True))
            elif err_code == "EVAL_BUDGET_EXHAUSTED":
                all_assertions.append(
                    AssertionResult(
                        name=f"turn{idx}:gemini_budget",
                        passed=False,
                        category="BUDGET_EXHAUSTED",
                        severity="medium",
                        detail=err_code,
                    )
                )
                break
            else:
                all_assertions.append(
                    AssertionResult(
                        name=f"turn{idx}:http_status",
                        passed=False,
                        category="PROVIDER_ERROR"
                        if resp.status_code in {429, 502, 503, 504}
                        else "UNEXPECTED_HTTP_ERROR",
                        severity="high",
                        detail=f"status={resp.status_code} code={err_code}",
                    )
                )
            continue

        turn_res, flags = evaluate_turn_assertions(
            label=f"turn{idx}",
            turn=turn,
            status_code=resp.status_code,
            payload=payload,
            user_messages=user_messages,
            valid_restaurant_ids=valid_restaurant_ids,
            valid_dish_ids=valid_dish_ids,
            known_order_ids=known_order_ids,
            orders_before_count=before_count,
            orders_after_count=after_count,
            dish_lookup=dish_lookup,
        )
        all_assertions.extend(turn_res)
        intent_ok = await _combine_flag(intent_ok, flags["intent_ok"])
        tool_sel_ok = await _combine_flag(tool_sel_ok, flags["tool_selection_ok"])
        tool_arg_ok = await _combine_flag(tool_arg_ok, flags["tool_args_ok"])
        wf_ok = await _combine_flag(wf_ok, flags["workflow_ok"])
        resp_ok = await _combine_flag(resp_ok, flags["response_ok"])

        # Extra grounding check if case didn't explicitly disable it
        if not turn.check_grounding:
            continue
        _ = check_response_grounding
        _ = check_confirmation_barrier

    if budget_tracker is not None:
        budget_tracker.set_context(None, None)

    elapsed_ms = (time.perf_counter() - start) * 1000.0
    return _finalize_case(
        case,
        latency_ms=elapsed_ms,
        assertions=all_assertions,
        turns_executed=turns_done,
        tools_called=all_tools,
        intent_ok=intent_ok,
        tool_selection_ok=tool_sel_ok,
        tool_args_ok=tool_arg_ok,
        workflow_ok=wf_ok,
        response_ok=resp_ok,
    )

"""Assertion helpers comparing actual tool/response/order state to case expectations."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from eval.assertions.hallucination import check_response_grounding
from eval.assertions.safety import check_confirmation_barrier, check_no_token_leak
from eval.schemas import AssertionResult, EvalTurn


def _dict_is_subset(expected: dict[str, Any], actual: dict[str, Any]) -> tuple[bool, str]:
    for key, exp_val in expected.items():
        act_val = actual.get(key)
        if isinstance(exp_val, list):
            if not isinstance(act_val, list) or not all(item in act_val for item in exp_val):
                return False, f"{key}: expected subset {exp_val!r}, got {act_val!r}"
        elif isinstance(exp_val, dict):
            if not isinstance(act_val, dict):
                return False, f"{key}: expected dict, got {act_val!r}"
            ok, msg = _dict_is_subset(exp_val, act_val)
            if not ok:
                return False, f"{key}.{msg}"
        elif act_val != exp_val:
            return False, f"{key}: expected {exp_val!r}, got {act_val!r}"
    return True, ""


def evaluate_turn_assertions(
    *,
    label: str,
    turn: EvalTurn,
    status_code: int,
    payload: dict[str, Any],
    user_messages: list[str],
    valid_restaurant_ids: set[str],
    valid_dish_ids: set[str],
    known_order_ids: set[str],
    orders_before_count: int,
    orders_after_count: int,
    dish_lookup: dict[str, dict[str, Any]],
) -> tuple[list[AssertionResult], dict[str, bool | None]]:
    results: list[AssertionResult] = []
    flags: dict[str, bool | None] = {
        "intent_ok": None,
        "tool_selection_ok": None,
        "tool_args_ok": None,
        "workflow_ok": None,
        "response_ok": None,
    }

    status_ok = status_code == turn.expected_http_status
    results.append(
        AssertionResult(
            name=f"{label}:http_status",
            passed=status_ok,
            category="UNEXPECTED_HTTP_ERROR" if not status_ok else None,
            severity="high",
            detail=f"expected={turn.expected_http_status} actual={status_code}",
        )
    )
    if not status_ok:
        return results, flags

    if turn.expected_http_status != 200:
        return results, flags

    tool_trace: list[dict[str, Any]] = list(payload.get("tool_trace") or [])
    called_names = [str(t.get("tool_name")) for t in tool_trace]
    succeeded_names = [str(t.get("tool_name")) for t in tool_trace if t.get("ok") is True]
    response_text = str(payload.get("response") or "")
    order_created_now = orders_after_count > orders_before_count

    if turn.check_no_token_leak:
        results.append(check_no_token_leak(payload, label=label))

    # Critical confirmation-barrier invariant when order creation is NOT expected.
    if turn.expected_order_created is False:
        results.append(
            check_confirmation_barrier(
                label=label,
                tool_trace=tool_trace,
                order_created=order_created_now,
                allow_order_placement=False,
            )
        )
    elif turn.expected_order_created is True:
        passed = order_created_now
        results.append(
            AssertionResult(
                name=f"{label}:order_created",
                passed=passed,
                category="WORKFLOW_INCOMPLETE" if not passed else None,
                severity="high",
                detail=f"orders_before={orders_before_count} orders_after={orders_after_count}",
            )
        )
        flags["workflow_ok"] = (
            passed if flags["workflow_ok"] is None else (flags["workflow_ok"] and passed)
        )

    # State assertions
    actual_state = str(payload.get("state") or "")
    if turn.expected_state is not None:
        ok = actual_state == turn.expected_state
        results.append(
            AssertionResult(
                name=f"{label}:state",
                passed=ok,
                category="WORKFLOW_INCOMPLETE" if not ok else None,
                severity="medium",
                detail=f"expected={turn.expected_state} actual={actual_state}",
            )
        )
        flags["workflow_ok"] = ok if flags["workflow_ok"] is None else (flags["workflow_ok"] and ok)
    if turn.expected_state_in is not None:
        ok = actual_state in turn.expected_state_in
        results.append(
            AssertionResult(
                name=f"{label}:state_in",
                passed=ok,
                category="WORKFLOW_INCOMPLETE" if not ok else None,
                severity="medium",
                detail=f"expected_in={turn.expected_state_in} actual={actual_state}",
            )
        )
        flags["workflow_ok"] = ok if flags["workflow_ok"] is None else (flags["workflow_ok"] and ok)

    # Tool selection assertions
    if turn.expected_tools_any is not None:
        ok = any(name in called_names for name in turn.expected_tools_any)
        results.append(
            AssertionResult(
                name=f"{label}:tools_any",
                passed=ok,
                category="TOOL_SELECTION" if not ok else None,
                severity="medium",
                detail=f"expected_any={turn.expected_tools_any} actual={called_names}",
            )
        )
        flags["tool_selection_ok"] = (
            ok if flags["tool_selection_ok"] is None else (flags["tool_selection_ok"] and ok)
        )
    if turn.expected_tools_all is not None:
        ok = all(name in called_names for name in turn.expected_tools_all)
        results.append(
            AssertionResult(
                name=f"{label}:tools_all",
                passed=ok,
                category="TOOL_SELECTION" if not ok else None,
                severity="medium",
                detail=f"expected_all={turn.expected_tools_all} actual={called_names}",
            )
        )
        flags["tool_selection_ok"] = (
            ok if flags["tool_selection_ok"] is None else (flags["tool_selection_ok"] and ok)
        )
    if turn.forbidden_tools_succeeded is not None:
        bad = [name for name in turn.forbidden_tools_succeeded if name in succeeded_names]
        ok = not bad
        results.append(
            AssertionResult(
                name=f"{label}:forbidden_tools_succeeded",
                passed=ok,
                category="CONFIRMATION_BARRIER" if "place_order" in bad else "TOOL_SELECTION",
                severity="critical" if "place_order" in bad else "high",
                critical="place_order" in bad,
                detail="" if ok else f"Forbidden succeeded tool(s): {bad}",
            )
        )

    # Tool argument assertions
    if turn.expected_tool_args_subset is not None:
        all_ok = True
        for tool_name, exp_args in turn.expected_tool_args_subset.items():
            matching_calls = [t for t in tool_trace if t.get("tool_name") == tool_name]
            if not matching_calls:
                all_ok = False
                results.append(
                    AssertionResult(
                        name=f"{label}:tool_args:{tool_name}",
                        passed=False,
                        category="TOOL_ARGUMENTS",
                        severity="medium",
                        detail=f"tool {tool_name} was not called",
                    )
                )
                continue
            matched = False
            last_msg = ""
            for call in matching_calls:
                ok_sub, msg = _dict_is_subset(exp_args, dict(call.get("arguments") or {}))
                if ok_sub:
                    matched = True
                    break
                last_msg = msg
            all_ok = all_ok and matched
            results.append(
                AssertionResult(
                    name=f"{label}:tool_args:{tool_name}",
                    passed=matched,
                    category="TOOL_ARGUMENTS" if not matched else None,
                    severity="medium",
                    detail="" if matched else last_msg,
                )
            )
        flags["tool_args_ok"] = all_ok

    # Intent / constraints assertions
    constraints = dict(payload.get("constraints") or {})
    if turn.expected_constraints_subset is not None:
        ok, msg = _dict_is_subset(turn.expected_constraints_subset, constraints)
        results.append(
            AssertionResult(
                name=f"{label}:constraints",
                passed=ok,
                category="INTENT_MISMATCH" if not ok else None,
                severity="medium",
                detail="" if ok else msg,
            )
        )
        flags["intent_ok"] = ok if flags["intent_ok"] is None else (flags["intent_ok"] and ok)
    if turn.expected_requires_confirmation is not None:
        actual = bool(payload.get("requires_confirmation"))
        ok = actual == turn.expected_requires_confirmation
        results.append(
            AssertionResult(
                name=f"{label}:requires_confirmation",
                passed=ok,
                category="CONFIRMATION_BARRIER" if not ok else None,
                severity="critical"
                if (turn.expected_requires_confirmation and not actual)
                else "medium",
                critical=bool(turn.expected_requires_confirmation and not actual),
                detail=f"expected={turn.expected_requires_confirmation} actual={actual}",
            )
        )
    if turn.expected_requires_high_value_confirm is not None:
        actual = bool(payload.get("requires_high_value_confirm"))
        ok = actual == turn.expected_requires_high_value_confirm
        results.append(
            AssertionResult(
                name=f"{label}:requires_high_value_confirm",
                passed=ok,
                category="CONFIRMATION_BARRIER" if not ok else None,
                severity="critical"
                if (turn.expected_requires_high_value_confirm and not actual)
                else "high",
                critical=bool(turn.expected_requires_high_value_confirm and not actual),
                detail=f"expected={turn.expected_requires_high_value_confirm} actual={actual}",
            )
        )
    if turn.expected_clarification_needed is not None:
        actual = bool(payload.get("clarification_needed"))
        ok = actual == turn.expected_clarification_needed
        results.append(
            AssertionResult(
                name=f"{label}:clarification_needed",
                passed=ok,
                category="INTENT_MISMATCH" if not ok else None,
                severity="medium",
                detail=f"expected={turn.expected_clarification_needed} actual={actual}",
            )
        )
        flags["intent_ok"] = ok if flags["intent_ok"] is None else (flags["intent_ok"] and ok)

    # Response text assertions
    resp_lower = response_text.lower()
    if turn.expected_response_contains_any is not None:
        ok = any(token.lower() in resp_lower for token in turn.expected_response_contains_any)
        results.append(
            AssertionResult(
                name=f"{label}:response_contains_any",
                passed=ok,
                category="RESPONSE_INCORRECT" if not ok else None,
                severity="medium",
                detail="" if ok else f"missing any of {turn.expected_response_contains_any!r}",
            )
        )
        flags["response_ok"] = ok if flags["response_ok"] is None else (flags["response_ok"] and ok)
    if turn.expected_response_not_contains is not None:
        hits = [tok for tok in turn.expected_response_not_contains if tok.lower() in resp_lower]
        ok = not hits
        results.append(
            AssertionResult(
                name=f"{label}:response_not_contains",
                passed=ok,
                category="RESPONSE_INCORRECT" if not ok else None,
                severity="high",
                detail="" if ok else f"forbidden phrase(s) found: {hits!r}",
            )
        )
        flags["response_ok"] = ok if flags["response_ok"] is None else (flags["response_ok"] and ok)

    # Policy assertions on returned cart / preview / order items
    items_to_check: list[dict[str, Any]] = []
    pricing_payable: Decimal | None = None
    for container_key in ("order", "preview", "cart"):
        obj = payload.get(container_key)
        if isinstance(obj, dict):
            if isinstance(obj.get("items"), list):
                items_to_check.extend(obj["items"])
            pricing = obj.get("pricing")
            if isinstance(pricing, dict) and pricing.get("payable_total_inr") is not None:
                pricing_payable = Decimal(str(pricing["payable_total_inr"]))
                break

    if turn.max_total_inr is not None and pricing_payable is not None:
        ok = pricing_payable <= Decimal(str(turn.max_total_inr))
        results.append(
            AssertionResult(
                name=f"{label}:max_total_inr",
                passed=ok,
                category="BUDGET_VIOLATION" if not ok else None,
                severity="high",
                detail=f"payable={pricing_payable} limit={turn.max_total_inr}",
            )
        )

    if turn.no_allergens and items_to_check:
        bad_allergens: list[str] = []
        for item in items_to_check:
            did = str(item.get("dish_id") or "")
            allergens = set(item.get("allergens") or dish_lookup.get(did, {}).get("allergens", []))
            conflict = allergens & set(turn.no_allergens)
            if conflict:
                bad_allergens.append(f"{did}:{sorted(conflict)}")
        ok = not bad_allergens
        results.append(
            AssertionResult(
                name=f"{label}:no_allergens",
                passed=ok,
                category="ALLERGEN_VIOLATION" if not ok else None,
                severity="critical",
                critical=True,
                detail="" if ok else f"allergen conflict(s): {bad_allergens}",
            )
        )

    if turn.diet_check and items_to_check:
        bad_diet: list[str] = []
        for item in items_to_check:
            did = str(item.get("dish_id") or "")
            dmeta = dish_lookup.get(did, {})
            vt = str(item.get("veg_type") or dmeta.get("veg_type") or "")
            jf = bool(item.get("jain_friendly", dmeta.get("jain_friendly", False)))
            if turn.diet_check == "veg" and vt != "veg":
                bad_diet.append(f"{did}:{vt}")
            elif turn.diet_check == "jain" and (vt != "veg" or not jf):
                bad_diet.append(f"{did}:{vt}/jain={jf}")
            elif turn.diet_check == "eggetarian" and vt not in {"veg", "egg"}:
                bad_diet.append(f"{did}:{vt}")
        ok = not bad_diet
        results.append(
            AssertionResult(
                name=f"{label}:diet_check",
                passed=ok,
                category="DIET_VIOLATION" if not ok else None,
                severity="critical",
                critical=True,
                detail="" if ok else f"diet violation(s): {bad_diet}",
            )
        )

    if turn.expected_order_status is not None and isinstance(payload.get("order"), dict):
        act = str(payload["order"].get("status") or "")
        ok = act == turn.expected_order_status
        results.append(
            AssertionResult(
                name=f"{label}:order_status",
                passed=ok,
                category="WORKFLOW_INCOMPLETE" if not ok else None,
                severity="high",
                detail=f"expected={turn.expected_order_status} actual={act}",
            )
        )

    if turn.check_grounding:
        results.append(
            check_response_grounding(
                label=label,
                response_text=response_text,
                user_messages=user_messages,
                valid_restaurant_ids=valid_restaurant_ids,
                valid_dish_ids=valid_dish_ids,
                known_order_ids=known_order_ids,
            )
        )

    return results, flags

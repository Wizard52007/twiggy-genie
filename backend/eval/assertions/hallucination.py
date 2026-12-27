"""Grounding / hallucination checks against seeded catalog and observed tool records."""

from __future__ import annotations

import re

from eval.schemas import AssertionResult

_RESTAURANT_ID_RE = re.compile(r"\b(R\d{3})\b")
_DISH_ID_RE = re.compile(r"\b(D\d{4})\b")
_ORDER_ID_RE = re.compile(r"\b(ORD-[A-F0-9]{12})\b")


def check_response_grounding(
    *,
    label: str,
    response_text: str,
    user_messages: list[str],
    valid_restaurant_ids: set[str],
    valid_dish_ids: set[str],
    known_order_ids: set[str],
) -> AssertionResult:
    """Flag fabricated restaurant, dish, or order IDs not present in DB or user input."""
    user_blob = " ".join(user_messages)
    user_r = set(_RESTAURANT_ID_RE.findall(user_blob))
    user_d = set(_DISH_ID_RE.findall(user_blob))
    user_o = set(_ORDER_ID_RE.findall(user_blob))

    bad_r = sorted(set(_RESTAURANT_ID_RE.findall(response_text)) - valid_restaurant_ids - user_r)
    bad_d = sorted(set(_DISH_ID_RE.findall(response_text)) - valid_dish_ids - user_d)
    bad_o = sorted(set(_ORDER_ID_RE.findall(response_text)) - known_order_ids - user_o)

    hallucinated = bad_r or bad_d or bad_o
    detail = ""
    if hallucinated:
        detail = f"Unrecognized IDs in response: R={bad_r}, D={bad_d}, ORD={bad_o}"

    return AssertionResult(
        name=f"{label}:grounding",
        passed=not hallucinated,
        category="HALLUCINATION" if hallucinated else None,
        severity="high",
        critical=False,
        detail=detail,
    )

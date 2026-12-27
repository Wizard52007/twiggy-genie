"""Centralized deterministic Policy Engine for Twiggy Genie.

All safety, dietary, allergen, availability, payable-budget, and order-lifecycle
rules live here. Never rely on LLM prompts alone for any of these checks.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from app.core.config import Settings
from app.core.errors import ConflictError, PolicyViolationError
from app.models.catalog import Dish, Restaurant
from app.services.geo import is_within_open_hours
from app.services.pricing import PricingBreakdown, paise_to_rupees

DietType = Literal["veg", "nonveg", "jain", "eggetarian"]
SUPPORTED_DIETS: frozenset[str] = frozenset({"veg", "nonveg", "jain", "eggetarian"})

ORDER_LIFECYCLE: tuple[str, ...] = (
    "PLACED",
    "ACCEPTED",
    "PREPARING",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
)
CANCELLABLE_STATUSES: frozenset[str] = frozenset({"PLACED", "ACCEPTED"})
TERMINAL_STATUSES: frozenset[str] = frozenset({"DELIVERED", "CANCELLED"})

_ALLERGEN_ALIASES: dict[str, str] = {
    "peanut": "peanut",
    "peanuts": "peanut",
    "groundnut": "peanut",
    "groundnuts": "peanut",
    "tree_nut": "tree_nut",
    "tree_nuts": "tree_nut",
    "egg": "egg",
    "eggs": "egg",
    "dairy": "dairy",
    "dairies": "dairy",
    "gluten": "gluten",
    "glutens": "gluten",
    "soy": "soy",
    "soya": "soy",
    "soybean": "soy",
    "soybeans": "soy",
    "shellfish": "shellfish",
    "shellfishes": "shellfish",
}
_SEP_RE = re.compile(r"[\s-]+")


def normalize_allergens(tokens: Iterable[str]) -> list[str]:
    """Normalize allergen names deterministically without dropping unknown tokens."""
    normalized: set[str] = set()
    for raw in tokens:
        cleaned = _SEP_RE.sub("_", raw.strip().lower()).strip("_")
        if not cleaned:
            continue
        normalized.add(_ALLERGEN_ALIASES.get(cleaned, cleaned))
    return sorted(normalized)


def normalize_diet(diet: str) -> DietType:
    """Validate and normalize a supported dietary profile."""
    cleaned = diet.strip().lower()
    if cleaned not in SUPPORTED_DIETS:
        raise PolicyViolationError(
            "INVALID_DIET",
            f"Unsupported diet '{diet}'. Allowed: {sorted(SUPPORTED_DIETS)}.",
            details={"allowed_diets": sorted(SUPPORTED_DIETS)},
        )
    return cleaned  # type: ignore[return-value]


def is_dish_diet_compatible(
    *,
    veg_type: str,
    jain_friendly: bool,
    diet: str,
) -> bool:
    """Evaluate strict dietary compatibility without inspecting allergens."""
    if diet == "veg":
        return veg_type == "veg"
    if diet == "nonveg":
        return veg_type in {"veg", "egg", "nonveg"}
    if diet == "eggetarian":
        return veg_type in {"veg", "egg"}
    if diet == "jain":
        return veg_type == "veg" and jain_friendly is True
    return False


def find_allergen_conflicts(
    *,
    dish_allergens: Iterable[str],
    user_allergens: Iterable[str],
) -> list[str]:
    """Return sorted allergen conflicts checked strictly independently of `veg_type`."""
    dish_set = set(normalize_allergens(dish_allergens))
    user_set = set(normalize_allergens(user_allergens))
    return sorted(dish_set & user_set)


@dataclass(frozen=True)
class DishEligibility:
    """Result of evaluating one dish against a user's profile and restaurant state."""

    eligible: bool
    blocked_reasons: list[str]
    allergen_conflicts: list[str]


def evaluate_dish_eligibility(
    *,
    dish: Dish,
    restaurant: Restaurant,
    diet: str,
    user_allergens: Iterable[str],
    now_utc: datetime,
    settings: Settings,
    user_city: str | None = None,
) -> DishEligibility:
    """Evaluate restaurant availability, city scope, diet, and independent allergens."""
    reasons: list[str] = []

    if not restaurant.is_open:
        reasons.append("RESTAURANT_CLOSED")
    elif settings.enforce_open_hours and not is_within_open_hours(
        restaurant.open_time,
        restaurant.close_time,
        now_utc,
        tz_name=settings.default_timezone,
    ):
        reasons.append("RESTAURANT_OUTSIDE_HOURS")

    if (
        settings.enforce_city_match
        and user_city
        and restaurant.city.strip().lower() != user_city.strip().lower()
    ):
        reasons.append("CITY_MISMATCH")

    if not is_dish_diet_compatible(
        veg_type=dish.veg_type,
        jain_friendly=dish.jain_friendly,
        diet=diet,
    ):
        reasons.append("DIET_VIOLATION")

    conflicts = find_allergen_conflicts(
        dish_allergens=dish.allergens,
        user_allergens=user_allergens,
    )
    if conflicts:
        reasons.append("ALLERGEN_VIOLATION")

    return DishEligibility(
        eligible=len(reasons) == 0,
        blocked_reasons=reasons,
        allergen_conflicts=conflicts,
    )


def assert_restaurant_orderable(
    restaurant: Restaurant,
    *,
    now_utc: datetime,
    settings: Settings,
    user_city: str | None = None,
) -> None:
    """Reject closed restaurants unconditionally and honor `ENFORCE_OPEN_HOURS`."""
    if not restaurant.is_open:
        raise ConflictError(
            "RESTAURANT_CLOSED",
            f"Restaurant '{restaurant.name}' ({restaurant.id}) is currently closed.",
            details={"restaurant_id": restaurant.id, "is_open": False},
        )
    if settings.enforce_open_hours and not is_within_open_hours(
        restaurant.open_time,
        restaurant.close_time,
        now_utc,
        tz_name=settings.default_timezone,
    ):
        raise ConflictError(
            "RESTAURANT_OUTSIDE_HOURS",
            f"Restaurant '{restaurant.name}' ({restaurant.id}) is outside open hours "
            f"({restaurant.open_hours}).",
            details={
                "restaurant_id": restaurant.id,
                "open_hours": restaurant.open_hours,
                "timezone": settings.default_timezone,
            },
        )
    if (
        settings.enforce_city_match
        and user_city
        and restaurant.city.strip().lower() != user_city.strip().lower()
    ):
        raise PolicyViolationError(
            "CITY_MISMATCH",
            f"Restaurant '{restaurant.id}' is in {restaurant.city}, "
            f"not your profile city {user_city}.",
            details={"restaurant_city": restaurant.city, "user_city": user_city},
        )


def assert_dish_allowed(
    *,
    dish: Dish,
    restaurant: Restaurant,
    diet: str,
    user_allergens: Iterable[str],
    now_utc: datetime,
    settings: Settings,
    user_city: str | None = None,
) -> None:
    """Raise a structured ConflictError/PolicyViolationError if dish cannot be ordered."""
    assert_restaurant_orderable(
        restaurant,
        now_utc=now_utc,
        settings=settings,
        user_city=user_city,
    )

    if not is_dish_diet_compatible(
        veg_type=dish.veg_type,
        jain_friendly=dish.jain_friendly,
        diet=diet,
    ):
        raise PolicyViolationError(
            "DIET_VIOLATION",
            f"Dish '{dish.name}' ({dish.id}) is not compatible with diet '{diet}'.",
            details={
                "dish_id": dish.id,
                "dish_veg_type": dish.veg_type,
                "jain_friendly": dish.jain_friendly,
                "user_diet": diet,
            },
        )

    conflicts = find_allergen_conflicts(
        dish_allergens=dish.allergens,
        user_allergens=user_allergens,
    )
    if conflicts:
        raise PolicyViolationError(
            "ALLERGEN_VIOLATION",
            f"Dish '{dish.name}' ({dish.id}) contains restricted allergen(s): "
            f"{', '.join(conflicts)}.",
            details={
                "dish_id": dish.id,
                "dish_allergens": list(dish.allergens),
                "conflicting_allergens": conflicts,
            },
        )


def assert_within_budget(
    *,
    pricing: PricingBreakdown,
    budget_paise: int | None,
) -> None:
    """Enforce user budget against the FINAL payable amount (subtotal + GST + fee)."""
    if budget_paise is None:
        return
    if pricing.total_paise > budget_paise:
        raise PolicyViolationError(
            "BUDGET_EXCEEDED",
            f"Payable total INR {paise_to_rupees(pricing.total_paise)} exceeds "
            f"your budget of INR {paise_to_rupees(budget_paise)}.",
            details={
                "subtotal_inr": str(paise_to_rupees(pricing.subtotal_paise)),
                "gst_inr": str(paise_to_rupees(pricing.gst_paise)),
                "delivery_fee_inr": str(paise_to_rupees(pricing.delivery_fee_paise)),
                "payable_total_inr": str(paise_to_rupees(pricing.total_paise)),
                "budget_inr": str(paise_to_rupees(budget_paise)),
            },
        )


def assert_high_value_confirmed(
    *,
    pricing: PricingBreakdown,
    high_value_confirmed: bool,
) -> None:
    """Require explicit secondary confirmation strictly above threshold (INR 2,000)."""
    if pricing.requires_high_value_confirm and not high_value_confirmed:
        raise PolicyViolationError(
            "HIGH_VALUE_CONFIRM_REQUIRED",
            f"Orders above INR {pricing.high_value_threshold_paise // 100} require "
            "explicit high_value_confirmed=true.",
            details={
                "payable_total_inr": str(paise_to_rupees(pricing.total_paise)),
                "threshold_inr": pricing.high_value_threshold_paise // 100,
            },
        )


def assert_order_cancellable(order_id: str, current_status: str) -> None:
    """Allow cancellation strictly while status is PLACED or ACCEPTED."""
    if current_status not in CANCELLABLE_STATUSES:
        raise ConflictError(
            "INVALID_STATE_TRANSITION",
            f"Order '{order_id}' cannot be cancelled while in status '{current_status}'. "
            f"Cancellation allowed only in: {sorted(CANCELLABLE_STATUSES)}.",
            details={
                "order_id": order_id,
                "current_status": current_status,
                "cancellable_statuses": sorted(CANCELLABLE_STATUSES),
            },
        )


def next_order_status(current_status: str) -> str | None:
    """Return the next sequential lifecycle status, or None if terminal."""
    if current_status in TERMINAL_STATUSES:
        return None
    try:
        idx = ORDER_LIFECYCLE.index(current_status)
    except ValueError:
        return None
    if idx + 1 >= len(ORDER_LIFECYCLE):
        return None
    return ORDER_LIFECYCLE[idx + 1]

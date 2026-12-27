"""Unit tests for Pricing Engine, Policy Engine, ETA, and overnight operating hours."""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta, timezone
from decimal import Decimal

import pytest

from app.core.config import Settings
from app.core.errors import ConflictError, PolicyViolationError
from app.services.geo import estimate_eta_minutes, haversine_km, is_within_open_hours
from app.services.policy import (
    assert_order_cancellable,
    find_allergen_conflicts,
    is_dish_diet_compatible,
    next_order_status,
    normalize_allergens,
)
from app.services.pricing import calculate_pricing, paise_to_rupees

IST = timezone(timedelta(hours=5, minutes=30))


def _settings(**overrides: object) -> Settings:
    return Settings(_env_file=None, **overrides)  # type: ignore[arg-type]


def test_pricing_defaults_and_round_half_up() -> None:
    s = _settings()
    assert calculate_pricing(0, s).total_paise == 0

    # Intent #1 boundary: INR 266 -> 266 + 13.30 + 20 = 299.30; INR 267 -> 300.35
    b_ok = calculate_pricing(26600, s)
    assert paise_to_rupees(b_ok.subtotal_paise) == Decimal("266.00")
    assert paise_to_rupees(b_ok.gst_paise) == Decimal("13.30")
    assert paise_to_rupees(b_ok.delivery_fee_paise) == Decimal("20.00")
    assert paise_to_rupees(b_ok.total_paise) == Decimal("299.30")
    assert b_ok.requires_high_value_confirm is False

    b_over = calculate_pricing(26700, s)
    assert paise_to_rupees(b_over.total_paise) == Decimal("300.35")

    # ROUND_HALF_UP check: 10 paise * 0.05 = 0.5 paise -> rounds to 1 paisa.
    assert calculate_pricing(10, s).gst_paise == 1

    # High-value confirmation strictly ABOVE INR 2,000 payable.
    below_2k = calculate_pricing(188500, s)
    assert paise_to_rupees(below_2k.total_paise) == Decimal("1999.25")
    assert below_2k.requires_high_value_confirm is False

    above_2k = calculate_pricing(188600, s)
    assert paise_to_rupees(above_2k.total_paise) == Decimal("2000.30")
    assert above_2k.requires_high_value_confirm is True


def test_pricing_is_configurable_not_hardcoded() -> None:
    custom = _settings(
        delivery_fee_inr=50,
        gst_rate=Decimal("0.10"),
        gst_applies_to_delivery_fee=True,
        high_value_confirm_threshold_inr=1000,
    )
    b = calculate_pricing(100000, custom)  # 1000 + 50 fee = 1050 taxable * 10% = 105 GST
    assert b.gst_paise == 10500
    assert b.delivery_fee_paise == 5000
    assert b.total_paise == 115500
    assert b.requires_high_value_confirm is True


@pytest.mark.parametrize(
    ("diet", "veg_type", "jain_friendly", "expected"),
    [
        ("veg", "veg", False, True),
        ("veg", "veg", True, True),
        ("veg", "egg", False, False),
        ("veg", "nonveg", False, False),
        ("nonveg", "veg", False, True),
        ("nonveg", "egg", False, True),
        ("nonveg", "nonveg", False, True),
        ("eggetarian", "veg", False, True),
        ("eggetarian", "egg", False, True),
        ("eggetarian", "nonveg", False, False),
        ("jain", "veg", True, True),
        ("jain", "veg", False, False),
        ("jain", "egg", True, False),
        ("jain", "nonveg", True, False),
    ],
)
def test_diet_compatibility_truth_table(
    diet: str,
    veg_type: str,
    jain_friendly: bool,
    expected: bool,
) -> None:
    assert (
        is_dish_diet_compatible(
            veg_type=veg_type,
            jain_friendly=jain_friendly,
            diet=diet,
        )
        is expected
    )


def test_allergen_normalization_and_independence() -> None:
    assert normalize_allergens(["Peanuts", "Tree Nuts", "SOYA", "sesame"]) == [
        "peanut",
        "sesame",
        "soy",
        "tree_nut",
    ]
    # Nonveg dish carrying egg allergen must still conflict for egg allergy.
    conflicts = find_allergen_conflicts(
        dish_allergens=["egg", "gluten"],
        user_allergens=["eggs"],
    )
    assert conflicts == ["egg"]


def test_overnight_open_hours_ist() -> None:
    # Overnight window: 18:00-02:00 IST
    assert (
        is_within_open_hours(
            time(18, 0), time(2, 0), datetime(2026, 12, 24, 17, 59, tzinfo=IST).astimezone(UTC)
        )
        is False
    )
    assert (
        is_within_open_hours(
            time(18, 0), time(2, 0), datetime(2026, 12, 24, 18, 0, tzinfo=IST).astimezone(UTC)
        )
        is True
    )
    assert (
        is_within_open_hours(
            time(18, 0), time(2, 0), datetime(2026, 12, 25, 1, 30, tzinfo=IST).astimezone(UTC)
        )
        is True
    )
    assert (
        is_within_open_hours(
            time(18, 0), time(2, 0), datetime(2026, 12, 25, 2, 0, tzinfo=IST).astimezone(UTC)
        )
        is False
    )

    # Daytime window: 10:00-23:00 IST
    assert (
        is_within_open_hours(
            time(10, 0), time(23, 0), datetime(2026, 12, 25, 1, 30, tzinfo=IST).astimezone(UTC)
        )
        is False
    )
    assert (
        is_within_open_hours(
            time(10, 0), time(23, 0), datetime(2026, 12, 25, 12, 0, tzinfo=IST).astimezone(UTC)
        )
        is True
    )


def test_eta_and_haversine_calculation() -> None:
    s = _settings(delivery_speed_kmph=20.0, delivery_handoff_minutes=5)
    assert haversine_km(12.97, 77.59, 12.97, 77.59) == Decimal("0.00")

    dist_same, eta_same = estimate_eta_minutes(
        prep_minutes=15,
        restaurant_lat=12.97,
        restaurant_lng=77.59,
        customer_lat=12.97,
        customer_lng=77.59,
        settings=s,
    )
    assert dist_same == Decimal("0.00")
    assert eta_same == 20  # 15 prep + 5 min handoff floor

    dist_far, eta_far = estimate_eta_minutes(
        prep_minutes=10,
        restaurant_lat=12.90,
        restaurant_lng=77.59,
        customer_lat=12.99,
        customer_lng=77.59,
        settings=s,
    )
    assert dist_far == Decimal("10.01")
    assert eta_far == 41  # 10 prep + ceil(10.01 / 20 * 60) = 10 + 31


def test_cancellation_and_lifecycle_rules() -> None:
    assert_order_cancellable("ORD-1", "PLACED")
    assert_order_cancellable("ORD-1", "ACCEPTED")
    for status in ("PREPARING", "OUT_FOR_DELIVERY", "DELIVERED", "CANCELLED"):
        with pytest.raises(ConflictError) as exc_info:
            assert_order_cancellable("ORD-1", status)
        assert exc_info.value.code == "INVALID_STATE_TRANSITION"

    assert next_order_status("PLACED") == "ACCEPTED"
    assert next_order_status("ACCEPTED") == "PREPARING"
    assert next_order_status("PREPARING") == "OUT_FOR_DELIVERY"
    assert next_order_status("OUT_FOR_DELIVERY") == "DELIVERED"
    assert next_order_status("DELIVERED") is None
    assert next_order_status("CANCELLED") is None


def test_invalid_diet_raises_policy_error() -> None:
    from app.services.policy import normalize_diet

    with pytest.raises(PolicyViolationError) as exc_info:
        normalize_diet("keto")
    assert exc_info.value.code == "INVALID_DIET"

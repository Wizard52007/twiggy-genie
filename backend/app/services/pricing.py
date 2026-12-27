"""Centralized, configurable pricing engine using integer paise arithmetic.

All pricing constants (`delivery_fee_inr`, `gst_rate`, `gst_applies_to_delivery_fee`,
`high_value_confirm_threshold_inr`) are prototype assumptions loaded strictly from
`Settings` — never hardcoded outside `app.core.config`.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from app.core.config import Settings


@dataclass(frozen=True)
class PricingBreakdown:
    """Authoritative order pricing calculated strictly in integer paise."""

    subtotal_paise: int
    gst_paise: int
    delivery_fee_paise: int
    total_paise: int
    delivery_fee_inr: int
    gst_rate: Decimal
    gst_applies_to_delivery_fee: bool
    high_value_threshold_paise: int
    requires_high_value_confirm: bool
    is_prototype_assumption: bool = True

    def to_config_snapshot(self) -> dict[str, object]:
        return {
            "delivery_fee_inr": self.delivery_fee_inr,
            "gst_rate": str(self.gst_rate),
            "gst_applies_to_delivery_fee": self.gst_applies_to_delivery_fee,
            "high_value_threshold_inr": self.high_value_threshold_paise // 100,
            "is_prototype_assumption": self.is_prototype_assumption,
        }


def paise_to_rupees(paise: int) -> Decimal:
    """Convert integer paise to an exact 2-decimal Decimal rupee value."""
    return (Decimal(paise) / Decimal(100)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def rupees_to_paise(rupees: int | Decimal) -> int:
    """Convert integer or Decimal rupees to integer paise using ROUND_HALF_UP."""
    return int((Decimal(rupees) * Decimal(100)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def calculate_pricing(subtotal_paise: int, settings: Settings) -> PricingBreakdown:
    """Calculate subtotal, GST simulation, delivery fee, and final payable total.

    For an empty cart (`subtotal_paise == 0`), delivery fee and GST are both 0.
    """
    if subtotal_paise < 0:
        msg = "subtotal_paise cannot be negative."
        raise ValueError(msg)

    threshold_paise = settings.high_value_confirm_threshold_inr * 100
    if subtotal_paise == 0:
        return PricingBreakdown(
            subtotal_paise=0,
            gst_paise=0,
            delivery_fee_paise=0,
            total_paise=0,
            delivery_fee_inr=settings.delivery_fee_inr,
            gst_rate=settings.gst_rate,
            gst_applies_to_delivery_fee=settings.gst_applies_to_delivery_fee,
            high_value_threshold_paise=threshold_paise,
            requires_high_value_confirm=False,
        )

    delivery_fee_paise = settings.delivery_fee_inr * 100
    gst_base_paise = subtotal_paise + (
        delivery_fee_paise if settings.gst_applies_to_delivery_fee else 0
    )
    gst_paise = int(
        (Decimal(gst_base_paise) * settings.gst_rate).quantize(
            Decimal("1"),
            rounding=ROUND_HALF_UP,
        )
    )
    total_paise = subtotal_paise + gst_paise + delivery_fee_paise

    return PricingBreakdown(
        subtotal_paise=subtotal_paise,
        gst_paise=gst_paise,
        delivery_fee_paise=delivery_fee_paise,
        total_paise=total_paise,
        delivery_fee_inr=settings.delivery_fee_inr,
        gst_rate=settings.gst_rate,
        gst_applies_to_delivery_fee=settings.gst_applies_to_delivery_fee,
        high_value_threshold_paise=threshold_paise,
        requires_high_value_confirm=total_paise > threshold_paise,
    )

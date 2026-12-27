"""Pydantic v2 schemas for pricing, cart, order confirmations, and order lifecycle."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

OrderStatusLiteral = Literal[
    "PLACED",
    "ACCEPTED",
    "PREPARING",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
    "CANCELLED",
]


class PricingBreakdownOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subtotal_inr: Decimal
    gst_inr: Decimal
    gst_rate: Decimal
    gst_applies_to_delivery_fee: bool
    delivery_fee_inr: Decimal
    payable_total_inr: Decimal
    high_value_threshold_inr: int
    requires_high_value_confirm: bool
    is_prototype_assumption: bool = True


class CartItemAddRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dish_id: str = Field(min_length=1, max_length=8)
    quantity: int = Field(default=1, ge=1, le=50)
    replace_cart_if_different_restaurant: bool = False


class CartItemUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quantity: int = Field(ge=1, le=50)


class CartItemOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    dish_id: str
    dish_name: str
    veg_type: Literal["veg", "egg", "nonveg"]
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    unit_price_inr: Decimal
    quantity: int
    line_total_inr: Decimal
    eligible_for_user: bool
    blocked_reasons: list[str]


class CartOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    restaurant_id: str | None
    restaurant_name: str | None
    restaurant_is_open: bool | None
    version: int
    items: list[CartItemOut]
    pricing: PricingBreakdownOut
    warnings: list[str]


class OrderPreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Strictly references a user-owned Address row; no free-text override accepted.
    address_id: UUID | None = None


class OrderPreviewResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmation_id: UUID
    confirmation_token: str
    expires_at: datetime
    cart_version: int
    restaurant_id: str
    restaurant_name: str
    delivery_address: dict[str, Any]
    items: list[dict[str, Any]]
    pricing: PricingBreakdownOut
    eta_minutes: int
    distance_km: Decimal
    requires_high_value_confirm: bool
    exceeds_budget: bool


class PlaceOrderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmation_id: UUID
    confirmation_token: str | None = None
    high_value_confirmed: bool = False
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=64)


class OrderCancelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=300)


class OrderItemOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dish_id: str
    dish_name: str
    veg_type: Literal["veg", "egg", "nonveg"]
    jain_friendly: bool
    allergens: list[str]
    unit_price_inr: Decimal
    quantity: int
    line_total_inr: Decimal


class OrderEventOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    from_status: OrderStatusLiteral | None
    to_status: OrderStatusLiteral
    actor: str
    note: str | None
    created_at: datetime


class OrderOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    restaurant_id: str
    restaurant_name: str
    confirmation_id: UUID
    status: OrderStatusLiteral
    cancellable: bool
    delivery_address: dict[str, Any]
    pricing: PricingBreakdownOut
    eta_minutes: int
    estimated_delivery_at: datetime
    cancelled_reason: str | None
    items: list[OrderItemOut]
    events: list[OrderEventOut]
    created_at: datetime
    updated_at: datetime


class OrderListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total: int
    items: list[OrderOut]


class TrackingLocationOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lat: float
    lng: float
    heading_deg: float | None = None
    id: str | None = None
    name: str | None = None
    label: str | None = None
    city: str | None = None
    line1: str | None = None


class TrackingRouteOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    points: list[list[float]]
    source: Literal["osrm", "fallback"]
    distance_km: Decimal


class OrderTrackingResponse(BaseModel):
    """Simulated delivery tracking payload returned by `GET /api/orders/{order_id}/tracking`."""

    model_config = ConfigDict(extra="forbid")

    order_id: str
    status: OrderStatusLiteral
    cancellable: bool
    is_simulated: Literal[True] = True
    tracking_label: Literal["Simulated live tracking"] = "Simulated live tracking"
    restaurant: TrackingLocationOut
    destination: TrackingLocationOut
    rider: TrackingLocationOut
    route: TrackingRouteOut
    progress: float
    eta_minutes: int
    estimated_delivery_at: datetime
    updated_at: datetime

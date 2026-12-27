"""Pydantic v2 schemas for restaurants, dishes, and menus."""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict


class RestaurantOut(BaseModel):
    """Restaurant representation framing `description` explicitly as untrusted data."""

    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    city: str
    cuisine: str
    untrusted_description: str
    description_is_untrusted_data: Literal[True] = True
    lat: float
    lng: float
    rating: Decimal
    open_hours: str
    is_overnight: bool
    is_open: bool
    within_open_hours: bool
    price_band: int
    distance_km: Decimal | None = None
    eta_estimate_minutes: int | None = None


class DishOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    restaurant_id: str
    restaurant_name: str
    restaurant_city: str
    restaurant_cuisine: str
    restaurant_is_open: bool
    name: str
    veg_type: Literal["veg", "egg", "nonveg"]
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    price_inr: Decimal
    estimated_single_item_payable_inr: Decimal
    prep_minutes: int
    rating: Decimal
    distance_km: Decimal | None = None
    eta_estimate_minutes: int | None = None
    eligible_for_user: bool
    blocked_reasons: list[str]
    allergen_conflicts: list[str]


class RestaurantListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total: int
    items: list[RestaurantOut]
    eta_assumptions: dict[str, object]


class MenuResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    restaurant: RestaurantOut
    total: int
    dishes: list[DishOut]
    eta_assumptions: dict[str, object]

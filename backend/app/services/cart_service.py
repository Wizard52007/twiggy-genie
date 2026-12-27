"""Cart CRUD service enforcing single-restaurant cart, policy, and payable budget."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import Settings
from app.core.errors import ConflictError, NotFoundError, PolicyViolationError
from app.models.catalog import Dish, Restaurant
from app.models.commerce import Cart, CartItem
from app.schemas.commerce import (
    CartItemAddRequest,
    CartItemOut,
    CartItemUpdateRequest,
    CartOut,
    PricingBreakdownOut,
)
from app.services.auth_service import AuthenticatedPrincipal
from app.services.policy import (
    assert_dish_allowed,
    assert_within_budget,
    evaluate_dish_eligibility,
)
from app.services.pricing import PricingBreakdown, calculate_pricing, paise_to_rupees

MAX_ITEM_QUANTITY = 50


def serialize_pricing(pricing: PricingBreakdown) -> PricingBreakdownOut:
    return PricingBreakdownOut(
        subtotal_inr=paise_to_rupees(pricing.subtotal_paise),
        gst_inr=paise_to_rupees(pricing.gst_paise),
        gst_rate=pricing.gst_rate,
        gst_applies_to_delivery_fee=pricing.gst_applies_to_delivery_fee,
        delivery_fee_inr=paise_to_rupees(pricing.delivery_fee_paise),
        payable_total_inr=paise_to_rupees(pricing.total_paise),
        high_value_threshold_inr=pricing.high_value_threshold_paise // 100,
        requires_high_value_confirm=pricing.requires_high_value_confirm,
        is_prototype_assumption=pricing.is_prototype_assumption,
    )


async def get_or_create_cart(
    session: AsyncSession,
    user_id: UUID,
    *,
    now_utc: datetime,
    populate_existing: bool = False,
) -> Cart:
    stmt = (
        select(Cart)
        .options(
            selectinload(Cart.restaurant),
            selectinload(Cart.items).selectinload(CartItem.dish).selectinload(Dish.restaurant),
        )
        .where(Cart.user_id == user_id)
    )
    if populate_existing:
        stmt = stmt.execution_options(populate_existing=True)
    cart = await session.scalar(stmt)
    if cart is not None:
        return cart

    cart = Cart(user_id=user_id, restaurant_id=None, version=1, updated_at=now_utc)
    session.add(cart)
    await session.flush()
    return await session.scalar(
        select(Cart)
        .options(
            selectinload(Cart.restaurant),
            selectinload(Cart.items).selectinload(CartItem.dish).selectinload(Dish.restaurant),
        )
        .where(Cart.id == cart.id)
    )  # type: ignore[return-value]


def _serialize_cart(
    cart: Cart,
    principal: AuthenticatedPrincipal,
    *,
    now_utc: datetime,
    settings: Settings,
) -> CartOut:
    sorted_items = sorted(cart.items, key=lambda i: (i.created_at, str(i.id)))
    items_out: list[CartItemOut] = []
    warnings: list[str] = []
    subtotal_paise = 0

    for item in sorted_items:
        dish = item.dish
        rest = dish.restaurant
        line_total = dish.price_paise * item.quantity
        subtotal_paise += line_total

        elig = evaluate_dish_eligibility(
            dish=dish,
            restaurant=rest,
            diet=principal.profile.diet,
            user_allergens=principal.profile.allergens,
            user_city=principal.profile.city,
            now_utc=now_utc,
            settings=settings,
        )
        if not elig.eligible:
            warnings.append(
                f"Item '{dish.name}' ({dish.id}) is currently ineligible: "
                f"{', '.join(elig.blocked_reasons)}."
            )
        items_out.append(
            CartItemOut(
                id=item.id,
                dish_id=dish.id,
                dish_name=dish.name,
                veg_type=dish.veg_type,  # type: ignore[arg-type]
                jain_friendly=dish.jain_friendly,
                spice_level=dish.spice_level,
                allergens=list(dish.allergens),
                unit_price_inr=paise_to_rupees(dish.price_paise),
                quantity=item.quantity,
                line_total_inr=paise_to_rupees(line_total),
                eligible_for_user=elig.eligible,
                blocked_reasons=elig.blocked_reasons,
            )
        )

    pricing = calculate_pricing(subtotal_paise, settings)
    if principal.profile.budget_paise is not None and pricing.total_paise > (
        principal.profile.budget_paise
    ):
        warnings.append(
            f"Payable total INR {paise_to_rupees(pricing.total_paise)} exceeds your "
            f"budget of INR {paise_to_rupees(principal.profile.budget_paise)}."
        )
    if pricing.requires_high_value_confirm:
        warnings.append(
            f"Orders above INR {pricing.high_value_threshold_paise // 100} require "
            "explicit high_value_confirmed=true."
        )

    return CartOut(
        id=cart.id,
        restaurant_id=cart.restaurant_id,
        restaurant_name=cart.restaurant.name if cart.restaurant is not None else None,
        restaurant_is_open=cart.restaurant.is_open if cart.restaurant is not None else None,
        version=cart.version,
        items=items_out,
        pricing=serialize_pricing(pricing),
        warnings=warnings,
    )


async def get_cart_view(
    session: AsyncSession,
    principal: AuthenticatedPrincipal,
    *,
    now_utc: datetime,
    settings: Settings,
) -> CartOut:
    cart = await get_or_create_cart(session, principal.user.id, now_utc=now_utc)
    await session.commit()
    return _serialize_cart(cart, principal, now_utc=now_utc, settings=settings)


async def add_cart_item(
    session: AsyncSession,
    principal: AuthenticatedPrincipal,
    payload: CartItemAddRequest,
    *,
    now_utc: datetime,
    settings: Settings,
) -> CartOut:
    dish = await session.scalar(
        select(Dish).options(selectinload(Dish.restaurant)).where(Dish.id == payload.dish_id)
    )
    if dish is None:
        raise NotFoundError(f"Dish '{payload.dish_id}' not found.")
    restaurant: Restaurant = dish.restaurant

    assert_dish_allowed(
        dish=dish,
        restaurant=restaurant,
        diet=principal.profile.diet,
        user_allergens=principal.profile.allergens,
        user_city=principal.profile.city,
        now_utc=now_utc,
        settings=settings,
    )

    cart = await get_or_create_cart(session, principal.user.id, now_utc=now_utc)
    replacing = False
    if cart.restaurant_id is not None and cart.restaurant_id != restaurant.id and cart.items:
        if not payload.replace_cart_if_different_restaurant:
            raise ConflictError(
                "DIFFERENT_RESTAURANT",
                f"Cart already contains items from restaurant '{cart.restaurant_id}'. "
                "Clear your cart or set replace_cart_if_different_restaurant=true.",
                details={
                    "current_restaurant_id": cart.restaurant_id,
                    "requested_restaurant_id": restaurant.id,
                },
            )
        replacing = True

    existing_item = (
        None if replacing else next((i for i in cart.items if i.dish_id == dish.id), None)
    )
    new_qty = (existing_item.quantity if existing_item is not None else 0) + payload.quantity
    if new_qty > MAX_ITEM_QUANTITY:
        raise PolicyViolationError(
            "INVALID_QUANTITY",
            f"Quantity for dish '{dish.id}' cannot exceed {MAX_ITEM_QUANTITY}.",
            details={"dish_id": dish.id, "requested_total_quantity": new_qty},
        )

    projected_subtotal = 0
    if not replacing:
        for item in cart.items:
            if existing_item is not None and item.id == existing_item.id:
                continue
            projected_subtotal += item.dish.price_paise * item.quantity
    projected_subtotal += dish.price_paise * new_qty

    projected_pricing = calculate_pricing(projected_subtotal, settings)
    assert_within_budget(pricing=projected_pricing, budget_paise=principal.profile.budget_paise)

    if replacing:
        await session.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
        cart.items.clear()

    cart.restaurant_id = restaurant.id
    if existing_item is None:
        session.add(
            CartItem(
                cart_id=cart.id,
                dish_id=dish.id,
                quantity=new_qty,
                created_at=now_utc,
                updated_at=now_utc,
            )
        )
    else:
        existing_item.quantity = new_qty
        existing_item.updated_at = now_utc

    user_id = principal.user.id
    cart.version += 1
    cart.updated_at = now_utc
    await session.commit()

    refreshed = await get_or_create_cart(
        session,
        user_id,
        now_utc=now_utc,
        populate_existing=True,
    )
    return _serialize_cart(refreshed, principal, now_utc=now_utc, settings=settings)


async def update_cart_item(
    session: AsyncSession,
    principal: AuthenticatedPrincipal,
    item_id: UUID,
    payload: CartItemUpdateRequest,
    *,
    now_utc: datetime,
    settings: Settings,
) -> CartOut:
    user_id = principal.user.id
    cart = await get_or_create_cart(session, user_id, now_utc=now_utc)
    target = next((i for i in cart.items if i.id == item_id), None)
    if target is None:
        raise NotFoundError("Cart item not found.")

    assert_dish_allowed(
        dish=target.dish,
        restaurant=target.dish.restaurant,
        diet=principal.profile.diet,
        user_allergens=principal.profile.allergens,
        user_city=principal.profile.city,
        now_utc=now_utc,
        settings=settings,
    )

    projected_subtotal = sum(
        (payload.quantity if i.id == target.id else i.quantity) * i.dish.price_paise
        for i in cart.items
    )
    projected_pricing = calculate_pricing(projected_subtotal, settings)
    assert_within_budget(pricing=projected_pricing, budget_paise=principal.profile.budget_paise)

    target.quantity = payload.quantity
    target.updated_at = now_utc
    cart.version += 1
    cart.updated_at = now_utc
    await session.commit()

    refreshed = await get_or_create_cart(
        session,
        user_id,
        now_utc=now_utc,
        populate_existing=True,
    )
    return _serialize_cart(refreshed, principal, now_utc=now_utc, settings=settings)


async def delete_cart_item(
    session: AsyncSession,
    principal: AuthenticatedPrincipal,
    item_id: UUID,
    *,
    now_utc: datetime,
    settings: Settings,
) -> CartOut:
    user_id = principal.user.id
    cart = await get_or_create_cart(session, user_id, now_utc=now_utc)
    target = next((i for i in cart.items if i.id == item_id), None)
    if target is None:
        raise NotFoundError("Cart item not found.")

    await session.delete(target)
    await session.flush()

    remaining_count = len(cart.items) - 1
    if remaining_count <= 0:
        cart.restaurant_id = None
    cart.version += 1
    cart.updated_at = now_utc
    await session.commit()

    refreshed = await get_or_create_cart(
        session,
        user_id,
        now_utc=now_utc,
        populate_existing=True,
    )
    return _serialize_cart(refreshed, principal, now_utc=now_utc, settings=settings)

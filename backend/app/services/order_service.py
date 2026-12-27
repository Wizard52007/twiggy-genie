"""Order preview, atomic confirmation-bound placement, tracking, and cancellation."""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import Settings
from app.core.errors import ConflictError, NotFoundError, PolicyViolationError
from app.core.security import generate_opaque_token, hash_token, verify_token_hash
from app.models.catalog import Dish, Restaurant
from app.models.commerce import (
    Cart,
    CartItem,
    Confirmation,
    Order,
    OrderEvent,
    OrderItem,
    OrderTracking,
)
from app.models.user import Address
from app.schemas.commerce import (
    OrderCancelRequest,
    OrderEventOut,
    OrderItemOut,
    OrderListResponse,
    OrderOut,
    OrderPreviewRequest,
    OrderPreviewResponse,
    OrderTrackingResponse,
    PlaceOrderRequest,
    PricingBreakdownOut,
    TrackingLocationOut,
    TrackingRouteOut,
)
from app.services.auth_service import AuthenticatedPrincipal, resolve_city_centroid
from app.services.cart_service import get_or_create_cart, serialize_pricing
from app.services.geo import estimate_eta_minutes
from app.services.policy import (
    CANCELLABLE_STATUSES,
    TERMINAL_STATUSES,
    assert_dish_allowed,
    assert_high_value_confirmed,
    assert_order_cancellable,
    assert_restaurant_orderable,
    assert_within_budget,
)
from app.services.pricing import calculate_pricing, paise_to_rupees
from app.services.routing import (
    build_fallback_route,
    compute_progress_for_status,
    compute_remaining_eta_minutes,
    fetch_osrm_route,
    interpolate_along_route,
)


def _generate_order_id() -> str:
    return f"ORD-{secrets.token_hex(6).upper()}"


def _cart_signature(items: list[CartItem]) -> list[tuple[str, int]]:
    return sorted((item.dish_id, item.quantity) for item in items)


def _snapshot_signature(items_snapshot: list[dict[str, Any]]) -> list[tuple[str, int]]:
    return sorted((str(item["dish_id"]), int(item["quantity"])) for item in items_snapshot)


def _serialize_order(order: Order, settings: Settings) -> OrderOut:
    threshold_paise = settings.high_value_confirm_threshold_inr * 100
    pricing_out = PricingBreakdownOut(
        subtotal_inr=paise_to_rupees(order.subtotal_paise),
        gst_inr=paise_to_rupees(order.gst_paise),
        gst_rate=settings.gst_rate,
        gst_applies_to_delivery_fee=settings.gst_applies_to_delivery_fee,
        delivery_fee_inr=paise_to_rupees(order.delivery_fee_paise),
        payable_total_inr=paise_to_rupees(order.total_paise),
        high_value_threshold_inr=settings.high_value_confirm_threshold_inr,
        requires_high_value_confirm=order.total_paise > threshold_paise,
        is_prototype_assumption=True,
    )
    sorted_items = sorted(order.items, key=lambda i: (i.dish_id, str(i.id)))
    sorted_events = sorted(order.events, key=lambda e: (e.created_at, str(e.id)))
    return OrderOut(
        id=order.id,
        restaurant_id=order.restaurant_id,
        restaurant_name=order.restaurant.name,
        confirmation_id=order.confirmation_id,
        status=order.status,  # type: ignore[arg-type]
        cancellable=order.status in CANCELLABLE_STATUSES,
        delivery_address=dict(order.delivery_address_snapshot),
        pricing=pricing_out,
        eta_minutes=order.eta_minutes,
        estimated_delivery_at=order.estimated_delivery_at,
        cancelled_reason=order.cancelled_reason,
        items=[
            OrderItemOut(
                dish_id=item.dish_id,
                dish_name=item.dish_name_snapshot,
                veg_type=item.veg_type_snapshot,  # type: ignore[arg-type]
                jain_friendly=item.jain_friendly_snapshot,
                allergens=list(item.allergens_snapshot),
                unit_price_inr=paise_to_rupees(item.unit_price_paise),
                quantity=item.quantity,
                line_total_inr=paise_to_rupees(item.line_total_paise),
            )
            for item in sorted_items
        ],
        events=[
            OrderEventOut(
                from_status=ev.from_status,  # type: ignore[arg-type]
                to_status=ev.to_status,  # type: ignore[arg-type]
                actor=ev.actor,
                note=ev.note,
                created_at=ev.created_at,
            )
            for ev in sorted_events
        ],
        created_at=order.created_at,
        updated_at=order.updated_at,
    )


async def _load_order_for_user(
    session: AsyncSession,
    order_id: str,
    user_id: UUID,
    *,
    populate_existing: bool = False,
) -> Order:
    stmt = (
        select(Order)
        .options(
            selectinload(Order.restaurant),
            selectinload(Order.items),
            selectinload(Order.events),
        )
        .where(Order.id == order_id, Order.user_id == user_id)
    )
    if populate_existing:
        stmt = stmt.execution_options(populate_existing=True)
    order = await session.scalar(stmt)
    if order is None:
        raise NotFoundError(f"Order '{order_id}' not found.")
    return order


async def _resolve_delivery_address(
    session: AsyncSession,
    principal: AuthenticatedPrincipal,
    address_id: UUID | None,
) -> tuple[UUID | None, dict[str, Any], float, float]:
    if address_id is not None:
        address = await session.scalar(
            select(Address).where(Address.id == address_id, Address.user_id == principal.user.id)
        )
        if address is None:
            raise NotFoundError("Delivery address not found.")
        return (
            address.id,
            {
                "id": str(address.id),
                "label": address.label,
                "city": address.city,
                "line1": address.line1,
                "lat": address.lat,
                "lng": address.lng,
            },
            address.lat,
            address.lng,
        )

    default_addr = await session.scalar(
        select(Address)
        .where(Address.user_id == principal.user.id)
        .order_by(Address.is_default.desc(), Address.created_at.asc())
        .limit(1)
    )
    if default_addr is not None:
        return (
            default_addr.id,
            {
                "id": str(default_addr.id),
                "label": default_addr.label,
                "city": default_addr.city,
                "line1": default_addr.line1,
                "lat": default_addr.lat,
                "lng": default_addr.lng,
            },
            default_addr.lat,
            default_addr.lng,
        )

    lat, lng = await resolve_city_centroid(session, principal.profile.city)
    return (
        None,
        {
            "label": "Default",
            "city": principal.profile.city,
            "line1": f"{principal.profile.city} City Center (default)",
            "lat": lat,
            "lng": lng,
        },
        lat,
        lng,
    )


async def preview_order(
    session: AsyncSession,
    principal: AuthenticatedPrincipal,
    payload: OrderPreviewRequest,
    *,
    now_utc: datetime,
    settings: Settings,
) -> OrderPreviewResponse:
    cart = await get_or_create_cart(session, principal.user.id, now_utc=now_utc)
    if not cart.items or cart.restaurant_id is None:
        raise PolicyViolationError("EMPTY_CART", "Cannot preview order with an empty cart.")

    restaurant = cart.restaurant
    if restaurant is None:
        raise NotFoundError("Cart restaurant not found.")

    assert_restaurant_orderable(
        restaurant,
        now_utc=now_utc,
        settings=settings,
        user_city=principal.profile.city,
    )

    items_snapshot: list[dict[str, Any]] = []
    subtotal_paise = 0
    max_prep = 0
    for item in sorted(cart.items, key=lambda i: (i.dish_id, str(i.id))):
        dish = item.dish
        if dish.restaurant_id != restaurant.id:
            raise ConflictError(
                "DIFFERENT_RESTAURANT",
                "Cart contains dishes from multiple restaurants.",
            )
        assert_dish_allowed(
            dish=dish,
            restaurant=restaurant,
            diet=principal.profile.diet,
            user_allergens=principal.profile.allergens,
            user_city=principal.profile.city,
            now_utc=now_utc,
            settings=settings,
        )
        line_total = dish.price_paise * item.quantity
        subtotal_paise += line_total
        max_prep = max(max_prep, dish.prep_minutes)
        items_snapshot.append(
            {
                "dish_id": dish.id,
                "dish_name": dish.name,
                "veg_type": dish.veg_type,
                "jain_friendly": dish.jain_friendly,
                "allergens": list(dish.allergens),
                "unit_price_inr": str(paise_to_rupees(dish.price_paise)),
                "unit_price_paise": dish.price_paise,
                "quantity": item.quantity,
                "line_total_inr": str(paise_to_rupees(line_total)),
                "line_total_paise": line_total,
            }
        )

    pricing = calculate_pricing(subtotal_paise, settings)
    assert_within_budget(pricing=pricing, budget_paise=principal.profile.budget_paise)

    addr_id, addr_snapshot, cust_lat, cust_lng = await _resolve_delivery_address(
        session, principal, payload.address_id
    )
    distance_km, eta_minutes = estimate_eta_minutes(
        prep_minutes=max_prep,
        restaurant_lat=restaurant.lat,
        restaurant_lng=restaurant.lng,
        customer_lat=cust_lat,
        customer_lng=cust_lng,
        settings=settings,
    )

    raw_confirm_token = generate_opaque_token(24)
    expires_at = now_utc + timedelta(minutes=settings.preview_token_ttl_minutes)
    confirmation = Confirmation(
        user_id=principal.user.id,
        cart_version=cart.version,
        restaurant_id=restaurant.id,
        address_id=addr_id,
        delivery_address_snapshot=addr_snapshot,
        items_snapshot=items_snapshot,
        subtotal_paise=pricing.subtotal_paise,
        gst_paise=pricing.gst_paise,
        delivery_fee_paise=pricing.delivery_fee_paise,
        total_paise=pricing.total_paise,
        pricing_config_snapshot=pricing.to_config_snapshot(),
        eta_minutes=eta_minutes,
        distance_km=distance_km,
        requires_high_value_confirm=pricing.requires_high_value_confirm,
        confirmation_token_hash=hash_token(raw_confirm_token),
        expires_at=expires_at,
        created_at=now_utc,
    )
    session.add(confirmation)
    await session.commit()

    return OrderPreviewResponse(
        confirmation_id=confirmation.id,
        confirmation_token=raw_confirm_token,
        expires_at=expires_at,
        cart_version=confirmation.cart_version,
        restaurant_id=restaurant.id,
        restaurant_name=restaurant.name,
        delivery_address=addr_snapshot,
        items=items_snapshot,
        pricing=serialize_pricing(pricing),
        eta_minutes=eta_minutes,
        distance_km=distance_km,
        requires_high_value_confirm=pricing.requires_high_value_confirm,
        exceeds_budget=(
            principal.profile.budget_paise is not None
            and pricing.total_paise > principal.profile.budget_paise
        ),
    )


async def place_order(
    session: AsyncSession,
    principal: AuthenticatedPrincipal,
    payload: PlaceOrderRequest,
    *,
    header_idempotency_key: str | None,
    now_utc: datetime,
    settings: Settings,
) -> tuple[OrderOut, bool]:
    """Place an order atomically. Returns `(order_out, created)`."""
    idem_key = (header_idempotency_key or payload.idempotency_key or "").strip() or None
    if idem_key is not None:
        existing_order = await session.scalar(
            select(Order)
            .options(
                selectinload(Order.restaurant),
                selectinload(Order.items),
                selectinload(Order.events),
            )
            .where(Order.user_id == principal.user.id, Order.idempotency_key == idem_key)
        )
        if existing_order is not None:
            return _serialize_order(existing_order, settings), False

    # User-scoped lookup prevents cross-user confirmation discovery/reuse.
    confirmation = await session.scalar(
        select(Confirmation).where(
            Confirmation.id == payload.confirmation_id,
            Confirmation.user_id == principal.user.id,
        )
    )
    if confirmation is None:
        raise NotFoundError("Confirmation not found.")

    if payload.confirmation_token is not None and not verify_token_hash(
        payload.confirmation_token, confirmation.confirmation_token_hash
    ):
        raise ConflictError(
            "INVALID_CONFIRMATION_TOKEN",
            "Confirmation token does not match confirmation ID.",
        )

    if confirmation.consumed_at is not None:
        raise ConflictError(
            "CONFIRMATION_ALREADY_USED",
            "This confirmation has already been used to place an order.",
        )

    if confirmation.expires_at <= now_utc:
        raise ConflictError(
            "CONFIRMATION_EXPIRED",
            "This confirmation has expired. Please preview your order again.",
        )

    cart: Cart = await get_or_create_cart(session, principal.user.id, now_utc=now_utc)
    if not cart.items or cart.restaurant_id != confirmation.restaurant_id:
        raise ConflictError(
            "CONFIRMATION_INVALIDATED",
            "Your cart changed after preview. Please preview your order again.",
        )
    if cart.version != confirmation.cart_version or _cart_signature(
        cart.items
    ) != _snapshot_signature(confirmation.items_snapshot):
        raise ConflictError(
            "CONFIRMATION_INVALIDATED",
            "Your cart was modified after preview. Please generate a new confirmation.",
        )

    restaurant = await session.scalar(
        select(Restaurant).where(Restaurant.id == confirmation.restaurant_id)
    )
    if restaurant is None:
        raise NotFoundError("Restaurant not found.")

    assert_restaurant_orderable(
        restaurant,
        now_utc=now_utc,
        settings=settings,
        user_city=principal.profile.city,
    )

    # Revalidate every dish live from DB against policy & pricing.
    live_subtotal = 0
    order_items_to_create: list[OrderItem] = []
    order_id = _generate_order_id()
    for item in sorted(cart.items, key=lambda i: (i.dish_id, str(i.id))):
        dish = await session.scalar(select(Dish).where(Dish.id == item.dish_id))
        if dish is None or dish.restaurant_id != restaurant.id:
            raise ConflictError(
                "CONFIRMATION_INVALIDATED",
                "Cart item is no longer available from this restaurant.",
            )
        assert_dish_allowed(
            dish=dish,
            restaurant=restaurant,
            diet=principal.profile.diet,
            user_allergens=principal.profile.allergens,
            user_city=principal.profile.city,
            now_utc=now_utc,
            settings=settings,
        )
        line_total = dish.price_paise * item.quantity
        live_subtotal += line_total
        order_items_to_create.append(
            OrderItem(
                order_id=order_id,
                dish_id=dish.id,
                dish_name_snapshot=dish.name,
                veg_type_snapshot=dish.veg_type,
                jain_friendly_snapshot=dish.jain_friendly,
                allergens_snapshot=list(dish.allergens),
                unit_price_paise=dish.price_paise,
                quantity=item.quantity,
                line_total_paise=line_total,
            )
        )

    pricing = calculate_pricing(live_subtotal, settings)
    if pricing.total_paise != confirmation.total_paise:
        raise ConflictError(
            "PRICING_CHANGED",
            "Authoritative pricing changed since preview. Please preview your order again.",
        )

    assert_within_budget(pricing=pricing, budget_paise=principal.profile.budget_paise)
    assert_high_value_confirmed(
        pricing=pricing,
        high_value_confirmed=payload.high_value_confirmed,
    )

    # Single-use atomic consume guard protects against concurrent double-submission.
    consume_res = await session.execute(
        update(Confirmation)
        .where(
            Confirmation.id == confirmation.id,
            Confirmation.user_id == principal.user.id,
            Confirmation.consumed_at.is_(None),
        )
        .values(consumed_at=now_utc)
    )
    if consume_res.rowcount != 1:
        await session.rollback()
        raise ConflictError(
            "CONFIRMATION_ALREADY_USED",
            "This confirmation has already been used to place an order.",
        )

    order = Order(
        id=order_id,
        user_id=principal.user.id,
        restaurant_id=restaurant.id,
        confirmation_id=confirmation.id,
        idempotency_key=idem_key,
        status="PLACED",
        delivery_address_snapshot=dict(confirmation.delivery_address_snapshot),
        subtotal_paise=pricing.subtotal_paise,
        gst_paise=pricing.gst_paise,
        delivery_fee_paise=pricing.delivery_fee_paise,
        total_paise=pricing.total_paise,
        eta_minutes=confirmation.eta_minutes,
        estimated_delivery_at=now_utc + timedelta(minutes=confirmation.eta_minutes),
        created_at=now_utc,
        updated_at=now_utc,
    )
    event = OrderEvent(
        order_id=order_id,
        from_status=None,
        to_status="PLACED",
        actor="user",
        note="Order placed with valid confirmation.",
        created_at=now_utc,
    )
    session.add(order)
    session.add_all(order_items_to_create)
    session.add(event)

    dest_lat = float(confirmation.delivery_address_snapshot.get("lat", restaurant.lat))
    dest_lng = float(confirmation.delivery_address_snapshot.get("lng", restaurant.lng))
    init_route = build_fallback_route(restaurant.lat, restaurant.lng, dest_lat, dest_lng)
    rider_lat, rider_lng, heading = interpolate_along_route(init_route.points, 0.0)
    session.add(
        OrderTracking(
            order_id=order_id,
            restaurant_lat=restaurant.lat,
            restaurant_lng=restaurant.lng,
            destination_lat=dest_lat,
            destination_lng=dest_lng,
            rider_lat=rider_lat,
            rider_lng=rider_lng,
            heading_deg=heading,
            route_points=init_route.points,
            route_source="fallback",
            osrm_attempted_at=None,
            distance_km=init_route.distance_km,
            progress=0.0,
            eta_minutes=confirmation.eta_minutes,
            updated_at=now_utc,
        )
    )

    await session.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
    cart.restaurant_id = None
    cart.version += 1
    cart.updated_at = now_utc

    await session.commit()
    loaded = await _load_order_for_user(session, order_id, principal.user.id)
    return _serialize_order(loaded, settings), True


async def list_orders(
    session: AsyncSession,
    principal: AuthenticatedPrincipal,
    *,
    settings: Settings,
) -> OrderListResponse:
    rows = (
        await session.scalars(
            select(Order)
            .options(
                selectinload(Order.restaurant),
                selectinload(Order.items),
                selectinload(Order.events),
            )
            .where(Order.user_id == principal.user.id)
            .order_by(Order.created_at.desc())
        )
    ).all()
    items = [_serialize_order(row, settings) for row in rows]
    return OrderListResponse(total=len(items), items=items)


async def get_order_detail(
    session: AsyncSession,
    principal: AuthenticatedPrincipal,
    order_id: str,
    *,
    settings: Settings,
) -> OrderOut:
    order = await _load_order_for_user(session, order_id, principal.user.id)
    return _serialize_order(order, settings)


async def get_order_tracking(
    session: AsyncSession,
    principal: AuthenticatedPrincipal,
    order_id: str,
    *,
    now_utc: datetime,
    settings: Settings,
) -> OrderTrackingResponse:
    """Return user-scoped simulated delivery tracking, lazily upgrading route via OSRM once."""
    order = await _load_order_for_user(session, order_id, principal.user.id)
    restaurant = order.restaurant
    tracking = await session.scalar(select(OrderTracking).where(OrderTracking.order_id == order.id))

    dirty = False
    if tracking is None:
        raw_lat = order.delivery_address_snapshot.get("lat")
        raw_lng = order.delivery_address_snapshot.get("lng")
        if raw_lat is not None and raw_lng is not None:
            dest_lat, dest_lng = float(raw_lat), float(raw_lng)
        else:
            dest_lat, dest_lng = await resolve_city_centroid(
                session, str(order.delivery_address_snapshot.get("city") or restaurant.city)
            )
        init_route = build_fallback_route(restaurant.lat, restaurant.lng, dest_lat, dest_lng)
        init_progress = 1.0 if order.status == "DELIVERED" else 0.0
        rider_lat, rider_lng, heading = interpolate_along_route(init_route.points, init_progress)
        tracking = OrderTracking(
            order_id=order.id,
            restaurant_lat=restaurant.lat,
            restaurant_lng=restaurant.lng,
            destination_lat=dest_lat,
            destination_lng=dest_lng,
            rider_lat=rider_lat,
            rider_lng=rider_lng,
            heading_deg=heading,
            route_points=init_route.points,
            route_source="fallback",
            osrm_attempted_at=None,
            distance_km=init_route.distance_km,
            progress=init_progress,
            eta_minutes=compute_remaining_eta_minutes(
                order_eta_minutes=order.eta_minutes,
                status=order.status,
                progress=init_progress,
            ),
            updated_at=now_utc,
        )
        session.add(tracking)
        dirty = True

    # Upgrade to OSRM road route once for active orders; graceful fallback on failure.
    if (
        tracking.osrm_attempted_at is None
        and settings.osrm_enabled
        and order.status not in TERMINAL_STATUSES
    ):
        osrm_route = await fetch_osrm_route(
            restaurant_lat=tracking.restaurant_lat,
            restaurant_lng=tracking.restaurant_lng,
            destination_lat=tracking.destination_lat,
            destination_lng=tracking.destination_lng,
            settings=settings,
        )
        tracking.route_points = osrm_route.points
        tracking.route_source = osrm_route.source
        tracking.distance_km = osrm_route.distance_km
        tracking.osrm_attempted_at = now_utc
        dirty = True

    # Compute smooth live position synchronized with lifecycle (frozen once CANCELLED/DELIVERED).
    if order.status != "CANCELLED":
        elapsed = max(0.0, (now_utc - order.updated_at).total_seconds())
        live_progress = compute_progress_for_status(
            status=order.status,
            elapsed_in_stage_seconds=elapsed,
            stage_interval_seconds=settings.order_stage_interval_seconds,
            current_progress=tracking.progress,
        )
        rider_lat, rider_lng, heading = interpolate_along_route(
            tracking.route_points, live_progress
        )
        remaining_eta = compute_remaining_eta_minutes(
            order_eta_minutes=order.eta_minutes,
            status=order.status,
            progress=live_progress,
        )
        if (
            abs(live_progress - tracking.progress) > 1e-4
            or rider_lat != tracking.rider_lat
            or rider_lng != tracking.rider_lng
            or remaining_eta != tracking.eta_minutes
        ):
            tracking.progress = round(live_progress, 4)
            tracking.rider_lat = rider_lat
            tracking.rider_lng = rider_lng
            tracking.heading_deg = heading
            tracking.eta_minutes = remaining_eta
            tracking.updated_at = now_utc
            dirty = True

    if dirty:
        await session.commit()

    addr = order.delivery_address_snapshot
    return OrderTrackingResponse(
        order_id=order.id,
        status=order.status,  # type: ignore[arg-type]
        cancellable=order.status in CANCELLABLE_STATUSES,
        restaurant=TrackingLocationOut(
            id=restaurant.id,
            name=restaurant.name,
            lat=tracking.restaurant_lat,
            lng=tracking.restaurant_lng,
            city=restaurant.city,
        ),
        destination=TrackingLocationOut(
            lat=tracking.destination_lat,
            lng=tracking.destination_lng,
            label=str(addr.get("label") or "Delivery"),
            city=str(addr.get("city") or restaurant.city),
            line1=str(addr.get("line1") or ""),
        ),
        rider=TrackingLocationOut(
            lat=tracking.rider_lat,
            lng=tracking.rider_lng,
            heading_deg=tracking.heading_deg,
        ),
        route=TrackingRouteOut(
            points=list(tracking.route_points),
            source=tracking.route_source,  # type: ignore[arg-type]
            distance_km=tracking.distance_km,
        ),
        progress=round(float(tracking.progress), 4),
        eta_minutes=int(tracking.eta_minutes),
        estimated_delivery_at=order.estimated_delivery_at,
        updated_at=tracking.updated_at,
    )


async def cancel_order(
    session: AsyncSession,
    principal: AuthenticatedPrincipal,
    order_id: str,
    payload: OrderCancelRequest,
    *,
    now_utc: datetime,
    settings: Settings,
) -> OrderOut:
    user_id = principal.user.id
    order = await _load_order_for_user(session, order_id, user_id)
    assert_order_cancellable(order.id, order.status)

    previous_status = order.status
    # Guarded atomic update prevents racing with background status simulator.
    res = await session.execute(
        update(Order)
        .where(
            Order.id == order.id,
            Order.user_id == user_id,
            Order.status.in_(tuple(CANCELLABLE_STATUSES)),
        )
        .values(
            status="CANCELLED",
            cancelled_reason=payload.reason,
            updated_at=now_utc,
        )
    )
    if res.rowcount != 1:
        await session.rollback()
        refreshed = await _load_order_for_user(session, order_id, user_id, populate_existing=True)
        assert_order_cancellable(refreshed.id, refreshed.status)

    session.add(
        OrderEvent(
            order_id=order_id,
            from_status=previous_status,
            to_status="CANCELLED",
            actor="user",
            note=payload.reason or "Cancelled by customer.",
            created_at=now_utc,
        )
    )
    tracking = await session.scalar(select(OrderTracking).where(OrderTracking.order_id == order_id))
    if tracking is not None:
        tracking.eta_minutes = 0
        tracking.updated_at = now_utc
    await session.commit()
    loaded = await _load_order_for_user(session, order_id, user_id, populate_existing=True)
    return _serialize_order(loaded, settings)

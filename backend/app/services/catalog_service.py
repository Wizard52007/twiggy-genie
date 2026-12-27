"""Catalog search, menu filtering, ETA estimation, and policy annotation services."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import NotFoundError
from app.models.catalog import Dish, Restaurant
from app.models.user import User
from app.schemas.catalog import (
    DishOut,
    MenuResponse,
    RestaurantListResponse,
    RestaurantOut,
)
from app.services.auth_service import resolve_city_centroid
from app.services.geo import estimate_eta_minutes, is_within_open_hours
from app.services.policy import (
    evaluate_dish_eligibility,
    find_allergen_conflicts,
    is_dish_diet_compatible,
    normalize_allergens,
    normalize_diet,
)
from app.services.pricing import calculate_pricing, paise_to_rupees


def eta_assumptions_payload(settings: Settings) -> dict[str, object]:
    return {
        "formula": "prep_minutes + max(handoff_minutes, ceil(haversine_km / speed_kmph * 60))",
        "delivery_speed_kmph": settings.delivery_speed_kmph,
        "delivery_handoff_minutes": settings.delivery_handoff_minutes,
        "is_prototype_assumption": True,
    }


async def resolve_customer_coords(
    session: AsyncSession,
    *,
    user: User | None,
    city: str | None,
    lat: float | None,
    lng: float | None,
) -> tuple[float, float] | None:
    if lat is not None and lng is not None:
        return lat, lng
    if user is not None:
        default_addr = next((a for a in user.addresses if a.is_default), None)
        if default_addr is not None:
            return default_addr.lat, default_addr.lng
        if user.addresses:
            return user.addresses[0].lat, user.addresses[0].lng
        if user.profile is not None:
            return await resolve_city_centroid(session, user.profile.city)
    if city:
        return await resolve_city_centroid(session, city)
    return None


def serialize_restaurant(
    restaurant: Restaurant,
    *,
    now_utc: datetime,
    settings: Settings,
    customer_coords: tuple[float, float] | None,
    min_prep_minutes: int | None = None,
) -> RestaurantOut:
    within_hours = is_within_open_hours(
        restaurant.open_time,
        restaurant.close_time,
        now_utc,
        tz_name=settings.default_timezone,
    )
    distance_km: Decimal | None = None
    eta_estimate: int | None = None
    if customer_coords is not None:
        dist, eta = estimate_eta_minutes(
            prep_minutes=min_prep_minutes if min_prep_minutes is not None else 15,
            restaurant_lat=restaurant.lat,
            restaurant_lng=restaurant.lng,
            customer_lat=customer_coords[0],
            customer_lng=customer_coords[1],
            settings=settings,
        )
        distance_km = dist
        eta_estimate = eta

    return RestaurantOut(
        id=restaurant.id,
        name=restaurant.name,
        city=restaurant.city,
        cuisine=restaurant.cuisine,
        untrusted_description=restaurant.description,
        lat=restaurant.lat,
        lng=restaurant.lng,
        rating=restaurant.rating,
        open_hours=restaurant.open_hours,
        is_overnight=restaurant.is_overnight,
        is_open=restaurant.is_open,
        within_open_hours=within_hours,
        price_band=restaurant.price_band,
        distance_km=distance_km,
        eta_estimate_minutes=eta_estimate,
    )


def serialize_dish(
    dish: Dish,
    restaurant: Restaurant,
    *,
    user_diet: str,
    user_allergens: list[str],
    user_city: str | None,
    now_utc: datetime,
    settings: Settings,
    customer_coords: tuple[float, float] | None,
) -> DishOut:
    eligibility = evaluate_dish_eligibility(
        dish=dish,
        restaurant=restaurant,
        diet=user_diet,
        user_allergens=user_allergens,
        user_city=user_city,
        now_utc=now_utc,
        settings=settings,
    )
    distance_km: Decimal | None = None
    eta_minutes: int | None = None
    if customer_coords is not None:
        distance_km, eta_minutes = estimate_eta_minutes(
            prep_minutes=dish.prep_minutes,
            restaurant_lat=restaurant.lat,
            restaurant_lng=restaurant.lng,
            customer_lat=customer_coords[0],
            customer_lng=customer_coords[1],
            settings=settings,
        )
    pricing = calculate_pricing(dish.price_paise, settings)
    return DishOut(
        id=dish.id,
        restaurant_id=dish.restaurant_id,
        restaurant_name=restaurant.name,
        restaurant_city=restaurant.city,
        restaurant_cuisine=restaurant.cuisine,
        restaurant_is_open=restaurant.is_open,
        name=dish.name,
        veg_type=dish.veg_type,  # type: ignore[arg-type]
        jain_friendly=dish.jain_friendly,
        spice_level=dish.spice_level,
        allergens=list(dish.allergens),
        price_inr=paise_to_rupees(dish.price_paise),
        estimated_single_item_payable_inr=paise_to_rupees(pricing.total_paise),
        prep_minutes=dish.prep_minutes,
        rating=dish.rating,
        distance_km=distance_km,
        eta_estimate_minutes=eta_minutes,
        eligible_for_user=eligibility.eligible,
        blocked_reasons=eligibility.blocked_reasons,
        allergen_conflicts=eligibility.allergen_conflicts,
    )


def _dish_matches_filters(
    dish: Dish,
    restaurant: Restaurant,
    *,
    effective_diet: str | None,
    excluded_allergens: list[str],
    max_price_paise: int | None,
    min_rating: Decimal | None,
    max_eta: int | None,
    spice_level: int | None,
    min_spice: int | None,
    max_spice: int | None,
    query: str | None,
    customer_coords: tuple[float, float] | None,
    settings: Settings,
) -> bool:
    if effective_diet and not is_dish_diet_compatible(
        veg_type=dish.veg_type,
        jain_friendly=dish.jain_friendly,
        diet=effective_diet,
    ):
        return False
    if excluded_allergens and find_allergen_conflicts(
        dish_allergens=dish.allergens,
        user_allergens=excluded_allergens,
    ):
        return False
    if max_price_paise is not None and dish.price_paise > max_price_paise:
        return False
    if min_rating is not None and dish.rating < min_rating:
        return False
    if spice_level is not None and dish.spice_level != spice_level:
        return False
    if min_spice is not None and dish.spice_level < min_spice:
        return False
    if max_spice is not None and dish.spice_level > max_spice:
        return False
    if query and query.strip().lower() not in dish.name.lower():
        return False
    if max_eta is not None and customer_coords is not None:
        _, eta = estimate_eta_minutes(
            prep_minutes=dish.prep_minutes,
            restaurant_lat=restaurant.lat,
            restaurant_lng=restaurant.lng,
            customer_lat=customer_coords[0],
            customer_lng=customer_coords[1],
            settings=settings,
        )
        if eta > max_eta:
            return False
    return True


async def list_restaurants(
    session: AsyncSession,
    *,
    user: User | None,
    now_utc: datetime,
    settings: Settings,
    city: str | None = None,
    cuisine: str | None = None,
    query: str | None = None,
    open_only: bool = True,
    diet: str | None = None,
    max_price: int | None = None,
    min_rating: Decimal | None = None,
    max_eta: int | None = None,
    spice_level: int | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    exclude_allergens: list[str] | None = None,
    lat: float | None = None,
    lng: float | None = None,
    limit: int = 20,
    offset: int = 0,
) -> RestaurantListResponse:
    effective_city = city
    if effective_city is None and user is not None and user.profile is not None:
        effective_city = user.profile.city

    effective_diet: str | None = None
    if diet is not None:
        effective_diet = normalize_diet(diet)
    elif user is not None and user.profile is not None:
        effective_diet = user.profile.diet

    merged_allergens = normalize_allergens(
        [
            *(exclude_allergens or []),
            *(user.profile.allergens if user is not None and user.profile is not None else []),
        ]
    )

    stmt = select(Restaurant)
    if effective_city:
        stmt = stmt.where(Restaurant.city.ilike(effective_city.strip()))
    if cuisine:
        stmt = stmt.where(Restaurant.cuisine.ilike(cuisine.strip()))
    if open_only:
        stmt = stmt.where(Restaurant.is_open.is_(True))
    if min_rating is not None:
        stmt = stmt.where(Restaurant.rating >= min_rating)
    if query and query.strip():
        needle = f"%{query.strip()}%"
        # Search both name and cuisine; never infer cuisine from restaurant name.
        stmt = stmt.where(Restaurant.name.ilike(needle) | Restaurant.cuisine.ilike(needle))

    restaurants = (
        await session.scalars(stmt.order_by(Restaurant.rating.desc(), Restaurant.id.asc()))
    ).all()

    customer_coords = await resolve_customer_coords(
        session,
        user=user,
        city=effective_city,
        lat=lat,
        lng=lng,
    )

    needs_dish_filter = any(
        val is not None
        for val in (effective_diet, max_price, max_eta, spice_level, min_spice, max_spice)
    ) or bool(merged_allergens)

    restaurant_ids = [r.id for r in restaurants]
    dishes_by_restaurant: dict[str, list[Dish]] = defaultdict(list)
    if restaurant_ids:
        all_dishes = (
            await session.scalars(select(Dish).where(Dish.restaurant_id.in_(restaurant_ids)))
        ).all()
        for dish in all_dishes:
            dishes_by_restaurant[dish.restaurant_id].append(dish)

    max_price_paise = max_price * 100 if max_price is not None else None
    matched: list[RestaurantOut] = []
    for rest in restaurants:
        rest_dishes = dishes_by_restaurant.get(rest.id, [])
        if needs_dish_filter:
            matching_dishes = [
                d
                for d in rest_dishes
                if _dish_matches_filters(
                    d,
                    rest,
                    effective_diet=effective_diet,
                    excluded_allergens=merged_allergens,
                    max_price_paise=max_price_paise,
                    min_rating=None,
                    max_eta=max_eta,
                    spice_level=spice_level,
                    min_spice=min_spice,
                    max_spice=max_spice,
                    query=None,
                    customer_coords=customer_coords,
                    settings=settings,
                )
            ]
            if not matching_dishes:
                continue
            min_prep = min(d.prep_minutes for d in matching_dishes)
        else:
            min_prep = min((d.prep_minutes for d in rest_dishes), default=15)

        out = serialize_restaurant(
            rest,
            now_utc=now_utc,
            settings=settings,
            customer_coords=customer_coords,
            min_prep_minutes=min_prep,
        )
        if (
            max_eta is not None
            and out.eta_estimate_minutes is not None
            and out.eta_estimate_minutes > max_eta
        ):
            continue
        matched.append(out)

    total = len(matched)
    paged = matched[offset : offset + limit]
    return RestaurantListResponse(
        total=total,
        items=paged,
        eta_assumptions=eta_assumptions_payload(settings),
    )


async def get_restaurant_detail(
    session: AsyncSession,
    restaurant_id: str,
    *,
    user: User | None,
    now_utc: datetime,
    settings: Settings,
    lat: float | None = None,
    lng: float | None = None,
) -> RestaurantOut:
    restaurant = await session.scalar(select(Restaurant).where(Restaurant.id == restaurant_id))
    if restaurant is None:
        raise NotFoundError(f"Restaurant '{restaurant_id}' not found.")

    dishes = (
        await session.scalars(select(Dish.prep_minutes).where(Dish.restaurant_id == restaurant_id))
    ).all()
    min_prep = min(dishes) if dishes else 15

    coords = await resolve_customer_coords(
        session,
        user=user,
        city=restaurant.city,
        lat=lat,
        lng=lng,
    )
    return serialize_restaurant(
        restaurant,
        now_utc=now_utc,
        settings=settings,
        customer_coords=coords,
        min_prep_minutes=min_prep,
    )


async def get_restaurant_menu(
    session: AsyncSession,
    restaurant_id: str,
    *,
    user: User | None,
    now_utc: datetime,
    settings: Settings,
    diet: str | None = None,
    max_price: int | None = None,
    min_rating: Decimal | None = None,
    max_eta: int | None = None,
    spice_level: int | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    exclude_allergens: list[str] | None = None,
    query: str | None = None,
    safe_for_user: bool = True,
    lat: float | None = None,
    lng: float | None = None,
) -> MenuResponse:
    restaurant = await session.scalar(select(Restaurant).where(Restaurant.id == restaurant_id))
    if restaurant is None:
        raise NotFoundError(f"Restaurant '{restaurant_id}' not found.")

    user_diet = (
        normalize_diet(diet)
        if diet is not None
        else (user.profile.diet if user is not None and user.profile is not None else "nonveg")
    )
    user_allergens = (
        list(user.profile.allergens) if user is not None and user.profile is not None else []
    )
    user_city = user.profile.city if user is not None and user.profile is not None else None

    coords = await resolve_customer_coords(
        session,
        user=user,
        city=restaurant.city,
        lat=lat,
        lng=lng,
    )

    dishes = (
        await session.scalars(
            select(Dish)
            .where(Dish.restaurant_id == restaurant_id)
            .order_by(Dish.rating.desc(), Dish.id.asc())
        )
    ).all()

    filter_diet = user_diet if (safe_for_user or diet is not None) else None
    filter_allergens = normalize_allergens(
        [*(exclude_allergens or []), *(user_allergens if safe_for_user else [])]
    )
    max_price_paise = max_price * 100 if max_price is not None else None

    filtered: list[DishOut] = []
    for dish in dishes:
        if not _dish_matches_filters(
            dish,
            restaurant,
            effective_diet=filter_diet,
            excluded_allergens=filter_allergens,
            max_price_paise=max_price_paise,
            min_rating=min_rating,
            max_eta=max_eta,
            spice_level=spice_level,
            min_spice=min_spice,
            max_spice=max_spice,
            query=query,
            customer_coords=coords,
            settings=settings,
        ):
            continue
        filtered.append(
            serialize_dish(
                dish,
                restaurant,
                user_diet=user_diet,
                user_allergens=user_allergens,
                user_city=user_city,
                now_utc=now_utc,
                settings=settings,
                customer_coords=coords,
            )
        )

    min_prep = min((d.prep_minutes for d in dishes), default=15)
    rest_out = serialize_restaurant(
        restaurant,
        now_utc=now_utc,
        settings=settings,
        customer_coords=coords,
        min_prep_minutes=min_prep,
    )
    return MenuResponse(
        restaurant=rest_out,
        total=len(filtered),
        dishes=filtered,
        eta_assumptions=eta_assumptions_payload(settings),
    )


async def get_dish_detail(
    session: AsyncSession,
    dish_id: str,
    *,
    user: User | None,
    now_utc: datetime,
    settings: Settings,
    lat: float | None = None,
    lng: float | None = None,
) -> DishOut:
    dish = await session.scalar(select(Dish).where(Dish.id == dish_id))
    if dish is None:
        raise NotFoundError(f"Dish '{dish_id}' not found.")
    restaurant = await session.scalar(select(Restaurant).where(Restaurant.id == dish.restaurant_id))
    if restaurant is None:
        raise NotFoundError(f"Restaurant '{dish.restaurant_id}' not found.")

    user_diet = user.profile.diet if user is not None and user.profile is not None else "nonveg"
    user_allergens = (
        list(user.profile.allergens) if user is not None and user.profile is not None else []
    )
    user_city = user.profile.city if user is not None and user.profile is not None else None
    coords = await resolve_customer_coords(
        session,
        user=user,
        city=restaurant.city,
        lat=lat,
        lng=lng,
    )
    return serialize_dish(
        dish,
        restaurant,
        user_diet=user_diet,
        user_allergens=user_allergens,
        user_city=user_city,
        now_utc=now_utc,
        settings=settings,
        customer_coords=coords,
    )

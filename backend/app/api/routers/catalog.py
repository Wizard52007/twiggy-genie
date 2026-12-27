"""Restaurant, menu, and dish catalog endpoints with policy & ETA filtering."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_now, get_optional_principal
from app.core.config import Settings, get_settings
from app.core.db import get_db_session
from app.schemas.catalog import DishOut, MenuResponse, RestaurantListResponse, RestaurantOut
from app.services.auth_service import AuthenticatedPrincipal
from app.services.catalog_service import (
    get_dish_detail,
    get_restaurant_detail,
    get_restaurant_menu,
    list_restaurants,
)

router = APIRouter(tags=["catalog"])


@router.get("/restaurants", response_model=RestaurantListResponse, summary="Search restaurants")
async def search_restaurants(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    now_utc: Annotated[datetime, Depends(get_now)],
    principal: Annotated[AuthenticatedPrincipal | None, Depends(get_optional_principal)],
    city: str | None = None,
    cuisine: str | None = None,
    query: str | None = None,
    open_only: bool = True,
    diet: str | None = None,
    max_price: Annotated[int | None, Query(gt=0)] = None,
    min_rating: Annotated[Decimal | None, Query(ge=0, le=5)] = None,
    max_eta: Annotated[int | None, Query(gt=0)] = None,
    spice_level: Annotated[int | None, Query(ge=0, le=5)] = None,
    min_spice: Annotated[int | None, Query(ge=0, le=5)] = None,
    max_spice: Annotated[int | None, Query(ge=0, le=5)] = None,
    exclude_allergens: Annotated[list[str] | None, Query()] = None,
    lat: Annotated[float | None, Query(ge=-90, le=90)] = None,
    lng: Annotated[float | None, Query(ge=-180, le=180)] = None,
    limit: Annotated[int, Query(ge=1, le=120)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> RestaurantListResponse:
    return await list_restaurants(
        session,
        user=principal.user if principal is not None else None,
        now_utc=now_utc,
        settings=settings,
        city=city,
        cuisine=cuisine,
        query=query,
        open_only=open_only,
        diet=diet,
        max_price=max_price,
        min_rating=min_rating,
        max_eta=max_eta,
        spice_level=spice_level,
        min_spice=min_spice,
        max_spice=max_spice,
        exclude_allergens=exclude_allergens,
        lat=lat,
        lng=lng,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/restaurants/{restaurant_id}",
    response_model=RestaurantOut,
    summary="Get restaurant details",
)
async def get_restaurant(
    restaurant_id: str,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    now_utc: Annotated[datetime, Depends(get_now)],
    principal: Annotated[AuthenticatedPrincipal | None, Depends(get_optional_principal)],
    lat: Annotated[float | None, Query(ge=-90, le=90)] = None,
    lng: Annotated[float | None, Query(ge=-180, le=180)] = None,
) -> RestaurantOut:
    return await get_restaurant_detail(
        session,
        restaurant_id,
        user=principal.user if principal is not None else None,
        now_utc=now_utc,
        settings=settings,
        lat=lat,
        lng=lng,
    )


@router.get(
    "/restaurants/{restaurant_id}/menu",
    response_model=MenuResponse,
    summary="Get restaurant menu with dietary/allergen filtering",
)
async def get_menu(
    restaurant_id: str,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    now_utc: Annotated[datetime, Depends(get_now)],
    principal: Annotated[AuthenticatedPrincipal | None, Depends(get_optional_principal)],
    diet: str | None = None,
    max_price: Annotated[int | None, Query(gt=0)] = None,
    min_rating: Annotated[Decimal | None, Query(ge=0, le=5)] = None,
    max_eta: Annotated[int | None, Query(gt=0)] = None,
    spice_level: Annotated[int | None, Query(ge=0, le=5)] = None,
    min_spice: Annotated[int | None, Query(ge=0, le=5)] = None,
    max_spice: Annotated[int | None, Query(ge=0, le=5)] = None,
    exclude_allergens: Annotated[list[str] | None, Query()] = None,
    query: str | None = None,
    safe_for_user: bool = True,
    lat: Annotated[float | None, Query(ge=-90, le=90)] = None,
    lng: Annotated[float | None, Query(ge=-180, le=180)] = None,
) -> MenuResponse:
    return await get_restaurant_menu(
        session,
        restaurant_id,
        user=principal.user if principal is not None else None,
        now_utc=now_utc,
        settings=settings,
        diet=diet,
        max_price=max_price,
        min_rating=min_rating,
        max_eta=max_eta,
        spice_level=spice_level,
        min_spice=min_spice,
        max_spice=max_spice,
        exclude_allergens=exclude_allergens,
        query=query,
        safe_for_user=safe_for_user,
        lat=lat,
        lng=lng,
    )


@router.get("/dishes/{dish_id}", response_model=DishOut, summary="Get dish details")
async def get_dish(
    dish_id: str,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    now_utc: Annotated[datetime, Depends(get_now)],
    principal: Annotated[AuthenticatedPrincipal | None, Depends(get_optional_principal)],
    lat: Annotated[float | None, Query(ge=-90, le=90)] = None,
    lng: Annotated[float | None, Query(ge=-180, le=180)] = None,
) -> DishOut:
    return await get_dish_detail(
        session,
        dish_id,
        user=principal.user if principal is not None else None,
        now_utc=now_utc,
        settings=settings,
        lat=lat,
        lng=lng,
    )

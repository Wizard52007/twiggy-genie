"""User-isolated cart management endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_principal, get_now
from app.core.config import Settings, get_settings
from app.core.db import get_db_session
from app.schemas.commerce import CartItemAddRequest, CartItemUpdateRequest, CartOut
from app.services.auth_service import AuthenticatedPrincipal
from app.services.cart_service import (
    add_cart_item,
    delete_cart_item,
    get_cart_view,
    update_cart_item,
)

router = APIRouter(prefix="/cart", tags=["cart"])


@router.get("", response_model=CartOut, summary="View the authenticated user's cart")
async def view_cart(
    principal: Annotated[AuthenticatedPrincipal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    now_utc: Annotated[datetime, Depends(get_now)],
) -> CartOut:
    return await get_cart_view(session, principal, now_utc=now_utc, settings=settings)


@router.post(
    "/items",
    response_model=CartOut,
    status_code=status.HTTP_201_CREATED,
    summary="Add a dish to the cart with policy and budget enforcement",
)
async def add_item(
    payload: CartItemAddRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    now_utc: Annotated[datetime, Depends(get_now)],
) -> CartOut:
    return await add_cart_item(session, principal, payload, now_utc=now_utc, settings=settings)


@router.patch(
    "/items/{item_id}",
    response_model=CartOut,
    summary="Update quantity for a cart item",
)
async def patch_item(
    item_id: UUID,
    payload: CartItemUpdateRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    now_utc: Annotated[datetime, Depends(get_now)],
) -> CartOut:
    return await update_cart_item(
        session,
        principal,
        item_id,
        payload,
        now_utc=now_utc,
        settings=settings,
    )


@router.delete(
    "/items/{item_id}",
    response_model=CartOut,
    summary="Remove an item from the cart",
)
async def remove_item(
    item_id: UUID,
    principal: Annotated[AuthenticatedPrincipal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    now_utc: Annotated[datetime, Depends(get_now)],
) -> CartOut:
    return await delete_cart_item(
        session,
        principal,
        item_id,
        now_utc=now_utc,
        settings=settings,
    )

"""Order preview, confirmation-bound placement, listing, tracking, and cancellation."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_principal, get_now
from app.core.config import Settings, get_settings
from app.core.db import get_db_session
from app.schemas.commerce import (
    OrderCancelRequest,
    OrderListResponse,
    OrderOut,
    OrderPreviewRequest,
    OrderPreviewResponse,
    OrderTrackingResponse,
    PlaceOrderRequest,
)
from app.services.auth_service import AuthenticatedPrincipal
from app.services.order_service import (
    cancel_order,
    get_order_detail,
    get_order_tracking,
    list_orders,
    place_order,
    preview_order,
)

router = APIRouter(prefix="/orders", tags=["orders"])


@router.post(
    "/preview",
    response_model=OrderPreviewResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Preview order and issue a single-use confirmation ID",
)
async def create_order_preview(
    principal: Annotated[AuthenticatedPrincipal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    now_utc: Annotated[datetime, Depends(get_now)],
    payload: OrderPreviewRequest | None = None,
) -> OrderPreviewResponse:
    return await preview_order(
        session,
        principal,
        payload or OrderPreviewRequest(),
        now_utc=now_utc,
        settings=settings,
    )


@router.post(
    "",
    response_model=OrderOut,
    status_code=status.HTTP_201_CREATED,
    summary="Place an order using a valid, unconsumed confirmation ID",
)
async def create_order(
    payload: PlaceOrderRequest,
    response: Response,
    principal: Annotated[AuthenticatedPrincipal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    now_utc: Annotated[datetime, Depends(get_now)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> OrderOut:
    order_out, created = await place_order(
        session,
        principal,
        payload,
        header_idempotency_key=idempotency_key,
        now_utc=now_utc,
        settings=settings,
    )
    if not created:
        response.status_code = status.HTTP_200_OK
    return order_out


@router.get("", response_model=OrderListResponse, summary="List the authenticated user's orders")
async def get_orders(
    principal: Annotated[AuthenticatedPrincipal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> OrderListResponse:
    return await list_orders(session, principal, settings=settings)


@router.get("/{order_id}", response_model=OrderOut, summary="Track a single order")
async def get_order(
    order_id: str,
    principal: Annotated[AuthenticatedPrincipal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> OrderOut:
    return await get_order_detail(session, principal, order_id, settings=settings)


@router.get(
    "/{order_id}/tracking",
    response_model=OrderTrackingResponse,
    summary="Get simulated live delivery tracking and route for an order",
)
async def get_live_order_tracking(
    order_id: str,
    principal: Annotated[AuthenticatedPrincipal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    now_utc: Annotated[datetime, Depends(get_now)],
) -> OrderTrackingResponse:
    return await get_order_tracking(
        session,
        principal,
        order_id,
        now_utc=now_utc,
        settings=settings,
    )


@router.post("/{order_id}/cancel", response_model=OrderOut, summary="Cancel an order")
async def cancel_user_order(
    order_id: str,
    principal: Annotated[AuthenticatedPrincipal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    now_utc: Annotated[datetime, Depends(get_now)],
    payload: OrderCancelRequest | None = None,
) -> OrderOut:
    return await cancel_order(
        session,
        principal,
        order_id,
        payload or OrderCancelRequest(),
        now_utc=now_utc,
        settings=settings,
    )

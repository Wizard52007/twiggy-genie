"""Async background order-status simulator with deterministic test hooks.

Advances non-terminal orders along:
`PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED`.

Uses guarded conditional UPDATEs so simulator ticks cannot overwrite a
concurrent customer cancellation, and exposes `tick_once()` so tests run
deterministically without arbitrary long sleeps.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from contextlib import suppress
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from app.core.clock import ClockFn, system_utc_now
from app.models.commerce import Order, OrderEvent, OrderTracking
from app.services.policy import TERMINAL_STATUSES, next_order_status
from app.services.routing import (
    compute_progress_for_status,
    compute_remaining_eta_minutes,
    interpolate_along_route,
)

logger = logging.getLogger(__name__)


async def _sync_tracking_for_transition(
    session: AsyncSession,
    order: Order,
    *,
    new_status: str,
    now_utc: datetime,
) -> None:
    tracking = await session.scalar(select(OrderTracking).where(OrderTracking.order_id == order.id))
    if tracking is None:
        return
    if new_status == "DELIVERED":
        lat, lng, heading = interpolate_along_route(tracking.route_points, 1.0)
        tracking.progress = 1.0
        tracking.rider_lat = lat
        tracking.rider_lng = lng
        tracking.heading_deg = heading
        tracking.eta_minutes = 0
        tracking.updated_at = now_utc
    elif new_status == "OUT_FOR_DELIVERY":
        lat, lng, heading = interpolate_along_route(tracking.route_points, 0.0)
        tracking.progress = 0.0
        tracking.rider_lat = lat
        tracking.rider_lng = lng
        tracking.heading_deg = heading
        tracking.eta_minutes = compute_remaining_eta_minutes(
            order_eta_minutes=order.eta_minutes,
            status=new_status,
            progress=0.0,
        )
        tracking.updated_at = now_utc


async def _advance_rider_position(
    session: AsyncSession,
    order: Order,
    *,
    stage_interval_seconds: float,
    now_utc: datetime,
) -> bool:
    """Smoothly progress rider along route while `OUT_FOR_DELIVERY`.

    Does NOT update `Order.updated_at` so stage duration timers stay exact.
    """
    if order.status != "OUT_FOR_DELIVERY":
        return False
    tracking = order.tracking
    if tracking is None:
        return False
    elapsed = (now_utc - order.updated_at).total_seconds()
    new_progress = compute_progress_for_status(
        status=order.status,
        elapsed_in_stage_seconds=elapsed,
        stage_interval_seconds=stage_interval_seconds,
        current_progress=tracking.progress,
    )
    if new_progress <= tracking.progress + 1e-4:
        return False
    lat, lng, heading = interpolate_along_route(tracking.route_points, new_progress)
    tracking.progress = round(new_progress, 4)
    tracking.rider_lat = lat
    tracking.rider_lng = lng
    tracking.heading_deg = heading
    tracking.eta_minutes = compute_remaining_eta_minutes(
        order_eta_minutes=order.eta_minutes,
        status=order.status,
        progress=new_progress,
    )
    tracking.updated_at = now_utc
    await session.commit()
    return True


async def advance_order_once(
    session: AsyncSession,
    order_id: str,
    *,
    now_utc: datetime,
    actor: str = "simulator",
    note: str | None = None,
) -> str | None:
    """Advance one order by a single lifecycle step using a guarded update.

    Returns the new status if advanced, or `None` if already terminal/raced.
    """
    order = await session.scalar(select(Order).where(Order.id == order_id))
    if order is None:
        return None
    from_status = order.status
    to_status = next_order_status(from_status)
    if to_status is None:
        return None

    res = await session.execute(
        update(Order)
        .where(Order.id == order.id, Order.status == from_status)
        .values(status=to_status, updated_at=now_utc)
    )
    if res.rowcount != 1:
        return None

    session.add(
        OrderEvent(
            order_id=order.id,
            from_status=from_status,
            to_status=to_status,
            actor=actor,
            note=note or f"Order moved to {to_status}.",
            created_at=now_utc,
        )
    )
    await _sync_tracking_for_transition(
        session,
        order,
        new_status=to_status,
        now_utc=now_utc,
    )
    await session.commit()
    return to_status


async def tick_once(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    stage_interval_seconds: float,
    now_utc: datetime | None = None,
) -> list[tuple[str, str]]:
    """Advance non-terminal orders and smoothly update rider coordinates."""
    current_time = now_utc or system_utc_now()
    advanced: list[tuple[str, str]] = []

    async with session_factory() as session:
        active_orders = (
            await session.scalars(
                select(Order)
                .options(selectinload(Order.tracking))
                .where(Order.status.not_in(tuple(TERMINAL_STATUSES)))
            )
        ).all()
        for order in active_orders:
            elapsed = (current_time - order.updated_at).total_seconds()
            if elapsed < stage_interval_seconds:
                await _advance_rider_position(
                    session,
                    order,
                    stage_interval_seconds=stage_interval_seconds,
                    now_utc=current_time,
                )
                continue
            new_status = await advance_order_once(
                session,
                order.id,
                now_utc=current_time,
                actor="simulator",
            )
            if new_status is not None:
                advanced.append((order.id, new_status))

    return advanced


class OrderSimulatorRunner:
    """Lifecycle-managed asyncio background task advancing simulated orders."""

    def __init__(
        self,
        session_factory_provider: Callable[[], async_sessionmaker[AsyncSession]],
        *,
        stage_interval_seconds: float,
        poll_seconds: float,
        clock: ClockFn = system_utc_now,
    ) -> None:
        self._session_factory_provider = session_factory_provider
        self._stage_interval_seconds = stage_interval_seconds
        self._poll_seconds = poll_seconds
        self._clock = clock
        self._stop_event = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        if self._task is not None and not self._task.done():
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._run_loop(), name="order-status-simulator")

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task is None:
            return
        self._task.cancel()
        with suppress(asyncio.CancelledError):
            await self._task
        self._task = None

    async def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                await tick_once(
                    self._session_factory_provider(),
                    stage_interval_seconds=self._stage_interval_seconds,
                    now_utc=self._clock(),
                )
            except Exception:
                logger.exception("Order simulator tick failed")
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=self._poll_seconds)
            except TimeoutError:
                continue

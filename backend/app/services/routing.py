"""Delivery routing (OSRM + deterministic fallback) and route interpolation helpers.

All coordinates are strictly validated `[lat, lng]` pairs anchored to the actual
restaurant and customer destination coordinates — never random locations.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

import httpx

from app.core.config import Settings
from app.services.geo import haversine_km

logger = logging.getLogger(__name__)

RouteSource = Literal["osrm", "fallback"]
_MAX_ROUTE_POINTS = 180
_FALLBACK_SEGMENTS = 24


@dataclass(frozen=True)
class DeliveryRoute:
    points: list[list[float]]
    source: RouteSource
    distance_km: Decimal


def _valid_coord(lat: float, lng: float) -> bool:
    return (
        math.isfinite(lat)
        and math.isfinite(lng)
        and -90.0 <= lat <= 90.0
        and -180.0 <= lng <= 180.0
    )


def _round_coord(lat: float, lng: float) -> list[float]:
    return [round(float(lat), 6), round(float(lng), 6)]


def _simplify_polyline(
    points: list[list[float]], max_points: int = _MAX_ROUTE_POINTS
) -> list[list[float]]:
    """Evenly downsample very dense polylines while always keeping start & end."""
    if len(points) <= max_points:
        return points
    step = (len(points) - 1) / float(max_points - 1)
    sampled = [points[round(i * step)] for i in range(max_points - 1)]
    sampled.append(points[-1])
    return sampled


def build_fallback_route(
    restaurant_lat: float,
    restaurant_lng: float,
    destination_lat: float,
    destination_lng: float,
) -> DeliveryRoute:
    """Build a deterministic smooth route between restaurant and customer.

    Uses a gentle quadratic arc approximating urban travel curvature so the rider
    moves smoothly along a plausible path between the two real endpoints whenever
    OSRM is unavailable or disabled.
    """
    distance_km = haversine_km(restaurant_lat, restaurant_lng, destination_lat, destination_lng)
    d_lat = destination_lat - restaurant_lat
    d_lng = destination_lng - restaurant_lng
    chord = math.hypot(d_lat, d_lng)
    if chord < 1e-6:
        return DeliveryRoute(
            points=[
                _round_coord(restaurant_lat, restaurant_lng),
                _round_coord(destination_lat, destination_lng),
            ],
            source="fallback",
            distance_km=Decimal("0.00"),
        )

    # Gentle perpendicular offset (10% of chord) creates a clean readable curve.
    mid_lat = (restaurant_lat + destination_lat) / 2.0
    mid_lng = (restaurant_lng + destination_lng) / 2.0
    perp_lat = (-d_lng / chord) * (chord * 0.10)
    perp_lng = (d_lat / chord) * (chord * 0.10)
    ctrl_lat = max(-90.0, min(90.0, mid_lat + perp_lat))
    ctrl_lng = max(-180.0, min(180.0, mid_lng + perp_lng))

    points: list[list[float]] = []
    for idx in range(_FALLBACK_SEGMENTS + 1):
        t = idx / float(_FALLBACK_SEGMENTS)
        one_minus_t = 1.0 - t
        lat = (
            one_minus_t**2 * restaurant_lat
            + 2 * one_minus_t * t * ctrl_lat
            + t**2 * destination_lat
        )
        lng = (
            one_minus_t**2 * restaurant_lng
            + 2 * one_minus_t * t * ctrl_lng
            + t**2 * destination_lng
        )
        points.append(_round_coord(lat, lng))

    points[0] = _round_coord(restaurant_lat, restaurant_lng)
    points[-1] = _round_coord(destination_lat, destination_lng)
    return DeliveryRoute(points=points, source="fallback", distance_km=distance_km)


async def fetch_osrm_route(
    *,
    restaurant_lat: float,
    restaurant_lng: float,
    destination_lat: float,
    destination_lng: float,
    settings: Settings,
    http_client: httpx.AsyncClient | None = None,
) -> DeliveryRoute:
    """Request a road-following route from OSRM; fall back cleanly on any failure."""
    fallback = build_fallback_route(
        restaurant_lat, restaurant_lng, destination_lat, destination_lng
    )
    base_url = settings.osrm_base_url.strip().rstrip("/")
    if not settings.osrm_enabled or not base_url:
        return fallback
    if not _valid_coord(restaurant_lat, restaurant_lng) or not _valid_coord(
        destination_lat, destination_lng
    ):
        return fallback
    if float(fallback.distance_km) < 0.02:
        return fallback

    url = (
        f"{base_url}/route/v1/driving/"
        f"{restaurant_lng:.6f},{restaurant_lat:.6f};"
        f"{destination_lng:.6f},{destination_lat:.6f}"
    )
    params = {"overview": "full", "geometries": "geojson"}

    async def _request(client: httpx.AsyncClient) -> DeliveryRoute:
        resp = await client.get(url, params=params, headers={"User-Agent": "TwiggyGenie/0.1"})
        resp.raise_for_status()
        payload = resp.json()
        routes = payload.get("routes") if isinstance(payload, dict) else None
        if not isinstance(routes, list) or not routes:
            return fallback
        route0 = routes[0]
        geometry = route0.get("geometry") if isinstance(route0, dict) else None
        coords = geometry.get("coordinates") if isinstance(geometry, dict) else None
        if not isinstance(coords, list) or len(coords) < 2:
            return fallback

        converted: list[list[float]] = []
        for pair in coords:
            if not isinstance(pair, (list, tuple)) or len(pair) < 2:
                continue
            lng_val = float(pair[0])
            lat_val = float(pair[1])
            if _valid_coord(lat_val, lng_val):
                converted.append(_round_coord(lat_val, lng_val))

        if len(converted) < 2:
            return fallback

        converted = _simplify_polyline(converted)
        converted[0] = _round_coord(restaurant_lat, restaurant_lng)
        converted[-1] = _round_coord(destination_lat, destination_lng)

        raw_dist = route0.get("distance")
        if isinstance(raw_dist, (int, float)) and math.isfinite(raw_dist) and raw_dist >= 0:
            dist_km = Decimal(str(raw_dist / 1000.0)).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
        else:
            dist_km = fallback.distance_km
        return DeliveryRoute(points=converted, source="osrm", distance_km=dist_km)

    try:
        if http_client is not None:
            return await _request(http_client)
        async with httpx.AsyncClient(timeout=settings.osrm_timeout_seconds) as client:
            return await _request(client)
    except Exception as exc:
        logger.warning("osrm_route_fallback reason=%s", type(exc).__name__)
        return fallback


def compute_cumulative_distances(points: list[list[float]]) -> list[float]:
    """Return cumulative Euclidean degree-scaled arc lengths for smooth interpolation."""
    if len(points) < 2:
        return [0.0] * len(points)
    cum = [0.0]
    for idx in range(1, len(points)):
        p0, p1 = points[idx - 1], points[idx]
        seg = math.hypot(float(p1[0]) - float(p0[0]), float(p1[1]) - float(p0[1]))
        cum.append(cum[-1] + seg)
    return cum


def _bearing_deg(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    d_lat = lat2 - lat1
    d_lng = lng2 - lng1
    if abs(d_lat) < 1e-9 and abs(d_lng) < 1e-9:
        return 0.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_lambda = math.radians(lng2 - lng1)
    y = math.sin(d_lambda) * math.cos(phi2)
    x = math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(d_lambda)
    return round((math.degrees(math.atan2(y, x)) + 360.0) % 360.0, 1)


def interpolate_along_route(
    points: list[list[float]],
    progress: float,
) -> tuple[float, float, float]:
    """Interpolate `(lat, lng, heading_deg)` strictly along `points` at `progress` in `[0, 1]`."""
    if not points:
        return 0.0, 0.0, 0.0
    clamped = max(0.0, min(1.0, float(progress)))
    if len(points) == 1:
        return float(points[0][0]), float(points[0][1]), 0.0
    if clamped <= 0.0:
        heading = _bearing_deg(points[0][0], points[0][1], points[1][0], points[1][1])
        return float(points[0][0]), float(points[0][1]), heading
    if clamped >= 1.0:
        heading = _bearing_deg(points[-2][0], points[-2][1], points[-1][0], points[-1][1])
        return float(points[-1][0]), float(points[-1][1]), heading

    cum = compute_cumulative_distances(points)
    total = cum[-1]
    if total <= 1e-9:
        return float(points[-1][0]), float(points[-1][1]), 0.0

    target = total * clamped
    for idx in range(1, len(cum)):
        if cum[idx] >= target:
            seg_len = cum[idx] - cum[idx - 1]
            local_t = 0.0 if seg_len <= 1e-12 else (target - cum[idx - 1]) / seg_len
            p0, p1 = points[idx - 1], points[idx]
            lat = float(p0[0]) + (float(p1[0]) - float(p0[0])) * local_t
            lng = float(p0[1]) + (float(p1[1]) - float(p0[1])) * local_t
            heading = _bearing_deg(p0[0], p0[1], p1[0], p1[1])
            return round(lat, 6), round(lng, 6), heading

    heading = _bearing_deg(points[-2][0], points[-2][1], points[-1][0], points[-1][1])
    return float(points[-1][0]), float(points[-1][1]), heading


def compute_progress_for_status(
    *,
    status: str,
    elapsed_in_stage_seconds: float,
    stage_interval_seconds: float,
    current_progress: float,
) -> float:
    """Map order lifecycle status + stage elapsed time to monotonic route progress."""
    if status == "DELIVERED":
        return 1.0
    if status == "CANCELLED":
        return max(0.0, min(1.0, float(current_progress)))
    if status in {"PLACED", "ACCEPTED", "PREPARING"}:
        return 0.0
    if status == "OUT_FOR_DELIVERY":
        ratio = elapsed_in_stage_seconds / max(float(stage_interval_seconds), 1.0)
        computed = max(0.0, min(0.96, ratio))
        return max(float(current_progress), computed)
    return max(0.0, min(1.0, float(current_progress)))


def compute_remaining_eta_minutes(
    *,
    order_eta_minutes: int,
    status: str,
    progress: float,
) -> int:
    """Calculate remaining ETA synchronized with order status and route progress."""
    if status in {"DELIVERED", "CANCELLED"}:
        return 0
    if status == "OUT_FOR_DELIVERY":
        remaining_fraction = max(0.0, 1.0 - max(0.0, min(1.0, progress)))
        return max(1, math.ceil(order_eta_minutes * remaining_fraction))
    return max(1, int(order_eta_minutes))

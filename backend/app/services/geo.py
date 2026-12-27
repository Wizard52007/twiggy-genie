"""Geospatial distance, ETA estimation, and IST operating-hours helpers.

Distance/ETA formula (prototype assumption):
- Great-circle distance computed via Haversine formula (Earth radius = 6371 km).
- Travel time = `ceil((distance_km / delivery_speed_kmph) * 60)` minutes.
- Total ETA = `prep_minutes + max(delivery_handoff_minutes, travel_minutes)`.
  Defaults: `delivery_speed_kmph = 20.0`, `delivery_handoff_minutes = 5`.
"""

from __future__ import annotations

import math
from datetime import datetime, time
from decimal import ROUND_HALF_UP, Decimal

from app.core.clock import to_local_time
from app.core.config import Settings

EARTH_RADIUS_KM = 6371.0

# Fallback coordinates used only if a city has zero restaurants in the DB.
CITY_FALLBACK_COORDS: dict[str, tuple[float, float]] = {
    "bengaluru": (12.9716, 77.5946),
    "mumbai": (19.0760, 72.8777),
    "delhi": (28.6139, 77.2090),
    "hyderabad": (17.3850, 78.4867),
    "pune": (18.5204, 73.8567),
    "chennai": (13.0827, 80.2707),
}


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> Decimal:
    """Return great-circle distance in km rounded to 2 decimal places."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)

    a = math.sin(d_phi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    distance = EARTH_RADIUS_KM * c
    return Decimal(str(distance)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def estimate_eta_minutes(
    *,
    prep_minutes: int,
    restaurant_lat: float,
    restaurant_lng: float,
    customer_lat: float,
    customer_lng: float,
    settings: Settings,
) -> tuple[Decimal, int]:
    """Return `(distance_km, eta_minutes)` using prep time + travel time."""
    distance_km = haversine_km(restaurant_lat, restaurant_lng, customer_lat, customer_lng)
    travel_minutes = math.ceil((float(distance_km) / settings.delivery_speed_kmph) * 60.0)
    eta = prep_minutes + max(settings.delivery_handoff_minutes, travel_minutes)
    return distance_km, eta


def is_within_open_hours(
    open_time: time,
    close_time: time,
    now_utc: datetime,
    *,
    tz_name: str = "Asia/Kolkata",
) -> bool:
    """Check whether `now_utc` falls inside `[open_time, close_time)` in local time.

    Correctly handles overnight wrap-around windows such as `18:00-02:00` where
    `close_time <= open_time`: open when `local >= open_time OR local < close_time`.
    """
    local_time = to_local_time(now_utc, tz_name=tz_name).time().replace(tzinfo=None)
    if close_time > open_time:
        return open_time <= local_time < close_time
    if close_time < open_time:
        return local_time >= open_time or local_time < close_time
    # Equal open & close implies 24-hour operation.
    return True

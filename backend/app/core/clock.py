"""Injectable UTC/IST clock abstraction for deterministic time-dependent tests."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

IST_TZ = timezone(timedelta(hours=5, minutes=30), name="IST")

ClockFn = Callable[[], datetime]


def system_utc_now() -> datetime:
    """Return current timezone-aware UTC time."""
    return datetime.now(UTC)


def resolve_timezone(tz_name: str) -> timezone | ZoneInfo:
    """Resolve `Asia/Kolkata` without requiring external OS tzdata on Windows."""
    if tz_name in {"Asia/Kolkata", "Asia/Calcutta", "IST"}:
        return IST_TZ
    if tz_name.upper() == "UTC":
        return UTC
    return ZoneInfo(tz_name)


def to_local_time(utc_dt: datetime, tz_name: str = "Asia/Kolkata") -> datetime:
    """Convert an aware UTC datetime into the configured local timezone."""
    if utc_dt.tzinfo is None or utc_dt.utcoffset() is None:
        msg = "to_local_time requires a timezone-aware datetime."
        raise ValueError(msg)
    return utc_dt.astimezone(resolve_timezone(tz_name))

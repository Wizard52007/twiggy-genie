"""Portable SQLAlchemy 2.0 column types compatible with SQLite and PostgreSQL."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import JSON, BigInteger, DateTime, Integer, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Dialect
from sqlalchemy.types import TypeDecorator

# 64-bit integer on PostgreSQL; standard INTEGER on SQLite (supports full 64-bit signed ints).
BigIntPortable = BigInteger().with_variant(Integer(), "sqlite")

# JSONB on PostgreSQL; JSON text storage on SQLite.
PortableJSON = JSON().with_variant(JSONB(), "postgresql")

# Native UUID on PostgreSQL; CHAR(32) hex storage on SQLite.
PortableUUID = Uuid(as_uuid=True)


def utc_now() -> datetime:
    """Return the current timezone-aware UTC timestamp."""
    return datetime.now(UTC)


class UTCDateTime(TypeDecorator[datetime]):
    """Timezone-aware UTC datetime portable across SQLite and PostgreSQL.

    - Rejects naive datetimes on bind to prevent silent local-timezone bugs.
    - Converts aware datetimes to UTC before persisting.
    - Restores UTC tzinfo on read for dialects like SQLite that strip tz metadata.
    """

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            msg = "UTCDateTime requires a timezone-aware datetime."
            raise ValueError(msg)
        return value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

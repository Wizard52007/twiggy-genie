"""Async SQLAlchemy 2.0 database engine, session factory, and lifecycle helpers."""

from __future__ import annotations

import logging
import ssl
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

from fastapi import Request
from sqlalchemy import MetaData, event
from sqlalchemy.engine import URL, make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import NullPool

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)

_POSTGRES_SCHEMES = frozenset({"postgres", "postgresql"})
_SUPPORTED_SSL_PASSTHROUGH = frozenset({"allow", "prefer"})
_DEFAULT_POOL_SIZE = 5
_DEFAULT_MAX_OVERFLOW = 10
_DEFAULT_POOL_TIMEOUT = 30
_DEFAULT_POOL_RECYCLE = 1800

NAMING_CONVENTION: dict[str, str] = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Shared declarative base with deterministic naming for Alembic batch mode."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


@dataclass(frozen=True)
class NormalizedDatabaseConfig:
    """Driver-normalized database URL and asyncpg/SQLite connection options."""

    url: URL
    connect_args: dict[str, Any]
    backend: str
    is_pooled_neon: bool
    safe_url_for_logs: str


def _first_query_value(value: str | tuple[str, ...]) -> str:
    if isinstance(value, tuple):
        return value[-1]
    return value


def _build_ssl_arg(sslmode: str) -> bool | str | ssl.SSLContext:
    """Map libpq `sslmode` values onto asyncpg `ssl` connection arguments."""
    mode = sslmode.strip().lower()
    if mode == "disable":
        return False
    if mode in _SUPPORTED_SSL_PASSTHROUGH:
        return mode
    if mode == "verify-ca":
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_REQUIRED
        return context
    if mode in {"require", "verify-full"}:
        return ssl.create_default_context()
    msg = f"Unsupported sslmode {sslmode!r} in DATABASE_URL."
    raise ValueError(msg)


def normalize_database_url(database_url: str) -> NormalizedDatabaseConfig:
    """Normalize SQLite or PostgreSQL/Neon URLs for async SQLAlchemy engines.

    Handles:
    - `postgres://` and `postgresql://` -> `postgresql+asyncpg://`
    - Existing `postgresql+asyncpg://` preserved as-is
    - Libpq `sslmode` stripped from query string and mapped to `connect_args["ssl"]`
      (verifying certificates via `ssl.create_default_context()` for `require` /
      `verify-full`, disabling hostname check for `verify-ca`, and defaulting to TLS
      for `*.neon.tech` hosts when neither `sslmode` nor `ssl` is supplied)
    - Libpq `channel_binding` stripped cleanly (asyncpg rejects it as a kwarg and
      negotiates SCRAM channel binding over TLS natively)
    - Neon pooled (`-pooler` hostname) endpoints disable both asyncpg's statement
      cache and SQLAlchemy's prepared-statement cache for PgBouncer compatibility
    - SQLite URLs are passed through with standard busy timeout options
    """
    raw_url = make_url(database_url)
    backend = raw_url.get_backend_name()

    if backend == "sqlite":
        return NormalizedDatabaseConfig(
            url=raw_url,
            connect_args={"timeout": 30},
            backend="sqlite",
            is_pooled_neon=False,
            safe_url_for_logs=raw_url.render_as_string(hide_password=True),
        )

    if backend not in _POSTGRES_SCHEMES:
        return NormalizedDatabaseConfig(
            url=raw_url,
            connect_args={},
            backend=backend,
            is_pooled_neon=False,
            safe_url_for_logs=raw_url.render_as_string(hide_password=True),
        )

    drivername = (
        "postgresql+asyncpg" if raw_url.drivername in _POSTGRES_SCHEMES else raw_url.drivername
    )

    remaining_query: dict[str, Any] = {}
    sslmode_value: str | None = None
    has_explicit_ssl = False
    stripped_channel_binding = False

    for key, val in raw_url.query.items():
        lower_key = key.lower()
        if lower_key == "sslmode":
            sslmode_value = _first_query_value(val)
        elif lower_key == "channel_binding":
            stripped_channel_binding = True
        else:
            if lower_key == "ssl":
                has_explicit_ssl = True
            remaining_query[key] = val

    connect_args: dict[str, Any] = {}
    host = (raw_url.host or "").lower()
    is_neon_host = host.endswith(".neon.tech")
    is_pooled_neon = "-pooler" in host

    if sslmode_value is not None:
        connect_args["ssl"] = _build_ssl_arg(sslmode_value)
    elif is_neon_host and not has_explicit_ssl:
        connect_args["ssl"] = ssl.create_default_context()

    if is_pooled_neon:
        connect_args["statement_cache_size"] = 0
        connect_args["prepared_statement_cache_size"] = 0

    if stripped_channel_binding:
        logger.debug(
            "Stripped libpq channel_binding query param for asyncpg compatibility (%s).",
            raw_url.set(drivername=drivername, query=remaining_query).render_as_string(
                hide_password=True
            ),
        )

    normalized_url = raw_url.set(drivername=drivername, query=remaining_query)
    return NormalizedDatabaseConfig(
        url=normalized_url,
        connect_args=connect_args,
        backend="postgresql",
        is_pooled_neon=is_pooled_neon,
        safe_url_for_logs=normalized_url.render_as_string(hide_password=True),
    )


def _configure_sqlite_connection(dbapi_conn: Any, _connection_record: Any) -> None:
    """Enable strict FK checks, WAL journaling, and busy timeout on SQLite.

    Note: under `aiosqlite`, SQLAlchemy passes an `AsyncAdapt_aiosqlite_connection`
    wrapper rather than a raw `sqlite3.Connection`, so do not guard with `isinstance`.
    """
    cursor = dbapi_conn.cursor()
    try:
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=5000")
    finally:
        cursor.close()


def create_engine_from_url(
    database_url: str,
    *,
    echo: bool = False,
    settings: Settings | None = None,
) -> AsyncEngine:
    """Create a portable AsyncEngine tuned for SQLite (dev) or PostgreSQL/Neon (prod)."""
    normalized = normalize_database_url(database_url)

    if normalized.backend == "sqlite":
        engine = create_async_engine(
            normalized.url,
            echo=echo,
            connect_args=normalized.connect_args,
        )
        event.listen(engine.sync_engine, "connect", _configure_sqlite_connection)
        return engine

    use_null_pool = settings.db_use_null_pool if settings is not None else False
    engine_kwargs: dict[str, Any] = {
        "echo": echo,
        "connect_args": normalized.connect_args,
        "pool_pre_ping": True,
    }
    if use_null_pool:
        engine_kwargs["poolclass"] = NullPool
    else:
        engine_kwargs["pool_size"] = (
            settings.db_pool_size if settings is not None else _DEFAULT_POOL_SIZE
        )
        engine_kwargs["max_overflow"] = (
            settings.db_max_overflow if settings is not None else _DEFAULT_MAX_OVERFLOW
        )
        engine_kwargs["pool_timeout"] = (
            settings.db_pool_timeout if settings is not None else _DEFAULT_POOL_TIMEOUT
        )
        engine_kwargs["pool_recycle"] = (
            settings.db_pool_recycle if settings is not None else _DEFAULT_POOL_RECYCLE
        )

    return create_async_engine(normalized.url, **engine_kwargs)


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Build an async session factory with `expire_on_commit=False`."""
    return async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)


class DatabaseManager:
    """Owns the async engine and session factory lifecycle for an app instance."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._engine: AsyncEngine | None = None
        self._session_factory: async_sessionmaker[AsyncSession] | None = None

    @property
    def engine(self) -> AsyncEngine:
        if self._engine is None:
            self._engine = create_engine_from_url(
                self._settings.database_url,
                echo=self._settings.db_echo,
                settings=self._settings,
            )
        return self._engine

    @property
    def session_factory(self) -> async_sessionmaker[AsyncSession]:
        if self._session_factory is None:
            self._session_factory = create_session_factory(self.engine)
        return self._session_factory

    async def dispose(self) -> None:
        if self._engine is not None:
            await self._engine.dispose()
            self._engine = None
            self._session_factory = None


_default_db_manager: DatabaseManager | None = None


def get_default_db_manager() -> DatabaseManager:
    """Lazily return the process-wide DatabaseManager for non-app scripts."""
    global _default_db_manager
    if _default_db_manager is None:
        _default_db_manager = DatabaseManager(get_settings())
    return _default_db_manager


async def get_db_session(request: Request) -> AsyncIterator[AsyncSession]:
    """FastAPI dependency yielding a scoped AsyncSession with clean rollback/close."""
    db_manager: DatabaseManager = getattr(request.app.state, "db", get_default_db_manager())
    async with db_manager.session_factory() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise

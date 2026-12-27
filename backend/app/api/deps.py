"""Shared FastAPI dependencies for DB sessions, clock, and bearer authentication."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import ClockFn, system_utc_now
from app.core.db import get_db_session
from app.core.errors import UnauthorizedError
from app.services.auth_service import AuthenticatedPrincipal, authenticate_bearer_token

_bearer_scheme = HTTPBearer(auto_error=False)


def get_now(request: Request) -> datetime:
    """Return current UTC time from the app's injectable clock."""
    clock: ClockFn = getattr(request.app.state, "clock", system_utc_now)
    return clock()


def _extract_raw_bearer(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None,
) -> str | None:
    auth_header = request.headers.get("authorization")
    if auth_header is None:
        return None
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise UnauthorizedError("Authorization header must use Bearer scheme.", code="INVALID_AUTH")
    return credentials.credentials


async def get_current_principal(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
    now_utc: Annotated[datetime, Depends(get_now)],
) -> AuthenticatedPrincipal:
    """Require and validate an active, unrevoked, unexpired bearer token."""
    raw_token = _extract_raw_bearer(request, credentials)
    if raw_token is None:
        raise UnauthorizedError("Missing Authorization Bearer token.", code="MISSING_TOKEN")
    return await authenticate_bearer_token(session, raw_token, now_utc=now_utc)


async def get_optional_principal(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
    now_utc: Annotated[datetime, Depends(get_now)],
) -> AuthenticatedPrincipal | None:
    """Allow anonymous catalog browsing, but reject invalid bearer headers with 401."""
    raw_token = _extract_raw_bearer(request, credentials)
    if raw_token is None:
        return None
    return await authenticate_bearer_token(session, raw_token, now_utc=now_utc)

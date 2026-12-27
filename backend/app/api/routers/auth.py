"""Authentication, profile management, and user address endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_principal, get_now
from app.core.config import Settings, get_settings
from app.core.db import get_db_session
from app.schemas.auth import (
    AddressCreateRequest,
    AddressOut,
    AddressUpdateRequest,
    AuthTokenResponse,
    LoginRequest,
    ProfileUpdateRequest,
    SignupRequest,
    UserOut,
    UserProfileOut,
)
from app.services.auth_service import (
    AuthenticatedPrincipal,
    create_address,
    delete_address,
    list_addresses,
    login_user,
    revoke_token,
    serialize_user,
    signup_user,
    update_address,
    update_profile,
)

router = APIRouter(tags=["auth"])


@router.post(
    "/auth/signup",
    response_model=AuthTokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new user account",
)
async def signup(
    payload: SignupRequest,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    now_utc: Annotated[datetime, Depends(get_now)],
) -> AuthTokenResponse:
    token, expires_at, user_out = await signup_user(
        session,
        payload,
        now_utc=now_utc,
        settings=settings,
    )
    return AuthTokenResponse(token=token, expires_at=expires_at, user=user_out)


@router.post("/auth/login", response_model=AuthTokenResponse, summary="Authenticate with password")
async def login(
    payload: LoginRequest,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    now_utc: Annotated[datetime, Depends(get_now)],
) -> AuthTokenResponse:
    token, expires_at, user_out = await login_user(
        session,
        payload,
        now_utc=now_utc,
        settings=settings,
    )
    return AuthTokenResponse(token=token, expires_at=expires_at, user=user_out)


@router.post(
    "/auth/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Revoke the active bearer token",
)
async def logout(
    principal: Annotated[AuthenticatedPrincipal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    now_utc: Annotated[datetime, Depends(get_now)],
) -> Response:
    await revoke_token(session, principal.token, now_utc=now_utc)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/auth/me", response_model=UserOut, summary="Return authenticated user profile")
async def me(
    principal: Annotated[AuthenticatedPrincipal, Depends(get_current_principal)],
) -> UserOut:
    return serialize_user(principal.user)


@router.patch("/profile", response_model=UserProfileOut, summary="Update dietary/budget profile")
async def patch_profile(
    payload: ProfileUpdateRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    now_utc: Annotated[datetime, Depends(get_now)],
) -> UserProfileOut:
    return await update_profile(session, principal, payload, now_utc=now_utc)


@router.get("/addresses", response_model=list[AddressOut], summary="List saved delivery addresses")
async def get_addresses(
    principal: Annotated[AuthenticatedPrincipal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> list[AddressOut]:
    return await list_addresses(session, principal.user.id)


@router.post(
    "/addresses",
    response_model=AddressOut,
    status_code=status.HTTP_201_CREATED,
    summary="Add a delivery address",
)
async def add_address(
    payload: AddressCreateRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    now_utc: Annotated[datetime, Depends(get_now)],
) -> AddressOut:
    return await create_address(session, principal.user.id, payload, now_utc=now_utc)


@router.patch(
    "/addresses/{address_id}",
    response_model=AddressOut,
    summary="Update a saved delivery address",
)
async def patch_address(
    address_id: UUID,
    payload: AddressUpdateRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> AddressOut:
    return await update_address(session, principal.user.id, address_id, payload)


@router.delete(
    "/addresses/{address_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a saved delivery address",
)
async def remove_address(
    address_id: UUID,
    principal: Annotated[AuthenticatedPrincipal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Response:
    await delete_address(session, principal.user.id, address_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

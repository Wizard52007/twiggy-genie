"""Evaluation token endpoint (`POST /api/eval/token`)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_now
from app.core.config import Settings, get_settings
from app.core.db import get_db_session
from app.schemas.auth import EvalTokenRequest, EvalTokenResponse
from app.services.auth_service import create_eval_user_and_token

router = APIRouter(tags=["evaluation"])


@router.post(
    "/eval/token",
    response_model=EvalTokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a fresh isolated evaluation user and return a bearer token",
)
async def issue_eval_token(
    payload: EvalTokenRequest,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    now_utc: Annotated[datetime, Depends(get_now)],
) -> EvalTokenResponse:
    token, expires_at, user_id, profile = await create_eval_user_and_token(
        session,
        payload,
        now_utc=now_utc,
        settings=settings,
    )
    return EvalTokenResponse(
        token=token,
        expires_at=expires_at,
        user_id=user_id,
        profile=profile,
    )

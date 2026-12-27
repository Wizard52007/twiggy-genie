"""Authenticated Genie AI agent endpoints (`/api/agent/*`)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.conversation import (
    delete_user_conversation,
    get_user_conversation_detail,
    list_user_conversations,
)
from app.ai.orchestrator import AgentOrchestrator
from app.ai.schemas.agent import (
    AgentChatRequest,
    AgentChatResponse,
    ConversationDetailOut,
    ConversationSummaryOut,
)
from app.api.deps import get_current_principal, get_now
from app.core.db import get_db_session
from app.services.auth_service import AuthenticatedPrincipal

router = APIRouter(prefix="/agent", tags=["agent"])


def _get_orchestrator(request: Request) -> AgentOrchestrator:
    return request.app.state.orchestrator


def _extract_raw_bearer_token(request: Request) -> str:
    auth_header = request.headers.get("authorization", "")
    parts = auth_header.strip().split(None, 1)
    return parts[1].strip() if len(parts) == 2 else ""


@router.post(
    "/chat",
    response_model=AgentChatResponse,
    summary="Send a natural-language ordering message to Genie AI",
)
async def chat_with_agent(
    payload: AgentChatRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    now_utc: Annotated[datetime, Depends(get_now)],
) -> AgentChatResponse:
    orchestrator = _get_orchestrator(request)
    raw_token = _extract_raw_bearer_token(request)
    return await orchestrator.handle_message(
        session,
        principal=principal,
        raw_token=raw_token,
        user_message=payload.message,
        conversation_id=payload.conversation_id,
        now_utc=now_utc,
    )


@router.get(
    "/conversations",
    response_model=list[ConversationSummaryOut],
    summary="List the authenticated user's persisted conversations",
)
async def list_conversations(
    principal: Annotated[AuthenticatedPrincipal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> list[ConversationSummaryOut]:
    return await list_user_conversations(session, principal.user.id)


@router.get(
    "/conversations/{conversation_id}",
    response_model=ConversationDetailOut,
    summary="Get a persisted conversation and its message history",
)
async def get_conversation(
    conversation_id: UUID,
    principal: Annotated[AuthenticatedPrincipal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> ConversationDetailOut:
    return await get_user_conversation_detail(
        session,
        user_id=principal.user.id,
        conversation_id=conversation_id,
    )


@router.delete(
    "/conversations/{conversation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a conversation and cascade-delete its messages",
)
async def delete_conversation(
    conversation_id: UUID,
    principal: Annotated[AuthenticatedPrincipal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Response:
    await delete_user_conversation(
        session,
        user_id=principal.user.id,
        conversation_id=conversation_id,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)

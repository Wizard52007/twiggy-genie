"""Database persistence service for Genie conversations and messages."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.ai.context import dump_context, load_context
from app.ai.schemas.agent import (
    ConversationContext,
    ConversationDetailOut,
    ConversationStateLiteral,
    ConversationSummaryOut,
    MessageOut,
    MessageRoleLiteral,
)
from app.core.errors import NotFoundError
from app.models.ai import Conversation, Message


def _build_title(first_message: str) -> str:
    cleaned = " ".join(first_message.strip().split())
    if len(cleaned) <= 72:
        return cleaned
    return f"{cleaned[:69].rstrip()}..."


async def get_or_create_conversation(
    session: AsyncSession,
    *,
    user_id: UUID,
    conversation_id: UUID | None,
    first_message: str,
    provider_name: str,
    now_utc: datetime,
) -> Conversation:
    """Load a user-owned conversation (404 on cross-user) or create a new one."""
    if conversation_id is not None:
        conversation = await session.scalar(
            select(Conversation)
            .options(selectinload(Conversation.messages))
            .where(Conversation.id == conversation_id, Conversation.user_id == user_id)
        )
        if conversation is None:
            raise NotFoundError(f"Conversation '{conversation_id}' not found.")
        return conversation

    conversation = Conversation(
        user_id=user_id,
        title=_build_title(first_message),
        state="IDLE",
        provider=provider_name,
        context_json=dump_context(ConversationContext()),
        created_at=now_utc,
        updated_at=now_utc,
    )
    session.add(conversation)
    await session.flush()
    return await session.scalar(
        select(Conversation)
        .options(selectinload(Conversation.messages))
        .where(Conversation.id == conversation.id)
    )  # type: ignore[return-value]


async def append_message(
    session: AsyncSession,
    *,
    conversation_id: UUID,
    role: MessageRoleLiteral,
    content: str,
    now_utc: datetime,
    tool_calls: list[dict[str, Any]] | None = None,
    tool_results: list[dict[str, Any]] | None = None,
) -> Message:
    msg = Message(
        conversation_id=conversation_id,
        role=role,
        content=content,
        tool_calls=tool_calls,
        tool_results=tool_results,
        created_at=now_utc,
    )
    session.add(msg)
    await session.flush()
    return msg


async def save_conversation_state(
    session: AsyncSession,
    conversation: Conversation,
    *,
    state: ConversationStateLiteral,
    context: ConversationContext,
    provider_name: str,
    now_utc: datetime,
) -> None:
    conversation.state = state
    conversation.provider = provider_name
    conversation.context_json = dump_context(context)
    conversation.updated_at = now_utc
    await session.commit()


async def list_user_conversations(
    session: AsyncSession,
    user_id: UUID,
) -> list[ConversationSummaryOut]:
    counts_subq = (
        select(Message.conversation_id, func.count(Message.id).label("msg_count"))
        .group_by(Message.conversation_id)
        .subquery()
    )
    stmt = (
        select(Conversation, func.coalesce(counts_subq.c.msg_count, 0))
        .outerjoin(counts_subq, Conversation.id == counts_subq.c.conversation_id)
        .where(Conversation.user_id == user_id)
        .order_by(Conversation.updated_at.desc(), Conversation.created_at.desc())
    )
    rows = (await session.execute(stmt)).all()
    return [
        ConversationSummaryOut(
            id=conv.id,
            title=conv.title,
            state=conv.state,  # type: ignore[arg-type]
            provider=conv.provider,
            message_count=int(msg_count),
            created_at=conv.created_at,
            updated_at=conv.updated_at,
        )
        for conv, msg_count in rows
    ]


async def get_user_conversation_detail(
    session: AsyncSession,
    *,
    user_id: UUID,
    conversation_id: UUID,
) -> ConversationDetailOut:
    conversation = await session.scalar(
        select(Conversation)
        .options(selectinload(Conversation.messages))
        .where(Conversation.id == conversation_id, Conversation.user_id == user_id)
    )
    if conversation is None:
        raise NotFoundError(f"Conversation '{conversation_id}' not found.")

    context = load_context(conversation.context_json)
    ordered = sorted(conversation.messages, key=lambda m: (m.created_at, str(m.id)))
    return ConversationDetailOut(
        id=conversation.id,
        title=conversation.title,
        state=conversation.state,  # type: ignore[arg-type]
        provider=conversation.provider,
        constraints=context.constraints,
        requires_confirmation=(
            conversation.state == "AWAITING_CONFIRMATION"
            and context.pending_confirmation is not None
        ),
        messages=[
            MessageOut(
                id=m.id,
                role=m.role,  # type: ignore[arg-type]
                content=m.content,
                tool_calls=m.tool_calls,
                tool_results=m.tool_results,
                created_at=m.created_at,
            )
            for m in ordered
        ],
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
    )


async def delete_user_conversation(
    session: AsyncSession,
    *,
    user_id: UUID,
    conversation_id: UUID,
) -> None:
    conversation = await session.scalar(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.user_id == user_id,
        )
    )
    if conversation is None:
        raise NotFoundError(f"Conversation '{conversation_id}' not found.")
    await session.delete(conversation)
    await session.commit()

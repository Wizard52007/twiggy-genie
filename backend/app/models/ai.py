"""AI conversation and message ORM models (M4A, SQLite & PostgreSQL portable)."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base
from app.core.types import PortableJSON, PortableUUID, UTCDateTime, utc_now

if TYPE_CHECKING:
    from app.models.user import User

CONVERSATION_STATE_SQL = (
    "('IDLE', 'SEARCHING', 'CART_BUILDING', 'PREVIEW_READY', "
    "'AWAITING_CONFIRMATION', 'ORDER_PLACED', 'CANCELLED')"
)
MESSAGE_ROLE_SQL = "('user', 'assistant', 'tool', 'system')"


class Conversation(Base):
    """Per-user persisted Genie conversation and ordering state machine."""

    __tablename__ = "conversations"
    __table_args__ = (
        CheckConstraint(f"state IN {CONVERSATION_STATE_SQL}", name="state_enum"),
        Index("ix_conversations_user_id", "user_id"),
        Index("ix_conversations_user_updated", "user_id", "updated_at"),
    )

    id: Mapped[UUID] = mapped_column(PortableUUID, primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        PortableUUID,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    title: Mapped[str | None] = mapped_column(String(120), nullable=True)
    state: Mapped[str] = mapped_column(String(32), nullable=False, default="IDLE")
    provider: Mapped[str] = mapped_column(String(32), nullable=False, default="mock")
    context_json: Mapped[dict[str, Any]] = mapped_column(PortableJSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime,
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )

    user: Mapped[User] = relationship(back_populates="conversations")
    messages: Mapped[list[Message]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
    )


class Message(Base):
    """Persisted turn message belonging to a Conversation (cascade deleted)."""

    __tablename__ = "messages"
    __table_args__ = (
        CheckConstraint(f"role IN {MESSAGE_ROLE_SQL}", name="role_enum"),
        Index("ix_messages_conversation_id", "conversation_id"),
        Index("ix_messages_conversation_created", "conversation_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(PortableUUID, primary_key=True, default=uuid4)
    conversation_id: Mapped[UUID] = mapped_column(
        PortableUUID,
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    tool_calls: Mapped[list[dict[str, Any]] | None] = mapped_column(PortableJSON, nullable=True)
    tool_results: Mapped[list[dict[str, Any]] | None] = mapped_column(PortableJSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)

    conversation: Mapped[Conversation] = relationship(back_populates="messages")

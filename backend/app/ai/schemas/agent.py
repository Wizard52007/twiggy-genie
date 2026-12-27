"""Pydantic v2 models for agent chat, tool traces, constraints, and persistence."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

ConversationStateLiteral = Literal[
    "IDLE",
    "SEARCHING",
    "CART_BUILDING",
    "PREVIEW_READY",
    "AWAITING_CONFIRMATION",
    "ORDER_PLACED",
    "CANCELLED",
]
SpicePreferenceLiteral = Literal["mild", "medium", "spicy"]
DietLiteral = Literal["veg", "nonveg", "jain", "eggetarian"]
MessageRoleLiteral = Literal["user", "assistant", "tool", "system"]


class ExtractedConstraints(BaseModel):
    """Structured constraints extracted from natural-language user requests."""

    model_config = ConfigDict(extra="forbid")

    diet: DietLiteral | None = None
    conflicting_diets: bool = False
    allergens_exclude: list[str] = Field(default_factory=list)
    max_budget_inr: int | None = Field(default=None, gt=0)
    spice_preference: SpicePreferenceLiteral | None = None
    min_spice: int | None = Field(default=None, ge=0, le=5)
    max_spice: int | None = Field(default=None, ge=0, le=5)
    cuisine: str | None = None
    restaurant_query: str | None = None
    max_eta_minutes: int | None = Field(default=None, gt=0)
    city: str | None = None
    dish_query: str | None = None
    quantity: int | None = Field(default=None, ge=1, le=50)
    target_order_id: str | None = None


class PendingConfirmationState(BaseModel):
    """Active server-issued preview awaiting explicit customer confirmation."""

    model_config = ConfigDict(extra="forbid")

    confirmation_id: str
    confirmation_token: str
    expires_at: str
    cart_version: int
    restaurant_id: str
    restaurant_name: str
    payable_total_inr: str
    requires_high_value_confirm: bool = False
    high_value_warning_shown: bool = False


class ConversationContext(BaseModel):
    """Persisted multi-turn context merged incrementally across messages."""

    model_config = ConfigDict(extra="forbid")

    constraints: ExtractedConstraints = Field(default_factory=ExtractedConstraints)
    intent_mode: Literal["browse", "order"] = "order"
    last_restaurant_id: str | None = None
    last_restaurant_name: str | None = None
    last_search_restaurants: list[dict[str, Any]] = Field(default_factory=list)
    last_menu_restaurant_id: str | None = None
    last_menu_dishes: list[dict[str, Any]] = Field(default_factory=list)
    last_selected_dish_id: str | None = None
    last_selected_dish_name: str | None = None
    last_order_id: str | None = None
    pending_confirmation: PendingConfirmationState | None = None


class ToolDefinition(BaseModel):
    """Provider-independent tool schema definition exported from MCP."""

    model_config = ConfigDict(extra="forbid")

    name: str
    description: str
    input_schema: dict[str, Any]


class ToolCallRequest(BaseModel):
    """A structured tool call emitted by an LLM provider."""

    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class ToolExecutionRecord(BaseModel):
    """Safe observability trace entry returned by `/api/agent/chat`."""

    model_config = ConfigDict(extra="forbid")

    tool_name: str
    arguments: dict[str, Any]
    ok: bool
    duration_ms: float
    error_code: str | None = None
    error_message: str | None = None
    summary: str | None = None


class ProviderMessage(BaseModel):
    """Provider-independent conversation message."""

    model_config = ConfigDict(extra="forbid")

    role: MessageRoleLiteral
    content: str
    tool_calls: list[ToolCallRequest] | None = None
    tool_results: list[dict[str, Any]] | None = None


class ProviderResponse(BaseModel):
    """Output returned by any `LLMProvider.generate()` implementation."""

    model_config = ConfigDict(extra="forbid")

    text: str | None = None
    tool_calls: list[ToolCallRequest] = Field(default_factory=list)
    state_hint: ConversationStateLiteral | None = None
    clarification_needed: bool = False
    context_updates: dict[str, Any] = Field(default_factory=dict)
    clear_pending_confirmation: bool = False
    opaque_turn_state: dict[str, Any] | None = None


class AgentChatRequest(BaseModel):
    """Request body for `POST /api/agent/chat`."""

    model_config = ConfigDict(extra="forbid")

    conversation_id: UUID | None = None
    message: str = Field(min_length=1, max_length=2000)


class AgentChatResponse(BaseModel):
    """Response body for `POST /api/agent/chat`."""

    model_config = ConfigDict(extra="forbid")

    conversation_id: UUID
    response: str
    state: ConversationStateLiteral
    provider: str
    tool_trace: list[ToolExecutionRecord]
    cart: dict[str, Any] | None = None
    preview: dict[str, Any] | None = None
    order: dict[str, Any] | None = None
    requires_confirmation: bool = False
    requires_high_value_confirm: bool = False
    clarification_needed: bool = False
    constraints: ExtractedConstraints = Field(default_factory=ExtractedConstraints)
    duration_ms: float = 0.0


class MessageOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    role: MessageRoleLiteral
    content: str
    tool_calls: list[dict[str, Any]] | None = None
    tool_results: list[dict[str, Any]] | None = None
    created_at: datetime


class ConversationSummaryOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    title: str | None
    state: ConversationStateLiteral
    provider: str
    message_count: int
    created_at: datetime
    updated_at: datetime


class ConversationDetailOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    title: str | None
    state: ConversationStateLiteral
    provider: str
    constraints: ExtractedConstraints
    requires_confirmation: bool
    messages: list[MessageOut]
    created_at: datetime
    updated_at: datetime

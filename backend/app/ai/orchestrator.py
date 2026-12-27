"""Provider-independent agent orchestrator executing M3 MCP tools in-process.

Enforces safety invariants in Python code regardless of which `LLMProvider` is active:
- Authenticated identity comes strictly from the API request's Bearer token.
- `place_order` is HARD-BLOCKED during any turn that generated a preview, or when
  the conversation was not already in `AWAITING_CONFIRMATION`.
- All catalog data stays isolated from system instructions.
- Structured observability omits bearer tokens and secret credentials.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.base import LLMProvider, build_llm_provider
from app.ai.confirmation import evaluate_confirmation_message
from app.ai.context import load_context
from app.ai.conversation import (
    append_message,
    get_or_create_conversation,
    save_conversation_state,
)
from app.ai.prompts import SYSTEM_PROMPT, TOOL_USE_INSTRUCTIONS
from app.ai.schemas.agent import (
    AgentChatResponse,
    ConversationContext,
    ConversationStateLiteral,
    PendingConfirmationState,
    ProviderMessage,
    ToolCallRequest,
    ToolDefinition,
    ToolExecutionRecord,
)
from app.core.config import Settings
from app.services.auth_service import AuthenticatedPrincipal
from app.services.pricing import paise_to_rupees

if TYPE_CHECKING:
    from mcp_server.executor import InProcessMCPToolExecutor

logger = logging.getLogger(__name__)

MAX_TOOL_STEPS = 8
_REDACTED_KEYS = frozenset({"confirmation_token", "authorization", "token", "password"})


def _redact_dict(payload: dict[str, Any]) -> dict[str, Any]:
    sanitized: dict[str, Any] = {}
    for key, value in payload.items():
        if key.lower() in _REDACTED_KEYS:
            sanitized[key] = "[REDACTED]"
        elif isinstance(value, dict):
            sanitized[key] = _redact_dict(value)
        elif isinstance(value, list):
            sanitized[key] = [_redact_dict(v) if isinstance(v, dict) else v for v in value]
        else:
            sanitized[key] = value
    return sanitized


def _summarize_tool_result(
    tool_name: str, ok: bool, data: dict[str, Any] | None, err: dict[str, Any] | None
) -> str:
    if not ok:
        code = (err or {}).get("code", "ERROR")
        return f"{tool_name} failed: {code}"
    payload = data or {}
    if tool_name == "search_restaurants":
        return f"Found {payload.get('total', 0)} restaurant(s)"
    if tool_name == "get_menu":
        return f"Loaded {payload.get('total', 0)} dish(es)"
    if tool_name in {"add_to_cart", "view_cart"}:
        pricing = payload.get("pricing") or {}
        count = len(payload.get("items") or [])
        return f"Cart items={count}, payable=INR {pricing.get('payable_total_inr', '0.00')}"
    if tool_name == "preview_order":
        pricing = payload.get("pricing") or {}
        return f"Preview ready, payable=INR {pricing.get('payable_total_inr', '0.00')}"
    if tool_name == "place_order":
        order = payload.get("order") or {}
        return f"Order {order.get('id')} status={order.get('status')}"
    if tool_name in {"track_order", "cancel_order"}:
        return f"Order {payload.get('id')} status={payload.get('status')}"
    return f"{tool_name} succeeded"


def _apply_context_updates(
    context: ConversationContext,
    updates: dict[str, Any],
    *,
    clear_pending: bool,
) -> ConversationContext:
    data = context.model_dump()
    if clear_pending:
        data["pending_confirmation"] = None

    for key, value in updates.items():
        if key == "high_value_warning_shown":
            if data.get("pending_confirmation") is not None:
                data["pending_confirmation"]["high_value_warning_shown"] = bool(value)
        elif key in data:
            data[key] = value

    return ConversationContext.model_validate(data)


def _build_provider_messages(conversation_messages: list[Any]) -> list[ProviderMessage]:
    ordered = sorted(conversation_messages, key=lambda m: (m.created_at, str(m.id)))
    out: list[ProviderMessage] = []
    for msg in ordered[-20:]:
        calls = None
        if msg.tool_calls:
            calls = [
                ToolCallRequest(
                    id=str(c.get("id", f"hist-{idx}")),
                    name=str(c.get("name", "")),
                    arguments=dict(c.get("arguments") or {}),
                )
                for idx, c in enumerate(msg.tool_calls)
            ]
        out.append(
            ProviderMessage(
                role=msg.role,
                content=msg.content,
                tool_calls=calls,
                tool_results=msg.tool_results,
            )
        )
    return out


class AgentOrchestrator:
    """Coordinates conversation state, LLMProvider turns, and in-process MCP tools."""

    def __init__(
        self,
        *,
        settings: Settings,
        mcp_executor: InProcessMCPToolExecutor,
        provider: LLMProvider | None = None,
    ) -> None:
        self._settings = settings
        self._mcp_executor = mcp_executor
        self._provider = provider

    def _resolve_provider(self) -> LLMProvider:
        if self._provider is None:
            self._provider = build_llm_provider(self._settings)
        return self._provider

    @property
    def provider_name(self) -> str:
        if self._provider is not None:
            return self._provider.name
        return self._settings.llm_provider

    def _tool_definitions(self) -> list[ToolDefinition]:
        return [
            ToolDefinition(
                name=spec.name,
                description=spec.description,
                input_schema=spec.input_schema,
            )
            for spec in self._mcp_executor.list_tool_specs()
        ]

    def _pricing_config_dict(self) -> dict[str, Any]:
        return {
            "delivery_fee_inr": self._settings.delivery_fee_inr,
            "gst_rate": str(self._settings.gst_rate),
            "gst_applies_to_delivery_fee": self._settings.gst_applies_to_delivery_fee,
            "high_value_confirm_threshold_inr": self._settings.high_value_confirm_threshold_inr,
        }

    def _user_profile_dict(self, principal: AuthenticatedPrincipal) -> dict[str, Any]:
        profile = principal.profile
        return {
            "diet": profile.diet,
            "allergens": list(profile.allergens),
            "city": profile.city,
            "budget_inr": (
                str(paise_to_rupees(profile.budget_paise))
                if profile.budget_paise is not None
                else None
            ),
        }

    async def handle_message(
        self,
        session: AsyncSession,
        *,
        principal: AuthenticatedPrincipal,
        raw_token: str,
        user_message: str,
        conversation_id: UUID | None,
        now_utc: datetime,
    ) -> AgentChatResponse:
        turn_start = time.perf_counter()
        provider = self._resolve_provider()
        user_id = principal.user.id
        token_id = principal.token.id
        user_profile_dict = self._user_profile_dict(principal)
        pricing_dict = self._pricing_config_dict()
        system_prompt = f"{SYSTEM_PROMPT}\n\n{TOOL_USE_INSTRUCTIONS}"
        tools = self._tool_definitions()

        conversation = await get_or_create_conversation(
            session,
            user_id=user_id,
            conversation_id=conversation_id,
            first_message=user_message,
            provider_name=provider.name,
            now_utc=now_utc,
        )
        conv_id = conversation.id
        initial_state: ConversationStateLiteral = conversation.state  # type: ignore[assignment]
        current_state: ConversationStateLiteral = initial_state
        context = load_context(conversation.context_json)

        # Ensure strictly monotonic message timestamps even under frozen clocks
        # or sub-millisecond back-to-back requests.
        max_prior_ts = max((m.created_at for m in conversation.messages), default=None)
        turn_ts = (
            max(now_utc, max_prior_ts + timedelta(milliseconds=1))
            if max_prior_ts is not None
            else now_utc
        )
        prior_messages = sorted(conversation.messages, key=lambda m: (m.created_at, str(m.id)))

        user_msg_row = await append_message(
            session,
            conversation_id=conv_id,
            role="user",
            content=user_message,
            now_utc=turn_ts,
        )
        await session.commit()

        history = _build_provider_messages([*prior_messages, user_msg_row])

        tool_trace: list[ToolExecutionRecord] = []
        step_tool_results: list[dict[str, Any]] = []
        persisted_tool_calls: list[dict[str, Any]] = []
        persisted_tool_results: list[dict[str, Any]] = []
        latest_cart: dict[str, Any] | None = None
        latest_preview: dict[str, Any] | None = None
        latest_order: dict[str, Any] | None = None
        preview_created_this_turn = False
        confirmation_blocked_this_turn = False
        clarification_needed = False
        confirm_intent = evaluate_confirmation_message(user_message)
        max_steps = self._settings.agent_max_tool_steps
        final_text = "I could not complete your request. Please try rephrasing."

        # Short-circuit explicit cancellation of a pending preview deterministically
        # so no LLM provider can ever ignore "cancel it" and place the order.
        if (
            initial_state == "AWAITING_CONFIRMATION"
            and context.pending_confirmation is not None
            and confirm_intent.kind == "cancel"
        ):
            context.pending_confirmation = None
            current_state = "CANCELLED"
            final_text = "Okay, I have cancelled the pending preview and have not placed the order."
            max_steps = 0

        for step_idx in range(max_steps):
            llm_resp = await provider.generate(
                system_prompt=system_prompt,
                messages=history,
                tools=tools,
                context=context,
                state=current_state,
                user_profile=user_profile_dict,
                step_tool_results=step_tool_results,
                pricing_config=pricing_dict,
            )

            if llm_resp.context_updates or llm_resp.clear_pending_confirmation:
                context = _apply_context_updates(
                    context,
                    llm_resp.context_updates,
                    clear_pending=llm_resp.clear_pending_confirmation,
                )
            if llm_resp.state_hint is not None:
                current_state = llm_resp.state_hint
            clarification_needed = llm_resp.clarification_needed or confirmation_blocked_this_turn

            if not llm_resp.tool_calls:
                if llm_resp.text:
                    final_text = llm_resp.text
                break

            opaque_model_content = (
                (llm_resp.opaque_turn_state or {}).get("model_content")
                if llm_resp.opaque_turn_state
                else None
            )

            for call_idx, call in enumerate(llm_resp.tool_calls):
                redacted_args = _redact_dict(call.arguments)
                persisted_tool_calls.append(
                    {"id": call.id, "name": call.name, "arguments": redacted_args}
                )
                round_opaque = opaque_model_content if call_idx == 0 else None

                # --- CRITICAL SAFETY BARRIER: forbid confirmation bypass ---
                block_code: str | None = None
                block_message: str | None = None
                if call.name == "place_order":
                    pending = context.pending_confirmation
                    if (
                        preview_created_this_turn
                        or initial_state != "AWAITING_CONFIRMATION"
                        or pending is None
                    ):
                        block_code = "CONFIRMATION_REQUIRED"
                        block_message = (
                            "Order placement requires a prior preview and explicit customer "
                            "confirmation in a subsequent turn."
                        )
                    elif confirm_intent.kind == "ambiguous":
                        block_code = "CONFIRMATION_REQUIRED"
                        block_message = (
                            "Ambiguous reply does not authorize order placement. Please reply "
                            "'confirm order' to proceed or 'cancel' to abort."
                        )
                    elif not confirm_intent.authorizes_standard_order:
                        block_code = "CONFIRMATION_REQUIRED"
                        block_message = (
                            "Explicit customer confirmation is required before placing this order."
                        )
                    elif (
                        pending.requires_high_value_confirm
                        and not confirm_intent.authorizes_high_value_order
                    ):
                        block_code = "HIGH_VALUE_CONFIRM_REQUIRED"
                        block_message = (
                            "This order exceeds the high-value threshold. Please reply "
                            "'confirm high value order' to place it, or 'cancel' to abort."
                        )

                if block_code is not None and block_message is not None:
                    err = {
                        "code": block_code,
                        "message": block_message,
                        "status_code": 409 if block_code == "CONFIRMATION_REQUIRED" else 422,
                        "details": {},
                    }
                    trace_rec = ToolExecutionRecord(
                        tool_name=call.name,
                        arguments=redacted_args,
                        ok=False,
                        duration_ms=0.0,
                        error_code=err["code"],
                        error_message=err["message"],
                        summary="Blocked: explicit confirmation required",
                    )
                    tool_trace.append(trace_rec)
                    step_tool_results.append(
                        {
                            "call_id": call.id,
                            "round": step_idx,
                            "tool_name": call.name,
                            "arguments": redacted_args,
                            "ok": False,
                            "error": err,
                            "opaque_model_content": round_opaque,
                        }
                    )
                    persisted_tool_results.append(
                        {"tool_name": call.name, "ok": False, "error": err}
                    )
                    confirmation_blocked_this_turn = True
                    clarification_needed = True
                    logger.warning(
                        "agent_tool_blocked conversation_id=%s provider=%s tool=%s code=%s",
                        conv_id,
                        provider.name,
                        call.name,
                        err["code"],
                    )
                    continue

                # Inject server-side confirmation_token strictly when authorized for
                # the active preview so external LLM providers never see the token.
                exec_args = dict(call.arguments)
                if (
                    call.name == "place_order"
                    and context.pending_confirmation is not None
                    and str(exec_args.get("confirmation_id") or "")
                    == context.pending_confirmation.confirmation_id
                ):
                    if not exec_args.get("confirmation_token"):
                        exec_args["confirmation_token"] = (
                            context.pending_confirmation.confirmation_token
                        )
                    exec_args["high_value_confirmed"] = bool(
                        context.pending_confirmation.requires_high_value_confirm
                        and confirm_intent.authorizes_high_value_order
                    )

                exec_res = await self._mcp_executor.execute(
                    call.name,
                    exec_args,
                    raw_token=raw_token,
                    user_id=user_id,
                    token_id=token_id,
                )
                error_code = (exec_res.error or {}).get("code")
                error_msg = (exec_res.error or {}).get("message")
                summary = _summarize_tool_result(
                    call.name,
                    exec_res.ok,
                    exec_res.data,
                    exec_res.error,
                )
                safe_tool_data = (
                    _redact_dict(exec_res.data) if isinstance(exec_res.data, dict) else None
                )
                tool_trace.append(
                    ToolExecutionRecord(
                        tool_name=call.name,
                        arguments=redacted_args,
                        ok=exec_res.ok,
                        duration_ms=exec_res.duration_ms,
                        error_code=str(error_code) if error_code else None,
                        error_message=str(error_msg) if error_msg else None,
                        summary=summary,
                    )
                )
                step_tool_results.append(
                    {
                        "call_id": call.id,
                        "round": step_idx,
                        "tool_name": call.name,
                        "arguments": redacted_args,
                        "ok": exec_res.ok,
                        "data": safe_tool_data,
                        "error": exec_res.error,
                        "opaque_model_content": round_opaque,
                    }
                )
                persisted_tool_results.append(
                    {
                        "tool_name": call.name,
                        "ok": exec_res.ok,
                        "summary": summary,
                        "error_code": error_code,
                    }
                )
                logger.info(
                    "agent_tool_call conversation_id=%s provider=%s tool=%s "
                    "ok=%s duration_ms=%.2f error_code=%s",
                    conv_id,
                    provider.name,
                    call.name,
                    exec_res.ok,
                    exec_res.duration_ms,
                    error_code,
                )

                if exec_res.ok and exec_res.data is not None:
                    if call.name in {"add_to_cart", "view_cart"}:
                        latest_cart = exec_res.data
                        if call.name == "add_to_cart":
                            # Any cart mutation immediately invalidates prior pending previews.
                            context.pending_confirmation = None
                    elif call.name == "preview_order":
                        latest_preview = exec_res.data
                        preview_created_this_turn = True
                        current_state = "AWAITING_CONFIRMATION"
                        context.pending_confirmation = PendingConfirmationState(
                            confirmation_id=str(exec_res.data["confirmation_id"]),
                            confirmation_token=str(exec_res.data["confirmation_token"]),
                            expires_at=str(exec_res.data["expires_at"]),
                            cart_version=int(exec_res.data["cart_version"]),
                            restaurant_id=str(exec_res.data["restaurant_id"]),
                            restaurant_name=str(exec_res.data["restaurant_name"]),
                            payable_total_inr=str(exec_res.data["pricing"]["payable_total_inr"]),
                            requires_high_value_confirm=bool(
                                exec_res.data.get("requires_high_value_confirm", False)
                            ),
                            high_value_warning_shown=bool(
                                exec_res.data.get("requires_high_value_confirm", False)
                            ),
                        )
                    elif call.name == "place_order":
                        latest_order = exec_res.data.get("order")
                        context.pending_confirmation = None
                        if latest_order is not None:
                            context.last_order_id = str(latest_order.get("id"))
                        current_state = "ORDER_PLACED"
                    elif call.name in {"track_order", "cancel_order"}:
                        latest_order = exec_res.data
                        if call.name == "cancel_order":
                            current_state = "CANCELLED"
        else:
            if max_steps > 0:
                logger.warning(
                    "agent_max_tool_rounds conversation_id=%s provider=%s max_steps=%d "
                    "error_code=MAX_TOOL_ROUNDS_EXCEEDED",
                    conv_id,
                    provider.name,
                    max_steps,
                )
                final_text = (
                    "I reached the maximum number of steps while handling your request. "
                    "Please narrow down what you would like to order."
                )
                clarification_needed = True

        # Persist tool & assistant messages plus updated state/context.
        next_ts = turn_ts + timedelta(milliseconds=1)
        if persisted_tool_calls:
            await append_message(
                session,
                conversation_id=conv_id,
                role="tool",
                content=f"Executed {len(persisted_tool_calls)} tool call(s).",
                now_utc=next_ts,
                tool_calls=persisted_tool_calls,
                tool_results=persisted_tool_results,
            )
            next_ts = next_ts + timedelta(milliseconds=1)
        await append_message(
            session,
            conversation_id=conv_id,
            role="assistant",
            content=final_text,
            now_utc=next_ts,
        )
        await save_conversation_state(
            session,
            conversation,
            state=current_state,
            context=context,
            provider_name=provider.name,
            now_utc=next_ts,
        )

        total_ms = round((time.perf_counter() - turn_start) * 1000.0, 2)
        logger.info(
            "agent_turn_complete conversation_id=%s provider=%s state=%s tools=%d duration_ms=%.2f",
            conv_id,
            provider.name,
            current_state,
            len(tool_trace),
            total_ms,
        )

        requires_confirmation = (
            current_state == "AWAITING_CONFIRMATION" and context.pending_confirmation is not None
        )
        requires_hv = bool(
            requires_confirmation
            and context.pending_confirmation is not None
            and context.pending_confirmation.requires_high_value_confirm
        )

        # Keep confirmation_id visible; REST/MCP confirmation_token stays server-side in context
        # for chat follow-up turns so it is never needlessly leaked to client logs.
        safe_preview: dict[str, Any] | None = None
        if latest_preview is not None:
            safe_preview = {k: v for k, v in latest_preview.items() if k != "confirmation_token"}

        return AgentChatResponse(
            conversation_id=conv_id,
            response=final_text,
            state=current_state,
            provider=provider.name,
            tool_trace=tool_trace,
            cart=latest_cart,
            preview=safe_preview,
            order=latest_order,
            requires_confirmation=requires_confirmation,
            requires_high_value_confirm=requires_hv,
            clarification_needed=clarification_needed,
            constraints=context.constraints,
            duration_ms=total_ms,
        )

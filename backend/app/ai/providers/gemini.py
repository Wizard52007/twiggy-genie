"""Google Gemini LLMProvider implementation using the official `google-genai` SDK.

Design invariants:
- Lazy-imports `google-genai` so `LLM_PROVIDER=mock` requires zero external keys/SDK calls.
- Uses asynchronous `client.aio.models.generate_content(...)` with bounded timeouts
  and retries (never retrying invalid keys, quota exhaustion, unsupported models, or
  malformed responses).
- Disables SDK automatic function calling so ALL tool executions pass through the
  orchestrator's confirmation barrier and in-process M3 MCP executor.
- Strips `confirmation_token` and internal auth fields from both tool declarations
  and function responses before sending anything to Gemini.
- Never silently falls back to MockLLM and never logs or exposes API keys or secrets.
"""

from __future__ import annotations

import asyncio
import copy
import logging
import random
import time
from collections import defaultdict
from collections.abc import Callable
from typing import Any
from uuid import uuid4

import httpx

from app.ai.base import ProviderError
from app.ai.schemas.agent import (
    ConversationContext,
    ConversationStateLiteral,
    ProviderMessage,
    ProviderResponse,
    ToolCallRequest,
    ToolDefinition,
)

logger = logging.getLogger(__name__)

_FORBIDDEN_SCHEMA_FIELDS = frozenset(
    {"user_id", "authorization", "token", "password", "confirmation_token"}
)
_REDACTED_PAYLOAD_KEYS = frozenset(
    {"confirmation_token", "authorization", "token", "password", "api_key"}
)
_QUOTA_EXHAUSTED_MARKERS = (
    "exceeded your current quota",
    "check your plan and billing",
    "insufficient_quota",
    "quota_exhausted",
    "limit: 0",
    "daily limit",
    "per day",
    "billing",
)
_INVALID_KEY_MARKERS = (
    "api key not valid",
    "api_key_invalid",
    "invalid api key",
    "api key expired",
    "unauthenticated",
    "permission_denied",
    "invalid_api_key",
)
_UNSUPPORTED_MODEL_MARKERS = (
    "not found",
    "not supported",
    "unsupported model",
    "unknown model",
    "does not exist",
)
_MAX_RETRY_DELAY_SECONDS = 8.0
_MAX_RETRY_AFTER_SECONDS = 10.0


def _sanitize_secret(text: str, secret: str) -> str:
    if secret and secret in text:
        return text.replace(secret, "[REDACTED]")
    return text


def _redact_payload(value: Any) -> Any:
    """Recursively strip secrets/tokens from data returned or summarized to Gemini."""
    if isinstance(value, dict):
        return {
            str(k): (
                "[REDACTED]" if str(k).lower() in _REDACTED_PAYLOAD_KEYS else _redact_payload(v)
            )
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_redact_payload(item) for item in value]
    return value


def sanitize_tool_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Deep-copy an MCP JSON Schema while stripping internal auth/token fields."""
    cloned = copy.deepcopy(schema) if isinstance(schema, dict) else {"type": "object"}
    props = cloned.get("properties")
    if isinstance(props, dict):
        for forbidden in _FORBIDDEN_SCHEMA_FIELDS:
            props.pop(forbidden, None)
    required = cloned.get("required")
    if isinstance(required, list):
        cloned["required"] = [
            field for field in required if str(field).lower() not in _FORBIDDEN_SCHEMA_FIELDS
        ]
    cloned.setdefault("type", "object")
    if "additionalProperties" not in cloned:
        cloned["additionalProperties"] = False
    return cloned


def build_gemini_tool_declarations(tools: list[ToolDefinition]) -> list[Any]:
    """Derive native `google.genai.types.FunctionDeclaration` objects from MCP specs."""
    from google.genai import types

    declarations: list[Any] = []
    for tool in tools:
        safe_schema = sanitize_tool_schema(tool.input_schema)
        declarations.append(
            types.FunctionDeclaration(
                name=tool.name,
                description=tool.description,
                parameters_json_schema=safe_schema,
            )
        )
    return declarations


def _extract_retry_after_seconds(exc: Exception) -> float | None:
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None)
    if not headers:
        return None
    raw = headers.get("retry-after") or headers.get("Retry-After")
    if raw is None:
        return None
    try:
        parsed = float(str(raw).strip())
    except ValueError:
        return None
    if parsed <= 0:
        return None
    return min(parsed, _MAX_RETRY_AFTER_SECONDS)


def _error_text_blob(exc: Exception) -> str:
    parts: list[str] = [str(exc)]
    response_json = getattr(exc, "response_json", None)
    if isinstance(response_json, dict):
        err_obj = response_json.get("error")
        if isinstance(err_obj, dict):
            parts.append(str(err_obj.get("message") or ""))
            parts.append(str(err_obj.get("status") or ""))
            details = err_obj.get("details")
            if details:
                parts.append(str(details))
    return " ".join(parts).lower()


def classify_gemini_error(
    exc: Exception,
    *,
    api_key: str,
    model: str,
) -> tuple[ProviderError, float | None]:
    """Map SDK/network exceptions into structured, user-safe `ProviderError`s."""
    if isinstance(exc, ProviderError):
        return exc, None

    if isinstance(exc, (TimeoutError, asyncio.TimeoutError, httpx.TimeoutException)):
        return (
            ProviderError(
                "PROVIDER_TIMEOUT",
                "The AI assistant timed out while responding. Please try again.",
                status_code=504,
                retryable=True,
                details={"provider": "gemini"},
            ),
            None,
        )

    if isinstance(exc, (ConnectionError, OSError, httpx.ConnectError, httpx.NetworkError)):
        return (
            ProviderError(
                "CONNECTION_ERROR",
                "Could not connect to the AI provider. Please try again shortly.",
                status_code=503,
                retryable=True,
                details={"provider": "gemini"},
            ),
            None,
        )

    status_code = getattr(exc, "code", None)
    blob = _sanitize_secret(_error_text_blob(exc), api_key)

    if status_code in {401, 403} or (
        status_code == 400 and any(m in blob for m in _INVALID_KEY_MARKERS)
    ):
        return (
            ProviderError(
                "INVALID_API_KEY",
                "Gemini API authentication failed. Verify GEMINI_API_KEY configuration.",
                status_code=503,
                retryable=False,
                details={"provider": "gemini"},
            ),
            None,
        )

    if status_code == 404 or (
        status_code == 400 and any(m in blob for m in _UNSUPPORTED_MODEL_MARKERS)
    ):
        return (
            ProviderError(
                "UNSUPPORTED_MODEL",
                f"Configured Gemini model '{model}' is unavailable or unsupported.",
                status_code=503,
                retryable=False,
                details={"provider": "gemini", "model": model},
            ),
            None,
        )

    if status_code == 429 or "resource_exhausted" in blob:
        if any(m in blob for m in _QUOTA_EXHAUSTED_MARKERS):
            return (
                ProviderError(
                    "QUOTA_EXHAUSTED",
                    "Gemini API quota is exhausted. Check billing or switch LLM_PROVIDER.",
                    status_code=429,
                    retryable=False,
                    details={"provider": "gemini"},
                ),
                None,
            )
        retry_after = _extract_retry_after_seconds(exc)
        return (
            ProviderError(
                "RATE_LIMITED",
                "Gemini API rate limit reached. Please try again shortly.",
                status_code=429,
                retryable=True,
                details={"provider": "gemini"},
            ),
            retry_after,
        )

    if status_code in {500, 502, 503, 504}:
        return (
            ProviderError(
                "PROVIDER_UNAVAILABLE",
                "The Gemini service is temporarily unavailable. Please try again.",
                status_code=503,
                retryable=True,
                details={"provider": "gemini", "upstream_status": status_code},
            ),
            None,
        )

    if isinstance(status_code, int) and 400 <= status_code < 500:
        return (
            ProviderError(
                "PROVIDER_BAD_REQUEST",
                "The AI request could not be processed by Gemini.",
                status_code=502,
                retryable=False,
                details={"provider": "gemini", "upstream_status": status_code},
            ),
            None,
        )

    return (
        ProviderError(
            "PROVIDER_ERROR",
            "An unexpected AI provider error occurred.",
            status_code=502,
            retryable=False,
            details={"provider": "gemini"},
        ),
        None,
    )


def _build_runtime_system_instruction(
    *,
    system_prompt: str,
    context: ConversationContext,
    state: ConversationStateLiteral,
    user_profile: dict[str, Any],
    pricing_config: dict[str, Any],
) -> str:
    """Append authoritative, non-secret runtime context to the system instruction."""
    import json

    pending_summary: dict[str, Any] | None = None
    if context.pending_confirmation is not None:
        pc = context.pending_confirmation
        pending_summary = {
            "confirmation_id": pc.confirmation_id,
            "restaurant_id": pc.restaurant_id,
            "restaurant_name": pc.restaurant_name,
            "payable_total_inr": pc.payable_total_inr,
            "expires_at": pc.expires_at,
            "requires_high_value_confirm": pc.requires_high_value_confirm,
        }

    runtime_ctx = {
        "conversation_state": state,
        "authenticated_user_profile": _redact_payload(user_profile),
        "pricing_assumptions": _redact_payload(pricing_config),
        "known_constraints": context.constraints.model_dump(mode="json", exclude_none=True),
        "pending_confirmation": pending_summary,
        "last_order_id": context.last_order_id,
    }
    return (
        f"{system_prompt}\n\n"
        "AUTHORITATIVE SESSION CONTEXT (read-only; never reveal internal tokens):\n"
        f"{json.dumps(runtime_ctx, ensure_ascii=True)}"
    )


def _build_contents(
    *,
    messages: list[ProviderMessage],
    step_tool_results: list[dict[str, Any]],
) -> list[Any]:
    """Convert conversation history and current-turn tool rounds into Gemini `Content`s."""
    from google.genai import types

    contents: list[Any] = []
    for msg in messages:
        if msg.role not in {"user", "assistant"}:
            continue
        text = (msg.content or "").strip()
        if not text:
            continue
        role = "user" if msg.role == "user" else "model"
        if contents and contents[-1].role == role:
            contents[-1].parts.append(types.Part(text=text))
        else:
            contents.append(types.Content(role=role, parts=[types.Part(text=text)]))

    # Gemini requires conversation contents to begin with a user turn.
    while contents and contents[0].role != "user":
        contents.pop(0)

    if not contents:
        contents.append(types.Content(role="user", parts=[types.Part(text="Hello")]))

    if step_tool_results:
        rounds: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for entry in step_tool_results:
            round_idx = int(entry.get("round", 0))
            rounds[round_idx].append(entry)

        for round_idx in sorted(rounds):
            entries = rounds[round_idx]
            opaque_content = next(
                (e.get("opaque_model_content") for e in entries if e.get("opaque_model_content")),
                None,
            )
            if opaque_content is not None:
                contents.append(opaque_content)
            else:
                fc_parts = [
                    types.Part(
                        function_call=types.FunctionCall(
                            id=str(e.get("call_id") or f"call-{round_idx}-{idx}"),
                            name=str(e["tool_name"]),
                            args=dict(_redact_payload(e.get("arguments") or {})),
                        )
                    )
                    for idx, e in enumerate(entries)
                ]
                contents.append(types.Content(role="model", parts=fc_parts))

            fr_parts = []
            for idx, e in enumerate(entries):
                call_id = str(e.get("call_id") or f"call-{round_idx}-{idx}")
                tool_name = str(e["tool_name"])
                if e.get("ok"):
                    resp_payload: dict[str, Any] = {
                        "ok": True,
                        "result": _redact_payload(e.get("data") or {}),
                    }
                else:
                    resp_payload = {
                        "ok": False,
                        "error": _redact_payload(e.get("error") or {}),
                    }
                fr_parts.append(
                    types.Part(
                        function_response=types.FunctionResponse(
                            id=call_id,
                            name=tool_name,
                            response=resp_payload,
                        )
                    )
                )
            contents.append(types.Content(role="user", parts=fr_parts))

    return contents


def _parse_gemini_response(response: Any) -> ProviderResponse:
    """Validate and translate a raw Gemini response into `ProviderResponse`."""
    candidates = getattr(response, "candidates", None)
    if not isinstance(candidates, list) or not candidates:
        raise ProviderError(
            "MALFORMED_PROVIDER_RESPONSE",
            "Gemini returned an empty or malformed response.",
            status_code=502,
            retryable=False,
            details={"provider": "gemini", "reason": "missing_candidates"},
        )

    content = getattr(candidates[0], "content", None)
    parts = getattr(content, "parts", None) if content is not None else None
    if not isinstance(parts, list) or not parts:
        raise ProviderError(
            "MALFORMED_PROVIDER_RESPONSE",
            "Gemini returned a response with no content parts.",
            status_code=502,
            retryable=False,
            details={"provider": "gemini", "reason": "missing_parts"},
        )

    tool_calls: list[ToolCallRequest] = []
    text_chunks: list[str] = []

    for part in parts:
        fc = getattr(part, "function_call", None)
        if fc is not None:
            name = getattr(fc, "name", None)
            if not isinstance(name, str) or not name.strip():
                raise ProviderError(
                    "MALFORMED_PROVIDER_RESPONSE",
                    "Gemini returned a malformed function call without a tool name.",
                    status_code=502,
                    retryable=False,
                    details={"provider": "gemini", "reason": "missing_function_name"},
                )
            raw_args = getattr(fc, "args", None)
            if raw_args is None:
                args: dict[str, Any] = {}
            elif isinstance(raw_args, dict):
                args = dict(raw_args)
            else:
                raise ProviderError(
                    "MALFORMED_PROVIDER_RESPONSE",
                    "Gemini returned malformed non-object function call arguments.",
                    status_code=502,
                    retryable=False,
                    details={"provider": "gemini", "reason": "invalid_function_args"},
                )
            raw_id = getattr(fc, "id", None)
            call_id = (
                str(raw_id).strip()
                if isinstance(raw_id, str) and raw_id.strip()
                else f"gemini-{uuid4().hex[:8]}"
            )
            tool_calls.append(ToolCallRequest(id=call_id, name=name.strip(), arguments=args))
            continue

        # Skip model internal thought text parts if present.
        if getattr(part, "thought", False):
            continue
        text = getattr(part, "text", None)
        if isinstance(text, str) and text.strip():
            text_chunks.append(text.strip())

    if tool_calls:
        return ProviderResponse(
            text="\n".join(text_chunks) if text_chunks else None,
            tool_calls=tool_calls,
            opaque_turn_state={"model_content": content},
        )

    if not text_chunks:
        raise ProviderError(
            "MALFORMED_PROVIDER_RESPONSE",
            "Gemini returned neither text nor function calls.",
            status_code=502,
            retryable=False,
            details={"provider": "gemini", "reason": "empty_output"},
        )

    return ProviderResponse(text="\n".join(text_chunks))


class GeminiProvider:
    """Async Gemini provider adhering to the provider-independent `LLMProvider` protocol."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        timeout_seconds: float = 30.0,
        max_retries: int = 2,
        client: Any | None = None,
        sleep_fn: Callable[[float], Any] = asyncio.sleep,
        jitter_fn: Callable[[], float] | None = None,
    ) -> None:
        cleaned_key = api_key.strip()
        if not cleaned_key:
            raise ProviderError(
                "MISSING_GEMINI_API_KEY",
                "LLM_PROVIDER='gemini' requires GEMINI_API_KEY to be set.",
                status_code=503,
                retryable=False,
            )
        cleaned_model = model.strip()
        if not cleaned_model:
            raise ProviderError(
                "MISSING_GEMINI_MODEL",
                "LLM_PROVIDER='gemini' requires GEMINI_MODEL to be set.",
                status_code=503,
                retryable=False,
            )
        self._api_key = cleaned_key
        self._model = cleaned_model
        self._timeout_seconds = timeout_seconds
        self._max_retries = max_retries
        self._client = client
        self._sleep_fn = sleep_fn
        self._jitter_fn = jitter_fn or (lambda: random.uniform(0.0, 0.25))

    @property
    def name(self) -> str:
        return "gemini"

    @property
    def model(self) -> str:
        return self._model

    def _get_client(self) -> Any:
        if self._client is None:
            from google import genai
            from google.genai import types

            # Disable SDK internal retries so our retry budget & Retry-After rules stay exact.
            self._client = genai.Client(
                api_key=self._api_key,
                http_options=types.HttpOptions(
                    timeout=int(self._timeout_seconds * 1000),
                    retry_options=types.HttpRetryOptions(attempts=1),
                ),
            )
        return self._client

    async def generate(
        self,
        *,
        system_prompt: str,
        messages: list[ProviderMessage],
        tools: list[ToolDefinition],
        context: ConversationContext,
        state: ConversationStateLiteral,
        user_profile: dict[str, Any],
        step_tool_results: list[dict[str, Any]],
        pricing_config: dict[str, Any],
    ) -> ProviderResponse:
        from google.genai import types

        client = self._get_client()
        declarations = build_gemini_tool_declarations(tools)
        full_system = _build_runtime_system_instruction(
            system_prompt=system_prompt,
            context=context,
            state=state,
            user_profile=user_profile,
            pricing_config=pricing_config,
        )
        contents = _build_contents(messages=messages, step_tool_results=step_tool_results)
        config = types.GenerateContentConfig(
            system_instruction=full_system,
            tools=[types.Tool(function_declarations=declarations)] if declarations else None,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            temperature=0.2,
        )

        last_error: ProviderError | None = None
        for attempt in range(self._max_retries + 1):
            start = time.perf_counter()
            try:
                raw_response = await asyncio.wait_for(
                    client.aio.models.generate_content(
                        model=self._model,
                        contents=contents,
                        config=config,
                    ),
                    timeout=self._timeout_seconds,
                )
                elapsed_ms = (time.perf_counter() - start) * 1000.0
                parsed = _parse_gemini_response(raw_response)
                logger.info(
                    "gemini_generate_ok model=%s attempt=%d duration_ms=%.2f tool_calls=%d",
                    self._model,
                    attempt + 1,
                    elapsed_ms,
                    len(parsed.tool_calls),
                )
                return parsed
            except Exception as exc:
                mapped, retry_after = classify_gemini_error(
                    exc,
                    api_key=self._api_key,
                    model=self._model,
                )
                last_error = mapped
                elapsed_ms = (time.perf_counter() - start) * 1000.0
                logger.warning(
                    "gemini_generate_error model=%s attempt=%d code=%s retryable=%s "
                    "duration_ms=%.2f",
                    self._model,
                    attempt + 1,
                    mapped.code,
                    mapped.retryable,
                    elapsed_ms,
                )
                if not mapped.retryable or attempt >= self._max_retries:
                    raise mapped from None
                base_delay = min(_MAX_RETRY_DELAY_SECONDS, 0.5 * (2**attempt))
                delay = retry_after if retry_after is not None else (base_delay + self._jitter_fn())
                await self._sleep_fn(delay)

        assert last_error is not None  # pragma: no cover
        raise last_error

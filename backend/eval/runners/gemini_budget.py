"""Hard-capped Gemini request budget proxy with zero modifications to `app/ai/`."""

from __future__ import annotations

import time
from typing import Any

from app.ai.base import ProviderError
from app.ai.providers.gemini import GeminiProvider
from eval.schemas import GeminiRequestTelemetry


class EvalBudgetExhaustedError(ProviderError):
    """Raised immediately before sending any model call beyond the eval request cap."""

    def __init__(self, max_requests: int) -> None:
        super().__init__(
            "EVAL_BUDGET_EXHAUSTED",
            f"Evaluation Gemini request budget exhausted ({max_requests}/{max_requests}).",
            status_code=429,
            retryable=False,
        )


class _BudgetedModelsProxy:
    def __init__(self, inner_models: Any, tracker: GeminiBudgetTracker) -> None:
        self._inner = inner_models
        self._tracker = tracker

    async def generate_content(self, *args: Any, **kwargs: Any) -> Any:
        self._tracker.reserve_request()
        start = time.perf_counter()
        model = str(kwargs.get("model") or self._tracker.model)
        try:
            response = await self._inner.generate_content(*args, **kwargs)
            elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
            usage = getattr(response, "usage_metadata", None)
            self._tracker.record(
                model=model,
                latency_ms=elapsed_ms,
                ok=True,
                error_code=None,
                prompt_tokens=getattr(usage, "prompt_token_count", None) if usage else None,
                candidates_tokens=getattr(usage, "candidates_token_count", None) if usage else None,
                total_tokens=getattr(usage, "total_token_count", None) if usage else None,
            )
            return response
        except Exception as exc:
            elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
            self._tracker.record(
                model=model,
                latency_ms=elapsed_ms,
                ok=False,
                error_code=type(exc).__name__,
                prompt_tokens=None,
                candidates_tokens=None,
                total_tokens=None,
            )
            raise


class _BudgetedAioProxy:
    def __init__(self, inner_aio: Any, tracker: GeminiBudgetTracker) -> None:
        self.models = _BudgetedModelsProxy(inner_aio.models, tracker)


class _BudgetedGenAIClientProxy:
    def __init__(self, inner_client: Any, tracker: GeminiBudgetTracker) -> None:
        self.aio = _BudgetedAioProxy(inner_client.aio, tracker)


class GeminiBudgetTracker:
    """Tracks every real Gemini API call and enforces a strict upper request cap."""

    def __init__(self, *, max_requests: int = 20, model: str = "gemini-3.5-flash-lite") -> None:
        if max_requests < 1:
            raise ValueError("max_requests must be >= 1")
        self.max_requests = max_requests
        self.model = model
        self.requests_used = 0
        self.requests_failed = 0
        self.current_case_id: str | None = None
        self.current_turn_index: int | None = None
        self.telemetry: list[GeminiRequestTelemetry] = []

    @property
    def remaining(self) -> int:
        return max(0, self.max_requests - self.requests_used)

    @property
    def exhausted(self) -> bool:
        return self.requests_used >= self.max_requests

    def set_context(self, case_id: str | None, turn_index: int | None) -> None:
        self.current_case_id = case_id
        self.current_turn_index = turn_index

    def reserve_request(self) -> None:
        if self.requests_used >= self.max_requests:
            raise EvalBudgetExhaustedError(self.max_requests)
        self.requests_used += 1

    def record(
        self,
        *,
        model: str,
        latency_ms: float,
        ok: bool,
        error_code: str | None,
        prompt_tokens: int | None,
        candidates_tokens: int | None,
        total_tokens: int | None,
    ) -> None:
        if not ok:
            self.requests_failed += 1
        self.telemetry.append(
            GeminiRequestTelemetry(
                request_index=len(self.telemetry) + 1,
                case_id=self.current_case_id,
                turn_index=self.current_turn_index,
                model=model,
                latency_ms=latency_ms,
                ok=ok,
                error_code=error_code,
                prompt_tokens=prompt_tokens,
                candidates_tokens=candidates_tokens,
                total_tokens=total_tokens,
            )
        )

    def token_totals(self) -> tuple[int | None, int | None, int | None]:
        p = [t.prompt_tokens for t in self.telemetry if t.prompt_tokens is not None]
        c = [t.candidates_tokens for t in self.telemetry if t.candidates_tokens is not None]
        tot = [t.total_tokens for t in self.telemetry if t.total_tokens is not None]
        return (
            sum(p) if p else None,
            sum(c) if c else None,
            sum(tot) if tot else None,
        )


def build_budgeted_gemini_provider(
    *,
    api_key: str,
    model: str,
    timeout_seconds: float = 30.0,
    max_requests: int = 20,
    inner_client: Any | None = None,
) -> tuple[GeminiProvider, GeminiBudgetTracker]:
    """Build a `GeminiProvider` with `max_retries=0` and a hard request-cap client proxy."""
    tracker = GeminiBudgetTracker(max_requests=max_requests, model=model)
    if inner_client is None:
        from google import genai
        from google.genai import types

        inner_client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                timeout=int(timeout_seconds * 1000),
                retry_options=types.HttpRetryOptions(attempts=1),
            ),
        )
    proxy_client = _BudgetedGenAIClientProxy(inner_client, tracker)
    provider = GeminiProvider(
        api_key=api_key,
        model=model,
        timeout_seconds=timeout_seconds,
        max_retries=0,
        client=proxy_client,
    )
    return provider, tracker

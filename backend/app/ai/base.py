"""Provider-independent LLM interface and configuration-driven provider factory."""

from __future__ import annotations

from typing import Any, Protocol

from app.ai.schemas.agent import (
    ConversationContext,
    ConversationStateLiteral,
    ProviderMessage,
    ProviderResponse,
    ToolDefinition,
)
from app.core.config import Settings
from app.core.errors import DomainError


class ProviderConfigurationError(DomainError):
    """Raised when the configured `LLM_PROVIDER` is unsupported or misconfigured."""

    def __init__(self, code: str, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(code=code, message=message, status_code=503, details=details)


class ProviderError(DomainError):
    """Raised when a configured LLM provider fails at runtime with a safe error."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status_code: int = 502,
        retryable: bool = False,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=status_code, details=details)
        self.retryable = retryable


class LLMProvider(Protocol):
    """Protocol implemented by MockLLMProvider and future providers (e.g., Gemini)."""

    @property
    def name(self) -> str: ...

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
    ) -> ProviderResponse: ...


def build_llm_provider(settings: Settings) -> LLMProvider:
    """Instantiate the configured provider from `Settings.llm_provider`.

    Supports `mock` (zero external API keys) and `gemini` (`google-genai`, lazy-imported).
    Never silently falls back from `gemini` to `mock`.
    """
    provider_name = (settings.llm_provider or "").strip().lower()
    if not provider_name:
        raise ProviderConfigurationError(
            "MISSING_LLM_PROVIDER",
            "LLM_PROVIDER must be configured (supported: 'mock', 'gemini').",
        )
    if provider_name == "mock":
        from app.ai.providers.mock import MockLLMProvider

        return MockLLMProvider()
    if provider_name == "gemini":
        if not settings.gemini_api_key.strip():
            raise ProviderConfigurationError(
                "MISSING_GEMINI_API_KEY",
                "LLM_PROVIDER='gemini' requires GEMINI_API_KEY to be set.",
            )
        if not settings.gemini_model.strip():
            raise ProviderConfigurationError(
                "MISSING_GEMINI_MODEL",
                "LLM_PROVIDER='gemini' requires GEMINI_MODEL to be set.",
            )
        from app.ai.providers.gemini import GeminiProvider

        return GeminiProvider(
            api_key=settings.gemini_api_key.strip(),
            model=settings.gemini_model.strip(),
            timeout_seconds=settings.gemini_timeout_seconds,
            max_retries=settings.gemini_max_retries,
        )
    raise ProviderConfigurationError(
        "UNSUPPORTED_LLM_PROVIDER",
        f"Unsupported LLM_PROVIDER '{provider_name}'. Supported providers: mock, gemini.",
        details={"supported_providers": ["mock", "gemini"]},
    )

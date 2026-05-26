"""Multi-provider LLM abstraction.

Supports OpenAI, Groq, Google Gemini, and OpenRouter through a unified factory.
Groq and OpenRouter use the OpenAI-compatible API (ChatOpenAI with custom base_url).
Gemini uses langchain-google-genai.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from typing import Any

from langchain_core.language_models import BaseChatModel

from app.core.config import settings

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Provider constants
# ---------------------------------------------------------------------------

PROVIDER_OPENAI = "openai"
PROVIDER_GROQ = "groq"
PROVIDER_GEMINI = "gemini"
PROVIDER_OPENROUTER = "openrouter"

SUPPORTED_PROVIDERS = frozenset(
    {
        PROVIDER_OPENAI,
        PROVIDER_GROQ,
        PROVIDER_GEMINI,
        PROVIDER_OPENROUTER,
    }
)

# Recommended default models per provider
DEFAULT_MODELS: dict[str, str] = {
    PROVIDER_OPENAI: "gpt-4.1-mini",
    PROVIDER_GROQ: "llama-3.3-70b-versatile",
    PROVIDER_GEMINI: "gemini-2.0-flash",
    PROVIDER_OPENROUTER: "openai/gpt-4o-mini",
}

# Groq models known to support tool calling
GROQ_TOOL_MODELS = frozenset(
    {
        "llama-3.3-70b-versatile",
        "llama-3.1-8b-instant",
        "mixtral-8x7b-32768",
        "deepseek-r1-distill-llama-70b",
    }
)

# ---------------------------------------------------------------------------
# API key resolution
# ---------------------------------------------------------------------------


def get_api_key(provider: str) -> str:
    """Return the API key for *provider*, or '' if not configured."""
    if provider == PROVIDER_OPENAI:
        return settings.OPENAI_API_KEY
    if provider == PROVIDER_GROQ:
        return settings.GROQ_API_KEY
    if provider == PROVIDER_GEMINI:
        return settings.GEMINI_API_KEY
    if provider == PROVIDER_OPENROUTER:
        return settings.OPENROUTER_API_KEY
    logger.warning("Unknown provider %r, falling back to OPENAI_API_KEY", provider)
    return settings.OPENAI_API_KEY


def validate_config(provider: str) -> str | None:
    """Return an error message if the provider config is invalid, or None."""
    if provider not in SUPPORTED_PROVIDERS:
        return (
            f"Unsupported LLM provider: {provider!r} "
            f"(supported: {', '.join(sorted(SUPPORTED_PROVIDERS))})"
        )
    if not get_api_key(provider):
        return (
            f"{provider.upper()}_API_KEY is not configured in .env. "
            f"Set it or change LLM_PROVIDER to a configured provider."
        )
    return None


# ---------------------------------------------------------------------------
# Model creation
# ---------------------------------------------------------------------------


def _create_openai_chat_model(
    model: str,
    temperature: float,
    api_key: str,
    *,
    base_url: str | None = None,
    default_headers: dict[str, str] | None = None,
    **kwargs: Any,
) -> BaseChatModel:
    """Create an OpenAI-compatible ChatOpenAI instance with optional custom base_url."""
    from langchain_openai import ChatOpenAI

    return ChatOpenAI(
        model=model,
        temperature=temperature,
        api_key=api_key,  # pyright: ignore[reportArgumentType]
        base_url=base_url,
        default_headers=default_headers,
        **kwargs,
    )


def _create_gemini_chat_model(
    model: str,
    temperature: float,
    api_key: str,
    **kwargs: Any,
) -> BaseChatModel:
    """Create a Google Gemini chat model."""
    from langchain_google_genai import (  # pyright: ignore[reportMissingImports]
        ChatGoogleGenerativeAI,
    )

    return ChatGoogleGenerativeAI(
        model=model,
        temperature=temperature,
        api_key=api_key,  # pyright: ignore[reportArgumentType]
        **kwargs,
    )


def create_chat_model(
    provider: str,
    model: str | None = None,
    temperature: float | None = None,
    **kwargs: Any,
) -> BaseChatModel:
    """Create a langchain ChatModel for the given provider.

    Args:
        provider: One of ``openai``, ``groq``, ``gemini``, ``openrouter``.
        model: Model name (provider-specific). Defaults to the recommended model.
        temperature: 0-2. Defaults to settings.AI_TEMPERATURE.

    Returns:
        A configured ``BaseChatModel`` instance.
    """
    provider = provider.lower()
    if provider not in SUPPORTED_PROVIDERS:
        msg = f"Unsupported LLM provider: {provider!r}"
        raise ValueError(msg)

    api_key = get_api_key(provider)
    if not api_key:
        logger.warning(
            "%s_API_KEY is empty — LLM calls will likely fail.",
            provider.upper(),
        )

    resolved_model = (model or DEFAULT_MODELS.get(provider)) or "gpt-4.1-mini"
    resolved_temperature = temperature if temperature is not None else settings.AI_TEMPERATURE

    if provider == PROVIDER_OPENAI:
        return _create_openai_chat_model(resolved_model, resolved_temperature, api_key, **kwargs)

    if provider == PROVIDER_GROQ:
        return _create_openai_chat_model(
            resolved_model,
            resolved_temperature,
            api_key,
            base_url="https://api.groq.com/openai/v1",
            **kwargs,
        )

    if provider == PROVIDER_GEMINI:
        return _create_gemini_chat_model(resolved_model, resolved_temperature, api_key, **kwargs)

    if provider == PROVIDER_OPENROUTER:
        return _create_openai_chat_model(
            resolved_model,
            resolved_temperature,
            api_key,
            base_url="https://openrouter.ai/api/v1",
            default_headers={
                "HTTP-Referer": "https://synapse.local",
                "X-Title": "Synapse",
            },
            **kwargs,
        )

    # unreachable — all known providers are handled above
    raise ValueError(f"Unhandled provider: {provider}")


# ---------------------------------------------------------------------------
# LangGraph-friendly wrapper (implements LLMProtocol-compatible invoke/stream)
# ---------------------------------------------------------------------------


class LLMClient:
    """Wraps a langchain BaseChatModel so it can be used with the Synapse agent protocol.

    This provides the ``invoke(prompt: str) -> str`` and ``stream(prompt: str)``
    methods expected by ``LLMProtocol`` in ``app.services.query_reasoning``,
    ``app.services.agents``, and ``app.services.knowledge_graph``.
    """

    def __init__(self, provider: str, model: str | None = None) -> None:
        err = validate_config(provider)
        if err:
            logger.warning("LLMClient: %s", err)

        self._provider: str = provider
        self._model_name: str = model or DEFAULT_MODELS.get(provider, "unknown")
        self._chat_model: BaseChatModel | None = None

    def _get_model(self) -> BaseChatModel:
        if self._chat_model is None:
            self._chat_model = create_chat_model(
                provider=self._provider,
                model=self._model_name,
            )
        return self._chat_model

    @property
    def model_name(self) -> str:
        return self._model_name

    async def invoke(self, prompt: str) -> str:
        """Send a prompt and return the text response."""
        from langchain_core.messages import HumanMessage

        result = await self._get_model().ainvoke([HumanMessage(content=prompt)])
        return str(result.content)

    async def stream(self, prompt: str) -> AsyncIterator[str]:
        """Stream tokens from the model."""
        from langchain_core.messages import HumanMessage

        async for chunk in self._get_model().astream([HumanMessage(content=prompt)]):
            content = getattr(chunk, "content", str(chunk))
            if content:
                yield str(content)


# ---------------------------------------------------------------------------
# Factory convenience
# ---------------------------------------------------------------------------


def get_default_llm() -> LLMClient:
    """Create an LLMClient using the provider from settings."""
    return LLMClient(provider=settings.LLM_PROVIDER)


def get_chat_model_for_assistant(
    provider: str | None = None,
    model: str | None = None,
    temperature: float | None = None,
) -> BaseChatModel:
    """Create a chat model suitable for LangGraph assistant (with tool support).

    Args:
        provider: Override provider (default: ``settings.LLM_PROVIDER``).
        model: Override model name (default: provider default).
        temperature: Override temperature (default: ``settings.AI_TEMPERATURE``).

    Returns:
        A langchain ``BaseChatModel`` ready for ``bind_tools()``.
    """
    resolved_provider = (provider or settings.LLM_PROVIDER).lower()

    if resolved_provider not in SUPPORTED_PROVIDERS:
        msg = f"Unsupported LLM provider: {resolved_provider!r}"
        raise ValueError(msg)

    resolved_model = model or DEFAULT_MODELS.get(resolved_provider)
    resolved_temperature = temperature if temperature is not None else settings.AI_TEMPERATURE

    kwargs: dict[str, Any] = {}
    if resolved_provider == PROVIDER_GEMINI:
        kwargs["convert_system_message_to_human"] = False

    return create_chat_model(
        provider=resolved_provider,
        model=resolved_model,
        temperature=resolved_temperature,
        **kwargs,
    )

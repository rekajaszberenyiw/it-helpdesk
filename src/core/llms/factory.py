"""LLM factory: creates configured LLM instances for different tasks.

Provides specialized LLM instances for agent, refinement, and summarization
tasks with appropriate model selection, temperature settings, and retry logic.

Supports multiple providers:
- OpenAI (default)
- Google Gemini (free tier available)
- Ollama (local, fully offline)
"""

from collections.abc import Callable
from typing import Any

from langchain_openai import ChatOpenAI
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from src.core.config import get_settings

try:
    from langchain_google_genai import ChatGoogleGenerativeAI
except ImportError:
    ChatGoogleGenerativeAI = None  # type: ignore

try:
    from langchain_ollama import ChatOllama
except ImportError:
    ChatOllama = None  # type: ignore


def _normalize_ollama_model(model: str) -> str:
    normalized = model.strip()
    if normalized and ":" not in normalized:
        return f"{normalized}:latest"
    return normalized


def _resolve_models_for_provider(settings) -> tuple[str, str, str]:
    provider = settings.llm_provider.strip().lower()
    if provider == "ollama":
        return (
            _normalize_ollama_model(settings.ollama_model or settings.openai_model),
            _normalize_ollama_model(settings.ollama_model_refine or settings.openai_model_refine),
            _normalize_ollama_model(settings.ollama_model_summarize or settings.openai_model_summarize),
        )
    if provider == "gemini":
        return (
            settings.gemini_model or settings.openai_model,
            settings.gemini_model_refine or settings.openai_model_refine,
            settings.gemini_model_summarize or settings.openai_model_summarize,
        )
    return settings.openai_model, settings.openai_model_refine, settings.openai_model_summarize


def _create_openai_llm(model: str, api_key: str, temperature: float) -> ChatOpenAI:
    return ChatOpenAI(
        model=model,
        api_key=api_key,
        temperature=temperature,
    )


def _create_gemini_llm(
    model: str,
    api_key: str,
    temperature: float,
    timeout: int = 120,
    max_retries: int = 5,
):
    if ChatGoogleGenerativeAI is None:
        raise ImportError(
            "langchain-google-genai is required for Gemini. "
            "Install it: pip install langchain-google-genai"
        )
    
    return ChatGoogleGenerativeAI(
        model=model,
        google_api_key=api_key,
        temperature=temperature,
        api_version="v1beta",
        timeout=timeout,
        max_retries=max_retries,
    )


def _create_ollama_llm(
    model: str,
    temperature: float,
    base_url: str | None = None,
    timeout: int = 120,
    max_retries: int = 5,
):
    if ChatOllama is None:
        raise ImportError(
            "langchain-ollama is required for Ollama. "
            "Install it: pip install langchain-ollama"
        )
    kwargs: dict[str, object] = {
        "model": model,
        "temperature": temperature,
        "timeout": timeout,
        "max_retries": max_retries,
    }
    if base_url:
        kwargs["base_url"] = base_url
    return ChatOllama(**kwargs)


def _create_llm(
    provider: str,
    model: str,
    api_key: str,
    temperature: float,
    timeout: int = 30,
    max_retries: int = 3,
    base_url: str | None = None,
):
    """Factory dispatch: create LLM based on provider."""
    if provider == "openai":
        return _create_openai_llm(model, api_key, temperature)
    elif provider == "gemini":
        return _create_gemini_llm(model, api_key, temperature, timeout, max_retries)
    elif provider == "ollama":
        return _create_ollama_llm(model, temperature, base_url, timeout, max_retries)
    else:
        raise ValueError(f"Unknown LLM provider: {provider}")


def _retry_decorator(func: Callable[..., Any]) -> Callable[..., Any]:
    """Wrap an LLM invocation with exponential-backoff retry.

    Retries on transient errors (rate limits, server errors, timeouts)
    with up to 3 attempts and 1–4 second backoff.
    """

    @retry(
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=4),
        retry=retry_if_exception_type(
            (
                Exception,  # Catch-all for API errors (rate limit, timeout, etc.)
            )
        ),
    )
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        return func(*args, **kwargs)

    return wrapper


# Exported retry wrapper for use in nodes
retry_llm_call = _retry_decorator


def create_agent_llm():
    """Create the main agent LLM (highest quality)."""
    settings = get_settings()
    agent_model, _, _ = _resolve_models_for_provider(settings)
    return _create_llm(
        provider=settings.llm_provider,
        model=agent_model,
        api_key=settings.openai_api_key,
        temperature=0.1,
        timeout=settings.llm_timeout_seconds,
        max_retries=settings.llm_max_retries,
        base_url=settings.ollama_base_url,
    )


def create_refine_llm():
    """Create a cheaper LLM for refinement tasks."""
    settings = get_settings()
    _, refine_model, _ = _resolve_models_for_provider(settings)
    return _create_llm(
        provider=settings.llm_provider,
        model=refine_model,
        api_key=settings.openai_api_key,
        temperature=0.0,
        timeout=settings.llm_timeout_seconds,
        max_retries=settings.llm_max_retries,
        base_url=settings.ollama_base_url,
    )


def create_summarize_llm():
    """Create a cheaper LLM for summarization tasks."""
    settings = get_settings()
    _, _, summarize_model = _resolve_models_for_provider(settings)
    return _create_llm(
        provider=settings.llm_provider,
        model=summarize_model,
        api_key=settings.openai_api_key,
        temperature=0.0,
        timeout=settings.llm_timeout_seconds,
        max_retries=settings.llm_max_retries,
        base_url=settings.ollama_base_url,
    )

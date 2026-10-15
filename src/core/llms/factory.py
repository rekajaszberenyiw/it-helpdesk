"""Create the chat model used by the agent workflow."""

from langchain_core.language_models import BaseChatModel
from langchain_ollama import ChatOllama
from langchain_openai import ChatOpenAI

from src.core.config import get_settings


def create_agent_llm() -> BaseChatModel:
    """Create the configured chat model.

    The default provider is the local Ollama model. The OpenAI-compatible
    provider is only for external test runs and must not be used for the
    submitted configuration.
    """
    settings = get_settings()
    provider = settings.llm_provider.strip().lower()

    if provider == "ollama":
        model = settings.ollama_model.strip()
        if model and ":" not in model:
            model = f"{model}:latest"
        return ChatOllama(
            model=model,
            temperature=0.1,
            timeout=settings.llm_timeout_seconds,
            base_url=settings.ollama_base_url,
        )

    if provider == "openai_compatible":
        if not settings.openai_compatible_api_key or not settings.openai_compatible_model:
            raise ValueError(
                "LLM_PROVIDER=openai_compatible requires OPENAI_COMPATIBLE_API_KEY "
                "and OPENAI_COMPATIBLE_MODEL"
            )
        return ChatOpenAI(
            model=settings.openai_compatible_model,
            api_key=settings.openai_compatible_api_key,
            base_url=settings.openai_compatible_base_url,
            temperature=0.1,
            timeout=settings.llm_timeout_seconds,
            max_retries=0,
        )

    raise ValueError(f"Unsupported LLM_PROVIDER: {settings.llm_provider!r}")

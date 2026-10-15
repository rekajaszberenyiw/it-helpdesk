"""LangSmith tracing integration for observability and evaluation.

Provides automatic tracing of all LLM calls and agent workflows
when LANGCHAIN_API_KEY is set.
"""

from langsmith import Client
from langsmith.run_helpers import traceable

from src.core.config import get_settings
from src.core.observability.logging import get_logger

logger = get_logger(__name__)


def setup_langsmith() -> None:
    """Configure LangSmith tracing if API key is available."""
    settings = get_settings()

    # LangSmith is configured via environment variables:
    # LANGCHAIN_API_KEY, LANGCHAIN_PROJECT, LANGCHAIN_ENDPOINT
    try:
        client = Client()
        project_name = settings.otel_service_name  # Use same service name
        logger.info(
            "langsmith_tracing_enabled",
            project=project_name,
            endpoint=client.api_url,
        )
    except Exception as e:
        logger.warning("langsmith_tracing_disabled", error=str(e))
        logger.info(
            "set_LANGCHAIN_API_KEY_to_enable_tracing",
            hint="Export LANGCHAIN_API_KEY=your-key",
        )


def get_traceable(name: str):
    """Decorator wrapper for LangSmith tracing.

    Usage:
        @get_traceable("triage_node")
        async def triage_node(state, config):
            ...
    """
    return traceable(name=name)

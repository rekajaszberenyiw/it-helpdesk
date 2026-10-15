from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import model_validator
from pydantic_settings import BaseSettings

# Project root directory (parent of src/)
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent


class Settings(BaseSettings):
    """Application configuration loaded from environment variables."""

    # LLM Provider (openai, gemini, ollama)
    llm_provider: str = "openai"

    # OpenAI API Configuration
    openai_api_key: str = ""
    # Multi-LLM architecture (Task 9)
    openai_model: str = "gpt-4o"
    openai_model_refine: str = "gpt-4o-mini"  # Cheaper for refinement
    openai_model_summarize: str = "gpt-4o-mini"  # Cheaper for summarization

    host: str = "0.0.0.0"
    port: int = 8000
    env: str = "development"

    chroma_persist_dir: str = str(_PROJECT_ROOT / "data" / "chroma")
    short_term_ttl_seconds: int = 3600

    log_level: str = "INFO"
    otel_service_name: str = "email-agent"
    otel_exporter_otlp_endpoint: str = ""

    cors_origins: list[str] = ["http://localhost:3000"]

    # Rate limiting
    rate_limit_enabled: bool = True
    rate_limit_capacity: int = 100  # tokens (requests) per bucket
    rate_limit_refill_rate: float = 10.0  # tokens per second
    rate_limit_bucket_ttl_seconds: int = 3600
    rate_limit_max_buckets: int = 10_000
    rate_limit_exempt_paths: str = "/health,/ready,/metrics"

    # API Key Authentication
    api_key: str = ""
    # Comma-separated list of paths that skip authentication (health checks, metrics)
    auth_exempt_paths: str = "/health,/ready,/metrics"

    # PostgreSQL checkpointing (Task 1)
    postgres_uri: str = "postgresql://postgres:postgres@localhost:5432/email_agent"
    checkpoint_pool_max_size: int = 10

    # Token-aware context management (Task 3)
    context_window_tokens: int = 8192  # GPT-4o default
    context_summary_threshold: float = 0.8  # Summarize when >80% full
    context_summary_keep_messages: int = 4  # Keep last N messages

    # MCP servers (external, discovered via HTTP)
    # Only truly external services go behind MCP (email, calendar)
    # Internal state (PostgreSQL, ChromaDB, tasks) stays inside the app
    mcp_email_uri: str = "http://localhost:9110/email"
    mcp_calendar_uri: str = "http://localhost:9111/calendar"

    # Computed property: dict of MCP server configs for MultiServerMCPClient
    @property
    def mcp_servers(self) -> dict[str, dict[str, Any]]:
        """Build MCP server configuration dict from URI settings.
        
        Returns a dict mapping server names to their configurations,
        as expected by MultiServerMCPClient.
        """
        servers: dict[str, dict[str, Any]] = {}
        for name, uri in [
            ("email", self.mcp_email_uri),
            ("calendar", self.mcp_calendar_uri),
        ]:
            if uri:
                servers[name] = {
                    "url": uri,
                    "transport": "streamable_http",
                }
        return servers

    # LLM timeouts and retries
    llm_timeout_seconds: int = 90
    llm_max_retries: int = 3
    llm_backoff_multiplier: int = 2  # seconds: 1, 2, 4
    # LangGraph workflow
    workflow_recursion_limit: int = 25  # Max node executions per workflow run

    # Approval timeout (Task: prevent workflows from hanging indefinitely)
    approval_timeout_minutes: int = 30  # Auto-reject after 30 minutes of inactivity

    # Multi-user workflow context
    default_user_id: str = "default"
    user_id_header_name: str = "X-User-ID"

    # Ollama configuration (local LLM)
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.2:latest"
    ollama_model_refine: str = "llama3.2:latest"
    ollama_model_summarize: str = "llama3.2:latest"

    # Gemini configuration
    gemini_model: str = "gemini-2.5-flash"
    gemini_model_refine: str = "gemini-2.5-flash"
    gemini_model_summarize: str = "gemini-2.5-flash"

    # LangSmith tracing (optional)
    langchain_tracing_v2: str = ""
    langchain_api_key: str = ""
    langchain_project: str = ""
    langchain_endpoint: str = ""

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}

    @model_validator(mode="after")
    def validate_api_key(self) -> "Settings":
        """Validate that API key is present when using a cloud LLM provider."""
        if self.env != "test" and self.llm_provider == "openai" and not self.openai_api_key:
            import warnings
            warnings.warn(
                "OPENAI_API_KEY is not set. The application will fail when making LLM calls. "
                "Set it via environment variable or .env file.",
                UserWarning,
                stacklevel=2,
            )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()

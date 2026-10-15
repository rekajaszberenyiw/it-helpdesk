from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic_settings import BaseSettings

# Project root directory (parent of src/)
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent


class Settings(BaseSettings):
    """Application configuration loaded from environment variables."""

    host: str = "0.0.0.0"
    port: int = 8000
    env: str = "development"

    chroma_persist_dir: str = str(_PROJECT_ROOT / "data" / "chroma")
    short_term_ttl_seconds: int = 3600

    log_level: str = "INFO"
    otel_service_name: str = "it-helpdesk"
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

    # PostgreSQL checkpointing
    postgres_uri: str = "postgresql://postgres:postgres@localhost:5432/it_helpdesk"
    checkpoint_pool_max_size: int = 10

    # Local MCP mock servers
    mcp_email_uri: str = "http://localhost:9110/email"
    mcp_ticket_uri: str = "http://localhost:9112/ticket"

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
            ("ticket", self.mcp_ticket_uri),
        ]:
            if uri:
                servers[name] = {
                    "url": uri,
                    "transport": "streamable_http",
                }
        return servers

    # LLM timeouts and retries
    llm_timeout_seconds: int = 90
    llm_max_retries: int = 2
    llm_backoff_multiplier: int = 2  # seconds: 1, 2, 4
    # Per-request budget; keep below the client timeout so abandoned work is cancelled
    request_timeout_seconds: int = 180
    # LangGraph workflow
    workflow_recursion_limit: int = 25  # Max node executions per workflow run

    # Approval timeout
    approval_timeout_minutes: int = 30  # Auto-reject after 30 minutes of inactivity

    # Multi-user workflow context
    default_user_id: str = "default"
    user_id_header_name: str = "X-User-ID"

    # Local Ollama/Llama configuration
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.2:latest"
    # "ollama" is the submitted runtime; "openai_compatible" is for external test runs only
    llm_provider: str = "ollama"
    openai_compatible_base_url: str = "https://openrouter.ai/api/v1"
    openai_compatible_api_key: str = ""
    openai_compatible_model: str = ""

    # LangSmith tracing (optional)
    langchain_tracing_v2: str = ""
    langchain_api_key: str = ""
    langchain_project: str = ""
    langchain_endpoint: str = ""

    model_config = {
        "env_file": ".env",
        "env_file_encoding": "utf-8",
        "extra": "ignore",
    }


@lru_cache
def get_settings() -> Settings:
    return Settings()

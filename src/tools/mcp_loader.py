"""MCP client for external servers.

Handles connections to external MCP servers configured via settings.
Internal tools are loaded via tool_loader.py (not via MCP protocol).

Resilience: Uses circuit breaker to prevent cascading failures when
MCP servers are unavailable.
"""

from typing import Any

from src.core.config import get_settings
from src.core.dependencies import get_container
from src.core.observability.logging import get_logger
from src.core.observability.metrics import MCP_CONNECTION_ERRORS, MCP_CONNECTIONS

logger = get_logger(__name__)


async def init_mcp_client() -> list[Any]:
    """Initialize MCP client with external servers (if configured).

    Uses circuit breaker pattern: if MCP servers fail 3 times consecutively,
    subsequent calls will fail fast until the recovery timeout (15s) elapses.

    Returns:
        List of external MCP tools discovered
    """
    container = get_container()
    settings = get_settings()

    if not settings.mcp_servers:
        logger.info("no_external_mcp_servers_configured")
        return []

    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient
    except ImportError:
        logger.warning("langchain_mcp_adapters_not_available")
        return []

    # Get or create circuit breaker for MCP connections
    mcp_breaker = getattr(container, "_mcp_breaker", None)
    if mcp_breaker is None:
        from src.core.circuit_breaker import CircuitBreaker
        mcp_breaker = CircuitBreaker(
            service_name="mcp_servers",
            failure_threshold=3,
            recovery_timeout=15.0,
            success_threshold=2,
        )
        container._mcp_breaker = mcp_breaker

    # Check circuit breaker state before attempting connection
    from src.core.circuit_breaker import CircuitBreakerError
    try:
        # Probe the circuit breaker (it will raise if OPEN)
        async def _probe():
            return True
        await mcp_breaker(_probe)()
    except CircuitBreakerError:
        logger.warning(
            "mcp_circuit_breaker_open",
            service="mcp_servers",
        )
        MCP_CONNECTION_ERRORS.labels(server_name="mcp_servers").inc()
        return []

    logger.info(
        "connecting_to_external_mcp_servers",
        server_count=len(settings.mcp_servers),
    )

    client = MultiServerMCPClient(settings.mcp_servers)
    container._mcp_client = client

    try:
        tools = await client.get_tools()
        container._mcp_tools = tools
        MCP_CONNECTIONS.labels(server_name="mcp_servers").set(len(settings.mcp_servers))
        logger.info(
            "external_mcp_tools_loaded",
            count=len(tools),
            tool_names=[tool.name for tool in tools],
        )
        return tools
    except Exception as e:
        # Record failure in circuit breaker
        await mcp_breaker.record_failure()
        MCP_CONNECTION_ERRORS.labels(server_name="mcp_servers").inc()
        logger.warning("external_mcp_connection_failed", error=str(e))
        container._mcp_tools = []
        return []


async def close_mcp_client() -> None:
    """Close external MCP client connections."""
    container = get_container()
    if container._mcp_client:
        try:
            # Exit the context manager to disconnect from MCP servers
            if hasattr(container._mcp_client, "__aexit__"):
                await container._mcp_client.__aexit__(None, None, None)
            elif hasattr(container._mcp_client, "close"):
                await container._mcp_client.close()
            elif hasattr(container._mcp_client, "aclose"):
                await container._mcp_client.aclose()
        except Exception as e:
            logger.warning("mcp_client_close_error", error=str(e))
        finally:
            container._mcp_client = None
            container._mcp_tools = []
            logger.info("mcp_client_closed")
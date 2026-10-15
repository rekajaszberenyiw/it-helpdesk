"""Prometheus metrics for the mock MCP servers, served on the health port (9113)."""

import functools
import time

from prometheus_client import Counter, Histogram

MCP_TOOL_CALLS = Counter(
    "mcp_tool_calls_total",
    "MCP tool invocations handled by the mock servers",
    ["tool", "status"],  # status: success, failed
)

MCP_TOOL_DURATION = Histogram(
    "mcp_tool_duration_seconds",
    "Latency of MCP tool invocations handled by the mock servers",
    ["tool"],
    buckets=[0.001, 0.005, 0.01, 0.05, 0.1, 0.5, 1.0],
)


def instrumented(tool_name: str):
    """Record call count, status and latency of an async MCP tool."""

    def decorator(func):
        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            started = time.perf_counter()
            status = "success"
            try:
                return await func(*args, **kwargs)
            except Exception:
                status = "failed"
                raise
            finally:
                MCP_TOOL_CALLS.labels(tool=tool_name, status=status).inc()
                MCP_TOOL_DURATION.labels(tool=tool_name).observe(time.perf_counter() - started)

        return wrapper

    return decorator

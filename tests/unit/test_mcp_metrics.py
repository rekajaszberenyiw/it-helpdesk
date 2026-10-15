"""Unit tests for the mock MCP servers' Prometheus instrumentation."""

import inspect
import sys
from pathlib import Path

import pytest
from prometheus_client import REGISTRY

_MCP_SRC = Path(__file__).resolve().parents[2] / "mcp" / "src"
if str(_MCP_SRC) not in sys.path:
    sys.path.insert(0, str(_MCP_SRC))

import metrics as mcp_metrics  # noqa: E402


def _calls(tool: str, status: str) -> float:
    value = REGISTRY.get_sample_value(
        "mcp_tool_calls_total", {"tool": tool, "status": status}
    )
    return value or 0.0


async def test_instrumented_success_counts_call_and_keeps_signature():
    @mcp_metrics.instrumented("test_success_tool")
    async def sample(title: str, priority: int = 2) -> str:
        return f"{title}:{priority}"

    before = _calls("test_success_tool", "success")

    assert await sample("Laptop") == "Laptop:2"
    assert _calls("test_success_tool", "success") == before + 1
    assert list(inspect.signature(sample).parameters) == ["title", "priority"]


async def test_instrumented_failure_counts_failed_and_reraises():
    @mcp_metrics.instrumented("test_failing_tool")
    async def broken() -> str:
        raise RuntimeError("boom")

    before = _calls("test_failing_tool", "failed")

    with pytest.raises(RuntimeError, match="boom"):
        await broken()
    assert _calls("test_failing_tool", "failed") == before + 1

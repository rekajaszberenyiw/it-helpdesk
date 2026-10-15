"""Unit tests for the approval-gated MCP execution node."""

import pytest
from langchain_core.tools import tool

from src.agents.nodes.execute import execute_node


def _config(tools):
    return {
        "configurable": {
            "thread_id": "thread-1",
            "user_id": "employee-1",
            "tools_by_worker": {"execute": tools},
        }
    }


@pytest.mark.asyncio
async def test_execute_calls_mapped_ticket_tool_and_injects_user_id():
    calls = []

    @tool
    async def create_it_service_ticket(title: str, user_id: str = "") -> str:
        """Create a ticket."""
        calls.append({"title": title, "user_id": user_id})
        return "Ticket ID: TK-1"

    result = await execute_node(
        {
            "user_id": "employee-1",
            "proposed_action": {
                "action_type": "create_it_service_ticket",
                "payload": {"title": "VPN", "unknown": "ignored"},
            },
        },
        _config([create_it_service_ticket]),
    )

    assert result["execution_result"]["status"] == "executed"
    assert calls == [{"title": "VPN", "user_id": "employee-1"}]


@pytest.mark.asyncio
async def test_execute_rejects_unmapped_action():
    result = await execute_node(
        {"proposed_action": {"action_type": "unknown_action", "payload": {}}},
        _config([]),
    )

    assert result["execution_result"]["status"] == "failed"
    assert "No MCP tool available" in result["execution_result"]["error"]


@pytest.mark.asyncio
async def test_execute_propagates_mcp_failure():
    @tool
    async def send_security_alert_email(subject: str) -> str:
        """Send an alert."""
        raise RuntimeError("mock MCP unavailable")

    result = await execute_node(
        {
            "proposed_action": {
                "action_type": "send_security_alert_email",
                "payload": {"subject": "Phishing"},
            },
        },
        _config([send_security_alert_email]),
    )

    assert result["execution_result"]["status"] == "failed"
    assert "mock MCP unavailable" in result["execution_result"]["error"]
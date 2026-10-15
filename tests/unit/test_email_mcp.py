"""Unit tests for the mock email MCP tool, called through an in-memory FastMCP client."""

import sys
from pathlib import Path

import pytest

pytest.importorskip("fastmcp", reason="install mcp/requirements.txt to run MCP tests")

_MCP_SRC = Path(__file__).resolve().parents[2] / "mcp" / "src"
if str(_MCP_SRC) not in sys.path:
    sys.path.insert(0, str(_MCP_SRC))

from email_server import email_mcp  # noqa: E402
from fastmcp import Client  # noqa: E402
from fastmcp.exceptions import ToolError  # noqa: E402

TOOL_NAME = "send_security_alert_email"


def _text(result) -> str:
    return result.content[0].text


async def test_email_server_exposes_only_the_security_alert_tool():
    async with Client(email_mcp) as client:
        tools = await client.list_tools()

    assert [tool.name for tool in tools] == [TOOL_NAME]


async def test_security_alert_returns_mock_alert_id_and_echoes_input():
    async with Client(email_mcp) as client:
        result = await client.call_tool(
            TOOL_NAME,
            {
                "subject": "Phishing email reported",
                "description": "User clicked a link in a suspicious invoice email.",
                "severity": "CRITICAL",
                "reporter_id": "employee",
            },
        )

    text = _text(result)
    assert "Mock security alert accepted." in text
    assert "Alert ID: SEC-" in text
    assert "Severity: CRITICAL" in text
    assert "Subject: Phishing email reported" in text
    assert "Reporter: employee" in text


async def test_security_alert_defaults_to_high_severity():
    async with Client(email_mcp) as client:
        result = await client.call_tool(
            TOOL_NAME,
            {"subject": "Suspicious login", "description": "Login from unknown IP."},
        )

    assert "Severity: HIGH" in _text(result)


async def test_security_alert_requires_subject_and_description():
    async with Client(email_mcp) as client:
        with pytest.raises(ToolError):
            await client.call_tool(TOOL_NAME, {"subject": "Missing description"})

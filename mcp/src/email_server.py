"""Mock MCP service exposing only the approved security-alert action."""

import logging
from datetime import datetime
from uuid import uuid4

from fastmcp import FastMCP
from metrics import instrumented
from pydantic import Field

logger = logging.getLogger(__name__)
email_mcp = FastMCP("Email Tools")


@email_mcp.tool(
    name="send_security_alert_email",
    annotations={"title": "Security: Send Alert to SecOps"},
)
@instrumented("send_security_alert_email")
async def send_security_alert_email_tool(
    subject: str = Field(description="Security alert subject"),
    description: str = Field(description="Details of the reported security incident"),
    severity: str = Field(default="HIGH", description="LOW, MEDIUM, HIGH, or CRITICAL"),
    reporter_id: str = Field(default="", description="Employee ID reporting the incident"),
) -> str:
    """Mock sending a security alert to the SecOps team."""
    logger.info(
        "mcp_tool_invocation_started tool=send_security_alert_email input=%s",
        {
            "subject": subject,
            "description": description,
            "severity": severity,
            "reporter_id": reporter_id,
        },
    )
    alert_id = f"SEC-{uuid4().hex[:6].upper()}"
    result = (
        f"Mock security alert accepted.\n"
        f"Alert ID: {alert_id}\n"
        f"Severity: {severity}\n"
        f"Subject: {subject}\n"
        f"Reporter: {reporter_id}\n"
        f"Timestamp: {datetime.now().isoformat()}"
    )
    logger.info(
        "mcp_tool_invocation_completed tool=send_security_alert_email alert_id=%s",
        alert_id,
    )
    return result
"""MCP Ticket Server - exposes IT Service Desk ticketing tools via FastMCP.

Simulates an EXTERNAL ticketing API (Jira, ServiceNow, Zendesk).
Runs as a standalone FastMCP HTTP service on port 9112.
"""

import logging
from uuid import uuid4

from fastmcp import FastMCP
from metrics import instrumented
from pydantic import Field

logger = logging.getLogger(__name__)

ticket_mcp = FastMCP("IT Ticket Tools")


@ticket_mcp.tool(
    name="create_it_service_ticket",
    annotations={"title": "IT Service Desk: Create Ticket"},
)
@instrumented("create_it_service_ticket")
async def create_it_service_ticket_tool(
    title: str = Field(description="Short summary of the IT issue"),
    category: str = Field(
        description=(
            "Category: password_reset, vpn_connectivity, hardware_request, "
            "software_installation, security_incident, other"
        ),
    ),
    priority: str = Field(default="LOW", description="Priority: LOW, MEDIUM, HIGH, CRITICAL"),
    description: str = Field(default="", description="Detailed explanation of the issue"),
    user_id: str = Field(default="", description="Employee ID reporting the issue"),
) -> str:
    """Create a formal IT Service Desk ticket in the system (Jira/ServiceNow mock).

    Use this non-retrieval action tool when a user issue requires IT staff intervention.
    This is a SIDE-EFFECT action — it creates a real ticket in the system.
    """
    logger.info(
        "mcp_tool_invocation_started tool=create_it_service_ticket input=%s",
        {
            "title": title,
            "category": category,
            "priority": priority,
            "description": description,
            "user_id": user_id,
        },
    )
    ticket_id = f"TK-{uuid4().hex[:6].upper()}"
    result = (
        f"SUCCESS: IT Service Ticket created successfully.\n"
        f"Ticket ID: {ticket_id}\n"
        f"Priority: {priority}\n"
        f"Category: {category}\n"
        f"Status: OPEN"
    )
    logger.info(
        "mcp_tool_invocation_completed tool=create_it_service_ticket ticket_id=%s result=%s",
        ticket_id,
        result,
    )
    return result



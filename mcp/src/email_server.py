"""MCP Email Server - exposes email operation tools via FastMCP.

Runs as a standalone service on port 9110.
Discovered by the main app via MCP protocol (HTTP transport).
"""

from fastmcp import FastMCP
from pydantic import Field

# Mock email storage (in production, this would connect to a real email API)
_emails = [
    {
        "id": "msg-001",
        "from": {"name": "Alice Johnson", "email": "alice@example.com"},
        "to": [{"email": "me@example.com"}],
        "subject": "Q3 Budget Review Meeting",
        "body": "Hi,\n\nCan we schedule a budget review for next week? I need to present the Q3 numbers.\n\nThanks,\nAlice",
        "timestamp": "2026-08-01T09:00:00Z",
    },
    {
        "id": "msg-002",
        "from": {"name": "Bob Smith", "email": "bob@company.com"},
        "to": [{"email": "me@example.com"}],
        "subject": "Server Maintenance Window",
        "body": "The production server will be down for maintenance on Saturday 2-6 AM UTC.\n\nPlease plan accordingly.\n\nBob",
        "timestamp": "2026-08-02T14:30:00Z",
    },
]

email_mcp = FastMCP("Email Tools")


@email_mcp.tool(
    name="fetch_inbox",
    annotations={"title": "Email: Fetch Inbox", "idempotentHint": True},
)
async def fetch_inbox_tool(
    limit: int = Field(default=20, description="Maximum number of emails to return"),
) -> str:
    """Fetch emails from the inbox. Returns a list of recent emails with id, from, and subject."""
    result = [
        {"id": e["id"], "from": e["from"]["email"], "subject": e["subject"]}
        for e in _emails[:limit]
    ]
    return "\n".join(f"[{e['id']}] {e['from']}: {e['subject']}" for e in result)


@email_mcp.tool(
    name="get_email",
    annotations={"title": "Email: Get Email", "idempotentHint": True},
)
async def get_email_tool(
    email_id: str = Field(description="The unique email identifier"),
) -> str:
    """Get a specific email by ID, including full body and metadata."""
    email = next((e for e in _emails if e["id"] == email_id), None)
    if not email:
        return "Email not found"
    import json
    return json.dumps(email, indent=2)


@email_mcp.tool(
    name="get_thread",
    annotations={"title": "Email: Get Thread", "idempotentHint": True},
)
async def get_thread_tool(
    thread_id: str = Field(description="The unique thread identifier"),
) -> str:
    """Get all emails in a conversation thread to understand the full context."""
    # Mock: return all emails for now
    import json
    return json.dumps({"thread_id": thread_id, "messages": _emails}, indent=2)


@email_mcp.tool(
    name="send_reply",
    annotations={"title": "Email: Send Reply"},
)
async def send_reply_tool(
    email_id: str = Field(description="The email ID to reply to"),
    body: str = Field(description="The reply body text"),
) -> str:
    """Send a reply to an existing email."""
    return f"Reply sent to {email_id}: {body[:50]}..."


@email_mcp.tool(
    name="apply_labels",
    annotations={"title": "Email: Apply Labels"},
)
async def apply_labels_tool(
    email_id: str = Field(description="The email ID"),
    labels: list[str] = Field(description="List of labels to apply"),
) -> str:
    """Apply labels to an email for categorization."""
    return f"Labels applied to {email_id}: {', '.join(labels)}"
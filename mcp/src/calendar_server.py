"""MCP Calendar Server - exposes Google Calendar-like tools via FastMCP.

This simulates an EXTERNAL calendar API (Google Calendar, Outlook, etc.).
Internal agent tasks/follow-ups are handled by the Task MCP server (port 9114).

Runs as a standalone service on port 9111.
Discovered by the main app via MCP protocol (HTTP transport).
"""

from datetime import datetime, timedelta

from fastmcp import FastMCP
from pydantic import Field

# Mock calendar storage (simulates Google Calendar API)
_events = [
    {
        "id": "evt-001",
        "title": "Team Standup",
        "start": datetime.now().isoformat(),
        "end": (datetime.now() + timedelta(hours=1)).isoformat(),
    },
]

calendar_mcp = FastMCP("Calendar Tools")


@calendar_mcp.tool(
    name="get_calendar_events",
    annotations={"title": "Calendar: Get Events", "idempotentHint": True},
)
async def get_calendar_events_tool(
    start_date: str = Field(
        default="",
        description="Start date in ISO format (e.g. 2026-08-03). Defaults to today.",
    ),
    end_date: str = Field(
        default="",
        description="End date in ISO format. Defaults to 7 days from start.",
    ),
) -> str:
    """Get calendar events for a date range. Use this to check availability or find scheduling conflicts.
    This queries an external calendar (Google Calendar, Outlook, etc)."""
    now = datetime.now()
    start = datetime.fromisoformat(start_date) if start_date else now
    end = datetime.fromisoformat(end_date) if end_date else start + timedelta(days=7)

    result = [
        f"[{e['id']}] {e['title']}: {e['start']} - {e['end']}" for e in _events
    ]
    return "\n".join(result) if result else "No events in this date range."
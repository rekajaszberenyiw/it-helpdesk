"""Tool loader - defines worker-to-domain mapping for tool filtering.

Architecture:
- MCP servers (mcp/ directory) expose EXTERNAL services only: Email, Calendar
- Internal tools (memory, tasks) are created directly as Python functions
  and combined with MCP-discovered tools at runtime

Tool sources:
- Email tools:   MCP server (port 9110) - swappable (Gmail, Outlook, etc.)
- Calendar tools: MCP server (port 9111) - swappable (Google Calendar, etc.)
- Memory tools:   Internal Python functions (direct ChromaDB access)
- Task tools:     Internal Python functions (direct PostgreSQL TaskStore access)
"""


from langchain_core.tools import tool

from src.core.observability.logging import get_logger
from src.tools.calendar_client import CalendarClient
from src.tools.email_client import EmailClient
from src.tools.memory_client import MemoryClient

logger = get_logger(__name__)


# =============================================================================
# Internal Memory Tools (direct ChromaDB access - NOT behind MCP)
# =============================================================================

def create_memory_tools(memory_client: MemoryClient) -> list:
    """Create LangChain tools for memory operations (direct ChromaDB access)."""

    @tool
    async def search_contacts(query: str) -> str:
        """Search for known contacts by name or email. Use to understand the relationship with a sender."""
        results = await memory_client.search_contacts(query)
        return "\n".join(str(r) for r in results) if results else "No contacts found"

    @tool
    async def get_user_preferences(category: str = "all") -> str:
        """Get user communication preferences (tone, style, signature). Use before drafting replies."""
        prefs = await memory_client.get_user_preferences(category)
        return str(prefs) if prefs else "No preferences found"

    @tool
    async def search_facts(query: str) -> str:
        """Search organizational knowledge base. Use to find relevant facts about topics, projects, or people."""
        results = await memory_client.search_facts(query)
        return "\n".join(str(r) for r in results) if results else "No facts found"

    return [search_contacts, get_user_preferences, search_facts]


# =============================================================================
# Internal Task Tools (direct PostgreSQL TaskStore access - NOT behind MCP)
# =============================================================================

def create_task_tools(calendar_client: CalendarClient) -> list:
    """Create LangChain tools for task/follow-up management (direct PostgreSQL access)."""

    @tool
    async def schedule_followup(email_id: str, description: str, hours_from_now: int) -> str:
        """Schedule a follow-up task or reminder. Use when an email requires a future action.
        This creates an internal task in the agent's tracking system (PostgreSQL TaskStore)."""
        from datetime import UTC, datetime, timedelta

        follow_up_time = datetime.now(UTC) + timedelta(hours=hours_from_now)
        task_id = await calendar_client.schedule_followup(
            email_id=email_id,
            description=description,
            follow_up_time=follow_up_time,
        )
        return f"Follow-up scheduled: {task_id}"

    @tool
    async def get_pending_tasks() -> str:
        """Get all pending tasks and follow-ups. Use to check what actions are still outstanding.
        These are internal agent tasks stored in PostgreSQL (not calendar events)."""
        tasks = await calendar_client.get_pending_tasks()
        if not tasks:
            return "No pending tasks."
        return "\n".join(f"[{t.id}] {t.title} (due: {t.due_date})" for t in tasks)

    return [schedule_followup, get_pending_tasks]


# =============================================================================
# Tool Filtering by Worker Type
# =============================================================================

WORKER_TOOL_MAP = {
    "triage": [
        # From MCP (email)
        "fetch_inbox", "get_email", "get_thread",
        # Internal (memory - ChromaDB)
        "search_contacts", "search_facts", "get_user_preferences",
        # Internal (tasks - PostgreSQL)
        "get_pending_tasks",
    ],
    "compose": [
        # From MCP (email) — read-only tools only
        "get_email", "get_thread",
        # NOTE: send_reply is intentionally excluded — compose only drafts,
        # actual sending happens in execute_node after human approval
        # Internal (memory - ChromaDB)
        "search_contacts", "get_user_preferences",
    ],
    "schedule": [
        # From MCP (calendar)
        "get_calendar_events",
        # Internal (tasks - PostgreSQL)
        "schedule_followup", "get_pending_tasks",
    ],
    "summarize": [
        # From MCP (email)
        "get_email", "get_thread",
    ],
}


def get_tools_for_worker(
    worker_type: str,
    mcp_tools: list,
    email_client: EmailClient,
    calendar_client: CalendarClient,
    memory_client: MemoryClient,
) -> list:
    """Get filtered tool list for a specific worker type.

    Combines MCP-discovered tools (email, calendar) with internal Python tools
    (memory, tasks) and filters by worker type.

    Args:
        worker_type: One of 'triage', 'compose', 'schedule', 'summarize'
        mcp_tools: Tools discovered from MCP servers (email, calendar)
        email_client: Email client instance
        calendar_client: Calendar client instance (also handles tasks)
        memory_client: Memory client instance

    Returns:
        List of LangChain tools appropriate for this worker
    """
    allowed_names = set(WORKER_TOOL_MAP.get(worker_type, []))

    # Filter MCP tools by name
    filtered_mcp = [t for t in mcp_tools if t.name in allowed_names]

    # Create internal tools and filter by name
    internal_tools = create_memory_tools(memory_client) + create_task_tools(calendar_client)
    filtered_internal = [t for t in internal_tools if t.name in allowed_names]

    all_tools = filtered_mcp + filtered_internal
    logger.info(
        "worker_tools_assembled",
        worker=worker_type,
        mcp_count=len(filtered_mcp),
        internal_count=len(filtered_internal),
        total_count=len(all_tools),
    )
    return all_tools


def get_all_tools(
    mcp_tools: list,
    email_client: EmailClient,
    calendar_client: CalendarClient,
    memory_client: MemoryClient,
) -> list:
    """Get all tools (MCP + internal) for backward compatibility / debugging."""
    internal = create_memory_tools(memory_client) + create_task_tools(calendar_client)
    return mcp_tools + internal
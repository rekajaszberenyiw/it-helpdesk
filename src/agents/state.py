"""Agent state definitions for the IT Helpdesk & Security Agent LangGraph orchestrator."""

from datetime import UTC, datetime
from functools import partial
from operator import add
from typing import Annotated, Any

from langgraph.graph import MessagesState
from langgraph.types import Overwrite
from pydantic import Field

from src.api.models.agent import AgentEvent

_utcnow = partial(datetime.now, UTC)


# ---------------------------------------------------------------------------
# IT Helpdesk & Security Agent state
# ---------------------------------------------------------------------------


class ITHelpdeskState(MessagesState):
    """State for the IT Helpdesk & Security Agent workflow.

    Extends MessagesState to get LLM message history tracking,
    and adds domain-specific fields for IT helpdesk ticketing,
    RAG-based knowledge retrieval, and human-in-the-loop approval.

    The "Side-Effect Gate" principle: the AI may freely answer and research
    (read-only RAG), but whenever it proposes any external action (tool call,
    ticket creation, email sending) via `proposed_action`, the graph MUST
    pause at a native `interrupt()` until an Admin intervenes.
    """

    # --- Identity & Input ---
    user_id: str = ""
    user_name: str = "User"
    thread_id: str = ""
    user_query: str = ""

    # --- Triage ---
    issue_category: str | None = None
    priority: str | None = "LOW"

    # --- RAG Context ---
    rag_context: list[dict[str, Any]] = Field(default_factory=list)
    rag_answer: str | None = None

    # --- Response Draft ---
    draft_response: str | None = None

    # --- Side-Effect Gate (Human-in-the-Loop) ---
    # When the AI proposes a service ticket or security alert
    proposed_action: dict[str, Any] | None = None

    # Approval flag: set by human_approval_node after interrupt()
    action_approved: bool | None = None

    # Result after execution
    execution_result: dict[str, Any] | None = None

    # Approval request registered for the admin dashboard
    pending_action_id: str | None = None

    # --- Routing ---
    # "chitchat" (greeting), "question" (answered from policy evidence), or
    # "action" (ticket or security alert request); set by the intent worker
    request_type: str | None = None
    # Set by guardrails when the input must not be processed further
    blocked: bool = False
    # Node chosen by the supervisor router for the current step
    next_step: str | None = None

    # --- Observability ---
    events: Annotated[list[AgentEvent], add] = Field(default_factory=list)
    current_node: str = ""
    workflow_id: str = ""
    started_at: datetime = Field(default_factory=_utcnow)
    step_count: int = 0

    # Error handling
    errors: Annotated[list[str], add] = Field(default_factory=list)

    # Backward compatibility property
    @property
    def error(self) -> str:
        """Return the most recent error for backward compatibility."""
        return self.errors[-1] if self.errors else ""

    @property
    def requires_approval(self) -> bool:
        """Return True if approval is pending."""
        return self.proposed_action is not None and self.action_approved is not True


def new_turn_state() -> dict[str, Any]:
    """Per-turn fields to reset; a continued thread restores them from its checkpoint.

    `events` uses the append reducer, so it is overwritten explicitly; otherwise
    events from earlier turns of the same thread would accumulate.
    """
    return {
        "events": Overwrite([]),
        "issue_category": None,
        "priority": "LOW",
        "rag_context": [],
        "rag_answer": None,
        "draft_response": None,
        "proposed_action": None,
        "action_approved": None,
        "execution_result": None,
        "pending_action_id": None,
        "request_type": None,
        "blocked": False,
        "next_step": None,
    }

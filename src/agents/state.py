"""Agent state definitions for the LangGraph orchestrator."""

from datetime import UTC, datetime
from enum import StrEnum
from functools import partial
from operator import add
from typing import Annotated

from langgraph.graph import MessagesState
from pydantic import Field

from src.api.models.agent import AgentEvent
from src.api.models.approval import PendingAction
from src.api.models.email import (
    DraftReplyResponse,
    Email,
    EmailSummaryResponse,
    EmailTriageResult,
)

_utcnow = partial(datetime.now, UTC)


class ApprovalState(StrEnum):
    """Explicit approval state machine."""
    NOT_REQUIRED = "not_required"
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class EmailAgentState(MessagesState):
    """Complete state for the email processing workflow.

    Extends MessagesState to get LLM message history tracking,
    and adds domain-specific fields for email processing.
    """

    # Input
    email: Email | None = None
    thread_emails: list[Email] = Field(default_factory=list)
    user_instructions: str = ""

    # Processing results
    triage_result: EmailTriageResult | None = None
    summary: EmailSummaryResponse | None = None
    draft_reply: DraftReplyResponse | None = None
    scheduled_followup: str = ""

    # Workflow control
    pending_actions: list[PendingAction] = Field(default_factory=list)
    approval_state: ApprovalState = ApprovalState.NOT_REQUIRED
    approved: bool = False  # Kept for backward compatibility with interrupt()

    # Supervisor routing (for supervisor-based workflow)
    next_worker: str = ""
    supervisor_reasoning: str = ""

    # Observability
    events: Annotated[list[AgentEvent], add] = Field(default_factory=list)
    current_node: str = ""
    workflow_id: str = ""
    started_at: datetime = Field(default_factory=_utcnow)
    step_count: int = 0  # Track number of steps for debugging infinite loops

    # Error handling (list to preserve all errors)
    errors: Annotated[list[str], add] = Field(default_factory=list)

    # Long-term memory context loaded by context_check node (ChromaDB)
    memory_context: str = ""

    # Thread-based conversations (Task 6)
    thread_id: str = ""

    # Token-aware context management (Task 3)
    agent_call_seq_num: int = 0
    should_summarize_context: bool = False

    # Backward compatibility property
    @property
    def error(self) -> str:
        """Return the most recent error for backward compatibility."""
        return self.errors[-1] if self.errors else ""

    @property
    def requires_approval(self) -> bool:
        """Return True if approval is pending."""
        return self.approval_state == ApprovalState.PENDING

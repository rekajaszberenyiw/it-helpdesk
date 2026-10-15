import uuid
from datetime import UTC, datetime
from enum import StrEnum
from functools import partial
from typing import Any

from pydantic import BaseModel, Field

_utcnow = partial(datetime.now, UTC)


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    MODIFIED = "modified"


class ActionType(StrEnum):
    """Side-effect actions; values are the MCP tool names that execute them."""

    CREATE_IT_TICKET = "create_it_service_ticket"
    SEND_SECURITY_ALERT = "send_security_alert_email"


class PendingAction(BaseModel):
    """An action awaiting human approval."""
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    user_id: str = "default"
    action_type: ActionType
    description: str
    payload: dict[str, Any]
    created_at: datetime = Field(default_factory=_utcnow)
    status: ApprovalStatus = ApprovalStatus.PENDING
    agent_reasoning: str = ""
    thread_id: str = ""  # LangGraph checkpoint run id for resuming interrupted workflows
    chat_thread_id: str = ""  # Chat history key where the approval outcome is recorded
    expires_at: datetime | None = None  # Timeout for approval; None means no timeout


class ApprovalDecision(BaseModel):
    """Human decision on a pending action."""
    action_id: str
    status: ApprovalStatus
    modifications: dict[str, Any] = Field(default_factory=dict)
    feedback: str = ""
    resume_workflow: bool = False  # If True, resume the LangGraph workflow after deciding


class ApprovalResponse(BaseModel):
    action_id: str
    status: ApprovalStatus
    executed: bool
    message: str
    execution_result: dict[str, Any] | None = None  # Output of the execute node, if it ran

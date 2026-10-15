from datetime import UTC, datetime
from enum import StrEnum
from functools import partial
from typing import Any

from pydantic import BaseModel, Field

_utcnow = partial(datetime.now, UTC)


class AgentStatus(StrEnum):
    IDLE = "idle"
    PROCESSING = "processing"
    AWAITING_APPROVAL = "awaiting_approval"
    ERROR = "error"


class AgentEvent(BaseModel):
    """Structured event emitted by agents during processing."""
    timestamp: datetime = Field(default_factory=_utcnow)
    agent_name: str
    event_type: str
    message: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class WorkflowStatus(BaseModel):
    workflow_id: str
    status: AgentStatus
    current_node: str
    events: list[AgentEvent] = Field(default_factory=list)
    started_at: datetime
    completed_at: datetime | None = None

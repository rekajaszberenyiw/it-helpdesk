"""IT Helpdesk chat request/response models."""

from typing import Any

from pydantic import BaseModel, Field


class ITQueryRequest(BaseModel):
    """Request to process a new IT helpdesk query."""
    user_query: str = Field(min_length=1, max_length=4096)
    user_id: str = "default"
    user_name: str = "User"
    thread_id: str | None = None


class ITHelpdeskResponse(BaseModel):
    """Response from the IT Helpdesk workflow."""
    thread_id: str
    user_query: str
    draft_response: str | None = None
    rag_answer: str | None = None
    rag_context: list[dict[str, Any]] = Field(default_factory=list)
    issue_category: str | None = None
    priority: str | None = None
    proposed_action: dict[str, Any] | None = None
    execution_result: dict[str, Any] | None = None
    status: str = "COMPLETED"  # AWAITING_APPROVAL / COMPLETED / ERROR


class ITTicketModel(BaseModel):
    """IT Service Desk ticket model."""
    ticket_id: str
    title: str
    category: str
    priority: str
    status: str
    description: str
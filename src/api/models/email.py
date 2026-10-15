from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class EmailPriority(StrEnum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class EmailLabel(StrEnum):
    INBOX = "inbox"
    ACTION_REQUIRED = "action_required"
    FOLLOW_UP = "follow_up"
    INFORMATIONAL = "informational"
    SPAM = "spam"


class EmailAddress(BaseModel):
    name: str = ""
    email: str


class Email(BaseModel):
    id: str
    thread_id: str
    user_id: str = ""
    from_address: EmailAddress
    to_addresses: list[EmailAddress]
    cc_addresses: list[EmailAddress] = Field(default_factory=list)
    subject: str
    body: str
    timestamp: datetime
    labels: list[EmailLabel] = Field(default_factory=list)
    priority: EmailPriority | None = None
    is_read: bool = False


class EmailThread(BaseModel):
    thread_id: str
    subject: str
    messages: list[Email]
    participant_count: int = 0


class IncomingEmailRequest(BaseModel):
    """Request to process a new incoming email."""
    email: Email


class EmailTriageResult(BaseModel):
    email_id: str
    assigned_priority: EmailPriority
    assigned_labels: list[EmailLabel]
    suggested_action: str
    reasoning: str


class EmailSummaryResponse(BaseModel):
    thread_id: str
    summary: str
    key_points: list[str]
    action_items: list[str]
    participants: list[str]


class DraftReplyRequest(BaseModel):
    email_id: str
    instructions: str = ""
    tone: str = "professional"


class DraftReplyResponse(BaseModel):
    email_id: str
    draft_body: str
    suggested_subject: str
    confidence: float = Field(ge=0.0, le=1.0)

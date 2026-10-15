from datetime import UTC, datetime
from functools import partial
from typing import Any

from pydantic import BaseModel, Field

_utcnow = partial(datetime.now, UTC)


class ConversationEntry(BaseModel):
    """A single entry in short-term conversation memory."""
    role: str
    content: str
    timestamp: datetime = Field(default_factory=_utcnow)
    metadata: dict[str, Any] = Field(default_factory=dict)


class UserPreference(BaseModel):
    """Persistent user preference stored in long-term memory."""
    key: str
    value: str
    category: str
    updated_at: datetime = Field(default_factory=_utcnow)


class ContactInfo(BaseModel):
    """Contact information stored in long-term memory."""
    email: str
    name: str
    organization: str = ""
    relationship: str = ""
    notes: str = ""
    last_interaction: datetime | None = None


class OrganizationalFact(BaseModel):
    """Organizational knowledge stored in long-term memory."""
    fact: str
    source: str
    confidence: float = Field(ge=0.0, le=1.0, default=1.0)
    created_at: datetime = Field(default_factory=_utcnow)

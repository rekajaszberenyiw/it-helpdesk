"""Models for short-term chat history."""

from datetime import UTC, datetime
from functools import partial
from typing import Any

from pydantic import BaseModel, Field

_utcnow = partial(datetime.now, UTC)


class ConversationEntry(BaseModel):
    """A single entry in short-term conversation history."""

    role: str
    content: str
    timestamp: datetime = Field(default_factory=_utcnow)
    metadata: dict[str, Any] = Field(default_factory=dict)

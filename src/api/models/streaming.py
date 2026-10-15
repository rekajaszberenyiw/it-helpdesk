"""Streaming event models for SSE responses."""

from datetime import UTC, datetime
from enum import StrEnum
from functools import partial
from typing import Any

from pydantic import BaseModel, Field

_utcnow = partial(datetime.now, UTC)


class EventType(StrEnum):
    """Types of streaming events emitted by the agent."""
    CONTENT_DELTA = "content_delta"
    TOOL_CALL = "tool_call"
    TOOL_RESULT = "tool_result"
    ASK_USER = "ask_user"
    NODE_START = "node_start"
    NODE_END = "node_end"
    GENERATION_COMPLETED = "generation_completed"
    ERROR = "error"


class StreamingEvent(BaseModel):
    """Base streaming event for SSE responses."""
    type: EventType
    timestamp: datetime = Field(default_factory=_utcnow)
    thread_id: str = ""
    seq_num: int = 0  # Sequence number for ordering LLM calls
    data: dict[str, Any] = Field(default_factory=dict)


class ContentDeltaEvent(StreamingEvent):
    """Partial content chunk from LLM."""
    type: EventType = EventType.CONTENT_DELTA
    content: str = ""


class ToolCallEvent(StreamingEvent):
    """Tool invocation started."""
    type: EventType = EventType.TOOL_CALL
    tool_name: str = ""
    tool_display_name: str = ""
    args: dict[str, str] = Field(default_factory=dict)


class ToolResultEvent(StreamingEvent):
    """Tool invocation completed."""
    type: EventType = EventType.TOOL_RESULT
    tool_name: str = ""
    result: str = ""


class AskUserEvent(StreamingEvent):
    """Agent is asking the user a question (human-in-the-loop)."""
    type: EventType = EventType.ASK_USER
    question: str = ""


class NodeStartEvent(StreamingEvent):
    """Agent node started execution."""
    type: EventType = EventType.NODE_START
    node_name: str = ""


class NodeEndEvent(StreamingEvent):
    """Agent node finished execution."""
    type: EventType = EventType.NODE_END
    node_name: str = ""
    duration_ms: float = 0.0


class GenerationCompletedEvent(StreamingEvent):
    """Full generation cycle completed."""
    type: EventType = EventType.GENERATION_COMPLETED
    final_content: str = ""
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)


class ErrorEvent(StreamingEvent):
    """Error occurred during generation."""
    type: EventType = EventType.ERROR
    error: str = ""
    error_type: str = ""

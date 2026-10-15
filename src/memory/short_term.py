"""Short-term memory for IT Helpdesk conversations.

Stores recent conversation history per thread/session with TTL-based expiry.
Chat routes use it to load and return history for continued conversations.
"""

import asyncio
from abc import ABC, abstractmethod
from collections import defaultdict
from datetime import UTC, datetime, timedelta

from src.core.observability.logging import get_logger
from src.core.observability.metrics import MEMORY_OPERATIONS
from src.memory.models import ConversationEntry

logger = get_logger(__name__)


class ShortTermMemoryStore(ABC):
    """Interface for short-term conversation memory (IT Helpdesk sessions)."""

    @abstractmethod
    async def add_entry(self, session_id: str, entry: ConversationEntry) -> None: ...

    @abstractmethod
    async def get_history(self, session_id: str, limit: int = 20) -> list[ConversationEntry]: ...

    @abstractmethod
    async def clear_session(self, session_id: str) -> None: ...


class InMemoryShortTermStore(ShortTermMemoryStore):
    """In-memory short-term memory for IT Helpdesk conversations with TTL-based expiry.

    Each IT helpdesk thread (thread_id) gets its own conversation history.
    Entries expire after TTL (default 1 hour) to prevent unbounded memory growth.
    """

    def __init__(self, ttl_seconds: int = 3600) -> None:
        self._store: dict[str, list[ConversationEntry]] = defaultdict(list)
        self._ttl = timedelta(seconds=ttl_seconds)
        self._lock = asyncio.Lock()

    async def add_entry(self, session_id: str, entry: ConversationEntry) -> None:
        """Add a conversation entry to the IT Helpdesk session history."""
        async with self._lock:
            self._store[session_id].append(entry)
            self._evict_expired(session_id)
        MEMORY_OPERATIONS.labels(operation="add", store_type="short_term").inc()
        logger.debug("short_term_memory_add", session_id=session_id)

    async def get_history(self, session_id: str, limit: int = 20) -> list[ConversationEntry]:
        """Get recent conversation history for an IT Helpdesk thread."""
        async with self._lock:
            self._evict_expired(session_id)
            entries = self._store.get(session_id, [])
            result = entries[-limit:]
        MEMORY_OPERATIONS.labels(operation="get", store_type="short_term").inc()
        return result

    async def clear_session(self, session_id: str) -> None:
        """Clear conversation history for a completed IT Helpdesk session."""
        async with self._lock:
            self._store.pop(session_id, None)
        MEMORY_OPERATIONS.labels(operation="clear", store_type="short_term").inc()
        logger.info("short_term_memory_cleared", session_id=session_id)

    def _evict_expired(self, session_id: str) -> None:
        """Remove expired entries from the session history."""
        cutoff = datetime.now(UTC) - self._ttl
        self._store[session_id] = [
            e for e in self._store[session_id] if e.timestamp > cutoff
        ]

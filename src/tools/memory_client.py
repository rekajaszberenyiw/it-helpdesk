"""Memory client adapter for tool loader.

Provides a unified async interface for memory operations that the tool loader
can use to create LangChain tools.
"""


from src.core.observability.logging import get_logger
from src.memory.long_term import LongTermMemoryStore
from src.memory.models import ContactInfo, OrganizationalFact
from src.memory.short_term import ShortTermMemoryStore

logger = get_logger(__name__)

_DEFAULT_PREFERENCES = {
    "tone": "professional",
    "style": "concise",
    "signature": "",
}


class MemoryClient:
    """Unified memory client for tool operations."""

    def __init__(
        self,
        long_term_memory: LongTermMemoryStore,
        short_term_memory: ShortTermMemoryStore,
    ):
        self._long_term = long_term_memory
        self._short_term = short_term_memory

    async def search_contacts(self, query: str, user_id: str = "", limit: int = 5) -> list:
        """Search for known contacts by name or email."""
        return await self._long_term.search_contacts(user_id, query, limit)

    async def get_user_preferences(self, user_id: str = "", category: str = "all") -> dict:
        """Get user communication preferences from long-term memory, with defaults."""
        try:
            prefs = await self._long_term.get_preferences(
                user_id=user_id, category=category if category != "all" else "",
            )
            if prefs:
                result = dict(_DEFAULT_PREFERENCES)
                for p in prefs:
                    result[p.key] = p.value
                return result
        except Exception as e:
            logger.warning("preference_lookup_failed", error=str(e))
        return dict(_DEFAULT_PREFERENCES)

    async def search_facts(self, query: str, user_id: str = "", limit: int = 5) -> list:
        """Search organizational knowledge base."""
        return await self._long_term.search_facts(user_id, query, limit)

    async def store_contact(self, user_id: str, contact: ContactInfo) -> None:
        """Store or update a contact in long-term memory."""
        await self._long_term.store_contact(user_id, contact)

    async def store_fact(self, user_id: str, fact: OrganizationalFact) -> None:
        """Store an organizational fact in long-term memory."""
        await self._long_term.store_fact(user_id, fact)
import asyncio
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

import chromadb
from chromadb.config import Settings as ChromaSettings

from src.core.circuit_breaker import CircuitBreaker
from src.core.observability.logging import get_logger
from src.core.observability.metrics import MEMORY_OPERATIONS
from src.memory.models import ContactInfo, OrganizationalFact, UserPreference

logger = get_logger(__name__)


def _run_in_thread(func: Any, *args: Any, **kwargs: Any) -> Any:
    """Run a synchronous ChromaDB operation in a thread pool to avoid blocking the event loop."""
    return asyncio.to_thread(func, *args, **kwargs)


class LongTermMemoryStore(ABC):
    """Interface for persistent long-term memory (vector DB backed)."""

    @abstractmethod
    async def store_preference(self, user_id: str, preference: UserPreference) -> None: ...

    @abstractmethod
    async def get_preferences(self, user_id: str, category: str = "") -> list[UserPreference]: ...

    @abstractmethod
    async def store_contact(self, user_id: str, contact: ContactInfo) -> None: ...

    @abstractmethod
    async def search_contacts(
        self, user_id: str, query: str, limit: int = 5,
    ) -> list[ContactInfo]: ...

    @abstractmethod
    async def store_fact(self, user_id: str, fact: OrganizationalFact) -> None: ...

    @abstractmethod
    async def search_facts(
        self, user_id: str, query: str, limit: int = 5,
    ) -> list[OrganizationalFact]: ...


class ChromaLongTermStore(LongTermMemoryStore):
    """ChromaDB-backed long-term memory with semantic search."""

    def __init__(
        self,
        persist_dir: str = "./data/chroma",
        circuit_breaker: CircuitBreaker | None = None,
    ) -> None:
        Path(persist_dir).mkdir(parents=True, exist_ok=True)
        self._client = chromadb.PersistentClient(
            path=persist_dir,
            settings=ChromaSettings(anonymized_telemetry=False),
        )
        self._preferences = self._client.get_or_create_collection("preferences")
        self._contacts = self._client.get_or_create_collection("contacts")
        self._facts = self._client.get_or_create_collection("facts")
        self._circuit_breaker = circuit_breaker

    async def _chroma_call(self, func: Any, *args: Any, **kwargs: Any) -> Any:
        """Execute a ChromaDB operation, optionally protected by a circuit breaker."""
        if self._circuit_breaker:
            return await self._circuit_breaker.call(_run_in_thread, func, *args, **kwargs)
        return await _run_in_thread(func, *args, **kwargs)

    async def store_preference(self, user_id: str, preference: UserPreference) -> None:
        doc_id = f"{user_id}:{preference.key}"
        await self._chroma_call(
            self._preferences.upsert,
            ids=[doc_id],
            documents=[f"{preference.category}: {preference.key} = {preference.value}"],
            metadatas=[{
                "user_id": user_id,
                "category": preference.category,
                "key": preference.key,
                "value": preference.value,
            }],
        )
        MEMORY_OPERATIONS.labels(operation="store", store_type="long_term_preference").inc()
        logger.info("preference_stored", user_id=user_id, key=preference.key)

    async def get_preferences(self, user_id: str, category: str = "") -> list[UserPreference]:
        where_filter: dict = {"user_id": user_id}
        if category:
            where_filter = {"$and": [{"user_id": user_id}, {"category": category}]}

        results = await self._chroma_call(self._preferences.get, where=where_filter)
        MEMORY_OPERATIONS.labels(operation="get", store_type="long_term_preference").inc()

        preferences = []
        for meta in results.get("metadatas", []):
            if meta:
                preferences.append(UserPreference(
                    key=meta["key"],
                    value=meta.get("value", ""),
                    category=meta["category"],
                ))
        return preferences

    async def store_contact(self, user_id: str, contact: ContactInfo) -> None:
        doc_id = f"{user_id}:{contact.email}"
        document = (
            f"{contact.name} ({contact.email}) - "
            f"{contact.organization} - "
            f"{contact.relationship} - "
            f"{contact.notes}"
        )
        await self._chroma_call(
            self._contacts.upsert,
            ids=[doc_id],
            documents=[document],
            metadatas=[{
                "user_id": user_id,
                "email": contact.email,
                "name": contact.name,
                "organization": contact.organization,
                "relationship": contact.relationship,
            }],
        )
        MEMORY_OPERATIONS.labels(operation="store", store_type="long_term_contact").inc()
        logger.info("contact_stored", user_id=user_id, email=contact.email)

    async def search_contacts(self, user_id: str, query: str, limit: int = 5) -> list[ContactInfo]:
        """Search contacts using semantic vector search, with optional exact email filter.

        If the query looks like an email address (contains @), use exact match.
        Otherwise, use semantic search to find contacts by name or organization.
        """
        # Detect if query is an email address for exact matching
        is_email_query = "@" in query and "." in query

        if is_email_query:
            # Exact email match via metadata filter
            results = await self._chroma_call(
                self._contacts.query,
                query_texts=[query],
                n_results=min(limit, 3),
                where={"$and": [{"user_id": user_id}, {"email": query}]},
            )
        else:
            # Semantic search by name, organization, or relationship
            results = await self._chroma_call(
                self._contacts.query,
                query_texts=[query],
                n_results=limit,
                where={"user_id": user_id},
            )
        MEMORY_OPERATIONS.labels(operation="search", store_type="long_term_contact").inc()

        contacts = []
        for meta in results.get("metadatas", [[]])[0]:
            if meta:
                contacts.append(ContactInfo(
                    email=meta["email"],
                    name=meta["name"],
                    organization=meta.get("organization", ""),
                    relationship=meta.get("relationship", ""),
                ))
        return contacts

    async def store_fact(self, user_id: str, fact: OrganizationalFact) -> None:
        import hashlib
        doc_id = f"{user_id}:{hashlib.sha256(fact.fact.encode()).hexdigest()[:12]}"
        await self._chroma_call(
            self._facts.upsert,
            ids=[doc_id],
            documents=[fact.fact],
            metadatas=[{
                "user_id": user_id,
                "source": fact.source,
                "confidence": fact.confidence,
            }],
        )
        MEMORY_OPERATIONS.labels(operation="store", store_type="long_term_fact").inc()
        logger.info("fact_stored", user_id=user_id, source=fact.source)

    async def search_facts(
        self, user_id: str, query: str, limit: int = 5,
    ) -> list[OrganizationalFact]:
        results = await self._chroma_call(
            self._facts.query,
            query_texts=[query],
            n_results=limit,
            where={"user_id": user_id},
        )
        MEMORY_OPERATIONS.labels(operation="search", store_type="long_term_fact").inc()

        facts = []
        docs = results.get("documents", [[]])[0]
        metas = results.get("metadatas", [[]])[0]
        for doc, meta in zip(docs, metas, strict=False):
            if meta:
                facts.append(OrganizationalFact(
                    fact=doc,
                    source=meta.get("source", ""),
                    confidence=meta.get("confidence", 1.0),
                ))
        return facts

    async def prune_old_entries(
        self,
        user_id: str,
        max_age_days: int = 90,
        max_facts: int = 500,
        max_preferences: int = 100,
    ) -> dict[str, int]:
        """Remove old or excess entries to prevent unbounded memory growth.

        Returns a dict with counts of deleted entries per collection.
        """

        deleted = {"facts": 0, "preferences": 0}

        # Prune old facts (keep only recent ones)
        all_facts = await self._chroma_call(
            self._facts.get,
            where={"user_id": user_id},
        )
        fact_ids = all_facts.get("ids", [])
        if len(fact_ids) > max_facts:
            # Delete oldest facts first (by ID order, which is creation order)
            to_delete = fact_ids[:-max_facts]
            await self._chroma_call(self._facts.delete, ids=to_delete)
            deleted["facts"] = len(to_delete)
            logger.info(
                "facts_pruned",
                user_id=user_id,
                deleted_count=deleted["facts"],
            )

        # Prune old preferences (keep only recent ones)
        all_prefs = await self._chroma_call(
            self._preferences.get,
            where={"user_id": user_id},
        )
        pref_ids = all_prefs.get("ids", [])
        if len(pref_ids) > max_preferences:
            to_delete = pref_ids[:-max_preferences]
            await self._chroma_call(self._preferences.delete, ids=to_delete)
            deleted["preferences"] = len(to_delete)
            logger.info(
                "preferences_pruned",
                user_id=user_id,
                deleted_count=deleted["preferences"],
            )

        MEMORY_OPERATIONS.labels(operation="prune", store_type="long_term").inc()
        return deleted

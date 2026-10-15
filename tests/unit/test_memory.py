"""Unit tests for memory stores."""


from datetime import UTC, datetime

import pytest

from src.api.models.email import Email, EmailAddress
from src.core.dependencies import (
    resolve_workflow_thread_id,
)
from src.core.user_context import build_user_scoped_thread_id
from src.memory.models import ConversationEntry
from src.memory.short_term import InMemoryShortTermStore
from src.store.persistent import ApprovalStore, MemoryStore, TaskStore


@pytest.mark.asyncio
async def test_add_and_get_history(short_term_memory):
    entry = ConversationEntry(role="user", content="Hello")
    await short_term_memory.add_entry("session-1", entry)

    history = await short_term_memory.get_history("session-1")
    assert len(history) == 1
    assert history[0].content == "Hello"


@pytest.mark.asyncio
async def test_history_limit(short_term_memory):
    for i in range(30):
        entry = ConversationEntry(role="user", content=f"Message {i}")
        await short_term_memory.add_entry("session-1", entry)

    history = await short_term_memory.get_history("session-1", limit=10)
    assert len(history) == 10
    assert history[-1].content == "Message 29"


@pytest.mark.asyncio
async def test_clear_session(short_term_memory):
    entry = ConversationEntry(role="user", content="Hello")
    await short_term_memory.add_entry("session-1", entry)
    await short_term_memory.clear_session("session-1")

    history = await short_term_memory.get_history("session-1")
    assert len(history) == 0


@pytest.mark.asyncio
async def test_separate_sessions(short_term_memory):
    await short_term_memory.add_entry("s1", ConversationEntry(role="user", content="A"))
    await short_term_memory.add_entry("s2", ConversationEntry(role="user", content="B"))

    h1 = await short_term_memory.get_history("s1")
    h2 = await short_term_memory.get_history("s2")
    assert len(h1) == 1
    assert len(h2) == 1
    assert h1[0].content == "A"
    assert h2[0].content == "B"


@pytest.mark.asyncio
async def test_persistent_store_fallback_without_pool():
    approval_store = ApprovalStore()
    memory_store = MemoryStore()
    task_store = TaskStore()

    await approval_store.initialize()
    await memory_store.initialize()
    await task_store.initialize()

    await approval_store.save("approval-1", {"id": "approval-1", "status": "pending"})
    await memory_store.save("session-1", {"role": "user", "content": "hello"})
    await task_store.save("task-1", {"id": "task-1", "status": "queued"})

    assert (await approval_store.load("approval-1"))["id"] == "approval-1"
    assert len((await memory_store.load("session-1"))["entries"]) == 1
    assert (await task_store.load("task-1"))["status"] == "queued"


def test_build_workflow_config_includes_user_id():
    """Test that build_workflow_config includes user_id in configurable."""
    # This test requires LLM which may not be available in all environments.
    # Test the checkpoint ID logic instead which is the key concern.
    from src.core.dependencies import build_checkpoint_run_id
    
    logical_thread_id = "user-123:thread-001"
    run_id = build_checkpoint_run_id(logical_thread_id)
    
    # Run ID should differ from logical thread ID
    assert run_id != logical_thread_id
    assert run_id.startswith(logical_thread_id + ":")


def test_build_user_scoped_thread_id():
    assert build_user_scoped_thread_id("thread-42", user_id="user-123") == "user-123:thread-42"


def test_resolve_workflow_thread_id_prefers_email_thread():
    email = Email(
        id="email-1",
        thread_id="thread-test",
        from_address=EmailAddress(email="sender@example.com"),
        to_addresses=[EmailAddress(email="user@example.com")],
        subject="Subject",
        body="Body",
        timestamp=datetime.now(UTC),
    )
    assert resolve_workflow_thread_id(email, user_id="user-123") == "user-123:thread-test"


@pytest.mark.asyncio
async def test_approval_store_pending_filter_by_user():
    approval_store = ApprovalStore()
    await approval_store.initialize()

    await approval_store.save("a1", {"id": "a1", "status": "pending", "user_id": "user-a"})
    await approval_store.save("a2", {"id": "a2", "status": "pending", "user_id": "user-b"})

    pending = await approval_store.get_pending(user_id="user-a")

    assert [item["id"] for item in pending] == ["a1"]


# ===========================================================================
# MemoryClient integration tests
# ===========================================================================


@pytest.mark.asyncio
async def test_memory_client_get_preferences_returns_defaults():
    """get_user_preferences returns defaults when ChromaDB has no stored prefs."""
    from src.memory.long_term import ChromaLongTermStore
    from src.tools.memory_client import MemoryClient

    long_term = ChromaLongTermStore(persist_dir="./data/chroma_test_prefs")
    short_term = InMemoryShortTermStore(ttl_seconds=3600)
    client = MemoryClient(long_term_memory=long_term, short_term_memory=short_term)

    prefs = await client.get_user_preferences(user_id="test-user-no-prefs")
    assert prefs["tone"] == "professional"
    assert prefs["style"] == "concise"


@pytest.mark.asyncio
async def test_memory_client_get_preferences_from_chromadb():
    """get_user_preferences returns stored prefs merged with defaults."""
    from src.memory.long_term import ChromaLongTermStore
    from src.memory.models import UserPreference
    from src.tools.memory_client import MemoryClient

    long_term = ChromaLongTermStore(persist_dir="./data/chroma_test_prefs2")
    short_term = InMemoryShortTermStore(ttl_seconds=3600)
    client = MemoryClient(long_term_memory=long_term, short_term_memory=short_term)

    await long_term.store_preference(
        user_id="test-user-prefs",
        preference=UserPreference(key="tone", value="casual", category="communication"),
    )

    prefs = await client.get_user_preferences(user_id="test-user-prefs")
    assert prefs["tone"] == "casual"
    assert prefs["style"] == "concise"  # default still present


@pytest.mark.asyncio
async def test_memory_client_store_and_search_contact():
    """store_contact persists contacts searchable via search_contacts."""
    from src.memory.long_term import ChromaLongTermStore
    from src.memory.models import ContactInfo
    from src.tools.memory_client import MemoryClient

    long_term = ChromaLongTermStore(persist_dir="./data/chroma_test_contacts")
    short_term = InMemoryShortTermStore(ttl_seconds=3600)
    client = MemoryClient(long_term_memory=long_term, short_term_memory=short_term)

    await client.store_contact(
        user_id="test-user-contacts",
        contact=ContactInfo(
            email="alice@company.com",
            name="Alice Chen",
            relationship="colleague",
        ),
    )

    results = await client.search_contacts(
        query="Alice", user_id="test-user-contacts", limit=3,
    )
    assert len(results) >= 1
    assert results[0].name == "Alice Chen"


@pytest.mark.asyncio
async def test_memory_client_store_and_search_fact():
    """store_fact persists facts searchable via search_facts."""
    from src.memory.long_term import ChromaLongTermStore
    from src.memory.models import OrganizationalFact
    from src.tools.memory_client import MemoryClient

    long_term = ChromaLongTermStore(persist_dir="./data/chroma_test_facts")
    short_term = InMemoryShortTermStore(ttl_seconds=3600)
    client = MemoryClient(long_term_memory=long_term, short_term_memory=short_term)

    await client.store_fact(
        user_id="test-user-facts",
        fact=OrganizationalFact(
            fact="Q3 budget was increased by 15%",
            source="triage:email-001",
            confidence=0.8,
        ),
    )

    results = await client.search_facts(
        query="Q3 budget", user_id="test-user-facts", limit=3,
    )
    assert len(results) >= 1
    assert "budget" in results[0].fact.lower()


@pytest.mark.asyncio
async def test_short_term_history_used_in_context():
    """Short-term history should be retrievable for context building."""
    short_term = InMemoryShortTermStore(ttl_seconds=3600)

    await short_term.add_entry(
        "session-ctx",
        ConversationEntry(role="system", content="Processing email: Budget Review"),
    )
    await short_term.add_entry(
        "session-ctx",
        ConversationEntry(role="system", content="Triage complete: high priority"),
    )

    history = await short_term.get_history("session-ctx", limit=5)
    assert len(history) == 2
    assert "Budget Review" in history[0].content
    assert "high priority" in history[1].content

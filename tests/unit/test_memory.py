"""Tests for short-term chat history and persistent workflow stores."""

import pytest

from src.core.dependencies import build_checkpoint_run_id, resolve_workflow_thread_id
from src.core.user_context import build_user_scoped_thread_id
from src.memory.models import ConversationEntry
from src.store.persistent import ApprovalStore


@pytest.mark.asyncio
async def test_add_and_get_history(short_term_memory):
    await short_term_memory.add_entry("session-1", ConversationEntry(role="user", content="Hello"))

    history = await short_term_memory.get_history("session-1")

    assert len(history) == 1
    assert history[0].content == "Hello"


@pytest.mark.asyncio
async def test_history_limit_and_order(short_term_memory):
    for index in range(30):
        await short_term_memory.add_entry(
            "session-1", ConversationEntry(role="user", content=f"Message {index}")
        )

    history = await short_term_memory.get_history("session-1", limit=10)

    assert len(history) == 10
    assert history[-1].content == "Message 29"


@pytest.mark.asyncio
async def test_clear_session(short_term_memory):
    await short_term_memory.add_entry("session-1", ConversationEntry(role="user", content="Hello"))
    await short_term_memory.clear_session("session-1")

    assert await short_term_memory.get_history("session-1") == []


@pytest.mark.asyncio
async def test_histories_are_isolated_by_thread(short_term_memory):
    await short_term_memory.add_entry("thread-a", ConversationEntry(role="user", content="A"))
    await short_term_memory.add_entry("thread-b", ConversationEntry(role="user", content="B"))

    assert (await short_term_memory.get_history("thread-a"))[0].content == "A"
    assert (await short_term_memory.get_history("thread-b"))[0].content == "B"


@pytest.mark.asyncio
async def test_persistent_approval_store_works_without_database():
    approval_store = ApprovalStore()

    await approval_store.initialize()

    await approval_store.save("approval-1", {"id": "approval-1", "status": "pending"})

    assert (await approval_store.load("approval-1"))["id"] == "approval-1"


def test_thread_ids_are_user_scoped_and_checkpoint_runs_are_unique():
    thread_id = build_user_scoped_thread_id("thread-1", user_id="user-1")
    assert thread_id == "user-1:thread-1"
    assert resolve_workflow_thread_id(user_id="user-1", thread_id="thread-1") == thread_id
    assert build_checkpoint_run_id(thread_id) != build_checkpoint_run_id(thread_id)
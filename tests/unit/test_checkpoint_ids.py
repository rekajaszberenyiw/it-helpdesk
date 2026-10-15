"""Tests for user-scoped chat thread and checkpoint run IDs."""

from src.core.dependencies import build_checkpoint_run_id, resolve_workflow_thread_id
from src.core.user_context import build_user_scoped_thread_id


def test_build_user_scoped_thread_id():
    assert build_user_scoped_thread_id("thread-001", user_id="user-123") == "user-123:thread-001"


def test_explicit_chat_thread_id_is_preserved_and_user_scoped():
    thread_id = resolve_workflow_thread_id(user_id="user-123", thread_id="thread-001")

    assert thread_id == "user-123:thread-001"


def test_missing_thread_id_generates_new_user_scoped_id():
    first = resolve_workflow_thread_id(user_id="user-123")
    second = resolve_workflow_thread_id(user_id="user-123")

    assert first.startswith("user-123:")
    assert second.startswith("user-123:")
    assert first != second


def test_checkpoint_run_id_is_unique_for_each_execution():
    thread_id = "user-123:thread-001"
    first = build_checkpoint_run_id(thread_id)
    second = build_checkpoint_run_id(thread_id)

    assert first != second
    assert first.startswith(f"{thread_id}:")
    assert len(first.rsplit(":", 1)[1]) == 8
"""End-to-end integration tests for multi-user workflow isolation."""

import pytest

from src.api.models.approval import ActionType
from src.core.user_context import build_user_scoped_thread_id
from src.services.approval_service import ApprovalService
from src.store.persistent import ApprovalStore


@pytest.mark.asyncio
async def test_user_scoped_thread_id_isolation():
    """User-scoped thread IDs produce distinct keys for different users."""
    thread_a = build_user_scoped_thread_id("thread-shared", user_id="user-a")
    thread_b = build_user_scoped_thread_id("thread-shared", user_id="user-b")

    assert thread_a == "user-a:thread-shared"
    assert thread_b == "user-b:thread-shared"
    assert thread_a != thread_b


@pytest.mark.asyncio
async def test_approval_service_user_isolation():
    """ApprovalService filters pending actions by user_id."""
    store = ApprovalStore()
    await store.initialize()

    service = ApprovalService(approval_store=store)

    # Submit actions for two users
    await service.submit_for_approval(
        action_type=ActionType.SCHEDULE_FOLLOWUP,
        description="Follow up for user-a",
        payload={"email_id": "msg-a"},
        user_id="user-a",
        thread_id="user-a:thread-001",
    )
    await service.submit_for_approval(
        action_type=ActionType.SCHEDULE_FOLLOWUP,
        description="Follow up for user-b",
        payload={"email_id": "msg-b"},
        user_id="user-b",
        thread_id="user-b:thread-001",
    )

    # User A should only see their own actions
    pending_a = await service.get_pending_actions(user_id="user-a")
    assert len(pending_a) == 1
    assert pending_a[0].user_id == "user-a"

    # User B should only see their own actions
    pending_b = await service.get_pending_actions(user_id="user-b")
    assert len(pending_b) == 1
    assert pending_b[0].user_id == "user-b"

    # The two lists should be disjoint
    ids_a = {action.id for action in pending_a}
    ids_b = {action.id for action in pending_b}
    assert ids_a.isdisjoint(ids_b), "Users should not share approval actions"


@pytest.mark.asyncio
async def test_approval_store_pending_filter_by_user():
    """ApprovalStore.get_pending filters by user_id when provided."""
    store = ApprovalStore()
    await store.initialize()

    await store.save("a1", {"id": "a1", "status": "pending", "user_id": "user-a", "thread_id": "user-a:thread-001"})
    await store.save("a2", {"id": "a2", "status": "pending", "user_id": "user-b", "thread_id": "user-b:thread-001"})

    pending_a = await store.get_pending(user_id="user-a")
    assert [item["id"] for item in pending_a] == ["a1"]

    pending_b = await store.get_pending(user_id="user-b")
    assert [item["id"] for item in pending_b] == ["a2"]

    # Without filter, both should be returned
    pending_all = await store.get_pending()
    assert len(pending_all) == 2


@pytest.mark.asyncio
async def test_approval_action_access_control():
    """A user cannot access another user's approval action."""
    store = ApprovalStore()
    await store.initialize()

    service = ApprovalService(approval_store=store)

    action = await service.submit_for_approval(
        action_type=ActionType.SCHEDULE_FOLLOWUP,
        description="Secret action for user-a",
        payload={"email_id": "msg-secret"},
        user_id="user-a",
        thread_id="user-a:thread-secret",
    )

    # User A can access their own action
    found_a = await service.get_action(action.id, user_id="user-a")
    assert found_a is not None
    assert found_a.user_id == "user-a"

    # User B cannot access user A's action
    found_b = await service.get_action(action.id, user_id="user-b")
    assert found_b is None
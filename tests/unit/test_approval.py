"""Unit tests for approval service."""

import pytest

from src.api.models.approval import (
    ActionType,
    ApprovalDecision,
    ApprovalStatus,
)
from src.store.persistent import ApprovalStore


@pytest.mark.asyncio
async def test_submit_for_approval(approval_service):
    action = await approval_service.submit_for_approval(
        action_type=ActionType.CREATE_IT_TICKET,
        description="Send reply to test email",
        payload={"body": "Hello"},
        reasoning="Test reasoning",
    )
    assert action.status == ApprovalStatus.PENDING
    assert action.action_type == ActionType.CREATE_IT_TICKET


@pytest.mark.asyncio
async def test_get_pending_actions(approval_service):
    await approval_service.submit_for_approval(
        action_type=ActionType.CREATE_IT_TICKET,
        description="Action 1",
        payload={},
    )
    await approval_service.submit_for_approval(
        action_type=ActionType.SEND_SECURITY_ALERT,
        description="Action 2",
        payload={},
    )
    pending = await approval_service.get_pending_actions()
    assert len(pending) == 2


@pytest.mark.asyncio
async def test_approve_action(approval_service):
    action = await approval_service.submit_for_approval(
        action_type=ActionType.CREATE_IT_TICKET,
        description="Test",
        payload={"body": "Hi"},
    )
    decision = ApprovalDecision(
        action_id=action.id,
        status=ApprovalStatus.APPROVED,
    )
    result = await approval_service.decide(decision)
    assert result.status == ApprovalStatus.APPROVED
    assert result.executed is True


@pytest.mark.asyncio
async def test_reject_action(approval_service):
    action = await approval_service.submit_for_approval(
        action_type=ActionType.CREATE_IT_TICKET,
        description="Test",
        payload={"body": "Hi"},
    )
    decision = ApprovalDecision(
        action_id=action.id,
        status=ApprovalStatus.REJECTED,
        feedback="Not appropriate",
    )
    result = await approval_service.decide(decision)
    assert result.status == ApprovalStatus.REJECTED
    assert result.executed is False


@pytest.mark.asyncio
async def test_modify_action(approval_service):
    action = await approval_service.submit_for_approval(
        action_type=ActionType.CREATE_IT_TICKET,
        description="Test",
        payload={"body": "Original"},
    )
    decision = ApprovalDecision(
        action_id=action.id,
        status=ApprovalStatus.MODIFIED,
        modifications={"body": "Modified content"},
    )
    result = await approval_service.decide(decision)
    assert result.status == ApprovalStatus.MODIFIED
    assert result.executed is True


@pytest.mark.asyncio
async def test_decide_nonexistent_action(approval_service):
    """Deciding on a nonexistent action should return rejected."""
    decision = ApprovalDecision(
        action_id="nonexistent-id",
        status=ApprovalStatus.APPROVED,
    )
    result = await approval_service.decide(decision)
    assert result.status == ApprovalStatus.REJECTED
    assert result.executed is False
    assert "not found" in result.message.lower()


@pytest.mark.asyncio
async def test_get_pending_excludes_decided(approval_service):
    """Decided actions should not appear in pending list."""
    action = await approval_service.submit_for_approval(
        action_type=ActionType.CREATE_IT_TICKET,
        description="Test",
        payload={},
    )
    pending = await approval_service.get_pending_actions()
    assert len(pending) == 1

    # Decide the action
    await approval_service.decide(ApprovalDecision(
        action_id=action.id,
        status=ApprovalStatus.APPROVED,
    ))

    pending = await approval_service.get_pending_actions()
    assert len(pending) == 0


@pytest.mark.asyncio
async def test_approval_store_persistence():
    """Test that approval actions are persisted to the store."""
    store = ApprovalStore()
    from src.services.approval_service import ApprovalService
    service = ApprovalService(approval_store=store)

    # Submit action
    action = await service.submit_for_approval(
        action_type=ActionType.CREATE_IT_TICKET,
        description="Test persistence",
        payload={"body": "Hello"},
    )

    # Verify it's in the store
    stored = await store.load(action.id)
    assert stored is not None
    assert stored["action_type"] == "create_it_service_ticket"
    assert stored["description"] == "Test persistence"


@pytest.mark.asyncio
async def test_approval_store_load_on_startup():
    """Test that pending actions are loaded from store on startup."""
    store = ApprovalStore()
    from src.services.approval_service import ApprovalService

    # First service: submit and persist
    service1 = ApprovalService(approval_store=store)
    action = await service1.submit_for_approval(
        action_type=ActionType.CREATE_IT_TICKET,
        description="Persisted action",
        payload={"body": "Hello"},
    )

    # Second service: load from store (simulates restart)
    service2 = ApprovalService(approval_store=store)
    loaded = await service2.get_action(action.id)
    assert loaded is not None
    assert loaded.description == "Persisted action"


@pytest.mark.asyncio
async def test_pending_actions_are_user_scoped():
    from src.services.approval_service import ApprovalService

    service = ApprovalService()
    await service.submit_for_approval(
        action_type=ActionType.CREATE_IT_TICKET,
        description="User A action",
        payload={},
        user_id="user-a",
    )
    await service.submit_for_approval(
        action_type=ActionType.CREATE_IT_TICKET,
        description="User B action",
        payload={},
        user_id="user-b",
    )

    pending_a = await service.get_pending_actions(user_id="user-a")
    pending_b = await service.get_pending_actions(user_id="user-b")

    assert len(pending_a) == 1
    assert len(pending_b) == 1
    assert pending_a[0].user_id == "user-a"
    assert pending_b[0].user_id == "user-b"

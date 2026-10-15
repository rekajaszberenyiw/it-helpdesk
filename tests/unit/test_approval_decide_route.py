"""Unit tests for the approvals decide route: outcome reporting and chat history."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from src.api.models.approval import ActionType, ApprovalDecision, ApprovalStatus
from src.api.routes.approvals import decide_action


class _RecordingMemory:
    def __init__(self) -> None:
        self.entries: list[tuple[str, str, str]] = []

    async def add_entry(self, thread_id, entry) -> None:
        self.entries.append((thread_id, entry.role, entry.content))


def _container(ainvoke: AsyncMock, memory: _RecordingMemory) -> SimpleNamespace:
    return SimpleNamespace(
        compiled_workflow=SimpleNamespace(ainvoke=ainvoke),
        short_term_memory=memory,
    )


async def _submit(approval_service):
    return await approval_service.submit_for_approval(
        action_type=ActionType.CREATE_IT_TICKET,
        description="Laptop request",
        payload={"title": "Laptop Request"},
        thread_id="user-1:chat-1:run-abc",
        chat_thread_id="user-1:chat-1",
        user_id="user-1",
    )


async def _decide(approval_service, action_id, status, container):
    decision = ApprovalDecision(
        action_id=action_id,
        status=status,
        resume_workflow=True,
    )
    with (
        patch("src.api.routes.approvals.get_container", return_value=container),
        patch("src.api.routes.approvals.build_workflow_config", return_value={}),
        patch("src.api.routes.approvals.get_settings", return_value=SimpleNamespace()),
    ):
        return await decide_action(
            decision=decision,
            request=None,
            x_user_id=None,
            approval_service=approval_service,
        )


@pytest.mark.asyncio
async def test_approved_action_returns_execution_result_and_records_chat(approval_service):
    action = await _submit(approval_service)
    memory = _RecordingMemory()
    ainvoke = AsyncMock(return_value={
        "current_node": "supervisor",
        "execution_result": {"status": "executed", "result": "TK-7B36B4 OPEN"},
    })

    response = await _decide(
        approval_service, action.id, ApprovalStatus.APPROVED, _container(ainvoke, memory)
    )

    assert response.executed is True
    assert response.execution_result == {"status": "executed", "result": "TK-7B36B4 OPEN"}
    assert "TK-7B36B4 OPEN" in response.message
    assert memory.entries == [
        ("user-1:chat-1", "assistant", "A jóváhagyott művelet végrehajtva: TK-7B36B4 OPEN"),
    ]


@pytest.mark.asyncio
async def test_failed_execution_is_reported_as_not_executed(approval_service):
    action = await _submit(approval_service)
    memory = _RecordingMemory()
    ainvoke = AsyncMock(return_value={
        "execution_result": {"status": "failed", "error": "MCP server down"},
    })

    response = await _decide(
        approval_service, action.id, ApprovalStatus.APPROVED, _container(ainvoke, memory)
    )

    assert response.executed is False
    assert response.message == "Action failed: MCP server down"
    assert memory.entries[0][2] == "A jóváhagyott művelet sikertelen: MCP server down"


@pytest.mark.asyncio
async def test_resume_exception_is_reported_not_raised(approval_service):
    action = await _submit(approval_service)
    memory = _RecordingMemory()
    ainvoke = AsyncMock(side_effect=RuntimeError("checkpoint missing"))

    response = await _decide(
        approval_service, action.id, ApprovalStatus.APPROVED, _container(ainvoke, memory)
    )

    assert response.executed is False
    assert "checkpoint missing" in response.message
    assert len(memory.entries) == 1


@pytest.mark.asyncio
async def test_rejected_action_ignores_stale_execution_result(approval_service):
    action = await _submit(approval_service)
    memory = _RecordingMemory()
    # State from an earlier action on the same thread must not be reported as this outcome.
    ainvoke = AsyncMock(return_value={
        "execution_result": {"status": "executed", "result": "old ticket"},
    })

    response = await _decide(
        approval_service, action.id, ApprovalStatus.REJECTED, _container(ainvoke, memory)
    )

    assert response.executed is False
    assert response.execution_result is None
    assert response.message == "Action rejected; nothing was executed."
    assert memory.entries[0][2].startswith("A javasolt műveletet elutasították")

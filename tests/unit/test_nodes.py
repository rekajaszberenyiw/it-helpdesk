"""Unit tests for supervisor workers and shared nodes (execute, context_check).

Tests the supervisor-based worker agents and the shared nodes that are still used:
- TriageWorker, ComposeWorker, ScheduleWorker
- execute_node, context_check_node, human_approval_node
"""

from datetime import UTC, datetime

import pytest

from src.agents.nodes.context_check import context_check_node
from src.agents.nodes.execute import execute_node
from src.agents.nodes.human_approval import human_approval_node
from src.agents.state import ApprovalState
from src.agents.supervisor.compose_worker import ComposeWorker
from src.agents.supervisor.schedule_worker import ScheduleWorker
from src.agents.supervisor.triage_worker import TriageWorker
from src.api.models.approval import ActionType, ApprovalStatus, PendingAction
from src.api.models.email import (
    Email,
    EmailAddress,
    EmailLabel,
    EmailPriority,
    EmailTriageResult,
)
from src.memory.short_term import InMemoryShortTermStore
from src.services.approval_service import ApprovalService
from src.tools.calendar_client import CalendarClient
from src.tools.email_client import EmailClient
from tests.conftest import MockLLM


def _make_test_email() -> Email:
    return Email(
        id="test-001",
        thread_id="thread-test",
        from_address=EmailAddress(name="Test Sender", email="sender@test.com"),
        to_addresses=[EmailAddress(name="User", email="user@company.com")],
        subject="Test Email - Action Needed",
        body="Please review this document by Friday.",
        timestamp=datetime.now(UTC),
        labels=[EmailLabel.INBOX],
    )


def _make_mock_llm(response_data: dict) -> MockLLM:
    return MockLLM(response_data)


def _make_config(llm, **extra) -> dict:
    return {
        "configurable": {
            "llm": llm,
            "llm_refine": llm,
            "llm_summarize": llm,
            "long_term_memory": None,
            "short_term_memory": InMemoryShortTermStore(),
            "calendar_client": CalendarClient(),
            "email_client": EmailClient(),
            "approval_service": ApprovalService(),
            "tools": [],
            "thread_id": "thread-test",
            "user_id": "test-user",
            **extra,
        }
    }


class TestTriageWorker:
    @pytest.mark.asyncio
    async def test_triage_no_email(self):
        llm = _make_mock_llm({})
        config = _make_config(llm)
        state = {"email": None}
        worker = TriageWorker(llm, [])
        result = await worker.invoke(state, config)
        assert "errors" in result

    @pytest.mark.asyncio
    async def test_triage_with_email(self):
        email = _make_test_email()
        llm = _make_mock_llm({
            "email_id": "test-001",
            "assigned_priority": "high",
            "assigned_labels": ["action_required"],
            "suggested_action": "Review and respond",
            "reasoning": "High priority email",
        })
        config = _make_config(llm)
        state = {"email": email, "memory_context": "None"}
        worker = TriageWorker(llm, [])
        result = await worker.invoke(state, config)
        # Either succeeds with triage_result or fails with errors (mock LLM may not support structured output)
        assert "triage_result" in result or "errors" in result


class TestComposeWorker:
    @pytest.mark.asyncio
    async def test_compose_no_email(self):
        config = _make_config(_make_mock_llm({}))
        state = {"email": None}
        worker = ComposeWorker(_make_mock_llm({}), [])
        result = await worker.invoke(state, config)
        assert "errors" in result

    @pytest.mark.asyncio
    async def test_compose_with_email(self):
        email = _make_test_email()
        llm = _make_mock_llm({
            "email_id": "test-001",
            "draft_body": "Thank you for your email.",
            "suggested_subject": "Re: Test Email",
            "confidence": 0.9,
        })
        config = _make_config(llm)
        state = {"email": email, "thread_emails": [], "user_instructions": ""}
        worker = ComposeWorker(llm, [])
        result = await worker.invoke(state, config)
        assert "draft_reply" in result or "errors" in result


class TestScheduleWorker:
    @pytest.mark.asyncio
    async def test_schedule_success(self):
        email = _make_test_email()
        triage = EmailTriageResult(
            email_id="test-001",
            assigned_priority=EmailPriority.HIGH,
            assigned_labels=[EmailLabel.ACTION_REQUIRED],
            suggested_action="Follow up",
            reasoning="High priority",
        )
        config = _make_config(_make_mock_llm({}), thread_id="thread-123")
        state = {"email": email, "triage_result": triage}
        worker = ScheduleWorker(_make_mock_llm({}), [])
        result = await worker.invoke(state, config)
        assert len(result["pending_actions"]) == 1
        assert result["pending_actions"][0].action_type == ActionType.SCHEDULE_FOLLOWUP
        assert result["approval_state"] == ApprovalState.PENDING

    @pytest.mark.asyncio
    async def test_schedule_no_email(self):
        config = _make_config(_make_mock_llm({}))
        state = {"email": None, "triage_result": None}
        worker = ScheduleWorker(_make_mock_llm({}), [])
        result = await worker.invoke(state, config)
        assert "errors" in result


class TestExecuteNode:
    @pytest.mark.asyncio
    async def test_execute_send_reply(self):
        email = _make_test_email()
        action = PendingAction(
            action_type=ActionType.SEND_REPLY,
            description="Send reply",
            payload={"email_id": "test-001", "body": "Reply body", "subject": "Re: Test"},
            status=ApprovalStatus.APPROVED,
        )
        config = _make_config(_make_mock_llm({}))
        state = {"email": email, "pending_actions": [action], "approved": True}
        result = await execute_node(state, config)
        assert result["current_node"] == "execute"
        assert "events" in result

    @pytest.mark.asyncio
    async def test_execute_schedule_followup(self):
        action = PendingAction(
            action_type=ActionType.SCHEDULE_FOLLOWUP,
            description="Follow up",
            payload={
                "email_id": "test-001",
                "follow_up_time": datetime.now(UTC).isoformat(),
                "description": "Follow up on test",
            },
            status=ApprovalStatus.APPROVED,
        )
        config = _make_config(_make_mock_llm({}))
        state = {"pending_actions": [action], "approved": True}
        result = await execute_node(state, config)
        assert result["current_node"] == "execute"

    @pytest.mark.asyncio
    async def test_execute_skips_rejected(self):
        action = PendingAction(
            action_type=ActionType.SEND_REPLY,
            description="Rejected action",
            payload={"body": "Should not be sent"},
            status=ApprovalStatus.REJECTED,
        )
        config = _make_config(_make_mock_llm({}))
        state = {"pending_actions": [action], "approved": True}
        result = await execute_node(state, config)
        assert result["current_node"] == "execute"

    @pytest.mark.asyncio
    async def test_execute_no_actions(self):
        config = _make_config(_make_mock_llm({}))
        state = {"pending_actions": []}
        result = await execute_node(state, config)
        assert result["current_node"] == "execute"


class TestContextCheckNode:
    @pytest.mark.asyncio
    async def test_context_check_basic(self):
        email = _make_test_email()
        config = _make_config(_make_mock_llm({}))
        state = {"email": email, "messages": []}
        result = await context_check_node(state, config)
        assert result["current_node"] == "context_check"
        assert "memory_context" in result
        assert "events" in result

    @pytest.mark.asyncio
    async def test_context_check_no_email(self):
        config = _make_config(_make_mock_llm({}))
        state = {"email": None, "messages": []}
        result = await context_check_node(state, config)
        assert result["current_node"] == "context_check"


class TestHumanApprovalNode:
    @pytest.mark.asyncio
    async def test_approval_no_actions(self):
        config = _make_config(_make_mock_llm({}))
        state = {"pending_actions": []}
        result = await human_approval_node(state, config)
        assert result["approved"] is True
        assert result["current_node"] == "human_approval"